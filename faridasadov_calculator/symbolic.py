"""Bounded, exact univariate polynomial algebra (no eval or dependencies)."""

from decimal import Decimal
from fractions import Fraction

from .errors import CalculatorError
from .evaluator import _parse_expression, _validate_operation_limit
from .functions import CONSTANTS
from .number import NumberStyle
from .tokenizer import _check_length

_MAX_LENGTH = 512
_MAX_DEGREE = 32
_MAX_BITS = 2048
_ZERO = Fraction(0)
_ONE = Fraction(1)
_Polynomial = dict[int, Fraction]


def _bounded(value: Fraction) -> Fraction:
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > _MAX_BITS:
        raise CalculatorError("symbolic_limit")
    return value


def _combine(left: _Polynomial, right: _Polynomial, sign: int) -> _Polynomial:
    result = left.copy()
    for degree, coefficient in right.items():
        value = _bounded(result.get(degree, _ZERO) + sign * coefficient)
        if value:
            result[degree] = value
        else:
            result.pop(degree, None)
    return result


def _multiply(left: _Polynomial, right: _Polynomial) -> _Polynomial:
    if not left or not right:
        return {}
    if max(left) + max(right) > _MAX_DEGREE:
        raise CalculatorError("symbolic_limit")
    result: _Polynomial = {}
    for a, first in left.items():
        for b, second in right.items():
            degree = a + b
            value = _bounded(result.get(degree, _ZERO) + first * second)
            if value:
                result[degree] = value
            else:
                result.pop(degree, None)
    return result


def _power(base: _Polynomial, exponent: Fraction) -> _Polynomial:
    if exponent.denominator != 1 or exponent < 0:
        raise CalculatorError("symbolic_unsupported")
    if exponent > _MAX_DEGREE:
        raise CalculatorError("symbolic_limit")
    result = {0: _ONE}
    for _ in range(int(exponent)):
        result = _multiply(result, base)
    return result


def _format(polynomial: _Polynomial) -> str:
    terms: list[str] = []
    for degree, coefficient in sorted(polynomial.items(), reverse=True):
        magnitude = abs(coefficient)
        if degree == 0:
            term = str(magnitude)
        else:
            term = "x" if degree == 1 else f"x^{degree}"
            if magnitude != 1:
                term = f"{magnitude}*{term}"
        sign = " - " if coefficient < 0 else " + "
        terms.append((sign if terms else "-" if coefficient < 0 else "") + term)
    return "".join(terms) or "0"


def simplify_polynomial(
    expression: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    derivative: bool = False,
    max_operations: int | None = None,
) -> str:
    """Expand and collect powers of ``x``, or return the first derivative.

    Coefficients are exact rational numbers. Division is allowed only by a
    nonzero constant; powers must be nonnegative integers. Limits apply to
    the input length, intermediate degree, and coefficient size.
    """
    _check_length(expression)
    _validate_operation_limit(max_operations)
    if len(expression) > _MAX_LENGTH:
        raise CalculatorError("expression_too_long", limit=_MAX_LENGTH)
    rpn = _parse_expression(
        expression,
        style,
        names={"x": 0},
        precision=_MAX_LENGTH,
        symbols=frozenset(CONSTANTS) | {"x"},
    )
    stack: list[_Polynomial] = []
    operations = 0
    for token in rpn:
        if not isinstance(token, str):
            # Avoid converting compact Decimal exponents to giant integers.
            if (
                isinstance(token, Decimal)
                and abs(int(token.as_tuple().exponent)) > _MAX_LENGTH
            ):
                raise CalculatorError("symbolic_limit")
            constant = _bounded(Fraction(token))
            stack.append({0: constant} if constant else {})
            continue
        if token == "x":
            stack.append({1: _ONE})
            continue
        operations += 1
        if max_operations is not None and operations > max_operations:
            raise CalculatorError("resource_limit", limit=max_operations)
        if token == "u+":
            continue
        if token == "u-":
            stack.append({degree: -value for degree, value in stack.pop().items()})
            continue
        if token not in {"+", "-", "*", "*u", "/", "**"}:
            raise CalculatorError("symbolic_unsupported")
        right, left = stack.pop(), stack.pop()
        if token in {"+", "-"}:
            result = _combine(left, right, 1 if token == "+" else -1)
        elif token in {"*", "*u"}:
            result = _multiply(left, right)
        else:
            if right and right.keys() != {0}:
                raise CalculatorError("symbolic_unsupported")
            constant = right.get(0, _ZERO)
            if token == "**":
                result = _power(left, constant)
            else:
                if not constant:
                    raise CalculatorError("division_zero")
                result = {
                    degree: _bounded(value / constant) for degree, value in left.items()
                }
        stack.append(result)
    polynomial = stack[0]
    if derivative:
        polynomial = {
            degree - 1: _bounded(degree * coefficient)
            for degree, coefficient in polynomial.items()
            if degree
        }
    return _format(polynomial)
