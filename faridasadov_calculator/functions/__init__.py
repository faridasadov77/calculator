"""Math functions, operators, constants, and numeric infrastructure."""

import math
import operator
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    InvalidOperation,
    localcontext,
)
from decimal import (
    Overflow as DecimalOverflow,
)
from enum import Enum
from functools import lru_cache
from types import MappingProxyType
from typing import Callable, Iterator, Mapping, NoReturn, cast

from ..errors import CalculatorError
from ..number import DECIMAL_CONTEXT

MAX_EXACT_TRIG_MULTIPLE = 1_000_000
MAX_FACTORIAL = 10_000
# Public numeric evaluations have a finite default budget. One arithmetic
# operator or function call costs one unit; primitives whose input controls
# internal iteration or arbitrary-precision work consume additional units.
# These are deterministic work units, never a wall-clock time estimate.
DEFAULT_MAX_OPERATIONS = 10_000
# A SymPy Permutation materialises an array of ``degree`` slots, so a cycle
# element such as ``(0 10000000)`` would allocate tens of megabytes (or raise
# MemoryError) from a handful of input characters. Cycle literals, the
# ``permutation()``/``cycle()`` functions, and session-file decoding all bound
# element indices with this shared limit before constructing anything.
MAX_PERMUTATION_DEGREE = 4096
_MODULO_DIRECT_THRESHOLD = 10_000

_ACTIVE_DECIMAL_CONTEXT: ContextVar[Context] = ContextVar(
    "calculator_decimal_context", default=DECIMAL_CONTEXT
)


@dataclass(slots=True)
class _WorkBudget:
    """Mutable counter scoped to one public numeric evaluation."""

    limit: int | None
    used: int = 0

    def consume(self, amount: int = 1) -> None:
        if self.limit is None:
            return
        if amount > self.limit - self.used:
            raise CalculatorError("resource_limit", limit=self.limit)
        self.used += amount


_ACTIVE_WORK_BUDGET: ContextVar[_WorkBudget | None] = ContextVar(
    "calculator_work_budget", default=None
)


@contextmanager
def _work_budget(limit: int | None) -> Iterator[_WorkBudget]:
    """Share a budget across parsing and any display-mode re-evaluation."""
    active = _ACTIVE_WORK_BUDGET.get()
    if active is not None:
        yield active
        return
    budget = _WorkBudget(limit)
    token = _ACTIVE_WORK_BUDGET.set(budget)
    try:
        yield budget
    finally:
        _ACTIVE_WORK_BUDGET.reset(token)


def _consume_work(amount: int = 1) -> None:
    """Charge work to the active public evaluation, if there is one."""
    budget = _ACTIVE_WORK_BUDGET.get()
    if budget is not None:
        budget.consume(amount)


def _consume_extra_work(estimated: int, *, included: int = 1) -> None:
    """Charge work beyond what the operator/function token already paid for."""
    if estimated > included:
        _consume_work(estimated - included)


def _decimal_context() -> Context:
    """Return the context scoped to the current evaluation."""
    return _ACTIVE_DECIMAL_CONTEXT.get()


def _context_for_precision(precision: int | None) -> Context:
    """Create a bounded Decimal context, keeping default behavior at 50 digits."""
    if precision is None:
        return DECIMAL_CONTEXT
    return Context(
        prec=precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )


class AngleUnit(str, Enum):
    """Angle unit used by direct and inverse trigonometric functions."""

    RADIANS = "radians"
    DEGREES = "degrees"


def _coerce_angle_unit(unit: AngleUnit | str) -> AngleUnit:
    """Normalize an angle unit or raise a localized calculator error."""
    try:
        return AngleUnit(unit)
    except (TypeError, ValueError):
        raise CalculatorError("unknown_angle_unit", unit=unit) from None


@lru_cache(maxsize=16)
def _decimal_pi(precision: int) -> Decimal:
    """Compute pi with guard digits using the rapidly convergent Chudnovsky series."""
    context = Context(
        prec=precision + 8,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(context):
        multiplier = 1
        linear = 13_591_409
        power = 1
        coefficient = 6
        series = Decimal(linear)
        for index in range(1, precision // 14 + 2):
            multiplier = (coefficient**3 - 16 * coefficient) * multiplier // index**3
            linear += 545_140_134
            power *= -262_537_412_640_768_000
            series += Decimal(multiplier * linear) / Decimal(power)
            coefficient += 12
        return +(Decimal(426_880) * Decimal(10_005).sqrt() / series)


@lru_cache(maxsize=16)
def _decimal_e(precision: int) -> Decimal:
    """Compute e at the requested precision with Decimal's correctly rounded exp."""
    context = Context(
        prec=precision + 8,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(context):
        return +Decimal(1).exp()


def _constant_value(name: str, precision: int | None) -> float | Decimal:
    """Return a built-in constant in the active numeric mode."""
    if precision is None:
        return CONSTANTS[name]
    # Charge logical constant work even when the generator's cache is warm;
    # budget outcomes must not depend on which earlier calls populated it.
    if name in {"pi", "tau", "e"}:
        _consume_extra_work(precision, included=50)
    context = _context_for_precision(precision)
    with localcontext(context):
        if name == "pi":
            return +_decimal_pi(precision)
        if name == "tau":
            return +(_decimal_pi(precision) * 2)
        if name == "e":
            return +_decimal_e(precision)
    raise CalculatorError("unknown_constant", name=name)


_CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e, "tau": math.tau}
CONSTANTS: Mapping[str, float] = MappingProxyType(_CONSTANTS)
_TRIG_NAMES = frozenset(("sin", "cos", "tan"))
_INVERSE_TRIG_NAMES = frozenset(("asin", "acos", "atan", "atan2"))


_MIN_NORMAL = sys.float_info.min
# Exact integer value of the largest finite binary64 float.
_MAX_FLOAT_INT: int = int(sys.float_info.max)
# Numeric bitwise operations return binary64. Bound masks, shifts and base
# conversions independently of both the operation budget and session warnings.
_MAX_BIT_WIDTH = _MAX_FLOAT_INT.bit_length()


def _is_normal_float(value: float) -> bool:
    """True for floats that need no Decimal fallback (zero or normal range)."""
    return value == 0.0 or abs(value) >= _MIN_NORMAL


def _to_decimal(value: float | Decimal) -> Decimal:
    """Convert a float operand to Decimal for mixed/extreme arithmetic."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _is_zero(value: int | float | Decimal) -> bool:
    """Test zero without comparing huge pure-Python Decimal coefficients to int."""
    return value.is_zero() if isinstance(value, Decimal) else value == 0


def _checked(value: float | Decimal) -> float | Decimal:
    """Reject results that overflowed to inf or became NaN."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("overflow")
        return value
    if not math.isfinite(value):
        raise CalculatorError("overflow")
    return value


def _check_decimal_result(value: Decimal, *, nonzero_inputs: bool) -> Decimal:
    """Reject Decimal results beyond the exponent range (absurd exponents only)."""
    if not value.is_finite():
        raise CalculatorError("overflow")
    if value.is_zero() and nonzero_inputs:
        raise CalculatorError("underflow")
    return value


def _decimal_operand(
    value: Decimal, precision: int | None, position: int | None
) -> Decimal:
    """Round a finite operand before evaluation, keeping its source position."""
    if value.is_zero():
        return Decimal(0)
    if precision is None:
        return value
    # Rounding can carry a valid Emax mantissa into the next decade. This
    # happens while building the RPN, before the operator exception handlers.
    try:
        rounded = _context_for_precision(precision).plus(value)
    except DecimalOverflow:
        raise CalculatorError("overflow", position=position) from None
    if rounded.is_zero():
        raise CalculatorError("underflow", position=position)
    return rounded


def _named_value(
    name: str,
    value: object,
    position: int | None = None,
    *,
    precision: int | None = None,
) -> float | Decimal:
    """Validate an external named value supplied via ``names`` (e.g. ``ans``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise CalculatorError("invalid_name_value", name=name, position=position)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_name_value", name=name, position=position)
        return _decimal_operand(value, precision, position)
    if isinstance(value, int):
        if precision is not None:
            with localcontext(_context_for_precision(precision)):
                return +_decimal_from_int(value)
        try:
            number = float(value)
        except OverflowError:
            return _decimal_from_int(value)
        if not math.isfinite(number):
            return _decimal_from_int(value)
        if abs(number) < _MIN_NORMAL and value != 0:
            return _decimal_from_int(value)
        return number
    if precision is not None:
        number = float(value)
        if not math.isfinite(number):
            raise CalculatorError("invalid_name_value", name=name, position=position)
        with localcontext(_context_for_precision(precision)):
            return +Decimal(str(number))
    try:
        number = float(value)
    except OverflowError:
        raise CalculatorError(
            "invalid_name_value", name=name, position=position
        ) from None
    if not math.isfinite(number):
        raise CalculatorError("invalid_name_value", name=name, position=position)
    if number == 0.0:
        return 0.0
    if abs(number) < _MIN_NORMAL:
        return Decimal(str(number))
    return number


def _multiply(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.mul(a, b))
        if value == 0.0 and a != 0.0 and b != 0.0:
            # Nonzero inputs rounding all the way to zero: retry as Decimal.
            with localcontext(_decimal_context()):
                result = _to_decimal(a) * _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        # Subnormal or overflow to inf: retry as Decimal.
        with localcontext(_decimal_context()):
            result = _to_decimal(a) * _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0 and b != 0.0))
    with localcontext(_decimal_context()):
        result = _to_decimal(a) * _to_decimal(b)
    return _check_decimal_result(
        result, nonzero_inputs=(not _is_zero(a) and not _is_zero(b))
    )


def _add(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.add(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        if math.isfinite(value):
            with localcontext(_decimal_context()):
                result = _to_decimal(a) + _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=False)
        with localcontext(_decimal_context()):
            result = _to_decimal(a) + _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(_decimal_context()):
        result = _to_decimal(a) + _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=False)


def _sub(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.sub(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(_decimal_context()):
            result = _to_decimal(a) - _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(_decimal_context()):
        result = _to_decimal(a) - _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=False)


def _decimal_power_work(base: Decimal, exponent: Decimal) -> int:
    """Estimate Decimal exponentiation work without expanding a huge exponent.

    Integral powers use exponentiation by squaring, so their iteration count
    grows with the exponent's bit length, not with the number of result digits.
    For an exponent too wide to convert cheaply, four work steps per decimal
    digit are a conservative upper estimate of that bit length.
    """
    if base in (0, 1, -1) or exponent.is_zero():
        return 1
    magnitude = exponent.copy_abs()
    if magnitude == magnitude.to_integral_value():
        adjusted = magnitude.adjusted()
        steps = int(magnitude).bit_length() if adjusted <= 18 else (adjusted + 1) * 4
    else:
        # Fractional powers use Decimal's transcendental path. Its precision
        # scaling is accounted for below, just like an eight-step integer pow.
        steps = 8
    precision_scale = max(1, (_decimal_context().prec + 49) // 50)
    return max(1, steps * precision_scale)


def _decimal_power(base: Decimal, exponent: Decimal) -> Decimal:
    """Charge estimated power work before entering Decimal's implementation."""
    _consume_extra_work(_decimal_power_work(base, exponent), included=8)
    return base**exponent


def _check_power(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    """Raise ValueError if a ** b would overflow, be complex, or divide by zero.

    Returns the validated result if successful. Float results that are
    subnormal, underflow to zero, or overflow to inf are retried as Decimal,
    so only absurd exponents beyond the Decimal range still raise.
    """
    if isinstance(a, float) and isinstance(b, float):
        try:
            result = a**b
        except OverflowError:
            with localcontext(_decimal_context()):
                try:
                    dec_result = _decimal_power(_to_decimal(a), _to_decimal(b))
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=(a != 0.0))
        except ZeroDivisionError:
            raise CalculatorError("zero_power") from None
        if isinstance(result, complex):
            # ValueError (not TypeError) is deliberate: it keeps the calculator's
            # whole error surface as one catchable family for the CLI loop.
            raise CalculatorError("complex_power")  # noqa: TRY004
        result = cast(float, result)
        if result == 0.0 and a != 0.0:
            with localcontext(_decimal_context()):
                try:
                    dec_result = _decimal_power(_to_decimal(a), _to_decimal(b))
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=True)
        if math.isfinite(result) and _is_normal_float(result):
            return result
        with localcontext(_decimal_context()):
            try:
                dec_result = _decimal_power(_to_decimal(a), _to_decimal(b))
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except InvalidOperation:
                raise CalculatorError("complex_power") from None
        return _check_decimal_result(dec_result, nonzero_inputs=(a != 0.0))
    # Decimal path (either operand is Decimal).
    dec_a = _to_decimal(a)
    dec_b = _to_decimal(b)
    if dec_a.is_zero() and dec_b < 0:
        raise CalculatorError("zero_power")
    with localcontext(_decimal_context()):
        try:
            dec_result = _decimal_power(dec_a, dec_b)
        except DecimalOverflow:
            raise CalculatorError("overflow") from None
        except InvalidOperation:
            raise CalculatorError("complex_power") from None
    return _check_decimal_result(dec_result, nonzero_inputs=(not dec_a.is_zero()))


def _divide(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    """Divide a by b, rejecting zero divisors; extremes fall back to Decimal."""
    if _is_zero(b):
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        value = a / b
        if value == 0.0 and a != 0.0:
            with localcontext(_decimal_context()):
                result = _to_decimal(a) / _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(_decimal_context()):
            result = _to_decimal(a) / _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0))
    with localcontext(_decimal_context()):
        result = _to_decimal(a) / _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=(not _is_zero(a)))


def _decimal_to_int_exp(value: Decimal) -> tuple[int, int]:
    """Return (int_coefficient, exponent) with value == coeff * 10**exp."""
    if value.is_zero():
        return 0, 0
    sign, digits, exp = value.as_tuple()
    coeff = 0
    for d in digits:
        coeff = coeff * 10 + d
    if sign:
        coeff = -coeff
    return coeff, exp  # type: ignore[return-value]


def _int_to_decimal_digits(value: int) -> tuple[int, ...]:
    """Return an integer's decimal digits without a large int-to-string cast."""
    value = abs(value)
    if value == 0:
        return (0,)

    # Python limits int-to-string conversions to 4,300 digits by default.
    # Divide into small chunks so exact Decimal construction also works for
    # the wide-exponent modulo results, which can exceed that limit.
    chunk_base = 10**9
    chunks: list[int] = []
    while value:
        value, remainder = divmod(value, chunk_base)
        chunks.append(remainder)

    digits = [int(digit) for digit in str(chunks.pop())]
    for chunk in reversed(chunks):
        digits.extend(int(digit) for digit in f"{chunk:09d}")
    return tuple(digits)


def _decimal_digit_count(value: int) -> int:
    """Count decimal digits without Python's large-int string conversion cap."""
    return len(_int_to_decimal_digits(value))


def _int_to_decimal(coeff: int, exp: int) -> Decimal:
    """Build Decimal(coeff * 10**exp) exactly, without context rounding."""
    if coeff == 0:
        return Decimal(0)
    sign = 0 if coeff >= 0 else 1
    # Use tuple constructor which is exact and ignores context precision.
    return Decimal((sign, _int_to_decimal_digits(coeff), exp))


def _modulo(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if _is_zero(b):
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        return _checked(a % b)

    # Python-style remainder (sign of divisor) is computed from the exact
    # Decimal coefficients. Rounded quotient arithmetic is not a safe fallback:
    # if an exact result would require unbounded temporary work, fail explicitly.
    with localcontext(_decimal_context()):
        dec_a = _to_decimal(a)
        dec_b = _to_decimal(b)
    if dec_b.is_zero():
        raise CalculatorError("division_zero")
    if dec_a.is_zero():
        return Decimal(0)

    coeff_a, exp_a = _decimal_to_int_exp(dec_a)
    coeff_b, exp_b = _decimal_to_int_exp(dec_b)
    if coeff_b == 0:
        raise CalculatorError("division_zero")
    if exp_a >= exp_b:
        exp_diff = exp_a - exp_b
        divisor = abs(coeff_b)
        if divisor == 1:
            remainder_abs = 0
        else:
            remainder_abs = ((coeff_a % divisor) * pow(10, exp_diff, divisor)) % divisor
        remainder = (
            remainder_abs
            if coeff_b > 0
            else remainder_abs - divisor
            if remainder_abs
            else 0
        )
        result = _int_to_decimal(remainder, exp_b)
        return _check_decimal_result(result, nonzero_inputs=False)

    exp_diff = exp_b - exp_a
    if exp_diff <= _MODULO_DIRECT_THRESHOLD:
        divisor = coeff_b * 10**exp_diff
        remainder = coeff_a % divisor
        result = _int_to_decimal(remainder, exp_a)
        return _check_decimal_result(result, nonzero_inputs=False)

    # With a gap above the direct threshold, the divisor normally dominates
    # the dividend. Keep the rare large-coefficient case exact while bounded.
    digits_a = _decimal_digit_count(coeff_a)
    digits_b = _decimal_digit_count(coeff_b) + exp_diff
    if digits_a >= digits_b:
        if exp_diff > 20_000:
            raise CalculatorError("overflow")
        divisor = coeff_b * 10**exp_diff
        remainder = coeff_a % divisor
        result = _int_to_decimal(remainder, exp_a)
        return _check_decimal_result(result, nonzero_inputs=False)
    if (coeff_a >= 0) == (coeff_b >= 0):
        return _check_decimal_result(dec_a, nonzero_inputs=False)
    if exp_diff > 20_000:
        raise CalculatorError("overflow")
    remainder = coeff_a + coeff_b * 10**exp_diff
    result = _int_to_decimal(remainder, exp_a)
    return _check_decimal_result(result, nonzero_inputs=False)


def _to_int(value: float | Decimal, *, limit: int = _MAX_FLOAT_INT) -> int:
    """Bound the magnitude of a bitwise operand before expanding a Decimal."""
    # Even zero can carry a huge positive exponent in intermediate results.
    if _is_zero(value):
        return 0
    if not -limit <= value <= limit:
        raise CalculatorError("overflow")
    integer = int(value)
    if integer != value:
        raise CalculatorError("integer_expected")
    return integer


def _bitwise_result(value: int) -> float:
    """Check the result of a bitwise operation before returning a float."""
    if abs(value) > _MAX_FLOAT_INT:
        raise CalculatorError("overflow")
    return float(value)


def _bitwise_and(a: float | Decimal, b: float | Decimal) -> float:
    return _bitwise_result(_to_int(a) & _to_int(b))


def _bitwise_or(a: float | Decimal, b: float | Decimal) -> float:
    return _bitwise_result(_to_int(a) | _to_int(b))


def _bitwise_xor(a: float | Decimal, b: float | Decimal) -> float:
    return _bitwise_result(_to_int(a) ^ _to_int(b))


def _shift_count(value: float | Decimal) -> int:
    shift = _to_int(value, limit=_MAX_BIT_WIDTH - 1)
    if shift < 0:
        raise CalculatorError("domain")
    return shift


def _left_shift(a: float | Decimal, b: float | Decimal) -> float:
    shift = _shift_count(b)
    n = _to_int(a)
    # Check the result against the finite limit without first constructing it.
    if abs(n) > _MAX_FLOAT_INT >> shift:
        raise CalculatorError("overflow")
    return float(n << shift)


def _right_shift(a: float | Decimal, b: float | Decimal) -> float:
    shift = _shift_count(b)
    return float(_to_int(a) >> shift)


def _int_division(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    """Floor the quotient, not the individual operands."""
    if _is_zero(b):
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        quotient = a // b
        if math.isfinite(quotient):
            return quotient
    # Decimal's own // truncates toward zero. Round the division down too,
    # so a quotient just below an integer cannot round up before flooring.
    with localcontext(_decimal_context()) as context:
        context.rounding = ROUND_FLOOR
        return (_to_decimal(a) / _to_decimal(b)).to_integral_value()


def _bitwise_not(a: float | Decimal) -> float:
    """Bitwise NOT (two's complement): ~x = -(x + 1)."""
    return _bitwise_result(~_to_int(a))


# Operators bound or check their results; eval_rpn translates arithmetic
# exceptions to CalculatorError. The public mappings are read-only views so
# callers cannot accidentally alter process-wide behavior.
_OPERATORS: dict[str, Callable[..., float | Decimal]] = {
    "+": _add,
    "-": _sub,
    "*": _multiply,
    "/": _divide,
    "%": _modulo,
    "**": _check_power,
    "&": _bitwise_and,
    "|": _bitwise_or,
    "^^": _bitwise_xor,
    "<<": _left_shift,
    ">>": _right_shift,
    "//": _int_division,
}
OPERATORS: Mapping[str, Callable[..., float | Decimal]] = MappingProxyType(_OPERATORS)
# Python 3.11 added math.cbrt; keep Python 3.10 on the same real-valued cube
# root with one Newton refinement step (intermediate x*x stays in float range
# because cbrt(float) lies between ~1.7e-108 and ~4.6e102).
_MATH_CBRT: Callable[[float], float] | None = getattr(math, "cbrt", None)

from .trig import (  # noqa: E402, I001
    _atan2 as _atan2,
    _check_angle as _check_angle,
    _cos as _cos,
    _decimal_atan as _decimal_atan,
    _decimal_trig_pair as _decimal_trig_pair,
    _degrees_to_radians as _degrees_to_radians,
    _display_trig as _display_trig,
    _radians_to_degrees as _radians_to_degrees,
    _sin as _sin,
    _tan as _tan,
)


def _sqrt(a: float | Decimal) -> float | Decimal:
    if a < 0:
        return _raise_sqrt_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.sqrt()
    return math.sqrt(a)


def _cbrt(a: float | Decimal) -> float | Decimal:
    """Real cube root, defined for negative arguments too: cbrt(-8) == -2."""
    if isinstance(a, Decimal):
        if a.is_zero():
            return Decimal(0)
        # Newton's iteration from a power-of-ten upper bound decreases until
        # rounding stops it. The estimate and its square stay in range even
        # at Emin/Emax; no rounded 1/3 exponent or giant integer is needed.
        magnitude = a.copy_abs()
        context = _decimal_context()
        with localcontext(context) as work:
            work.prec += 12
            estimate = Decimal(1).scaleb(a.adjusted() // 3 + 1)
            while True:
                candidate = (2 * estimate + magnitude / (estimate * estimate)) / 3
                if candidate >= estimate:
                    break
                estimate = candidate
            work.prec = context.prec
            return -estimate if a.is_signed() else +estimate

    if _MATH_CBRT is not None:
        root = _MATH_CBRT(a)
    elif a == 0.0:
        return 0.0
    else:
        absolute = abs(a)
        root = absolute ** (1.0 / 3.0)
        root = math.copysign((2.0 * root + absolute / (root * root)) / 3.0, a)
    # Some libm implementations miss integer cube roots by one ulp. Only
    # correct an exact cube, not an arbitrary float close to one.
    integer = round(root)
    return float(integer) if integer**3 == a else root


def _log(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_log_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.log10()
    return math.log10(a)


def _log2(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_log_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.ln() / Decimal(2).ln()
    return math.log2(a)


def _ln(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_ln_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.ln()
    return math.log(a)


def _asin(a: float | Decimal) -> float | Decimal:
    # asin/acos are guarded explicitly instead of relying on Python-version-
    # specific math domain error strings.
    if not -1 <= a <= 1:
        return _raise_domain_error()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            if a == 1:
                return +(_decimal_pi(_decimal_context().prec) / 2)
            if a == -1:
                return +(-_decimal_pi(_decimal_context().prec) / 2)
            # asin(a) = 2*atan(a / (1 + sqrt(1 - a*a))). The radicand is
            # factored as (1-a)(1+a): forming ``a*a`` first rounds away the
            # tiny difference between neighbouring squares, so for ``a`` one
            # ulp below 1 the square root lost most of its significant digits.
            root = ((Decimal(1) - a) * (Decimal(1) + a)).sqrt()
            return +(2 * _decimal_atan(a / (Decimal(1) + root)))
    return math.asin(a)


def _acos(a: float | Decimal) -> float | Decimal:
    if not -1 <= a <= 1:
        return _raise_domain_error()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            if a == 1:
                return Decimal(0)
            if a == -1:
                return +_decimal_pi(_decimal_context().prec)
            # acos(a) = 2*atan(sqrt((1-a)/(1+a))). Deriving it from
            # ``pi/2 - asin(a)`` subtracts two nearly equal values, which
            # discards almost every significant digit for ``a`` close to 1
            # (acos(1 - 1e-26) kept only ~23 of 50 digits). Both differences
            # here are exact or nearly exact, so the result stays accurate at
            # the domain edges as well as at the centre.
            ratio = (Decimal(1) - a) / (Decimal(1) + a)
            return +(2 * _decimal_atan(ratio.sqrt()))
    return math.acos(a)


def _atan(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_atan(a)
    return math.atan(a)


def _exp(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            result = a.exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    try:
        value = math.exp(a)
    except OverflowError:
        with localcontext(_decimal_context()):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if value == 0.0:
        # exp never returns an exact zero; this is underflow to zero.
        with localcontext(_decimal_context()):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if math.isfinite(value) and _is_normal_float(value):
        return value
    with localcontext(_decimal_context()):
        result = _to_decimal(a).exp()
    return _check_decimal_result(result, nonzero_inputs=True)


def _floor(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_FLOOR)
    return float(math.floor(a))


def _ceil(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_CEILING)
    return float(math.ceil(a))


def _round(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_HALF_EVEN)
    return float(round(a))


def _trunc(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_DOWN)
    return float(math.trunc(a))


def _chop(
    a: float | Decimal, epsilon: float | Decimal | None = None
) -> float | Decimal:
    """Snap near-zero residuals to exact zero (calcpy's ``chop``).

    Values whose magnitude is below ``epsilon`` (default 1e-10) become
    zero; everything else passes through unchanged.
    """
    threshold: float | Decimal = Decimal("1e-10") if epsilon is None else epsilon
    if isinstance(a, Decimal):
        if not isinstance(threshold, Decimal):
            threshold = Decimal(str(threshold))
        return Decimal("0") if abs(a) < threshold else a
    limit = float(threshold)
    return 0.0 if abs(a) < limit else a


def _abs(a: float | Decimal) -> float | Decimal:
    return cast(float | Decimal, abs(a))


def _decimal_from_int(value: int) -> Decimal:
    """Convert an int to Decimal without a giant int-to-string conversion.

    The pure-Python decimal implementation builds ``Decimal(value)`` via
    ``str(value)``, which hits Python's 4,300-digit conversion limit for large
    factorial results. Chunking keeps every string conversion small and works
    with both decimal implementations.
    """
    sign = 1 if value < 0 else 0
    return Decimal((sign, _int_to_decimal_digits(value), 0))


def _factorial(a: float | Decimal) -> float | Decimal:
    """Return n! up to a practical cap, using Decimal beyond binary64 range."""
    if isinstance(a, Decimal):
        if not a.is_finite():
            raise CalculatorError("domain")
        # to_integral_value() keeps Decimal's compact exponent form; using
        # math.floor() here would materialize a huge Python int (millions of
        # digits for 1e1000000) before the work cap can reject the argument.
        if a != a.to_integral_value():
            raise CalculatorError("domain")
    elif not math.isfinite(a) or a != math.floor(a):
        raise CalculatorError("domain")
    if isinstance(a, Decimal):
        if a.is_signed() and not a.is_zero():
            raise CalculatorError("domain")
        if a > Decimal(MAX_FACTORIAL):
            raise CalculatorError("overflow")
    else:
        if a < 0:
            raise CalculatorError("domain")
        if a > MAX_FACTORIAL:
            raise CalculatorError("overflow")
    integer = int(a)
    # math.factorial performs O(n) big-integer multiplications. Include small
    # factorials in the call's base unit, but charge larger ones up front.
    _consume_extra_work(integer, included=16)
    exact = math.factorial(integer)
    if isinstance(a, Decimal) or integer > 170:
        with localcontext(_decimal_context()):
            return +_decimal_from_int(exact)
    return float(exact)


def _min(*values: float | Decimal) -> float | Decimal:
    return min(values)


def _max(*values: float | Decimal) -> float | Decimal:
    return max(values)


def _log_base(value: float | Decimal, base: float | Decimal) -> float | Decimal:
    """Logarithm of ``value`` to ``base`` (positive base other than one)."""
    if value <= 0 or base <= 0 or base == 1:
        return _raise_domain_error()
    if isinstance(value, Decimal) or isinstance(base, Decimal):
        with localcontext(_decimal_context()):
            return _to_decimal(value).ln() / _to_decimal(base).ln()
    return math.log(value, base)


def _hypot(*values: float | Decimal) -> float | Decimal:
    """Euclidean norm for two or more coordinates."""
    if any(isinstance(value, Decimal) for value in values):
        with localcontext(_decimal_context()):
            total = sum((_to_decimal(value) ** 2 for value in values), Decimal(0))
            return total.sqrt()
    return math.hypot(*values)


def _combination(
    n: float | Decimal, r: float | Decimal, *, ordered: bool
) -> float | Decimal:
    """Binomial coefficient (``ordered=False``) or permutation count.

    ``r > n`` returns zero, the standard extended convention. Negative or
    non-integer arguments are outside the domain, and ``n`` beyond
    ``MAX_FACTORIAL`` is rejected as overflow before any big-integer work.
    """
    decimal_inputs = isinstance(n, Decimal) or isinstance(r, Decimal)
    for value in (n, r):
        if isinstance(value, Decimal):
            if (
                not value.is_finite()
                or value != value.to_integral_value()
                or (value.is_signed() and not value.is_zero())
            ):
                raise CalculatorError("domain")
        elif not math.isfinite(value) or value != math.floor(value) or value < 0:
            raise CalculatorError("domain")
    if r > n:
        return Decimal(0) if decimal_inputs else 0.0
    if n > MAX_FACTORIAL:
        raise CalculatorError("overflow")
    integer_n, integer_r = int(n), int(r)
    factors = integer_r if ordered else min(integer_r, integer_n - integer_r)
    _consume_extra_work(factors, included=16)
    if ordered:
        result = math.perm(integer_n, integer_r)
    else:
        result = math.comb(integer_n, integer_r)
    if not decimal_inputs and result <= _MAX_FLOAT_INT:
        return float(result)
    with localcontext(_decimal_context()):
        return +_decimal_from_int(result)


def _ncr(n: float | Decimal, r: float | Decimal) -> float | Decimal:
    """Number of r-combinations of n items: ``n! / (r! * (n - r)!)``."""
    return _combination(n, r, ordered=False)


def _npr(n: float | Decimal, r: float | Decimal) -> float | Decimal:
    """Number of r-permutations of n items: ``n! / (n - r)!``."""
    return _combination(n, r, ordered=True)


from .stats import (  # noqa: E402, I001
    _coerce_sample as _coerce_sample,
    _mean as _mean,
    _mean_of as _mean_of,
    _median as _median,
    _stdev as _stdev,
    _variance as _variance,
)


def _sum(*values: float | Decimal) -> float | Decimal:
    total = values[0]
    for value in values[1:]:
        total = _add(total, value)
    return total


def _product(*values: float | Decimal) -> float | Decimal:
    total = values[0]
    for value in values[1:]:
        total = _multiply(total, value)
    return total


_INTEGER_AGGREGATE_LIMIT = 10**1000


def _integer_aggregate(
    values: tuple[float | Decimal, ...], *, lcm: bool
) -> float | Decimal:
    # Reject huge compact Decimal exponents before materializing integers.
    integers: list[int] = []
    for value in values:
        if isinstance(value, Decimal):
            if not value.is_finite() or value != value.to_integral_value():
                raise CalculatorError("domain")
            if value.adjusted() >= 1000:
                raise CalculatorError("overflow")
        elif not math.isfinite(value) or value != math.floor(value):
            raise CalculatorError("domain")
        integers.append(int(value))
    # Arity accounting in _apply_function covers one 64-bit limb per value.
    # Euclidean gcd/lcm work also grows with the width of every wide operand.
    wide_limbs = sum(max(0, (abs(value).bit_length() - 1) // 64) for value in integers)
    if wide_limbs:
        _consume_work(wide_limbs)
    result = 1 if lcm else 0
    combine = math.lcm if lcm else math.gcd
    if not lcm or 0 not in integers:
        for value in integers:
            result = combine(result, value)
            if result >= _INTEGER_AGGREGATE_LIMIT:
                raise CalculatorError("overflow")
    else:
        result = 0
    if any(isinstance(value, Decimal) for value in values) or result > 2**53:
        with localcontext(_decimal_context()):
            return +_decimal_from_int(result)
    return float(result)


def _gcd(*values: float | Decimal) -> float | Decimal:
    return _integer_aggregate(values, lcm=False)


def _lcm(*values: float | Decimal) -> float | Decimal:
    return _integer_aggregate(values, lcm=True)


def _popcount(value: float | Decimal) -> float:
    """Count the number of 1-bits in the binary representation."""
    return float(_to_int(value).bit_count())


def _trailing_zeros(value: float | Decimal) -> float:
    """Count the number of trailing zero bits."""
    n = _to_int(value)
    if n == 0:
        return 0.0
    count = 0
    while (n & 1) == 0:
        count += 1
        n >>= 1
    return float(count)


def _xor(a: float | Decimal, b: float | Decimal) -> float:
    """Bitwise XOR of two integers."""
    return _bitwise_xor(a, b)


def _bin2int(value: float | Decimal) -> float | Decimal:
    """Interpret the decimal digits of an integer as a binary number.

    ``bin2int(1010)`` is 10: the argument must be a non-negative integer
    whose decimal representation uses only the digits 0 and 1.
    """
    n = _to_int(value)
    if n < 0:
        raise CalculatorError("domain")
    digits = str(n)
    if any(character not in "01" for character in digits):
        raise CalculatorError("domain")
    result = int(digits, 2)
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return +_decimal_from_int(result)
    return float(result)


def _bit_modulus(width: float | Decimal) -> int:
    """Return 2**width only for a supported, positive bit width."""
    w = _to_int(width, limit=_MAX_BIT_WIDTH)
    if w < 1:
        raise CalculatorError("domain")
    return 1 << w


def _to_signed(value: float | Decimal, width: float | Decimal) -> float:
    """Interpret value as a signed integer with the given bit width."""
    n = _to_int(value)
    modulus = _bit_modulus(width)
    n &= modulus - 1
    if n >= modulus // 2:
        n -= modulus
    return float(n)


def _twos_complement(value: float | Decimal, width: float | Decimal) -> float:
    """Return the two's complement of value within the given bit width."""
    n = _to_int(value)
    mask = _bit_modulus(width) - 1
    return _bitwise_result((-n) & mask)


def _to_binary(value: float | Decimal) -> str:
    """Return the binary representation as a string."""
    return bin(_to_int(value))


def _to_hex(value: float | Decimal) -> str:
    """Return the hexadecimal representation as a string."""
    return hex(_to_int(value))


def _to_octal(value: float | Decimal) -> str:
    """Return the octal representation as a string."""
    return oct(_to_int(value))


def _bytes_to_hex(value: float | Decimal) -> str:
    """Return byte data as a hexadecimal string."""
    n = _to_int(value)
    if n < 0:
        raise CalculatorError("domain")
    # Calculate the number of bytes needed
    byte_count = max(1, (n.bit_length() + 7) // 8)
    return n.to_bytes(byte_count, byteorder="big").hex()


_FUNCTIONS: dict[str, Callable[..., float | Decimal | str]] = {
    "sqrt": _sqrt,
    "cbrt": _cbrt,
    "sin": _sin,
    "cos": _cos,
    "tan": _tan,
    "log": _log,
    "log2": _log2,
    "ln": _ln,
    "abs": _abs,
    "factorial": _factorial,
    "asin": _asin,
    "acos": _acos,
    "atan": _atan,
    "exp": _exp,
    "floor": _floor,
    "ceil": _ceil,
    "round": _round,
    "trunc": _trunc,
    "chop": _chop,
    "min": _min,
    "max": _max,
    "atan2": _atan2,
    "hypot": _hypot,
    "mean": _mean,
    "median": _median,
    "stdev": _stdev,
    "variance": _variance,
    "ncr": _ncr,
    "choose": _ncr,
    "npr": _npr,
    "gcd": _gcd,
    "lcm": _lcm,
    "sum": _sum,
    "product": _product,
    "popcount": _popcount,
    "trailing_zeros": _trailing_zeros,
    "ctz": _trailing_zeros,
    "bin2int": _bin2int,
    "xor": _xor,
    "to_signed": _to_signed,
    "twos_complement": _twos_complement,
    "to_binary": _to_binary,
    "to_hex": _to_hex,
    "to_octal": _to_octal,
    "bytes_to_hex": _bytes_to_hex,
}
_FUNCTION_ARITIES: dict[str, tuple[int, int | None]] = {
    name: (1, 1) for name in _FUNCTIONS
}
_FUNCTION_ARITIES.update(
    {
        "log": (1, 2),
        "min": (2, None),
        "max": (2, None),
        "atan2": (2, 2),
        "hypot": (2, None),
        "mean": (2, None),
        "median": (2, None),
        "stdev": (2, None),
        "variance": (2, None),
        "ncr": (2, 2),
        "choose": (2, 2),
        "npr": (2, 2),
        "gcd": (2, None),
        "lcm": (2, None),
        "sum": (1, None),
        "product": (1, None),
        "xor": (2, 2),
        "to_signed": (2, 2),
        "twos_complement": (2, 2),
        "chop": (1, 2),
    }
)
FUNCTIONS: Mapping[str, Callable[..., float | Decimal | str]] = MappingProxyType(
    _FUNCTIONS
)


# The helpers below never return: they exist so a function can be used as an
# expression (``math.sqrt(a) if a >= 0 else _raise_sqrt_negative()``) without
# confusing the type checker about the result type.
def _raise_sqrt_negative() -> NoReturn:
    raise CalculatorError("sqrt_domain")


def _raise_log_negative() -> NoReturn:
    raise CalculatorError("log_domain")


def _raise_ln_negative() -> NoReturn:
    raise CalculatorError("ln_domain")


def _raise_domain_error() -> NoReturn:
    raise CalculatorError("domain")


def _number_token_value(
    value: object, position: int | None, precision: int | None = None
) -> float | Decimal:
    """Validate a NUMBER token from a hand-built token list like eval_rpn does."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_expression", position=position)
        return _decimal_operand(value, precision, position)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CalculatorError("invalid_expression", position=position)  # noqa: TRY004
    if precision is not None:
        if isinstance(value, int):
            with localcontext(_context_for_precision(precision)):
                return +Decimal(value)
        if not math.isfinite(value):
            raise CalculatorError("invalid_expression", position=position)
        with localcontext(_context_for_precision(precision)):
            return +Decimal(str(value))
    try:
        number = float(value)
    except OverflowError:
        raise CalculatorError("overflow", position=position) from None
    if not math.isfinite(number):
        raise CalculatorError("invalid_expression", position=position)
    return number


def _check_function_arity(name: str, actual: int, position: int | None) -> None:
    minimum, maximum = _FUNCTION_ARITIES[name]
    if actual < minimum or (maximum is not None and actual > maximum):
        # The bounds stay structured: ``CalculatorError.localized`` renders
        # the phrase per language, so the Turkish CLI never sees English
        # fragments such as "at least 2".
        raise CalculatorError(
            "function_arity",
            name=name,
            minimum=minimum,
            maximum=maximum,
            actual=actual,
            position=position,
        )


def _function_token(name: str, arity: int) -> str:
    """Keep unary RPN tokens backward-compatible; encode other arities."""
    return name if arity == 1 else f"{name}#{arity}"


_DISPLAY_FUNCTIONS = frozenset(
    {
        "to_binary",
        "to_hex",
        "to_octal",
        "bytes_to_hex",
    }
)
# Names whose result is text or a width-limited integer rather than a plain
# number. The symbolic session evaluates exact integers with the same rules
# and keeps an unevaluated node otherwise, so the session-file codec shares
# this name set.
DISPLAY_FUNCTIONS = _DISPLAY_FUNCTIONS | {"to_signed", "twos_complement"}
_VARIADIC_WORK_FUNCTIONS = frozenset(
    {
        "min",
        "max",
        "hypot",
        "mean",
        "median",
        "stdev",
        "variance",
        "gcd",
        "lcm",
        "sum",
        "product",
    }
)
_DECIMAL_SERIES_FUNCTIONS = frozenset(
    {
        "sqrt",
        "cbrt",
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "atan2",
        "exp",
        "hypot",
        "ln",
        "log",
        "log2",
        "mean",
        "median",
        "stdev",
        "variance",
    }
)


def _apply_function(
    name: str,
    arguments: list[float | Decimal],
    *,
    angle_unit: AngleUnit,
    display_roots: bool,
) -> float | Decimal | str:
    """Call one validated function with its parsed arguments and angle policy."""
    if name in _VARIADIC_WORK_FUNCTIONS:
        _consume_extra_work(len(arguments), included=2)
    if name in _DECIMAL_SERIES_FUNCTIONS and any(
        isinstance(argument, Decimal) for argument in arguments
    ):
        _consume_extra_work(_decimal_context().prec, included=50)
    if name in _DISPLAY_FUNCTIONS:
        return FUNCTIONS[name](*arguments)
    if name in _TRIG_NAMES:
        argument = arguments[0]
        degrees = angle_unit == AngleUnit.DEGREES
        result = FUNCTIONS[name](argument, degrees=degrees)
        if display_roots:
            result = _display_trig(name, argument, result, degrees=degrees)  # type: ignore[arg-type]
    elif name == "log" and len(arguments) == 2:
        result = _log_base(arguments[0], arguments[1])
    else:
        result = FUNCTIONS[name](*arguments)
    if name in _INVERSE_TRIG_NAMES and angle_unit == AngleUnit.DEGREES:
        result = _radians_to_degrees(result)  # type: ignore[arg-type]
    return _checked(result)  # type: ignore[arg-type]
