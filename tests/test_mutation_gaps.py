"""Regression tests for gaps found by mutation testing (mutmut).

Line and branch coverage reached 100% while the suite still let a large
number of mutants survive. Each test here pins one behaviour that a surviving
mutant showed was not actually asserted anywhere:

* error details were checked for their code but never for their *values*,
* boundary comparisons (``<`` versus ``<=``) were exercised only on one side
  of the boundary,
* a defensive ``is_finite`` branch had become unreachable from the public
  parsers and was only kept alive by internals.
"""

from decimal import Decimal
from typing import Any

import pytest
import sympy

import faridasadov_calculator.number as number
from faridasadov_calculator import (
    CalculatorError,
    evaluate_expression,
    parse_number,
)
from faridasadov_calculator.errors import _DETAIL_PREVIEW_LENGTH, _bounded_detail
from faridasadov_calculator.number import _parse_decimal

# ---------------------------------------------------------------------------
# Structured error details: assert the values, not just the code
# ---------------------------------------------------------------------------


def test_unknown_unit_details_carry_the_requested_name() -> None:
    from faridasadov_calculator import convert_units

    with pytest.raises(CalculatorError) as error:
        convert_units(1, "furlong", "m")
    assert error.value.code == "unknown_unit"
    assert error.value.details == {"unit": "furlong"}
    assert "furlong" in error.value.localized("en")


def test_complex_unsupported_details_carry_the_function_name() -> None:
    from faridasadov_calculator import evaluate_complex

    with pytest.raises(CalculatorError) as error:
        evaluate_complex("max(1, 2)")
    assert error.value.code == "complex_unsupported"
    assert error.value.details == {"name": "max"}
    assert "max" in error.value.localized("en")


def test_operation_limit_rejection_message_and_type() -> None:
    with pytest.raises(ValueError, match="non-negative integer or None"):
        evaluate_expression("1+1", max_operations=-1)
    with pytest.raises(ValueError, match="non-negative integer or None"):
        evaluate_expression("1+1", max_operations=True)


# ---------------------------------------------------------------------------
# _bounded_detail boundaries and localized fallbacks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("length", "bounded"),
    [(_DETAIL_PREVIEW_LENGTH, False), (_DETAIL_PREVIEW_LENGTH + 1, True)],
)
def test_bounded_detail_boundary_is_inclusive(length: int, bounded: bool) -> None:
    value = "x" * length
    result = _bounded_detail(value, "en")
    assert ("…" in result) is bounded
    if not bounded:
        assert result == value


def test_bounded_detail_reports_language_specific_character_counts() -> None:
    value = "a" * (_DETAIL_PREVIEW_LENGTH + 25)
    assert result_count(value, "en") == "characters"
    assert result_count(value, "tr") == "karakter"


def result_count(value: str, language: str) -> str:
    rendered = _bounded_detail(value, language)
    for word in ("characters", "karakter"):
        if rendered.endswith(f"{len(value)} {word})"):
            return word
    raise AssertionError(rendered)


def test_localized_unknown_error_code_uses_turkish_unless_english() -> None:
    error = CalculatorError("totally_custom_code")
    assert error.localized("tr").startswith("Bilinmeyen hesaplama hatası:")
    assert error.localized("en").startswith("Unknown calculator error:")
    # Any language other than "en" keeps the Turkish template.
    assert error.localized("fr").startswith("Bilinmeyen hesaplama hatası:")
    assert "totally_custom_code" in error.localized("en")


def test_localized_missing_detail_fallback_in_both_languages() -> None:
    error = CalculatorError("unknown_name")  # template needs {name}
    assert (
        error.localized("tr") == "Hesaplama hatası 'unknown_name': eksik ayrıntı 'name'"
    )
    assert (
        error.localized("en")
        == "Calculator error 'unknown_name': missing detail 'name'"
    )


def test_localized_accepts_hand_built_hint_without_hint_en() -> None:
    error = CalculatorError("grouping", literal="1,000", hint="use a dot")
    assert "use a dot" in error.localized("en")


# ---------------------------------------------------------------------------
# _parse_decimal: absurd exponents and the non-finite guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("literal", "code"),
    [
        # Past Decimal's exponent-field ceiling: the constructor raises.
        ("1e999999999999999999999999", "overflow"),
        ("1e-999999999999999999999999", "underflow"),
        # Inside that ceiling, but past the configured context range.
        ("1e1000000000", "overflow"),
        ("1e-1000000000", "underflow"),
    ],
)
def test_parse_decimal_rejects_absurd_exponents_with_the_right_code(
    literal: str, code: str
) -> None:
    with pytest.raises(CalculatorError) as error:
        parse_number(literal)
    assert error.value.code == code
    # And the direct helper agrees, so the mapping cannot drift.
    with pytest.raises(CalculatorError) as direct:
        _parse_decimal(literal)
    assert direct.value.code == code


def test_parse_decimal_non_finite_guard_is_reachable_and_correct() -> None:
    """``Decimal("NaN")`` parses fine, so the finite guard must still fire.

    Only a direct call reaches it: the literal grammar and NAN_INF_RE keep
    "nan"/"inf" away from _parse_decimal. A mutation that deleted the guard
    still passed the whole suite because nothing asserted this path.
    """

    with pytest.raises(CalculatorError) as nan_error:
        _parse_decimal("NaN")
    assert nan_error.value.code == "overflow"
    with pytest.raises(CalculatorError) as neg_nan_error:
        _parse_decimal("-NaN")
    assert neg_nan_error.value.code == "overflow"
    with pytest.raises(CalculatorError) as inf_error:
        _parse_decimal("Infinity")
    assert inf_error.value.code == "overflow"
    with pytest.raises(CalculatorError) as neg_inf_error:
        _parse_decimal("-Infinity")
    assert neg_inf_error.value.code == "overflow"


def test_parse_decimal_classifies_by_the_first_exponent_marker() -> None:
    """The helper splits on the first ``e``, so a negative exponent decides underflow.

    ``1e-999999999999999999999999`` is past Decimal's exponent-field ceiling, so
    the constructor raises; the code must be ``underflow`` because of the sign
    of the *first* exponent, not ``overflow`` from the last two characters.
    """

    with pytest.raises(CalculatorError) as error:
        _parse_decimal("1e-999999999999999999999999")
    assert error.value.code == "underflow"
    with pytest.raises(CalculatorError) as error:
        _parse_decimal("1e+999999999999999999999999")
    assert error.value.code == "overflow"


def test_parse_decimal_zero_mantissa_is_exact_zero_for_any_exponent() -> None:
    assert _parse_decimal("0e-1000000000") == 0
    assert _parse_decimal("-0e999999999") == 0


def test_parse_number_returns_float_zero_without_invoking_decimal_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A true zero stays a float zero; only non-zero mantissas fall back."""

    def fail(_: str) -> Decimal:
        raise AssertionError("_parse_decimal must not run for a plain zero literal")

    monkeypatch.setattr(number, "_parse_decimal", fail)
    assert parse_number("0.000") == 0.0
    assert parse_number("-0") == 0.0


# ---------------------------------------------------------------------------
# Turkish help surface (only the English description was asserted before)
# ---------------------------------------------------------------------------


def test_turkish_help_shows_the_localized_description() -> None:
    from io import StringIO

    from faridasadov_calculator import run

    out, err = StringIO(), StringIO()
    assert run(["--language", "tr", "--help"], stdout=out, stderr=err) == 0
    text = out.getvalue()
    assert "Türkçe arayüzlü ifade hesap makinesi." in text
    assert "Expression calculator." not in text
    # The usage line uses the localized option placeholder.
    assert "[SEÇENEKLER]" in text
    assert err.getvalue() == ""


def test_language_probe_error_text_uses_the_requested_language() -> None:
    from io import StringIO

    from faridasadov_calculator import run

    out, err = StringIO(), StringIO()
    assert run(["--language", "de", "-e", "1+1"], stdout=out, stderr=err) == 2
    assert "invalid choice" in err.getvalue()
    assert out.getvalue() == ""


# ---------------------------------------------------------------------------
# evaluate_display forwards every keyword to parsing and evaluation
# ---------------------------------------------------------------------------


def test_evaluate_display_forwards_precision_angle_unit_and_budget() -> None:
    from faridasadov_calculator import evaluate_display

    # precision: Decimal division keeps the requested significant digits
    assert str(evaluate_display("1/3", precision=5)) == "0.33333"
    # The parser itself must see the precision: at 20 digits pi is longer
    # than binary64 can represent, so a float-parsed literal would truncate.
    assert str(evaluate_display("pi", precision=20)) == "3.1415926535897932385"
    # angle_unit: degrees changes the trigonometric argument interpretation
    assert evaluate_display("sin(30)", angle_unit="degrees") == pytest.approx(0.5)
    # max_operations reaches the evaluator through the display path
    with pytest.raises(CalculatorError) as error:
        evaluate_display("1+1", max_operations=0)
    assert error.value.code == "resource_limit"
    assert evaluate_display("1+1", max_operations=1) == 2.0


def test_evaluate_display_rejects_invalid_operation_budget() -> None:
    from faridasadov_calculator import evaluate_display

    with pytest.raises(ValueError, match="non-negative integer or None"):
        evaluate_display("1+1", max_operations=-1)


def test_evaluate_display_detects_a_stale_result() -> None:
    from faridasadov_calculator import evaluate_display

    with pytest.raises(ValueError, match="does not match"):
        evaluate_display("sin(pi)", result=1.0)


def test_session_assignment_requires_an_identifier_before_equals() -> None:
    from faridasadov_calculator import CalculatorSession

    session = CalculatorSession()
    assert session.evaluate("x = 1") == 1
    assert session.variables == {"x": 1}
    # A leading '=' is a character error, not an assignment: the split point
    # must be strictly greater than zero.
    with pytest.raises(CalculatorError) as error:
        session.evaluate("=1")
    assert error.value.code == "invalid_character"


def test_help_description_lines_are_exact_not_just_substrings() -> None:
    """The English help test only matched a substring, so a decorated copy passed.

    ``"XXExpression calculator.XX"`` contains ``"Expression calculator"``, so a
    substring assertion cannot notice the description being mangled.
    """
    from io import StringIO

    from faridasadov_calculator import run

    out = StringIO()
    assert run(["--language", "en", "--help"], stdout=out, stderr=StringIO()) == 0
    lines = out.getvalue().splitlines()
    assert "Expression calculator." in lines

    out = StringIO()
    assert run(["--language", "tr", "--help"], stdout=out, stderr=StringIO()) == 0
    lines = out.getvalue().splitlines()
    assert "Türkçe arayüzlü ifade hesap makinesi." in lines


# ---------------------------------------------------------------------------
# Operation budgets: the equation solver must honour the caller's cap
# ---------------------------------------------------------------------------


def test_equation_solving_uses_the_cas_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """A default-budget solve is capped at ``MAX_CAS_OPERATIONS``, and an
    explicit ``max_operations`` reaches the solver unchanged.

    A surviving mutant flipped ``default_budget`` on the default path, which
    passed ``DEFAULT_MAX_OPERATIONS`` (10_000) instead of ``None`` and raised
    the solve cap twenty-fold; another forced ``None`` on the explicit path,
    discarding the caller's cap.
    """
    import faridasadov_calculator.cas as cas_module
    from faridasadov_calculator import DEFAULT_MAX_OPERATIONS, CalculatorSession

    seen: list[int] = []
    real_symbolic_operation = cas_module.symbolic_operation

    def spy(
        expression: str,
        operation: str,
        style: Any,
        *,
        max_operations: int,
        unit_prefixes: bool,
    ) -> Any:
        seen.append(max_operations)
        return real_symbolic_operation(
            expression,
            operation,
            style,
            max_operations=max_operations,
            unit_prefixes=unit_prefixes,
        )

    monkeypatch.setattr(cas_module, "symbolic_operation", spy)
    session = CalculatorSession()
    session.evaluate("x + 1 = 0")
    session.evaluate("x + 1 = 0", max_operations=DEFAULT_MAX_OPERATIONS)
    assert seen == [cas_module.MAX_CAS_OPERATIONS, DEFAULT_MAX_OPERATIONS]


# ---------------------------------------------------------------------------
# Symbolic float codec: both precision boundaries are supported
# ---------------------------------------------------------------------------


def test_symbolic_float_precision_boundaries_are_accepted() -> None:
    """The exact-bit float codec accepts ``2 <= precision <= _MAX`` at both
    ends: a stored payload at either boundary decodes, and a Float whose bit
    width is exactly the ceiling saves and reloads.

    Surviving mutants made one side of each comparison strict, rejecting
    exactly the boundary values the inclusive guard exists to accept.
    """
    from faridasadov_calculator import persistence
    from faridasadov_calculator.persistence import _MAX_SYMBOLIC_FLOAT_PRECISION

    floor = persistence.decode_symbolic_value({"float": [2, 0, 1, 0, 1]})
    assert getattr(floor, "_prec", None) == 2
    assert float(floor) == 1.0
    ceiling = persistence.decode_symbolic_value(
        {"float": [_MAX_SYMBOLIC_FLOAT_PRECISION, 0, 5, -2, 3]}
    )
    assert getattr(ceiling, "_prec", None) == _MAX_SYMBOLIC_FLOAT_PRECISION
    # dps 4931 is the decimal precision whose bit width is exactly the
    # ceiling (mpmath's dps-to-bits conversion), so the encoder's inclusive
    # upper bound is exercised rather than passed by a smaller float.
    top = sympy.Float("1", 4931)
    assert top._prec == _MAX_SYMBOLIC_FLOAT_PRECISION
    reloaded = persistence.decode_symbolic_value(persistence.encode_symbolic_value(top))
    assert reloaded == top
    assert getattr(reloaded, "_prec", None) == _MAX_SYMBOLIC_FLOAT_PRECISION
