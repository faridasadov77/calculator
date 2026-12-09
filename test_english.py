"""Tests for the English CLI surface.

The Python API always reports errors in Turkish; only the CLI translates
them when ``--language en`` is selected. These tests pin every translation
branch in ``calculator_cli._english_error`` (previously the only uncovered
code in the project) and the English end-to-end behaviour, so a reworded
Turkish message cannot silently degrade English output to the generic
fallback.
"""

import math
import subprocess
import sys

import pytest

from calculator import NumberStyle, evaluate_expression, main, parse_number
from calculator_cli import _display_result, _english_error, _format_result


def _run_cli(*args: str, input_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "calculator", *args],
        input=input_text,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=10,
        check=False,
    )


@pytest.mark.parametrize(
    ("turkish", "english"),
    [
        ("Boş sayı girişi", "Empty number"),
        ("NaN (Not a Number) geçersizdir", "NaN is not allowed"),
        ("Sonsuz değer geçersizdir", "Infinity is not allowed"),
        (
            "Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)",
            "Number is too small to represent (underflow)",
        ),
        ("Sonuç çok büyük (taşma)", "Result is too large (overflow)"),
        (
            "Sıfır negatif bir üsse yükseltilemez",
            "Zero cannot be raised to a negative power",
        ),
        (
            "Negatif sayının kesirli üssü tanımsızdır",
            "A negative base cannot have a fractional exponent",
        ),
        ("Geçersiz ifade", "Invalid expression"),
        ("Eşleşmeyen parantez", "Unmatched parentheses"),
        (
            "İki operand arasında işleç gerekir",
            "An operator is required between operands",
        ),
        ("Eksik operand", "Missing operand"),
        (
            "Sıfıra bölme tanımsızdır",
            "Division or modulo by zero is undefined",
        ),
        (
            "Karekök negatif sayı için tanımsızdır",
            "Square root of a negative number is undefined",
        ),
        (
            "Logaritma sıfır veya negatif için tanımsızdır",
            "Logarithm requires a positive argument",
        ),
        (
            "Doğal logaritma sıfır veya negatif için tanımsızdır",
            "Natural logarithm requires a positive argument",
        ),
        (
            "Fonksiyonun tanım kümesi dışında",
            "Argument is outside the function's domain",
        ),
        ("Boş ifade girilemez", "Expression cannot be empty"),
    ],
)
def test_english_error_exact_messages(turkish: str, english: str) -> None:
    assert _english_error(ValueError(turkish)) == english


@pytest.mark.parametrize(
    "expression",
    ["asin(2)", "asin(-2)", "acos(2)", "acos(-1.5)"],
)
def test_inverse_trig_domain_errors_do_not_leak_math_messages(
    expression: str,
) -> None:
    """Out-of-range asin/acos report our message, not CPython's.

    ``math.asin`` raised ``ValueError("math domain error")`` up to CPython
    3.13 and a different, longer message from 3.14 on. The evaluator must
    never surface either: the message is English, library-private and
    version-dependent, and it used to leak straight through to Turkish
    users as well.
    """
    with pytest.raises(ValueError) as excinfo:
        evaluate_expression(expression)
    assert str(excinfo.value) == "Fonksiyonun tanım kümesi dışında"
    assert _english_error(excinfo.value) == (
        "Argument is outside the function's domain"
    )


def test_english_error_ambiguous_number() -> None:
    message = (
        "Belirsiz sayı: '1,000' — binlik ayırıcı olarak 1000, "
        "ondalık ayırıcı olarak 1.000 demek. Ondalık ayırıcı olarak nokta "
        "için --number-style point, virgül için --number-style comma "
        "kullanın; binlik ayırıcı desteklenmez."
    )
    assert _english_error(ValueError(message)) == (
        "Ambiguous number: '1,000' — 1000 with a thousands separator, "
        "1.000 with a decimal separator. Use --number-style point or comma; "
        "thousands separators are unsupported."
    )


def test_english_error_invalid_number_format() -> None:
    with_advice = (
        "Geçersiz sayı formatı: '1,000,000' — binlik ayırıcı desteklenmez; "
        "nokta veya virgül ondalık ayırıcıdır"
    )
    assert _english_error(ValueError(with_advice)) == (
        "Invalid number format: '1,000,000' — check --number-style; "
        "thousands separators are unsupported"
    )
    assert (
        _english_error(ValueError("Geçersiz sayı formatı: 'abc'"))
        == "Invalid number format: 'abc'"
    )


@pytest.mark.parametrize(
    ("turkish", "english"),
    [
        (
            "Bilinmeyen fonksiyon veya sabit: 'foo'",
            "Unknown function or constant: 'foo'",
        ),
        ("Bilinmeyen sabit: 'tau'", "Unknown constant: 'tau'"),
        ("Bilinmeyen sayı biçimi: 'x'", "Unknown number style: 'x'"),
        ("Geçersiz karakter: '@'", "Invalid character: '@'"),
    ],
)
def test_english_error_prefixed_messages(turkish: str, english: str) -> None:
    assert _english_error(ValueError(turkish)) == english


def test_english_error_function_paren_hint() -> None:
    assert (
        _english_error(ValueError("'sqrt' fonksiyonundan sonra '(' gerekir"))
        == "'sqrt' must be followed by '('"
    )


def test_english_error_unknown_falls_back_to_generic() -> None:
    assert _english_error(ValueError("something entirely new")) == (
        "Invalid expression"
    )


@pytest.mark.parametrize(
    ("expression", "style"),
    [
        ("", NumberStyle.AUTO),
        ("1/0", NumberStyle.AUTO),
        ("5%0", NumberStyle.AUTO),
        ("sqrt(-1)", NumberStyle.AUTO),
        ("log(0)", NumberStyle.AUTO),
        ("ln(-1)", NumberStyle.AUTO),
        ("asin(2)", NumberStyle.AUTO),
        ("10**400", NumberStyle.AUTO),
        ("0**-1", NumberStyle.AUTO),
        ("(-8)**0.5", NumberStyle.AUTO),
        ("((1)", NumberStyle.AUTO),
        ("5 3", NumberStyle.AUTO),
        ("2+", NumberStyle.AUTO),
        ("()", NumberStyle.AUTO),
        ("foo(1)", NumberStyle.AUTO),
        ("1 @ 2", NumberStyle.AUTO),
        ("sqrt 25", NumberStyle.AUTO),
        ("1,000", NumberStyle.AUTO),
        ("1,000,000", NumberStyle.AUTO),
        ("2,5", NumberStyle.DECIMAL_POINT),
        ("2.5", NumberStyle.DECIMAL_COMMA),
        ("nan", NumberStyle.AUTO),
        ("inf", NumberStyle.AUTO),
        ("1e-400", NumberStyle.AUTO),
        ("1e400", NumberStyle.AUTO),
    ],
)
def test_every_evaluator_error_has_specific_english_translation(
    expression: str, style: NumberStyle
) -> None:
    """Every error the evaluator can raise must translate specifically.

    The generic fallback is reserved for messages the translator has never
    seen; if a new Turkish message is added without an English mapping,
    this test fails instead of English users silently seeing
    "Invalid expression".
    """
    with pytest.raises(ValueError) as excinfo:
        evaluate_expression(expression, style)
    turkish = str(excinfo.value)
    english = _english_error(excinfo.value)
    assert english != turkish
    # "Geçersiz ifade" itself maps to "Invalid expression" by design; every
    # other message must produce something more specific than the fallback.
    if turkish != "Geçersiz ifade":
        assert english != "Invalid expression" or turkish == "Geçersiz ifade"


@pytest.mark.parametrize(
    ("literal", "english"),
    [
        ("", "Empty number"),
        ("nan", "NaN is not allowed"),
        ("inf", "Infinity is not allowed"),
        ("1e-400", "Number is too small to represent (underflow)"),
        ("abc", "Invalid number format: 'abc'"),
    ],
)
def test_parse_number_errors_translate(literal: str, english: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        parse_number(literal)
    assert _english_error(excinfo.value) == english


@pytest.mark.parametrize(
    ("expression", "displayed"),
    [
        ("sin(pi)", "0"),
        ("sin(2*pi)", "0"),
        ("cos(pi/2)", "0"),
        ("cos(3*pi/2)", "0"),
        ("tan(pi)", "0"),
        ("sin(pi/2)", "1"),
        ("cos(pi)", "-1"),
        ("sin(pi/2)+1", "2"),
    ],
)
def test_display_result_trig_roots_show_as_zero(
    expression: str, displayed: str
) -> None:
    result = evaluate_expression(expression)
    assert _display_result(expression, result, NumberStyle.AUTO) == displayed


def test_display_result_does_not_hide_genuinely_small_values() -> None:
    result = evaluate_expression("sin(0.0001)")
    assert result != 0.0
    assert _display_result("sin(0.0001)", result, NumberStyle.AUTO) == (
        f"{result:.15g}"
    )


def test_display_result_leaves_non_trig_results_untouched() -> None:
    assert _display_result("2+3*4", 14.0, NumberStyle.AUTO) == "14"
    # tan(pi/2) is huge but finite: pi/2 is not an exact multiple of pi,
    # so the display fix must not zero it.
    result = evaluate_expression("tan(pi/2)")
    assert math.isfinite(result)
    assert _display_result("tan(pi/2)", result, NumberStyle.AUTO) == (f"{result:.15g}")


@pytest.mark.parametrize(
    ("value", "displayed"),
    [
        (-0.0, "0"),
        (0.0, "0"),
        (1.5, "1.5"),
        (1e20, "1e+20"),
        (1e-10, "1e-10"),
    ],
)
def test_format_result(value: float, displayed: str) -> None:
    assert _format_result(value) == displayed


def test_cli_english_single_expression() -> None:
    result = _run_cli("--language", "en", "-e", "2 + 3 * 4")
    assert result.returncode == 0
    assert result.stdout == "Result: 14\n"
    assert result.stderr == ""


def test_cli_english_single_expression_error() -> None:
    result = _run_cli("--language", "en", "-e", "1/0")
    assert result.returncode == 1
    assert result.stdout == ("Error: Division or modulo by zero is undefined\n")
    assert result.stderr == ""


def test_cli_english_batch_mode() -> None:
    result = _run_cli("--language", "en", "-", input_text="2+3\n1/0\n4*5\n")
    assert result.returncode == 1
    assert result.stdout == (
        "Result: 5\nError: Division or modulo by zero is undefined\nResult: 20\n"
    )
    assert result.stderr == ""


def test_cli_english_interactive_banner_and_recovery() -> None:
    result = _run_cli("--language", "en", input_text="1/0\n2^3\nquit\n")
    assert result.returncode == 0
    assert result.stderr == ""
    assert "Calculator" in result.stdout
    assert "Error: Division or modulo by zero is undefined" in result.stdout
    assert "Result: 8" in result.stdout
    assert result.stdout.rstrip().endswith("Goodbye!")


def test_cli_english_invalid_number_style_message() -> None:
    result = _run_cli("--language", "en", "--number-style", "bogus", "-e", "1+1")
    assert result.returncode == 2
    assert "invalid number style: 'bogus'" in result.stderr
    assert "Calculator" not in result.stdout


def test_cli_english_invalid_number_style_in_process(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # In-process variant so coverage counts the English ``style_arg`` branch
    # (the subprocess variant above exercises the same path but is invisible
    # to coverage).
    with pytest.raises(SystemExit) as excinfo:
        main(["--language", "en", "--number-style", "bogus", "-e", "1+1"])
    assert excinfo.value.code == 2
    assert "invalid number style: 'bogus'" in capsys.readouterr().err


def test_cli_english_help() -> None:
    result = _run_cli("--language", "en", "--help")
    assert result.returncode == 0
    assert "Expression calculator" in result.stdout
    assert "Enter expression" not in result.stdout
    assert result.stderr == ""


def test_cli_english_conflicting_modes_message() -> None:
    result = _run_cli("--language", "en", "-e", "2+2", "expressions.txt")
    assert result.returncode == 2
    assert "--expression and FILE cannot be combined" in result.stderr
    assert result.stdout == ""


def test_cli_english_duplicate_expression_message() -> None:
    result = _run_cli("--language", "en", "-e", "1+1", "-e", "2+2")
    assert result.returncode == 2
    assert "may only be specified once" in result.stderr
