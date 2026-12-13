"""Shared validation and Decimal helpers for standalone offline calculators."""

from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext
from typing import NoReturn, TypeAlias

from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

Numeric: TypeAlias = int | float | Decimal

CENT = Decimal("0.01")


def _invalid_input(parameter: str, expected: str) -> NoReturn:
    """Raise a structured error for an invalid standalone-calculator input."""
    raise CalculatorError("calculator_input", parameter=parameter, expected=expected)


def decimal_input(
    value: Numeric,
    parameter: str,
    *,
    minimum: Decimal | int | str | None = None,
    maximum: Decimal | int | str | None = None,
    minimum_exclusive: bool = False,
) -> Decimal:
    """Normalize a finite real input without importing a float's binary tail."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        _invalid_input(parameter, "a finite real number")
    if isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        result = Decimal(str(value))
    else:
        result = value
    if not result.is_finite():
        _invalid_input(parameter, "a finite real number")
    if minimum is not None:
        lower = Decimal(minimum)
        if result <= lower if minimum_exclusive else result < lower:
            relation = "greater than" if minimum_exclusive else "at least"
            _invalid_input(parameter, f"{relation} {lower}")
    if maximum is not None:
        upper = Decimal(maximum)
        if result > upper:
            _invalid_input(parameter, f"at most {upper}")
    return result


def integer_input(
    value: int,
    parameter: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    """Validate an actual integer (rather than accepting an integral float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        _invalid_input(parameter, "an integer")
    if minimum is not None and value < minimum:
        _invalid_input(parameter, f"at least {minimum}")
    if maximum is not None and value > maximum:
        _invalid_input(parameter, f"at most {maximum}")
    return value


def boolean_input(value: bool, parameter: str) -> bool:
    """Reject integer lookalikes for boolean feature switches."""
    if not isinstance(value, bool):
        _invalid_input(parameter, "a boolean")
    return value


def quantize(value: Decimal, quantum: Decimal = CENT) -> Decimal:
    """Round independently of the caller's Decimal context using half-up rules."""
    try:
        with localcontext(DECIMAL_CONTEXT):
            return value.quantize(quantum, rounding=ROUND_HALF_UP)
    except DecimalException as error:
        raise CalculatorError("overflow") from error


def money(value: Decimal) -> Decimal:
    """Round to cents and normalize signed zero for financial outputs."""
    rounded = quantize(value, CENT)
    return Decimal("0.00") if rounded.is_zero() else rounded
