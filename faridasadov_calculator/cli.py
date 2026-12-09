"""Command-line interface for the calculator."""

import argparse
import os
import re
import sys
from typing import Iterable, Sequence

from .core import FUNCTIONS, evaluate_display, evaluate_expression
from .errors import CalculatorError
from .number import NAN_INF_RE, NumberStyle, coerce_style

_STYLE_LABELS = {
    NumberStyle.AUTO: "nokta veya virgül; belirsiz sayılar reddedilir",
    NumberStyle.DECIMAL_POINT: "ondalık ayırıcı nokta; virgül reddedilir",
    NumberStyle.DECIMAL_COMMA: "ondalık ayırıcı virgül; nokta reddedilir",
}

# A bare option-like token after -e/--expression is ambiguous with valid
# double-unary expressions such as --2 and --pi. Preserve unknown options so
# argparse can diagnose them, while still attaching values that are clearly
# expressions or begin with a known calculator name.
_OPTION_LIKE_RE = re.compile(r"^--?[A-Za-z][A-Za-z0-9_-]*(?:=.*)?$")
_EXPRESSION_NAMES = frozenset(FUNCTIONS) | {"pi", "e"}


def _is_unknown_option(value: str) -> bool:
    if not _OPTION_LIKE_RE.fullmatch(value):
        return False
    # Calculator expressions never contain '=', so an attached value is
    # unambiguously option syntax (for example, --pi=1 or -e=2).
    if "=" in value:
        return True
    name = value.lstrip("-").lower()
    return name not in _EXPRESSION_NAMES and not NAN_INF_RE.fullmatch(name)


def parse_style(value: str) -> NumberStyle:
    """Translate a command-line ``--number-style`` value.

    ``auto`` keeps the locale-independent default; ``point`` and ``comma``
    fix the decimal separator, which is how a user states the locale that
    ``auto`` refuses to guess.
    """
    try:
        return NumberStyle(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"geçersiz sayı biçimi: '{value}' "
            f"(seçenekler: {', '.join(s.value for s in NumberStyle)})"
        ) from None


class _SingleExpressionAction(argparse.Action):
    """Store a single ``-e``/``--expression`` value, rejecting duplicates."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[object] | None,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest, None) is not None:
            parser.error(
                f"argument {option_string}: "
                + (
                    "may only be specified once"
                    if getattr(parser, "language", "tr") == "en"
                    else "yalnızca bir kez belirtilebilir"
                )
            )
        setattr(namespace, self.dest, values)


class _LanguageParser(argparse.ArgumentParser):
    language: str


def _build_parser(language: str = "tr") -> argparse.ArgumentParser:
    english = language == "en"
    parser = _LanguageParser(
        prog="calculator",
        description="Expression calculator."
        if english
        else "Türkçe arayüzlü ifade hesap makinesi.",
        allow_abbrev=False,
    )
    parser.language = language
    parser.add_argument(
        "--language",
        choices=("tr", "en"),
        default="tr",
        help="UI language (default: tr)" if english else "arayüz dili (varsayılan: tr)",
    )

    def style_arg(value: str) -> NumberStyle:
        try:
            return parse_style(value)
        except argparse.ArgumentTypeError:
            if english:
                raise argparse.ArgumentTypeError(
                    f"invalid number style: '{value}' (choose from auto, point, comma)"
                ) from None
            raise

    parser.add_argument(
        "--number-style",
        type=style_arg,
        default=None,
        metavar="{auto,point,comma}",
        help=(
            "number format: auto rejects ambiguous literals; point or comma selects a decimal separator (default: CALCULATOR_NUMBER_STYLE or auto)"
            if english
            else "sayıları okuma biçimi: auto (varsayılan; CALCULATOR_NUMBER_STYLE ile değiştirilebilir) noktayı ve virgülü "
            "ondalık ayırıcı sayar ve 1,000 gibi belirsiz sayıları reddeder; "
            "point ondalık ayırıcıyı nokta, comma virgül olarak sabitler "
            "(diğeri binlik ayırıcı sayılır ve desteklenmez)"
        ),
    )
    parser.add_argument(
        "-e",
        "--expression",
        action=_SingleExpressionAction,
        metavar="EXPRESSION" if english else "İFADE",
        help="evaluate one expression and exit"
        if english
        else "değerlendirilecek tek bir ifade; sonucu yazdırıp çıkılır",
    )
    parser.add_argument(
        "file",
        nargs="?",
        metavar="FILE" if english else "DOSYA",
        help='read expressions line by line; "-" reads standard input'
        if english
        else 'satır satır okunacak ifade dosyası; "-" standart girdiyi okur',
    )
    return parser


def _english_error(error: ValueError) -> str:
    """Localize known calculator errors; retain unexpected error details."""
    return error.localized("en") if isinstance(error, CalculatorError) else str(error)


def _error_text(error: ValueError, language: str) -> str:
    label = "Error" if language == "en" else "Hata"
    message = _english_error(error) if language == "en" else str(error)
    return f"{label}: {message}"


def _evaluate_for_display(expr: str, style: NumberStyle) -> float:
    """Evaluate raw input, then apply the CLI's exact-trig display convention.

    Exact roots can rescue a raw domain or complex-power error, such as
    ``(-1) ** sin(pi)``. If display evaluation also fails, preserve the raw
    error so genuinely invalid expressions are not hidden.
    """
    try:
        result = evaluate_expression(expr, style)
    except ValueError as raw_error:
        try:
            return evaluate_display(expr, style)
        except (ValueError, OverflowError):
            raise raw_error from None
    return evaluate_display(expr, style, result)


def _display_result(expr: str, result: float, style: NumberStyle) -> str:
    """Format a display-only re-evaluation with exact trig roots."""
    return _format_result(evaluate_display(expr, style, result))


def _format_result(result: float) -> str:
    """Format a result for display, showing negative zero as zero."""
    if result == 0:
        result = 0.0
    return f"{result:.15g}"


def _run_batch(
    source: Iterable[str], number_style: NumberStyle, language: str = "tr"
) -> bool:
    """Read expressions from ``source`` one per line and print each result.

    Blank lines are skipped. A ``ValueError`` on one line is reported as a
    ``Hata:`` line and processing continues with the next line, so a single
    bad expression does not abort the whole batch. Returns ``True`` if every
    evaluated line succeeded, or ``False`` if at least one line failed.
    """
    had_error = False
    for line in source:
        expr = line.strip()
        if not expr:
            continue
        try:
            result = _evaluate_for_display(expr, number_style)
        except ValueError as error:
            print(_error_text(error, language))
            had_error = True
            continue
        print(f"{'Result' if language == 'en' else 'Sonuç'}: {_format_result(result)}")
    return not had_error


def _expression_args(argv: Sequence[str]) -> list[str]:
    """Attach explicit expression values so argparse accepts leading minuses.

    Preserve recognized options and the end-of-options marker, so missing
    values still produce argparse's normal diagnostics. ``-e`` itself is a
    valid expression (negated Euler's constant), so ``["-e", "-e"]`` attaches
    the second ``-e`` as the expression value rather than treating it as a
    missing-argument error.
    """
    normalized: list[str] = []
    non_expr_options = {
        "-h",
        "--help",
        "--expression",
        "--number-style",
        "--language",
        "--",
    }
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            normalized.extend(argv[i:])
            break
        if arg in {"--number-style", "--language"} and i + 1 < len(argv):
            normalized.extend(argv[i : i + 2])
            i += 2
        elif (
            arg in {"-e", "--expression"}
            and i + 1 < len(argv)
            and argv[i + 1].split("=", 1)[0] not in non_expr_options
            and not _is_unknown_option(argv[i + 1])
        ):
            normalized.append(f"{arg}={argv[i + 1]}")
            i += 2
        else:
            normalized.append(arg)
            i += 1
    return normalized


def main(
    argv: Sequence[str] | None = None, *, style: NumberStyle | str | None = None
) -> None:
    """Run the interactive CLI, or a non-interactive batch/single-expression mode.

    ``argv`` and ``style`` exist so tests and embedders can supply the parsed
    arguments directly; ``style`` overrides what ``argv`` would select.

    When ``-e``/``--expression`` is given, the single expression is evaluated
    and the result is printed (no banner), exiting non-zero on error. When a
    positional ``file`` is given, expressions are read from it one per line
    (use ``-`` for standard input), exiting non-zero after the batch if any
    line failed. Otherwise the interactive loop runs.
    """
    normalized = _expression_args(sys.argv[1:] if argv is None else argv)
    # Inspect only actual option positions, not expression or file values.
    probe = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    probe.add_argument("--language", choices=("tr", "en"), default="tr")
    language, _ = probe.parse_known_args(normalized)
    parser = _build_parser(language.language)
    args = parser.parse_args(normalized)
    lang = args.language
    if args.expression is not None and args.file is not None:
        parser.error(
            "--expression and FILE cannot be combined"
            if lang == "en"
            else "--expression ve DOSYA birlikte kullanılamaz"
        )
    if style is not None:
        number_style = coerce_style(style)
    elif args.number_style is not None:
        number_style = args.number_style
    else:
        configured_style = os.environ.get("CALCULATOR_NUMBER_STYLE", "auto")
        try:
            number_style = coerce_style(configured_style)
        except CalculatorError as error:
            parser.error(
                f"CALCULATOR_NUMBER_STYLE: {_english_error(error) if lang == 'en' else error}"
            )

    # Single-expression mode: clean, scripting-friendly output, no banner.
    if args.expression is not None:
        try:
            result = _evaluate_for_display(args.expression, number_style)
        except ValueError as error:
            print(_error_text(error, lang))
            sys.exit(1)
        print(f"{'Result' if lang == 'en' else 'Sonuç'}: {_format_result(result)}")
        return

    # Batch mode: expressions from a file (one per line) or from stdin ("-").
    if args.file is not None:
        try:
            if args.file == "-":
                succeeded = _run_batch(sys.stdin, number_style, lang)
            else:
                with open(args.file, encoding="utf-8") as source:
                    succeeded = _run_batch(source, number_style, lang)
        except (OSError, UnicodeError) as error:
            print(
                f"{'Error: Could not read input' if lang == 'en' else 'Hata: Girdi okunamadı'}: {error}",
                file=sys.stderr,
            )
            sys.exit(1)
        if not succeeded:
            sys.exit(1)
        return

    if lang == "en":
        print("Calculator")
        print(
            "Operators: +, -, *, /, %, ** or ^ (power); implicit multiplication supported"
        )
        print(
            "Functions: sqrt, sin, cos, tan, asin, acos, atan, log, ln, exp, abs, floor, ceil"
        )
        print("Constants: pi, e")
        print(f"Number style: {number_style.value}")
        print("Enter 'q' or 'quit' to exit")
    else:
        print("Hesap Makinesi")
        print("İşlemler: +, -, *, /, %, ** veya ^ (üs alma)")
        print(
            "Fonksiyonlar: sqrt, sin, cos, tan, asin, acos, atan, log, ln, exp, abs, floor, ceil"
        )
        print("Sabitler: pi, e")
        print("Parantez desteklenir: (5 + 3) * 2")
        print("Örnekler: 5 + 3 * 2, (5 + 3) * 2, sqrt(25), 2 ** 3, sin(pi/2)")
        if number_style == NumberStyle.AUTO:
            print(
                "Sayı biçimi: otomatik (belirsiz sayılar reddedilir; --number-style point|comma)"
            )
        else:
            print(f"Sayı biçimi: {number_style.value} ({_STYLE_LABELS[number_style]})")
        print("Çıkmak için 'q' veya 'quit' yazın")
    while True:
        try:
            expr = input(
                "\nEnter expression (e.g. 5 + 3): "
                if lang == "en"
                else "\nİşlem girin (örn: 5 + 3): "
            )
            if expr.strip().lower() in {"q", "quit"}:
                break
            if not expr.strip():
                continue

            result = _evaluate_for_display(expr, number_style)
            print(f"{'Result' if lang == 'en' else 'Sonuç'}: {_format_result(result)}")

        except ValueError as e:
            print(_error_text(e, lang))
        except KeyboardInterrupt:
            print("\nExiting..." if lang == "en" else "\nÇıkılıyor...")
            break
        except EOFError:
            break

    print("Goodbye!" if lang == "en" else "Güle güle!")
