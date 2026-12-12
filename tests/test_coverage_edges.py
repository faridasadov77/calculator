"""Focused tests for numerical fallback and defensive paths in the math core."""

import math
from contextlib import contextmanager
from decimal import Context, Decimal, Underflow, localcontext
from fractions import Fraction
from typing import Iterator
from unittest.mock import patch

import pytest

import faridasadov_calculator.core as core
import faridasadov_calculator.functions as functions
import faridasadov_calculator.functions.trig as trig
import faridasadov_calculator.number as number
from faridasadov_calculator import CalculatorError
from faridasadov_calculator.units import convert_units


def _fraction_from_decimal(value: Decimal) -> Fraction:
    sign, digits, exponent = value.as_tuple()
    assert isinstance(exponent, int)
    coefficient = 0
    for digit in digits:
        coefficient = coefficient * 10 + digit
    if sign:
        coefficient = -coefficient
    if exponent >= 0:
        return Fraction(coefficient * 10**exponent)
    return Fraction(coefficient, 10 ** (-exponent))


def _fraction_modulo(a: Decimal, b: Decimal) -> Fraction:
    dividend = _fraction_from_decimal(a)
    divisor = _fraction_from_decimal(b)
    return dividend - (dividend // divisor) * divisor


def _decimal_from_digits(digits: tuple[int, ...]) -> Decimal:
    return Decimal((0, digits, 0))


class _InfiniteFloatInt(int):
    def __float__(self) -> float:
        return float("inf")


class _SubnormalFloatInt(int):
    def __float__(self) -> float:
        return 1e-320


class _OverflowingFloat(float):
    def __float__(self) -> float:
        raise OverflowError


def test_named_values_preserve_integer_when_float_conversion_is_unsafe() -> None:
    assert core._named_value("large", _InfiniteFloatInt(123)) == Decimal(123)
    assert core._named_value("tiny", _SubnormalFloatInt(7)) == Decimal(7)

    with pytest.raises(CalculatorError) as caught:
        core._named_value("overflow", _OverflowingFloat(1.0))
    assert caught.value.code == "invalid_name_value"


def test_named_value_unit_contract_preserves_types_and_zero_sign() -> None:
    # Normal ints stay as float (no precision) so float-path evaluation is preserved.
    int_value = core._named_value("x", 7)
    assert type(int_value) is float
    assert int_value == 7.0

    int_zero = core._named_value("x", 0)
    assert type(int_zero) is float
    assert int_zero == 0.0
    assert math.copysign(1.0, int_zero) == 1.0

    # Float negative zero is normalized at the named-value boundary.
    float_zero = core._named_value("x", -0.0)
    assert type(float_zero) is float
    assert float_zero == 0.0
    assert math.copysign(1.0, float_zero) == 1.0

    # Decimal negative zero is also normalized.
    decimal_zero = core._named_value("x", Decimal("-0"))
    assert isinstance(decimal_zero, Decimal)
    assert decimal_zero == Decimal(0)
    assert not decimal_zero.is_signed()


@pytest.mark.parametrize(
    ("base", "exponent", "converted", "code"),
    [
        (1e-200, 2.0, [Decimal("1e999999999"), Decimal(2)], "overflow"),
        (1e-200, 2.0, [Decimal(-2), Decimal("0.5")], "complex_power"),
        (5e-324, 1.0, [Decimal("1e999999999"), Decimal(2)], "overflow"),
        (5e-324, 1.0, [Decimal(-2), Decimal("0.5")], "complex_power"),
    ],
)
def test_float_power_decimal_retry_translates_decimal_signals(
    base: float, exponent: float, converted: list[Decimal], code: str
) -> None:
    with (
        patch.object(functions, "_to_decimal", side_effect=converted),
        pytest.raises(CalculatorError) as caught,
    ):
        functions._check_power(base, exponent)
    assert caught.value.code == code


def test_zero_coefficients_have_exact_decimal_representations() -> None:
    assert functions._decimal_to_int_exp(Decimal(0)) == (0, 0)
    assert functions._int_to_decimal(0, 123) == Decimal(0)


def test_modulo_zero_guards_and_exact_zero_remainders() -> None:
    assert functions._modulo(Decimal(0), Decimal(7)) == Decimal(0)

    # A nonzero source divisor that converts to zero still gets rejected.
    with (
        patch.object(functions, "_to_decimal", side_effect=[Decimal(1), Decimal(0)]),
        pytest.raises(CalculatorError) as caught,
    ):
        functions._modulo(Decimal(1), Decimal(7))
    assert caught.value.code == "division_zero"

    # The coefficient helper's zero-divisor invariant is checked as well.
    with (
        patch.object(functions, "_decimal_to_int_exp", side_effect=[(5, 0), (0, 0)]),
        pytest.raises(CalculatorError) as caught,
    ):
        functions._modulo(Decimal(5), Decimal(3))
    assert caught.value.code == "division_zero"

    # A unit divisor and a multiple in the exp_b > exp_a branch both yield 0.
    assert functions._modulo(Decimal(5), Decimal(1)) == Decimal(0)
    assert functions._modulo(Decimal(100), Decimal("1e2")) == Decimal(0)


def test_modulo_large_gap_with_long_dividend_coefficients() -> None:
    # These coefficients make |a| >= |b| despite the 10,001-place exponent gap,
    # exercising the exact large-coefficient fallback rather than q=0/-1.
    divisor = Decimal("1e10001")
    exact_multiple = _decimal_from_digits((1,) + (0,) * 15000)
    nonzero_remainder = _decimal_from_digits((1,) + (0,) * 15000 + (1,))

    assert functions._modulo(exact_multiple, divisor) == Decimal(0)
    assert functions._modulo(nonzero_remainder, divisor) == Decimal(1)


@pytest.mark.parametrize("exponent", [15000, 19995])
def test_modulo_widened_addition_survives_integer_conversion_memory_error(
    exponent: int,
) -> None:
    divisor = Decimal(f"-1e{exponent}")
    with patch.object(functions, "_int_to_decimal", side_effect=MemoryError):
        actual = functions._modulo(Decimal(1), divisor)

    assert isinstance(actual, Decimal)
    assert actual.is_finite()
    assert actual < 0


def test_modulo_widened_addition_caps_work_but_keeps_exact_cancellation() -> None:
    dividend = Decimal("9" * 49)
    divisor = Decimal("-1e49")
    with (
        patch.object(functions, "_MODULO_DIRECT_THRESHOLD", 10),
        patch.object(functions, "MAX_DECIMAL_PRECISION", 2),
        patch.object(functions, "_int_to_decimal", side_effect=MemoryError),
    ):
        actual = functions._modulo(dividend, divisor)

    assert isinstance(actual, Decimal)
    assert actual == Decimal(-1)
    assert _fraction_from_decimal(actual) == _fraction_modulo(dividend, divisor)


def test_modulo_rejects_inexact_result_beyond_widened_work_cap() -> None:
    with (
        patch.object(functions, "MAX_DECIMAL_PRECISION", 2),
        pytest.raises(CalculatorError) as caught,
    ):
        functions._modulo(Decimal(1), Decimal("-1e20001"))
    assert caught.value.code == "overflow"


def test_modulo_integer_failure_uses_both_quotient_fallback_branches() -> None:
    dividend = Decimal("1e30")
    divisor = Decimal(7)

    # Failure before coeff_b is assigned uses the conservative estimate.
    with patch.object(functions, "_decimal_to_int_exp", side_effect=RuntimeError):
        missing_coefficient = functions._modulo(dividend, divisor)
    assert isinstance(missing_coefficient, Decimal)
    assert _fraction_from_decimal(missing_coefficient) == 1

    # Failure after coefficient extraction uses its exact digit count.
    with patch.object(functions, "_int_to_decimal", side_effect=RuntimeError):
        known_coefficient = functions._modulo(dividend, divisor)
    assert isinstance(known_coefficient, Decimal)
    assert _fraction_from_decimal(known_coefficient) == 1

    # For |a| < |b|, the quotient is zero and the dividend is preserved.
    with patch.object(functions, "_decimal_to_int_exp", side_effect=RuntimeError):
        small_quotient = functions._modulo(Decimal("1.25"), Decimal("1e30"))
    assert small_quotient == Decimal("1.25")


def test_modulo_quotient_fallback_caps_precision() -> None:
    # The exact integer route is deliberately fault-injected to reach its
    # bounded fallback; the test checks that the cap remains finite and usable.
    with patch.object(functions, "_decimal_to_int_exp", side_effect=RuntimeError):
        actual = functions._modulo(Decimal("1e5000"), Decimal(3))
    assert isinstance(actual, Decimal)
    assert actual.is_finite()


def test_modulo_last_resort_runs_if_widened_context_creation_fails() -> None:
    original_localcontext = localcontext
    context_entries = 0

    @contextmanager
    def fail_second_context(context: Context | None = None) -> Iterator[Context]:
        nonlocal context_entries
        context_entries += 1
        if context_entries == 2:
            raise ArithmeticError("injected widened-context failure")
        with original_localcontext(context) as active:
            yield active

    with (
        patch("faridasadov_calculator.functions.localcontext", fail_second_context),
        patch.object(functions, "_decimal_to_int_exp", side_effect=RuntimeError),
    ):
        actual = functions._modulo(Decimal("1e30"), Decimal(7))

    assert actual == Decimal(1)


def test_decimal_trig_series_guards_report_nonconvergence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Keep the Taylor terms from ever meeting the convergence threshold so the
    # documented iteration guard is exercised without altering Decimal math.
    monkeypatch.setattr(trig, "abs", lambda _value: Decimal(1), raising=False)

    with pytest.raises(CalculatorError) as sine_error:
        trig._decimal_trig_pair(Decimal("0.25"))
    assert sine_error.value.code == "trig_precision"

    with pytest.raises(CalculatorError) as atan_error:
        trig._decimal_atan(Decimal("0.25"))
    assert atan_error.value.code == "trig_precision"


def test_float_cbrt_fallback_preserves_sign_and_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(functions, "_MATH_CBRT", None)
    assert functions._cbrt(0.0) == 0.0
    assert functions._cbrt(8.0) == 2.0
    assert functions._cbrt(-8.0) == -2.0


def test_decimal_factorial_rejects_negative_and_over_limit_values() -> None:
    with pytest.raises(CalculatorError) as negative:
        functions._factorial(Decimal("-1"))
    assert negative.value.code == "domain"

    with pytest.raises(CalculatorError) as too_large:
        functions._factorial(Decimal("10001"))
    assert too_large.value.code == "overflow"


def test_float_angle_validation_returns_in_range_value() -> None:
    assert trig._check_angle(0.5) == 0.5


def test_number_parser_nan_guard_is_explicit() -> None:
    with (
        patch("faridasadov_calculator.number.math.isnan", return_value=True),
        pytest.raises(CalculatorError) as caught,
    ):
        number.parse_number("1.25")
    assert caught.value.code == "nan"


def test_percent_operator_maps_decimal_underflow_to_calculator_error() -> None:
    # The percent operator divides by 100 and must translate a Decimal
    # underflow signal into the public "underflow" error code.
    with (
        patch(
            "faridasadov_calculator.evaluator._divide",
            side_effect=Underflow,
        ),
        pytest.raises(CalculatorError) as caught,
    ):
        core.eval_rpn([50.0, "percent"])
    assert caught.value.code == "underflow"


class _UnderflowingDecimal(Decimal):
    """Decimal whose fused multiply-add reports an underflow signal."""

    def fma(
        self,
        other: Decimal | int,
        third: Decimal | int,
        context: Context | None = None,
    ) -> Decimal:
        raise Underflow


def test_unit_conversion_maps_decimal_underflow_to_calculator_error() -> None:
    # Unit conversion computes its affine result with fma(); an underflow
    # signal there must surface as the public "underflow" error code.
    with pytest.raises(CalculatorError) as caught:
        convert_units(_UnderflowingDecimal("1"), "m", "km")
    assert caught.value.code == "underflow"


def test_cbrt_prefers_the_platform_implementation_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Python 3.10 has no math.cbrt, so this branch only runs naturally on
    # 3.11+. Injecting a callable keeps it covered on every interpreter.
    monkeypatch.setattr(functions, "_MATH_CBRT", lambda value: value + 1.0)
    assert functions._cbrt(8.0) == 9.0


def test_decimal_parser_wraps_decimal_invalid_operation() -> None:
    # A malformed literal never reaches _parse_decimal through the public
    # parser, but the C and pure-Python Decimal implementations both signal
    # InvalidOperation; it must surface as a CalculatorError.
    with pytest.raises(CalculatorError) as caught:
        number._parse_decimal("not-a-number")
    assert caught.value.code == "overflow"
