"""Tests for the English CLI surface.

The Python API always reports errors in Turkish; only the CLI translates
them when ``--language en`` is selected. These tests pin every translation
catalogue and the English end-to-end behaviour.
"""

import math
import subprocess
import sys
from pathlib import Path

import pytest

from faridasadov_calculator import (
    NumberStyle,
    evaluate_expression,
    main,
    parse_duration_text,
    parse_number,
)
from faridasadov_calculator.cli import (
    _default_language,
    _display_result,
    _english_error,
    _format_result,
)
from faridasadov_calculator.errors import MESSAGES, CalculatorError


def _run_cli(*args: str, input_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "faridasadov_calculator", *args],
        input=input_text,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=10,
        check=False,
    )


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({"LANGUAGE": "fr:en_US.UTF-8", "LC_ALL": "tr_TR.UTF-8"}, "en"),
        ({"LANGUAGE": "fr", "LC_ALL": "en_US.UTF-8"}, "en"),
        ({"LC_ALL": "C.UTF-8", "LANG": "en_US.UTF-8"}, "tr"),
        ({"LANGUAGE": "tr_TR:en", "LANG": "en_US"}, "tr"),
        ({"LANG": "tr_TR.UTF-8"}, "tr"),
        ({"LANG": "C.UTF-8"}, "tr"),
        ({}, "tr"),
    ],
)
def test_default_language_detection(environ: dict[str, str], expected: str) -> None:
    assert _default_language(environ) == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("en_US.UTF-8", "Result: 2\n"), ("tr_TR.UTF-8", "Sonuç: 2\n")],
)
def test_cli_uses_locale_as_default_language(
    locale: str,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", locale)
    main(["-e", "1+1"])
    assert capsys.readouterr().out == expected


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
        (
            "Sayı veya sonuç çok büyük (taşma)",
            "Numeric value or result is too large (overflow)",
        ),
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
            "Sıfıra bölme veya mod alma tanımsızdır",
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
        (
            "Tanjant π/2'nin tek katlarında tanımsızdır",
            "Tangent is undefined at odd multiples of pi/2",
        ),
        (
            "Trigonometri girdisi çok büyük; açı duyarlılığı kayboldu",
            "Trigonometric argument is too large for meaningful angle precision",
        ),
        ("Boş ifade girilemez", "Expression cannot be empty"),
    ],
)
def test_english_error_exact_messages(turkish: str, english: str) -> None:
    code = next(code for code, pair in MESSAGES.items() if pair[0] == turkish)
    error = CalculatorError(code)
    assert str(error) == turkish
    assert _english_error(error) == english


@pytest.mark.parametrize(
    ("expression", "turkish", "english"),
    [
        (
            "min(1)",
            "'min' fonksiyonu en az 2 bağımsız değişken bekler; 1 verildi",
            "'min' expects at least 2 argument(s); got 1",
        ),
        (
            "atan2(1)",
            "'atan2' fonksiyonu 2 bağımsız değişken bekler; 1 verildi",
            "'atan2' expects 2 argument(s); got 1",
        ),
        (
            "log()",
            "'log' fonksiyonu 1 veya 2 bağımsız değişken bekler; 0 verildi",
            "'log' expects 1 or 2 argument(s); got 0",
        ),
    ],
)
def test_function_arity_details_are_localized_per_language(
    expression: str, turkish: str, english: str
) -> None:
    """Arity bounds are structured details, rendered per language.

    The Turkish API/CLI must not leak the English "at least 2"/"1 or 2"
    fragments that used to be baked into the detail at construction time.
    """
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression(expression)
    assert set(caught.value.details) == {"name", "minimum", "maximum", "actual"}
    assert str(caught.value) == turkish
    assert caught.value.localized("en") == english


def test_function_arity_accepts_a_caller_supplied_expected_detail() -> None:
    error = CalculatorError("function_arity", name="f", expected="2 or 3", actual=1)
    assert str(error) == "'f' fonksiyonu 2 or 3 bağımsız değişken bekler; 1 verildi"
    assert error.localized("en") == "'f' expects 2 or 3 argument(s); got 1"


def test_function_arity_without_bounds_reports_the_missing_detail() -> None:
    error = CalculatorError("function_arity", name="f", actual=1)
    assert "eksik ayrıntı 'expected'" in str(error)
    assert "missing detail 'expected'" in error.localized("en")


def test_calculator_input_message_names_the_expected_detail() -> None:
    """The ``expected`` reason is interpolated, not silently dropped."""
    with pytest.raises(CalculatorError) as caught:
        parse_duration_text(123)  # type: ignore[arg-type]
    assert (
        str(caught.value) == "'duration' değeri bu hesaplama için geçerli değil: text"
    )
    assert (
        caught.value.localized("en")
        == "'duration' is not valid for this calculation: text"
    )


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
    with pytest.raises(ValueError) as excinfo:
        evaluate_expression("1,000", "auto")
    assert _english_error(excinfo.value) == (
        "Ambiguous number: '1,000' — 1000 with a thousands separator, "
        "1.000 with a decimal separator. Choose the decimal separator explicitly "
        "(Python API: style='point' or 'comma'; CLI: --number-style point or "
        "comma); thousands separators are unsupported in auto mode."
    )


def test_unexpected_errors_keep_details() -> None:
    assert (
        _english_error(ValueError("something entirely new")) == "something entirely new"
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
        ("10**1000000000", NumberStyle.AUTO),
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
        ("1e-1000000000", NumberStyle.AUTO),
        ("sin(1e20)", NumberStyle.AUTO),
        ("cos(1e20)", NumberStyle.AUTO),
        ("tan(1e20)", NumberStyle.AUTO),
        ("log2(0)", NumberStyle.AUTO),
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
        ("1e-1000000000", "Number is too small to represent (underflow)"),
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
    assert _display_result("sin(0.0001)", result, NumberStyle.AUTO) == (f"{result}")


def test_display_result_leaves_non_trig_results_untouched() -> None:
    assert _display_result("2+3*4", 14.0, NumberStyle.AUTO) == "14"


@pytest.mark.parametrize("expression", ["tan(pi/2)", "tan(-pi/2)", "tan(3*pi/2)"])
def test_display_result_rejects_tangent_poles(expression: str) -> None:
    """Raw float tan(pi/2) is ~1.63e16; display mode reports the real pole."""
    raw = evaluate_expression(expression)
    assert math.isfinite(raw)  # type: ignore[arg-type]
    with pytest.raises(CalculatorError) as error:
        _display_result(expression, raw, NumberStyle.AUTO)
    assert error.value.code == "tan_pole"
    assert _english_error(error.value) == (
        "Tangent is undefined at odd multiples of pi/2"
    )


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
    assert result.stdout == ""
    assert result.stderr == ("Error: Division or modulo by zero is undefined\n")


def test_cli_english_batch_mode() -> None:
    result = _run_cli("--language", "en", "-", input_text="2+3\n1/0\n4*5\n")
    assert result.returncode == 1
    assert result.stdout == "Result: 5\nResult: 20\n"
    assert result.stderr == ("Line 2: Error: Division or modulo by zero is undefined\n")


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


# Codes whose template is reachable only through a distinct error class or a
# helper that builds the message elsewhere; everything else must be raised
# somewhere in the package, so an unused template cannot silently rot.
_ALLOWED_UNRAISED_CODES = frozenset({"ambiguous"})


def test_every_message_code_is_raised_somewhere() -> None:
    """`MESSAGES` must not accumulate templates no code path can produce."""
    package = Path(__file__).resolve().parents[1] / "faridasadov_calculator"
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in package.rglob("*.py")
    )
    for code in MESSAGES:
        if code in _ALLOWED_UNRAISED_CODES:
            continue
        # Codes are raised either as CalculatorError("code") or as
        # CalculatorError("code", position=...); both spellings contain the
        # quoted literal, so one check covers each call site.
        assert f'"{code}"' in source, (
            f"error code {code!r} is declared in MESSAGES but never raised"
        )


def test_removed_dead_error_codes_stay_removed() -> None:
    """`bit_width_overflow`/`invalid_literal` never had a producer."""
    assert "bit_width_overflow" not in MESSAGES
    assert "invalid_literal" not in MESSAGES
