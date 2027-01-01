"""Command-line interface for the calculator."""

import argparse
import contextlib
import errno
import json
import os
import re
import sys
from contextvars import ContextVar
from decimal import Decimal
from functools import partial
from typing import Any, Callable, Mapping, NoReturn, Sequence, TextIO

from .._version import __version__
from ..cas import (
    MAX_CAS_OPERATIONS,
    SymbolicSession,
    symbolic_operation,
)
from ..complex_numbers import evaluate_complex
from ..core import (
    CONSTANTS,
    DEFAULT_MAX_OPERATIONS,
    FUNCTIONS,
    MAX_EXPRESSION_LENGTH,
    AngleUnit,
    CalculatorSession,
    evaluate_display,
    evaluate_expression,
    evaluate_for_display,
    format_integer_bases,
)
from ..errors import CalculatorError
from ..number import (
    DECIMAL_CONTEXT,
    NAN_INF_RE,
    NumberStyle,
    coerce_style,
    validate_precision,
)
from ..persistence import load_config as _load_config_file
from ..persistence import load_session as _load_session_file
from ..persistence import save_session as _save_session_file
from ..tokenizer import _identifier_end, _normalize_word
from ..units import convert_units
from ._shared import _caret_lines as _caret_lines
from ._shared import _check_expression_encoding as _check_expression_encoding
from ._shared import _error_text as _error_text
from ._shared import _escape_controls as _escape_controls
from ._shared import _format_result as _format_result
from ._shared import _format_symbolic_cli as _format_symbolic_cli
from ._shared import _is_integral_result as _is_integral_result
from ._shared import _json_error as _json_error
from ._shared import _json_number as _json_number
from ._shared import _json_success as _json_success
from ._shared import _json_symbolic_success as _json_symbolic_success
from ._shared import _print_diagnostic as _print_diagnostic
from ._shared import _read_bounded_line as _read_bounded_line
from ._shared import _result_number_type as _result_number_type
from ._shared import _safe_print as _safe_print
from ._shared import _text_width as _text_width

_STYLE_LABELS = {
    NumberStyle.AUTO: "nokta veya virgül; belirsiz sayılar reddedilir",
    NumberStyle.DECIMAL_POINT: "ondalık ayırıcı nokta; virgül reddedilir",
    NumberStyle.DECIMAL_COMMA: "ondalık ayırıcı virgül; nokta reddedilir",
    NumberStyle.GROUPED_POINT: "ondalık nokta, binlik virgül",
    NumberStyle.GROUPED_COMMA: "ondalık virgül, binlik nokta",
}
_FUNCTION_LIST = ", ".join(FUNCTIONS)
_CONSTANT_LIST = ", ".join(CONSTANTS)
_LIVE_PREVIEW_READER: ContextVar[Callable[[str], str] | None] = ContextVar(
    "calculator_live_preview_reader", default=None
)


def _configure_streams() -> None:
    """Make stdout/stderr degrade instead of crashing on narrow encodings.

    The Turkish UI always prints characters such as "ç", and diagnostics may
    echo any character the user typed. On an ASCII-only stdout (for example
    ``PYTHONIOENCODING=ascii`` under a cron job or CI runner) the default
    strict error handler would raise ``UnicodeEncodeError`` mid-output and
    print a traceback. Backslash-escaping keeps the output readable ASCII and
    the exit status meaningful. Streams without ``reconfigure`` (embedders,
    pytest capture objects) are left untouched.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        # A closed or already-detached stream is nothing to fix here.
        with contextlib.suppress(ValueError, OSError):
            reconfigure(errors="backslashreplace")


def _exit_after_output_failure(status: int = 1) -> NoReturn:
    """Replace stdout with /dev/null and exit with ``status``.

    A downstream consumer such as ``head`` closing the pipe (or Ctrl-C during
    batch input) must not produce a traceback. Redirecting stdout to /dev/null
    prevents the interpreter's own "Exception ignored in" flush error on
    shutdown.
    """
    _redirect_stdout_to_devnull()
    if os.name == "nt" and sys.stdout is not None and sys.stdout is sys.__stdout__:
        # Windows FileIO retains the original OS handle even after dup2.
        # Replace both references before closing it to prevent shutdown flushes.
        original = sys.stdout
        assert original is not None
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        setattr(sys, "__stdout__", sys.stdout)
        with contextlib.suppress(OSError, ValueError):
            original.close()
    sys.exit(status)


def _redirect_stdout_to_devnull() -> None:
    """Point file descriptor 1 at /dev/null, ignoring platforms without it."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)
    except (OSError, ValueError, AttributeError):
        pass


def _flush_stdout_or_exit(status: int) -> None:
    """Flush stdout before a ``sys.exit()`` status propagates.

    ``main()`` flushes inside its exception handler so a closed downstream
    pipe surfaces as ``BrokenPipeError`` there instead of an "Exception
    ignored" traceback (and CPython's flush-failure status 120) during
    interpreter shutdown. Exits through ``sys.exit()`` skip that flush, so
    they route through here: if the flush itself fails, the /dev/null
    redirection silences the shutdown flush and the status keeps the
    documented contract — a cut-short success (``--help`` into a closed
    pipe) becomes status 1, like the evaluation paths.
    """
    try:
        sys.stdout.flush()
    except (OSError, UnicodeEncodeError):
        _exit_after_output_failure(status or 1)


# A bare option-like token after -e/--expression is ambiguous with valid
# double-unary expressions such as --2 and --pi. Preserve unknown options so
# argparse can diagnose them, while still attaching values that are clearly
# expressions or begin with a known calculator name.
#
# Option names start with a letter followed by letters, digits, '-' or '_', and
# never contain expression punctuation. Requiring that shape keeps real
# negated calls such as "-log2(8)" or "-floor(2.5)" working: their trailing
# "(" or "." means no option could have that spelling.
_OPTION_LIKE_RE = re.compile(r"^--?[A-Za-z][A-Za-z0-9_-]*(?:=.*)?$")
_EXPRESSION_NAMES = frozenset(FUNCTIONS) | frozenset(CONSTANTS) | {"ans"}


def _is_implicit_multiplication_name(name: str) -> bool:
    """True for names such as ``pi2``/``e2``/``ans2`` (but not ``ex``).

    The parser reads trailing digits after a known constant as implicit
    multiplication, so ``-pi2`` is an expression. An option could have the
    same spelling, which is why only a known name followed by *digits* counts:
    ``-ex`` stays an unknown-option error.
    """
    for candidate in _EXPRESSION_NAMES:
        rest = name[len(candidate) :]
        if name.startswith(candidate) and rest and rest.isascii() and rest.isdigit():
            return True
    return False


def _is_unknown_option(value: str) -> bool:
    """Decide whether a token after ``-e`` is an option rather than an expression.

    Only letter/digit/dash/underscore names reach this point, so punctuation
    such as ``-floor(2.5)`` is attached to the expression by the caller. A name
    that is exactly a calculator name (``--pi``), a NaN/infinity spelling, or a
    known name plus trailing digits (``-pi2``) is an expression; anything else
    is left for argparse to diagnose as an unknown option.
    """
    if not _OPTION_LIKE_RE.fullmatch(value):
        return False
    # Calculator expressions never contain '=', so an attached value is
    # unambiguously option syntax (for example, --pi=1 or -e=2).
    if "=" in value:
        return True
    name = value.lstrip("-").lower()
    if name in _EXPRESSION_NAMES or NAN_INF_RE.fullmatch(name):
        return False
    return not _is_implicit_multiplication_name(name)


def parse_style(value: str) -> NumberStyle:
    """Parse a number style, raising ``CalculatorError`` for invalid values.

    ``auto`` keeps the locale-independent default; ``point`` and ``comma``
    fix the decimal separator, which is how a user states the locale that
    ``auto`` refuses to guess. The argparse adapter translates this public
    ``ValueError`` into its own command-line diagnostic.
    """
    return coerce_style(value)


def _default_language(environ: Mapping[str, str] | None = None) -> str:
    """Pick English or Turkish from the active locale, defaulting to Turkish."""
    env = os.environ if environ is None else environ
    for candidate in env.get("LANGUAGE", "").split(":"):
        language = re.split(r"[-_.@]", candidate, maxsplit=1)[0].lower()
        if language in {"en", "tr"}:
            return language
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(variable, "")
        if not value:
            continue
        language = re.split(r"[-_.@]", value, maxsplit=1)[0].lower()
        return language if language in {"en", "tr"} else "tr"
    return "tr"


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
    output: TextIO | None = None
    errors: TextIO | None = None

    def _print_message(self, message: str | None, file: Any = None) -> None:
        if message:
            target = self.errors if file is sys.stderr else self.output
            super()._print_message(message, target if target is not None else file)

    def error(self, message: str) -> NoReturn:
        super().error(_escape_controls(message))


def _build_parser(
    language: str = "tr", *, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> argparse.ArgumentParser:
    english = language == "en"
    parser = _LanguageParser(
        prog="calculator",
        usage="%(prog)s [OPTIONS] [-e EXPRESSION | FILE]"
        if english
        else "%(prog)s [SEÇENEKLER] [-e İFADE | DOSYA]",
        description="Expression calculator."
        if english
        else "Türkçe arayüzlü ifade hesap makinesi.",
        allow_abbrev=False,
    )
    parser.language = language
    parser.output = stdout
    parser.errors = stderr
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="use raw numerical semantics (no exact-root adjustment)"
        if english
        else "ham sayısal hesabı kullan (tam kök düzeltmesi yok)",
    )
    parser.add_argument(
        "--angle-unit",
        choices=tuple(unit.value for unit in AngleUnit),
        default=None,
        metavar="{radians,degrees}",
        help="angle unit for trigonometric functions (default: radians)"
        if english
        else "trigonometri fonksiyonlarının açı birimi (varsayılan: radians)",
    )
    parser.add_argument(
        "--precision",
        type=int,
        metavar="DIGITS",
        help="use Decimal arithmetic at 2..1000 significant digits"
        if english
        else "2..1000 anlamlı basamakta Decimal hesabı kullan",
    )
    parser.add_argument(
        "--max-operations",
        type=int,
        metavar="N",
        help=(
            "operation/work budget per expression, not a time limit "
            f"(default: {DEFAULT_MAX_OPERATIONS} numeric, {MAX_CAS_OPERATIONS} CAS)"
        )
        if english
        else (
            "ifade başına işlem/iş yükü bütçesi; süre sınırı değildir "
            f"(varsayılan: sayısal {DEFAULT_MAX_OPERATIONS}, CAS {MAX_CAS_OPERATIONS})"
        ),
    )
    parser.add_argument(
        "--unit-prefixes",
        action="store_true",
        help="enable engineering prefixes (2k = 2000, 4G/3.2n) in expressions"
        if english
        else "mühendislik öneklerini etkinleştir (2k = 2000, 4G/3.2n)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="write JSON records (JSON Lines in batch/stream mode)"
        if english
        else "JSON kayıtları yaz (toplu/akış modunda JSON Lines)",
    )
    parser.add_argument(
        "--language",
        choices=("tr", "en"),
        default=language,
        help=(
            f"UI language (default: {language})"
            if english
            else f"arayüz dili (varsayılan: {language})"
        ),
    )

    def style_arg(value: str) -> NumberStyle:
        try:
            return parse_style(value)
        except CalculatorError as error:
            message = error.localized("en" if english else "tr")
            message = message.replace(
                "Unknown number style" if english else "Bilinmeyen sayı biçimi",
                "invalid number style" if english else "geçersiz sayı biçimi",
            )
            choices = ", ".join(style.value for style in NumberStyle)
            message += (
                f" (choose from {choices})" if english else f" (seçenekler: {choices})"
            )
            raise argparse.ArgumentTypeError(message) from None

    parser.add_argument(
        "--number-style",
        type=style_arg,
        default=None,
        metavar="{auto,point,comma,grouped-point,grouped-comma}",
        help=(
            "number format: auto, point, comma, grouped-point (1,000.5), or grouped-comma (1.000,5); default: CALCULATOR_NUMBER_STYLE or point"
            if english
            else "sayıları okuma biçimi: auto noktayı ve virgülü "
            "ondalık ayırıcı sayar ve 1,000 gibi belirsiz sayıları reddeder; "
            "point ondalık ayırıcıyı nokta, comma virgül olarak sabitler "
            "grouped-point ve grouped-comma binlik ayırıcıyı destekler "
            "(varsayılan point; CALCULATOR_NUMBER_STYLE ile değiştirilebilir)"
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--cas",
        action="store_true",
        help="enter symbolic CAS mode (exact rationals, symbols, and SymPy)"
        if english
        else "sembolik CAS kipini aç (tam kesirler, semboller ve SymPy)",
    )
    modes.add_argument(
        "--complex",
        action="store_true",
        help="use complex numbers with -e"
        if english
        else "-e ile karmaşık sayıları kullan",
    )
    modes.add_argument(
        "--simplify",
        action="store_true",
        help="symbolically simplify an expression with -e"
        if english
        else "-e ifadesini sembolik olarak sadeleştir",
    )
    modes.add_argument(
        "--differentiate",
        action="store_true",
        help="symbolically differentiate with respect to --wrt"
        if english
        else "--wrt değişkenine göre sembolik türev al",
    )
    modes.add_argument(
        "--solve",
        action="store_true",
        help="solve an equation or expression equal to zero with -e"
        if english
        else "-e denklemine veya sıfıra eşit ifadeye çözüm bul",
    )
    modes.add_argument(
        "--integrate",
        action="store_true",
        help="symbolically integrate with respect to --wrt"
        if english
        else "--wrt değişkenine göre sembolik integral al",
    )
    modes.add_argument(
        "--factor",
        action="store_true",
        help="factor a symbolic expression with -e"
        if english
        else "-e ifadesini çarpanlarına ayır",
    )
    modes.add_argument(
        "--expand",
        action="store_true",
        help="expand a symbolic expression with -e"
        if english
        else "-e sembolik ifadesini aç",
    )
    modes.add_argument(
        "--analyze",
        action="store_true",
        help="show symbolic analysis for -e"
        if english
        else "-e ifadesinin sembolik analizini göster",
    )
    modes.add_argument(
        "--limit",
        nargs=2,
        metavar=("VARIABLE", "POINT"),
        help="compute a limit, e.g. --limit x 0 -e 'sin(x)/x'"
        if english
        else "limit hesapla; örn. --limit x 0 -e 'sin(x)/x'",
    )
    modes.add_argument(
        "--series",
        nargs=3,
        metavar=("VARIABLE", "POINT", "ORDER"),
        help="compute a series, e.g. --series x 0 6 -e 'exp(x)'"
        if english
        else "seri açılımı al; örn. --series x 0 6 -e 'exp(x)'",
    )
    modes.add_argument(
        "--convert",
        nargs=2,
        metavar=("FROM", "TO"),
        help="convert the value of -e between units"
        if english
        else "-e değerini belirtilen birimler arasında çevir",
    )
    parser.add_argument(
        "--wrt",
        default="x",
        metavar="VARIABLE",
        help="differentiation/integration variable (default: x)"
        if english
        else "türev/integral değişkeni (varsayılan: x)",
    )
    parser.add_argument(
        "--order",
        type=int,
        default=1,
        metavar="N",
        help="derivative order (1..32; default: 1)"
        if english
        else "türev derecesi (1..32; varsayılan: 1)",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="load defaults (style/precision/angle/mode) from a JSON config file"
        if english
        else "JSON yapılandırma dosyasından varsayılanları yükle",
    )
    parser.add_argument(
        "--session-file",
        default=None,
        metavar="PATH",
        help="load session variables from PATH at start and save them back at exit (JSON, offline)"
        if english
        else "oturum değişkenlerini başlangıçta PATH'ten yükle ve çıkışta geri kaydet (JSON, çevrimdışı)",
    )
    parser.add_argument(
        "--bases",
        action="store_true",
        help="show integer results as decimal = hex = binary"
        if english
        else "tam sayı sonuçlarını ondalık = hex = ikili olarak göster",
    )
    parser.add_argument(
        "--bit-width",
        type=int,
        default=None,
        metavar="N",
        help="bit width (1..64) for --bases padding and overflow marking"
        if english
        else "--bases dolgusu ve taşma işareti için bit genişliği (1..64)",
    )
    parser.add_argument(
        "--latex",
        action="store_true",
        help="print the symbolic result as LaTeX"
        if english
        else "sembolik sonucu LaTeX olarak yazdır",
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


def _english_error(error: Exception) -> str:
    """Localize known calculator errors; retain unexpected error details."""
    return error.localized("en") if isinstance(error, CalculatorError) else str(error)


def _evaluate_for_display(
    expr: str,
    style: NumberStyle,
    raw: bool = False,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
    unit_prefixes: bool = False,
) -> float | Decimal:
    """Select raw API semantics or the CLI exact-root display convention."""
    evaluator = evaluate_expression if raw else evaluate_for_display
    return evaluator(  # type: ignore[return-value]
        expr,
        style,
        names=names,
        precision=precision,
        angle_unit=angle_unit,
        max_operations=(
            DEFAULT_MAX_OPERATIONS if max_operations is None else max_operations
        ),
        unit_prefixes=unit_prefixes,
    )


def _display_result(
    expr: str, result: float | Decimal | str, style: NumberStyle
) -> str:
    """Format using the shared single-parse display evaluator and raw ``result``."""
    return _format_result(evaluate_display(expr, style, result))


def _session_path_exists(path: str) -> bool:
    """Treat inaccessible or dangling paths as existing so they are not clobbered."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return os.path.lexists(path)
    except (OSError, ValueError):
        return True
    return True


def _maybe_load_session(
    session: Any,
    path: str | None,
    *,
    lang: str,
    stream: TextIO,
    settings_overrides: Mapping[str, Any] | None = None,
) -> bool:
    """Load a session file, returning whether it is safe to save back."""
    if not path or not _session_path_exists(path):
        return True
    try:
        _load_session_file(session, path, settings_overrides=settings_overrides)
    except CalculatorError as error:
        print(
            "Warning: could not load session file"
            if lang == "en"
            else "Uyarı: oturum dosyası yüklenemedi",
            file=stream,
        )
        print(_english_error(error) if lang == "en" else str(error), file=stream)
        return False
    return True


def _maybe_save_session(
    session: Any,
    path: str | None,
    *,
    safe_to_save: bool = True,
    lang: str = "en",
    stream: TextIO | None = None,
) -> bool:
    """Persist a session unless an existing file failed to load.

    ``--session-file`` is an explicit request for persistence, so a save
    failure is reported on stderr (permission problems, size limits, or a
    value the session format cannot encode) instead of being swallowed, and
    the caller exits non-zero. Returns ``False`` when saving was attempted
    and failed; skipping (no path, or an unloadable existing file) counts
    as success because those cases already warned. The write itself stays
    atomic, so a failed save never clobbers the previous file.
    """
    if not path or not safe_to_save:
        return True
    try:
        _save_session_file(session, path)
    except (CalculatorError, OSError, TypeError, ValueError) as error:
        destination = stream if stream is not None else sys.stderr
        print(
            "Error: could not save session file"
            if lang == "en"
            else "Hata: oturum dosyası kaydedilemedi",
            file=destination,
        )
        print(_english_error(error) if lang == "en" else str(error), file=destination)
        return False
    return True


def _session_was_loaded(path: str | None, safe_to_save: bool) -> bool:
    return bool(path and safe_to_save and _session_path_exists(path))


def _display_bit_width(
    session: Any,
    configured_width: int | None,
    *,
    session_loaded: bool,
    explicitly_set: bool,
) -> int | None:
    if explicitly_set and configured_width is not None:
        return configured_width
    if session_loaded and isinstance(session, CalculatorSession):
        return session.bit_width
    return configured_width


def _validate_single_expression(expr: str) -> None:
    """Validate single-expression CLI input in batch-compatible order."""
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)
    _check_expression_encoding(expr)


def _read_interactive(prompt: str) -> str:
    preview_reader = _LIVE_PREVIEW_READER.get()
    if preview_reader is not None:
        return preview_reader(prompt)
    print(prompt, end="", flush=True)
    line = _read_bounded_line(sys.stdin)
    if line is None:
        raise EOFError
    return line


def _read_interactive_with_preview(
    prompt: str, preview_reader: Callable[[str], str]
) -> str:
    """Use a temporary context so existing ``_read_interactive`` hooks remain valid."""
    token = _LIVE_PREVIEW_READER.set(preview_reader)
    try:
        return _read_interactive(prompt)
    finally:
        _LIVE_PREVIEW_READER.reset(token)


_PREVIEW_IDENTIFIER_RE = re.compile(r"(?:[^\W\d]|_)[\w]*")


def _preview_references(expression: str) -> set[str]:
    """Find names used by a preview without materializing the whole session."""
    return {
        _normalize_word(match.group())
        for match in _PREVIEW_IDENTIFIER_RE.finditer(expression)
    }


def _preview_history_names(session: Any, references: set[str]) -> dict[str, Any]:
    """Resolve only explicitly referenced history slots from a live session."""
    names: dict[str, Any] = {}
    history = session._history
    if "_" in references and history:
        names["_"] = history[-1]
    for name in references:
        if not name.startswith("_") or name == "_":
            continue
        index_text = name[1:]
        if index_text.isascii() and index_text.isdigit() and len(index_text) <= 8:
            index = int(index_text)
            if 1 <= index <= len(history):
                names[name] = history[index - 1]
    return names


class _NumericPreviewSession(CalculatorSession):
    """Shallow, name-limited session snapshot used by live numeric previews."""

    def __init__(self, source: CalculatorSession, expression: str) -> None:
        super().__init__(
            source.style,
            precision=source.precision,
            angle_unit=source.angle_unit,
            bit_width=source.bit_width,
            unit_prefixes=source._unit_prefixes,
        )
        references = _preview_references(expression)
        self._variables = {
            name: source._variables[name]
            for name in references
            if name in source._variables
        }
        self._ans = source._ans if "ans" in references else None
        self._preview_source = source
        self._preview_references = references

    def _names(self) -> dict[str, float | Decimal | str]:
        names: dict[str, float | Decimal | str] = dict(self._variables)
        if self._ans is not None:
            names["ans"] = self._ans
        names.update(
            _preview_history_names(self._preview_source, self._preview_references)
        )
        return names


class _SymbolicPreviewSession(SymbolicSession):
    """Shallow, name-limited symbolic snapshot used by the live toolbar."""

    def __init__(self, source: SymbolicSession, expression: str) -> None:
        super().__init__(
            source.style,
            assumptions=source.assumptions,
            unit_prefixes=source._unit_prefixes,
        )
        references = _preview_references(expression)
        self._variables = {
            name: source._variables[name]
            for name in references
            if name in source._variables
        }
        self._ans = source._ans if "ans" in references else None
        self._preview_source = source
        self._preview_references = references

    def _scope(self) -> dict[str, Any]:
        names = self._variables.copy()
        if self._ans is not None:
            names["ans"] = self._ans
        names.update(
            _preview_history_names(self._preview_source, self._preview_references)
        )
        return names


def _preview_solves_equation(expression: str) -> bool:
    """True when evaluating ``expression`` would run the automatic solver.

    Mirrors the assignment-vs-equation split in
    ``CalculatorSession._evaluate_inner``: only a plain identifier left of a
    single ``=`` is an assignment. Every other ``=`` is solved through the
    CAS, whose text result the toolbar never displays — previewing it would
    cost a full solve on every keystroke for a result the user never sees.
    Leading ``=`` and read-only ``_name`` targets are excluded because the
    session rejects them before reaching the solver.
    """
    equals = expression.find("=")
    if equals < 0:
        return False
    target = expression[:equals].strip()
    if not target or target.startswith("_"):
        return False
    return not (target[0].isalpha() and _identifier_end(target, 1) == len(target))


def _preview_result(
    expression: str,
    session: CalculatorSession,
    *,
    raw: bool = False,
    max_operations: int | None = None,
) -> float | Decimal | None:
    """Return a live result without committing input to the real session.

    ``?`` queries and equation buffers are skipped before any evaluation:
    both return shapes the toolbar never displays (a report dict or solved
    text), so evaluating them would only add per-keystroke latency.
    """
    if not expression.strip() or len(expression) > MAX_EXPRESSION_LENGTH:
        return None
    if expression.rstrip().endswith("?") or _preview_solves_equation(expression):
        return None

    preview_session = _NumericPreviewSession(session, expression)
    try:
        if max_operations is None:
            result = preview_session.evaluate(expression, raw=raw)
        else:
            result = preview_session.evaluate(
                expression, raw=raw, max_operations=max_operations
            )
    except ValueError:
        # Incomplete and invalid prefixes are normal while the user is typing.
        return None
    # Display functions and solved equations return text, and "?" queries
    # return a report dict; neither has a numeric preview representation.
    if isinstance(result, (str, dict)):
        return None
    return result


def _is_tty(stream: TextIO) -> bool:
    """Return whether a text stream is attached to a terminal."""
    try:
        return stream.isatty()
    except (AttributeError, OSError, ValueError):
        return False


def _create_preview_reader(
    session: CalculatorSession,
    language: str,
    *,
    raw: bool,
    max_operations: int | None,
) -> Callable[[str], str] | None:
    """Build one prompt-toolkit reader whose toolbar previews the current buffer."""
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.formatted_text import FormattedText
    except ImportError:
        # Keep the standard-library input path usable when running directly
        # from a checkout without installing the declared runtime dependency.
        return None

    prompt_session: PromptSession[str] = PromptSession()

    def bottom_toolbar() -> FormattedText:
        expression = prompt_session.default_buffer.text
        result = _preview_result(
            expression, session, raw=raw, max_operations=max_operations
        )
        if result is None:
            return FormattedText([])
        label = "Preview" if language == "en" else "Önizleme"
        return FormattedText(
            [("class:bottom-toolbar", f" {label}: {_format_result(result)} ")]
        )

    def read(prompt: str) -> str:
        return prompt_session.prompt(prompt, bottom_toolbar=bottom_toolbar)

    return read


def _create_symbolic_preview_reader(
    session: SymbolicSession, language: str, *, max_operations: int | None
) -> Callable[[str], str] | None:
    """Create a read-only live preview for CAS expressions."""
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.formatted_text import FormattedText
    except ImportError:
        return None
    prompt_session: PromptSession[str] = PromptSession()

    def bottom_toolbar() -> FormattedText:
        expression = prompt_session.default_buffer.text
        # ``?`` reports and equations are skipped before any evaluation, just
        # like the numeric toolbar: a report is never displayed, and a solved
        # equation would run the whole solver (plus its expensive SymPy
        # transforms) on every keystroke for a result the toolbar cannot show.
        if (
            not expression.strip()
            or expression.rstrip().endswith("?")
            or _preview_solves_equation(expression)
        ):
            return FormattedText([])
        preview_session = _SymbolicPreviewSession(session, expression)
        try:
            result = preview_session.evaluate(
                expression,
                max_operations=MAX_CAS_OPERATIONS
                if max_operations is None
                else max_operations,
            )
        except ValueError:
            return FormattedText([])
        label = "Preview" if language == "en" else "Önizleme"
        rendered = _format_symbolic_cli(result)
        return FormattedText([("class:bottom-toolbar", f" {label}: {rendered} ")])

    def read(prompt: str) -> str:
        return prompt_session.prompt(prompt, bottom_toolbar=bottom_toolbar)

    return read


from .repl import _run_batch, _run_batch_file  # noqa: E402


def _value_option_token_counts(parser: argparse.ArgumentParser) -> dict[str, int]:
    """Map every parser option that takes a value to how many tokens it consumes.

    Derived from the parser's own actions so a newly added value-taking
    option is covered automatically. ``-e``/``--expression`` is excluded
    because it is handled separately by ``_expression_args``.
    """
    counts: dict[str, int] = {}
    for action in parser._actions:
        if not action.option_strings or action.nargs == 0:
            continue
        # Only plain store actions take a value token here; ``-e`` uses its
        # own action class and is handled by ``_expression_args``.
        if not isinstance(action, argparse._StoreAction):
            continue
        count = action.nargs if isinstance(action.nargs, int) else 1
        for option in action.option_strings:
            counts[option] = count
    return counts


def _expression_args(argv: Sequence[str]) -> list[str]:
    """Attach explicit expression values so argparse accepts leading minuses.

    Preserve recognized options and the end-of-options marker, so missing
    values still produce argparse's normal diagnostics. ``-e`` itself is a
    valid expression (negated Euler's constant), so ``["-e", "-e"]`` attaches
    the second ``-e`` as the expression value rather than treating it as a
    missing-argument error.

    The non-expression option set is derived from the parser's own option
    strings (every option except ``-e``) instead of a hand-maintained copy,
    so a newly added option can never be silently consumed as the ``-e``
    value. The value-taking options come from the parser too (see
    ``_value_option_token_counts``); their value tokens are skipped over so
    they are never re-interpreted (for example as a second ``-e`` flag).
    """
    normalized: list[str] = []
    parser = _build_parser("tr")
    non_expr_options = set(parser._option_string_actions) - {"-e"} | {"--"}
    value_options = _value_option_token_counts(parser)
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            normalized.extend(argv[i:])
            break
        if arg in value_options and i + value_options[arg] < len(argv):
            count = value_options[arg]
            normalized.extend(argv[i : i + count + 1])
            i += count + 1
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


def _option_was_supplied(argv: Sequence[str], option: str) -> bool:
    """Recognize both ``--option VALUE`` and ``--option=VALUE`` spellings."""
    prefix = option + "="
    return any(token == option or token.startswith(prefix) for token in argv)


def _main(
    argv: Sequence[str],
    style: NumberStyle | str | None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> None:
    """Argument parsing and the three run modes, without stream plumbing."""
    custom_streams = stdin is not None or stdout is not None or stderr is not None
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    print = partial(_safe_print, file=stdout)
    normalized = _expression_args(sys.argv[1:] if argv is None else argv)
    # Inspect only actual option positions, not expression or file values.
    default_language = _default_language()
    probe = _LanguageParser(add_help=False, allow_abbrev=False)
    probe.output = stdout
    probe.errors = stderr
    probe.add_argument("--language", choices=("tr", "en"), default=default_language)
    language, _ = probe.parse_known_args(normalized)
    parser = _build_parser(language.language, stdout=stdout, stderr=stderr)
    args = parser.parse_args(normalized)
    lang = args.language
    if args.expression is not None and args.file is not None:
        parser.error(
            "--expression and FILE cannot be combined"
            if lang == "en"
            else "--expression ve DOSYA birlikte kullanılamaz"
        )
    if style is not None:
        try:
            number_style = coerce_style(style)
        except CalculatorError as error:
            parser.error(f"style: {_english_error(error) if lang == 'en' else error}")
    elif args.number_style is not None:
        number_style = args.number_style
    else:
        configured_style = os.environ.get("CALCULATOR_NUMBER_STYLE", "point")
        try:
            number_style = coerce_style(configured_style)
        except CalculatorError as error:
            parser.error(
                f"CALCULATOR_NUMBER_STYLE: {_english_error(error) if lang == 'en' else error}"
            )
    try:
        precision = validate_precision(args.precision)
    except CalculatorError as error:
        parser.error(_english_error(error) if lang == "en" else str(error))
    max_operations = args.max_operations
    if max_operations is not None and max_operations < 0:
        parser.error(
            "--max-operations must be a non-negative integer"
            if lang == "en"
            else "--max-operations sıfır veya pozitif bir tamsayı olmalı"
        )
    angle_unit = AngleUnit(args.angle_unit or AngleUnit.RADIANS.value)

    # Optional JSON configuration file (--config): CLI flags win, then the
    # config file, then built-in/environment defaults.
    _config = None
    if getattr(args, "config", None):
        try:
            _config = _load_config_file(args.config)
        except CalculatorError as error:
            parser.error(_english_error(error) if lang == "en" else str(error))
    if _config is not None:
        if args.precision is None and _config.precision is not None:
            precision = _config.precision
        if args.angle_unit is None:
            angle_unit = AngleUnit(_config.angle_unit)
        if not args.unit_prefixes and _config.unit_prefixes:
            args.unit_prefixes = True
        if not args.bases and _config.bases:
            args.bases = True
        if args.bit_width is None:
            args.bit_width = _config.bit_width
        if (
            style is None
            and args.number_style is None
            and _config.style
            and "CALCULATOR_NUMBER_STYLE" not in os.environ
        ):
            try:
                number_style = coerce_style(_config.style)
            except CalculatorError as error:
                parser.error(_english_error(error) if lang == "en" else str(error))
        _any_mode = any(
            (
                args.cas,
                args.complex,
                args.simplify,
                args.differentiate,
                args.solve,
                args.integrate,
                args.factor,
                args.expand,
                args.analyze,
                args.limit is not None,
                args.series is not None,
                args.convert is not None,
            )
        )
        if _config.cas and not _any_mode:
            args.cas = True
        if _config.language and not _option_was_supplied(normalized, "--language"):
            lang = args.language = _config.language

    session_setting_overrides: dict[str, Any] = {}
    if style is not None or args.number_style is not None:
        session_setting_overrides["style"] = number_style
    if args.precision is not None:
        session_setting_overrides["precision"] = precision
    if args.angle_unit is not None:
        session_setting_overrides["angle_unit"] = angle_unit
    if _option_was_supplied(normalized, "--unit-prefixes"):
        session_setting_overrides["unit_prefixes"] = True
    if _option_was_supplied(normalized, "--bit-width") and args.bit_width is not None:
        session_setting_overrides["bit_width"] = args.bit_width
    if args.bit_width is not None and not 1 <= args.bit_width <= 64:
        parser.error(
            "--bit-width must be an integer from 1 through 64"
            if lang == "en"
            else "--bit-width 1 ile 64 arasında bir tamsayı olmalı"
        )

    symbolic = any(
        (
            args.simplify,
            args.differentiate,
            args.solve,
            args.integrate,
            args.factor,
            args.expand,
            args.analyze,
            args.limit is not None,
            args.series is not None,
        )
    )
    advanced = args.complex or symbolic or args.convert is not None
    if advanced and args.expression is None:
        parser.error(
            "symbolic operations, --complex and --convert require -e"
            if lang == "en"
            else "sembolik işlemler, --complex ve --convert için -e gerekir"
        )
    if args.latex and not (args.cas or symbolic):
        parser.error(
            "--latex requires --cas or a symbolic operation"
            if lang == "en"
            else "--latex için --cas veya sembolik bir işlem gerekir"
        )
    if (args.complex or symbolic) and (
        precision is not None or angle_unit != AngleUnit.RADIANS
    ):
        parser.error(
            "complex and symbolic operations do not support --precision or degrees"
            if lang == "en"
            else "karmaşık ve sembolik işlemler --precision veya dereceyi desteklemez"
        )
    if args.cas and angle_unit != AngleUnit.RADIANS:
        parser.error(
            "--cas uses symbolic radians and does not accept --angle-unit degrees"
            if lang == "en"
            else "--cas sembolik radyan kullanır; --angle-unit degrees desteklenmez"
        )

    # Single-expression mode: output one value/record and do not print a banner.
    if args.expression is not None:
        single_session = CalculatorSession(
            number_style,
            precision=precision,
            angle_unit=angle_unit,
            bit_width=args.bit_width if args.bit_width is not None else 32,
            unit_prefixes=args.unit_prefixes,
        )
        session_save_safe = True
        if not args.cas:
            # A CAS run loads the file into the symbolic session created
            # below; loading it into the numeric one as well would only warn
            # about the (expected) session-kind mismatch.
            session_save_safe = _maybe_load_session(
                single_session,
                getattr(args, "session_file", None),
                lang=lang,
                stream=stderr,
                settings_overrides=session_setting_overrides,
            )
        symbolic_assignment: str | None = None
        # Text output prints a ``?`` report on its own lines (like every
        # other report), while JSON records keep the assignment field.
        text_assignment: str | None = None
        cas_session_save_safe = True
        try:
            _validate_single_expression(args.expression)
            result: Any
            if args.cas:
                cas_session = SymbolicSession(
                    number_style, unit_prefixes=args.unit_prefixes
                )
                cas_session_save_safe = _maybe_load_session(
                    cas_session,
                    getattr(args, "session_file", None),
                    lang=lang,
                    stream=stderr,
                    settings_overrides={
                        key: value
                        for key, value in session_setting_overrides.items()
                        if key in {"style", "unit_prefixes"}
                    },
                )
                result = cas_session.evaluate(
                    args.expression,
                    max_operations=MAX_CAS_OPERATIONS
                    if max_operations is None
                    else max_operations,
                )
                symbolic_assignment = cas_session.last_assignment
                text_assignment = (
                    None if cas_session.last_query else symbolic_assignment
                )
            elif args.complex:
                result = evaluate_complex(
                    args.expression,
                    single_session.style,
                    max_operations=(
                        DEFAULT_MAX_OPERATIONS
                        if max_operations is None
                        else max_operations
                    ),
                    unit_prefixes=single_session._unit_prefixes,
                )
            elif symbolic:
                if args.simplify:
                    operation = "simplify"
                elif args.differentiate:
                    operation = "differentiate"
                elif args.solve:
                    operation = "solve"
                elif args.integrate:
                    operation = "integrate"
                elif args.factor:
                    operation = "factor"
                elif args.expand:
                    operation = "expand"
                elif args.analyze:
                    operation = "analyze"
                elif args.limit is not None:
                    operation = "limit"
                else:
                    operation = "series"
                variable = args.wrt
                point: str | int = "0"
                order = args.order
                if args.limit is not None:
                    variable, point = args.limit
                if args.series is not None:
                    variable, point, order_text = args.series
                    try:
                        order = int(order_text)
                    except ValueError:
                        parser.error("--series ORDER must be an integer")
                result = symbolic_operation(
                    args.expression,
                    operation,
                    single_session.style,
                    variable=variable,
                    point=point,
                    order=order,
                    max_operations=max_operations,
                    unit_prefixes=single_session._unit_prefixes,
                )
            elif args.convert is not None:
                value = _evaluate_for_display(
                    args.expression,
                    single_session.style,
                    raw=args.raw,
                    precision=max(DECIMAL_CONTEXT.prec, single_session.precision or 0),
                    angle_unit=single_session.angle_unit,
                    max_operations=max_operations,
                    unit_prefixes=single_session._unit_prefixes,
                )
                result = convert_units(
                    value, *args.convert, precision=single_session.precision
                )
            else:
                if max_operations is None:
                    result = single_session.evaluate(args.expression, raw=args.raw)
                else:
                    result = single_session.evaluate(
                        args.expression, raw=args.raw, max_operations=max_operations
                    )
        except ValueError as error:
            if args.json:
                print(_json_error(error, lang))
            else:
                _print_diagnostic(error, lang, stderr, expr=args.expression)
            sys.exit(1)
        label = "Result" if lang == "en" else "Sonuç"
        if args.cas or symbolic:
            if args.json:
                print(
                    _json_symbolic_success(
                        result,
                        precision=precision,
                        assignment=symbolic_assignment,
                        latex=args.latex,
                    )
                )
            else:
                rendered = _format_symbolic_cli(
                    result, precision=precision, latex=args.latex
                )
                if text_assignment is not None:
                    print(f"{text_assignment} = {rendered}")
                else:
                    print(f"{label}: {rendered}")
        elif isinstance(result, complex):
            if args.json:
                print(
                    json.dumps(
                        {
                            "ok": True,
                            "result": {"real": result.real, "imag": result.imag},
                            "number_type": "complex",
                        },
                        separators=(",", ":"),
                    )
                )
            else:
                real, imag = (
                    _format_result(result.real),
                    _format_result(abs(result.imag)),
                )
                sign = "-" if result.imag < 0 else "+"
                print(f"{label}: {real}{sign}{imag}i")
        elif isinstance(result, str):
            # Numeric-mode display functions (to_hex, to_binary, ...). CAS and
            # symbolic-operation strings were handled by the branch above, so
            # these are plain text results and use the shared record shape.
            if args.json:
                print(_json_success(result, assignment=single_session.last_assignment))
            elif single_session.last_assignment is not None:
                print(f"{single_session.last_assignment} = {result}")
            else:
                print(f"{label}: {result}")
        elif args.json:
            print(_json_success(result, assignment=single_session.last_assignment))
        elif (
            single_session.last_assignment is not None and not single_session.last_query
        ):
            print(f"{single_session.last_assignment} = {_format_result(result)}")
        elif args.bases and _is_integral_result(result):
            try:
                rendered_bases = format_integer_bases(
                    result,
                    bit_width=_display_bit_width(
                        single_session,
                        args.bit_width,
                        session_loaded=_session_was_loaded(
                            getattr(args, "session_file", None), session_save_safe
                        ),
                        explicitly_set=_option_was_supplied(normalized, "--bit-width"),
                    ),
                )
            except ValueError as error:
                # Rendering can fail on an oversized result (display_limit).
                # JSON mode never reaches this branch: it prints the raw
                # result above instead of the base renderings, so the
                # diagnostic always goes to stderr.
                _print_diagnostic(error, lang, stderr, expr=args.expression)
                sys.exit(1)
            print(f"{label}: {rendered_bases}")
        else:
            print(f"{label}: {_format_result(result)}")
        _active_session = cas_session if args.cas else single_session
        saved = _maybe_save_session(
            _active_session,
            getattr(args, "session_file", None),
            safe_to_save=cas_session_save_safe if args.cas else session_save_safe,
            lang=lang,
            stream=stderr,
        )
        if not saved:
            sys.exit(1)
        return

    # Batch mode: expressions from a file (one per line) or from stdin ("-").
    if args.file is not None:
        batch_session: CalculatorSession | SymbolicSession
        batch_overrides = session_setting_overrides
        if args.cas:
            batch_session = SymbolicSession(
                number_style, unit_prefixes=args.unit_prefixes
            )
            batch_overrides = {
                key: value
                for key, value in session_setting_overrides.items()
                if key in {"style", "unit_prefixes"}
            }
        else:
            batch_session = CalculatorSession(
                number_style,
                precision=precision,
                angle_unit=angle_unit,
                bit_width=args.bit_width if args.bit_width is not None else 32,
                unit_prefixes=args.unit_prefixes,
            )
        session_path = getattr(args, "session_file", None)
        batch_save_safe = _maybe_load_session(
            batch_session,
            session_path,
            lang=lang,
            stream=stderr,
            settings_overrides=batch_overrides,
        )
        batch_bit_width = _display_bit_width(
            batch_session,
            args.bit_width,
            session_loaded=_session_was_loaded(session_path, batch_save_safe),
            explicitly_set=_option_was_supplied(normalized, "--bit-width"),
        )
        try:
            if args.file == "-":
                succeeded = _run_batch(
                    stdin,
                    number_style,
                    lang,
                    args.raw,
                    json_output=args.json,
                    precision=precision,
                    angle_unit=angle_unit,
                    max_operations=max_operations,
                    cas=args.cas,
                    latex=args.latex,
                    unit_prefixes=args.unit_prefixes,
                    session=batch_session,
                    bases=args.bases,
                    bit_width=batch_bit_width,
                    stdout=stdout,
                    stderr=stderr,
                )
            else:
                succeeded = _run_batch_file(
                    args.file,
                    number_style,
                    lang,
                    args.raw,
                    json_output=args.json,
                    precision=precision,
                    angle_unit=angle_unit,
                    max_operations=max_operations,
                    cas=args.cas,
                    latex=args.latex,
                    unit_prefixes=args.unit_prefixes,
                    session=batch_session,
                    bases=args.bases,
                    bit_width=batch_bit_width,
                    stdout=stdout,
                    stderr=stderr,
                )
        except BrokenPipeError:
            raise
        except OSError as error:
            input_error = CalculatorError("input_error", message=str(error))
            if args.json:
                print(_json_error(input_error, lang))
            else:
                print(_escape_controls(_error_text(input_error, lang)), file=stderr)
            sys.exit(1)
        saved = _maybe_save_session(
            batch_session,
            session_path,
            safe_to_save=batch_save_safe,
            lang=lang,
            stream=stderr,
        )
        if not succeeded or not saved:
            sys.exit(1)
        return

    session: CalculatorSession | SymbolicSession
    if args.cas:
        session = SymbolicSession(number_style, unit_prefixes=args.unit_prefixes)
        session_overrides = {
            key: value
            for key, value in session_setting_overrides.items()
            if key in {"style", "unit_prefixes"}
        }
    else:
        session = CalculatorSession(
            number_style,
            precision=precision,
            angle_unit=angle_unit,
            bit_width=args.bit_width if args.bit_width is not None else 32,
            unit_prefixes=args.unit_prefixes,
        )
        session_overrides = session_setting_overrides
    session_save_safe = _maybe_load_session(
        session,
        getattr(args, "session_file", None),
        lang=lang,
        stream=stderr,
        settings_overrides=session_overrides,
    )
    number_style = session.style
    if isinstance(session, CalculatorSession):
        precision = session.precision
        angle_unit = session.angle_unit
    interactive_bit_width = _display_bit_width(
        session,
        args.bit_width,
        session_loaded=_session_was_loaded(
            getattr(args, "session_file", None), session_save_safe
        ),
        explicitly_set=_option_was_supplied(normalized, "--bit-width"),
    )

    if not args.json:
        if args.cas:
            print("Symbolic CAS" if lang == "en" else "Sembolik CAS")
            print(
                "Exact rationals, automatic symbols, calculus, equation solving, and SymPy functions"
                if lang == "en"
                else "Tam kesirler, otomatik semboller, kalkülüs, denklem çözümü ve SymPy fonksiyonları"
            )
            print(
                "Append '?' for expression analysis; enter 'q' or 'quit' to exit"
                if lang == "en"
                else "İfade analizi için sonuna '?' ekleyin; çıkmak için 'q' veya 'quit' yazın"
            )
        elif lang == "en":
            print("Calculator")
            print(
                "Operators: +, -, *, /, % (remainder or postfix percent), ** or ^ (power); Unicode aliases and implicit multiplication supported"
            )
            print(f"Functions: {_FUNCTION_LIST}")
            print(f"Constants: {_CONSTANT_LIST}")
            print(f"Number style: {number_style.value}")
            print(f"Angle unit: {angle_unit.value}")
            if precision is not None:
                print(f"Decimal precision: {precision} digits")
            print("Assignments and previous result are available for this session")
            print("Enter 'q' or 'quit' to exit")
        else:
            print("Hesap Makinesi")
            print(
                "İşlemler: +, -, *, /, % (kalan veya sonda yüzde), ** veya ^ (üs alma)"
            )
            print(f"Fonksiyonlar: {_FUNCTION_LIST}")
            print(f"Sabitler: {_CONSTANT_LIST}")
            print("Parantez desteklenir: (5 + 3) * 2")
            print("Örnekler: 5 + 3 * 2, (5 + 3) * 2, sqrt(25), 2 ** 3, sin(pi/2)")
            if number_style == NumberStyle.AUTO:
                print(
                    "Sayı biçimi: otomatik (belirsiz sayılar reddedilir; --number-style point|comma)"
                )
            else:
                print(
                    f"Sayı biçimi: {number_style.value} ({_STYLE_LABELS[number_style]})"
                )
            print(f"Açı birimi: {angle_unit.value}")
            if precision is not None:
                print(f"Decimal hassasiyeti: {precision} basamak")
            print("Değişken ataması ve önceki sonuç bu oturumda kullanılabilir")
            print("Çıkmak için 'q' veya 'quit' yazın")

    def _read_interactive_stream(prompt: str) -> str:
        _safe_print(prompt, end="", flush=True, file=stdout)
        line = _read_bounded_line(stdin)
        if line is None:
            raise EOFError
        return line

    def _read_json_stream() -> str:
        line = _read_bounded_line(stdin)
        if line is None:
            raise EOFError
        return line

    preview_reader = None
    if (
        not args.json
        and stdin is sys.stdin
        and stdout is sys.stdout
        and _is_tty(stdin)
        and _is_tty(stdout)
    ):
        if isinstance(session, SymbolicSession):
            preview_reader = _create_symbolic_preview_reader(
                session, lang, max_operations=max_operations
            )
        else:
            preview_reader = _create_preview_reader(
                session, lang, raw=args.raw, max_operations=max_operations
            )

    # JSON streams read to EOF like batch input, so an evaluation failure
    # anywhere in the stream must surface as status 1 (README), while the
    # interactive text loop keeps its continue-after-error behavior.
    stream_had_error = False
    while True:
        expr: str | None = None
        try:
            if args.json:
                expr = _read_json_stream()
            else:
                if args.cas:
                    prompt = (
                        "\nSymbolic expression: "
                        if lang == "en"
                        else "\nSembolik ifade: "
                    )
                else:
                    prompt = (
                        "\nEnter expression (e.g. 5 + 3): "
                        if lang == "en"
                        else "\nİşlem girin (örn: 5 + 3): "
                    )
                if preview_reader is not None:
                    expr = _read_interactive_with_preview(prompt, preview_reader)
                elif custom_streams:
                    expr = _read_interactive_stream(prompt)
                else:
                    expr = _read_interactive(prompt)
            if not args.json and expr.strip().lower() in {"q", "quit"}:
                # REPL quit words are interactive-only: a JSON stream reads
                # to EOF, so ``q`` is an ordinary expression there (it may
                # even be an assigned variable) and must not stop the input.
                break
            if not expr.strip():
                continue
            if isinstance(session, SymbolicSession):
                result = session.evaluate(
                    expr,
                    max_operations=MAX_CAS_OPERATIONS
                    if max_operations is None
                    else max_operations,
                )
                if args.json:
                    print(
                        _json_symbolic_success(
                            result,
                            precision=precision,
                            assignment=session.last_assignment,
                            latex=args.latex,
                        )
                    )
                elif session.last_assignment is not None and not session.last_query:
                    print(
                        f"{session.last_assignment} = "
                        f"{_format_symbolic_cli(result, precision=precision, latex=args.latex)}"
                    )
                else:
                    print(
                        f"{'Result' if lang == 'en' else 'Sonuç'}: "
                        f"{_format_symbolic_cli(result, precision=precision, latex=args.latex)}"
                    )
            else:
                if max_operations is None:
                    result = session.evaluate(expr, raw=args.raw)
                else:
                    result = session.evaluate(
                        expr, raw=args.raw, max_operations=max_operations
                    )
                if args.json:
                    print(_json_success(result, assignment=session.last_assignment))
                elif session.last_assignment is not None and not session.last_query:
                    print(f"{session.last_assignment} = {_format_result(result)}")
                elif getattr(args, "bases", False) and _is_integral_result(result):
                    print(
                        f"{'Result' if lang == 'en' else 'Sonuç'}: "
                        f"{format_integer_bases(result, bit_width=interactive_bit_width)}"
                    )
                else:
                    print(
                        f"{'Result' if lang == 'en' else 'Sonuç'}: {_format_result(result)}"
                    )

        except ValueError as error:
            if args.json:
                print(_json_error(error, lang))
                stream_had_error = True
            else:
                _print_diagnostic(error, lang, stdout, expr=expr)
        except KeyboardInterrupt:
            if not args.json:
                print("\nExiting..." if lang == "en" else "\nÇıkılıyor...")
            break
        except EOFError:
            break

    saved = _maybe_save_session(
        session,
        getattr(args, "session_file", None),
        safe_to_save=session_save_safe,
        lang=lang,
        stream=stderr,
    )
    if not args.json:
        print("Goodbye!" if lang == "en" else "Güle güle!")
    if not saved or (args.json and stream_had_error):
        sys.exit(1)


def run(
    argv: Sequence[str] | None = None,
    *,
    style: NumberStyle | str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the CLI without changing process streams or exiting the interpreter.

    Streams default to the current standard streams. CLI options are supplied
    through ``argv``; for example, ``run(["--max-operations", "100", "-e",
    "1 + 2"])`` applies a per-expression operation budget. Returns 0 on success,
    1 for evaluation or output errors, 2 for argument errors, and 130 on an
    uncaught interruption. Interactive Ctrl-C ends the session normally.
    """
    try:
        _main(
            sys.argv[1:] if argv is None else argv,
            style,
            stdin=sys.stdin if stdin is None else stdin,
            stdout=sys.stdout if stdout is None else stdout,
            stderr=sys.stderr if stderr is None else stderr,
        )
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 1
    except KeyboardInterrupt:
        return 130
    except (BrokenPipeError, UnicodeEncodeError):
        return 1
    else:
        return 0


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

    Output streams are switched to a backslash-escaping error handler first,
    so the Turkish UI cannot crash under an ASCII locale, and a closed
    downstream pipe (``calculator -e 1+1 | head -0``, or a batch run with a
    failed line) exits with status 1 and no traceback — success and
    ``sys.exit()`` paths alike.
    """
    _configure_streams()
    try:
        _main(sys.argv[1:] if argv is None else argv, style)
        # Flush here, inside the handler: a closed downstream pipe otherwise
        # surfaces as an "Exception ignored" traceback during shutdown.
        sys.stdout.flush()
    except SystemExit as error:
        # argparse's --help/--version and _main's failure paths (failed -e
        # expression, failed batch line) exit through sys.exit(), which skips
        # the flush above. Flush here so a closed downstream pipe stays quiet
        # instead of printing "Exception ignored ... BrokenPipeError" during
        # interpreter shutdown with CPython's flush-failure status 120.
        _flush_stdout_or_exit(error.code if isinstance(error.code, int) else 1)
        raise
    except KeyboardInterrupt:
        # Conventional 128 + SIGINT, and no traceback while reading input.
        _exit_after_output_failure(130)
    except BrokenPipeError:
        _exit_after_output_failure()
    except UnicodeEncodeError:
        _exit_after_output_failure()
    except OSError as error:
        if os.name == "nt" and error.errno == errno.EINVAL:
            _exit_after_output_failure()
        raise
