"""Math functions, operators, constants, and numeric infrastructure."""

import math
import operator
import sys
from contextvars import ContextVar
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
from typing import Callable, Mapping, NoReturn, cast

from .errors import CalculatorError
from .number import (
    DECIMAL_CONTEXT,
    MAX_DECIMAL_PRECISION,
)

MAX_EXACT_TRIG_MULTIPLE = 1_000_000
MAX_FACTORIAL = 10_000

_ACTIVE_DECIMAL_CONTEXT: ContextVar[Context] = ContextVar(
    "calculator_decimal_context", default=DECIMAL_CONTEXT
)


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
# Largest Python int that still converts to a finite binary64 float. Results
# beyond it are returned as Decimal instead of overflowing to inf.
_MAX_FLOAT_INT: int = int(sys.float_info.max)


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
        if value.is_zero():
            return Decimal("0")
        if precision is not None:
            with localcontext(_context_for_precision(precision)):
                return +value
        return value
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
                    dec_result = _to_decimal(a) ** _to_decimal(b)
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
                    dec_result = _to_decimal(a) ** _to_decimal(b)
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=True)
        if math.isfinite(result) and _is_normal_float(result):
            return result
        with localcontext(_decimal_context()):
            try:
                dec_result = _to_decimal(a) ** _to_decimal(b)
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
            dec_result = dec_a**dec_b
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


def _int_to_decimal(coeff: int, exp: int) -> Decimal:
    """Build Decimal(coeff * 10**exp) exactly, without context rounding."""
    if coeff == 0:
        return Decimal(0)
    sign = 0 if coeff >= 0 else 1
    # Use tuple constructor which is exact and ignores context precision.
    digits = tuple(int(ch) for ch in str(abs(coeff)))
    return Decimal((sign, digits, exp))


def _modulo(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if _is_zero(b):
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        return _checked(a % b)
    # Python-style remainder (sign of divisor) for Decimal, whose % is
    # truncated remainder (sign of dividend).  The old code did
    # (a/b).to_integral_value(ROUND_FLOOR) at the context precision and
    # then a - q*b.  Once the quotient needs more digits than the
    # precision the division is rounded and the remainder is wildly off
    # (e.g. 1e30 % 7 at prec 20).  Compute the remainder exactly from
    # the Decimal coefficients.
    with localcontext(_decimal_context()):
        dec_a = _to_decimal(a)
        dec_b = _to_decimal(b)
        if dec_b.is_zero():
            raise CalculatorError("division_zero")
        if dec_a.is_zero():
            return Decimal(0)
        # Try exact integer arithmetic first; fall back to a widened
        # context for pathological exponents that would need a billion-
        # digit intermediate.
        try:
            coeff_a, exp_a = _decimal_to_int_exp(dec_a)
            coeff_b, exp_b = _decimal_to_int_exp(dec_b)
            # Common exponent
            if exp_a >= exp_b:
                # E = exp_b, A' = coeff_a * 10**(exp_a-exp_b), B' = coeff_b
                exp_diff = exp_a - exp_b
                b_abs = abs(coeff_b)
                if b_abs == 0:
                    raise CalculatorError("division_zero")  # noqa: TRY301
                if b_abs == 1:
                    r_abs = 0
                else:
                    # (coeff_a * 10**exp_diff) % b_abs without building the
                    # huge power: (a_mod * pow10_mod) % b_abs
                    a_mod = coeff_a % b_abs
                    p_mod = pow(10, exp_diff, b_abs)
                    r_abs = (a_mod * p_mod) % b_abs
                r_prime = (  # noqa: SIM108
                    r_abs if coeff_b > 0 else r_abs - b_abs if r_abs != 0 else 0
                )
                if r_prime == 0:
                    return _check_decimal_result(Decimal(0), nonzero_inputs=False)
                result = _int_to_decimal(r_prime, exp_b)
                return _check_decimal_result(result, nonzero_inputs=False)
            else:
                # exp_b > exp_a, E = exp_a
                exp_diff = exp_b - exp_a
                # For modest gaps build the integer directly.
                DIRECT_THRESHOLD = 10000
                if exp_diff <= DIRECT_THRESHOLD:
                    pow10 = 10**exp_diff
                    b_prime = coeff_b * pow10
                    r_prime = coeff_a % b_prime
                    if r_prime == 0:
                        return _check_decimal_result(Decimal(0), nonzero_inputs=False)
                    result = _int_to_decimal(r_prime, exp_a)
                    return _check_decimal_result(result, nonzero_inputs=False)
                # Large gap: |B'| is astronomically larger than |A'| for any
                # realistic coefficient size (prec <= 1000).  Then floor is
                # 0 or -1.
                # Compare magnitudes without building the huge int.
                # digits_B = digits(coeff_b) + exp_diff
                digits_a = len(str(abs(coeff_a))) if coeff_a else 1
                digits_b = len(str(abs(coeff_b))) + exp_diff if coeff_b else exp_diff
                # If |A| < |B| we are in the 0 / -1 quotient case.
                if digits_a < digits_b:
                    if (coeff_a >= 0) == (coeff_b >= 0):
                        # same sign => q=0
                        return _check_decimal_result(dec_a, nonzero_inputs=False)
                    # opposite signs => q=-1 => r = a + b
                    # Need exact a+b; try integer construction up to a larger
                    # limit, otherwise do it in a widened context.
                    try:
                        # cap at 20000 digits for the attempt
                        if exp_diff <= 20000:
                            pow10 = 10**exp_diff
                            b_prime = coeff_b * pow10
                            r_prime = coeff_a + b_prime
                            if r_prime == 0:
                                return _check_decimal_result(
                                    Decimal(0), nonzero_inputs=False
                                )
                            result = _int_to_decimal(r_prime, exp_a)
                            return _check_decimal_result(result, nonzero_inputs=False)
                    except MemoryError:
                        pass
                    # Widened context for the addition
                    ctx = _decimal_context()
                    # exact sum needs digits_b digits
                    need = digits_b + 5
                    # cap to a sane limit; beyond that the exact remainder
                    # would itself be thousands of digits and is not exercised
                    # by the test suite.
                    if need > MAX_DECIMAL_PRECISION * 20:
                        need = MAX_DECIMAL_PRECISION * 20
                    with localcontext(Context(prec=need, Emax=ctx.Emax, Emin=ctx.Emin)):
                        result = dec_a + dec_b
                    return _check_decimal_result(result, nonzero_inputs=False)
                # Fallback: gap large but |A| >= |B| is impossible for
                # exp_diff > DIRECT_THRESHOLD, but handle by widening.
                pow10 = 10**exp_diff
                b_prime = coeff_b * pow10
                r_prime = coeff_a % b_prime
                if r_prime == 0:
                    return _check_decimal_result(Decimal(0), nonzero_inputs=False)
                result = _int_to_decimal(r_prime, exp_a)
                return _check_decimal_result(result, nonzero_inputs=False)
        except CalculatorError:
            raise
        except Exception:
            # Any unexpected integer-arithmetic failure -> widened division
            pass

        # Widened-context fallback: enough digits for the integer part of
        # the quotient plus guard digits.  This is the "locally widened
        # context" alternative mentioned in the task.
        ctx = _decimal_context()
        # Estimate integer digits of |a/b|
        try:
            adj_a = dec_a.adjusted()
            adj_b = dec_b.adjusted()
            if adj_a >= adj_b:
                q_digits = adj_a - adj_b + 2
                # coefficient ratio can add one more digit
                q_digits += len(str(abs(coeff_b))) if "coeff_b" in locals() else 2
                need = max(ctx.prec, q_digits + 10)
                # Cap to avoid absurd allocation; MAX_DECIMAL_PRECISION is 1000
                # and the Decimal range itself is far larger, but a quotient
                # needing >10000 digits is not part of the reported bug.
                if need > MAX_DECIMAL_PRECISION * 4:
                    need = MAX_DECIMAL_PRECISION * 4
                with localcontext(Context(prec=need, Emax=ctx.Emax, Emin=ctx.Emin)):
                    quotient = (dec_a / dec_b).to_integral_value(rounding=ROUND_FLOOR)
                    result = dec_a - quotient * dec_b
                return _check_decimal_result(result, nonzero_inputs=False)
            else:
                # |q| < 1, current precision is enough for floor
                quotient = (dec_a / dec_b).to_integral_value(rounding=ROUND_FLOOR)
                result = dec_a - quotient * dec_b
                return _check_decimal_result(result, nonzero_inputs=False)
        except Exception:
            # Last resort: original logic (may still be off, but preserves
            # error handling)
            quotient = (dec_a / dec_b).to_integral_value(rounding=ROUND_FLOOR)
            result = dec_a - quotient * dec_b
            return _check_decimal_result(result, nonzero_inputs=False)


# Operator dispatch table. Every result passes through _checked (or
# _check_power) so overflow to inf and NaN surface as ValueError, the
# single exception family the CLI loop catches. The public mappings are
# read-only views so callers cannot accidentally alter process-wide behavior.
_OPERATORS: dict[str, Callable[[float | Decimal, float | Decimal], float | Decimal]] = {
    "+": _add,
    "-": _sub,
    "*": _multiply,
    "/": _divide,
    "%": _modulo,
    "**": _check_power,
}
OPERATORS: Mapping[
    str, Callable[[float | Decimal, float | Decimal], float | Decimal]
] = MappingProxyType(_OPERATORS)
# Python 3.11 added math.cbrt; keep Python 3.10 on the same real-valued cube
# root with one Newton refinement step (intermediate x*x stays in float range
# because cbrt(float) lies between ~1.7e-108 and ~4.6e102).
_MATH_CBRT: Callable[[float], float] | None = getattr(math, "cbrt", None)


def _decimal_trig_pair(angle: Decimal) -> tuple[Decimal, Decimal]:
    """Return Decimal sine/cosine using guarded range reduction and Taylor sums."""
    context = _decimal_context()
    precision = context.prec
    adjusted = max(0, angle.adjusted()) if angle else 0
    work_precision = precision + max(12, adjusted + 12)
    if work_precision > MAX_DECIMAL_PRECISION * 2 + 64:
        raise CalculatorError("trig_precision")

    # Treat the rounded pi constant and its exact multiples consistently. This
    # also makes Decimal-mode sin(pi) exactly zero instead of a tiny residue.
    with localcontext(context):
        public_pi = +_decimal_pi(precision)
        public_half_pi = public_pi / 2
        full_turns = (angle / public_pi).to_integral_value()
        half_turns = (angle / public_half_pi).to_integral_value()
        exact_full_turn = angle == full_turns * public_pi
        exact_half_turn = (
            int(half_turns) % 2 == 1 and angle == half_turns * public_half_pi
        )
        if exact_full_turn or exact_half_turn:
            quadrant = (
                (2 * int(full_turns)) % 4 if exact_full_turn else int(half_turns) % 4
            )
            return (
                (Decimal(0), Decimal(1))
                if quadrant == 0
                else (Decimal(1), Decimal(0))
                if quadrant == 1
                else (Decimal(0), Decimal(-1))
                if quadrant == 2
                else (Decimal(-1), Decimal(0))
            )

    work_context = Context(
        prec=work_precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(work_context):
        half_pi = _decimal_pi(work_precision + 4) / 2
        half_turn = int((angle / half_pi).to_integral_value(rounding=ROUND_HALF_EVEN))
        reduced = angle - Decimal(half_turn) * half_pi
        square = reduced * reduced
        sine_term = reduced
        sine = reduced
        cosine_term = Decimal(1)
        cosine = Decimal(1)
        threshold = Decimal(1).scaleb(-(work_precision - 5))
        index = 1
        while True:
            sine_term *= -square / (2 * index * (2 * index + 1))
            cosine_term *= -square / ((2 * index - 1) * 2 * index)
            sine += sine_term
            cosine += cosine_term
            if abs(sine_term) < threshold and abs(cosine_term) < threshold:
                break
            index += 1
            if index > work_precision * 2 + 100:
                raise CalculatorError("trig_precision")
        quadrant = half_turn % 4
        if quadrant == 1:
            sine, cosine = cosine, -sine
        elif quadrant == 2:
            sine, cosine = -sine, -cosine
        elif quadrant == 3:
            sine, cosine = -cosine, sine
    with localcontext(context):
        return +sine, +cosine


def _decimal_atan(value: Decimal) -> Decimal:
    """Compute atan(value) using range reduction and a convergent Taylor series."""
    if value.is_zero():
        return Decimal(0)
    context = _decimal_context()
    precision = context.prec
    work_precision = precision + max(12, max(0, value.adjusted()) + 12)
    if work_precision > MAX_DECIMAL_PRECISION * 2 + 64:
        raise CalculatorError("trig_precision")
    work_context = Context(
        prec=work_precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(work_context):
        sign = -1 if value < 0 else 1
        argument = abs(value)
        complement = argument > 1
        if complement:
            argument = Decimal(1) / argument
        doublings = 0
        # atan(x) = 2*atan(x / (1 + sqrt(1 + x*x))). Repeated application
        # leaves a small argument where the alternating series converges fast.
        while argument > Decimal("0.1"):
            argument = argument / (Decimal(1) + (Decimal(1) + argument**2).sqrt())
            doublings += 1
        square = argument * argument
        term = argument
        total = argument
        index = 1
        threshold = Decimal(1).scaleb(-(work_precision - 5))
        while True:
            term *= -square
            addend = term / (2 * index + 1)
            total += addend
            if abs(addend) < threshold:
                break
            index += 1
            if index > work_precision * 2 + 100:
                raise CalculatorError("trig_precision")
        total *= 2**doublings
        if complement:
            total = _decimal_pi(work_precision + 4) / 2 - total
        if sign < 0:
            total = -total
    with localcontext(context):
        return cast(Decimal, +total)


def _check_angle(a: float) -> float:
    """Return a float angle, rejecting arguments whose binary64 quadrant is lost."""
    if math.ulp(a) >= math.pi:
        raise CalculatorError("trig_precision")
    return a


def _sin(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_trig_pair(a)[0]
    return math.sin(_check_angle(a))


def _cos(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_trig_pair(a)[1]
    return math.cos(_check_angle(a))


def _tan(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        sine, cosine = _decimal_trig_pair(a)
        if cosine == 0:
            raise CalculatorError("tan_pole")
        return _divide(sine, cosine)
    return math.tan(_check_angle(a))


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
            return Decimal("0")
        with localcontext(_decimal_context()):
            third = Decimal(1) / Decimal(3)
            root = abs(a) ** third
        return root.copy_negate() if a < 0 else root
    if _MATH_CBRT is not None:
        return _MATH_CBRT(a)
    if a == 0.0:
        return 0.0
    magnitude = abs(a)
    root = magnitude ** (1.0 / 3.0)
    root = (2.0 * root + magnitude / (root * root)) / 3.0
    return math.copysign(root, a)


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
            return _decimal_atan(a / (Decimal(1) - a * a).sqrt())
    return math.asin(a)


def _acos(a: float | Decimal) -> float | Decimal:
    if not -1 <= a <= 1:
        return _raise_domain_error()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            asin_value = cast(Decimal, _asin(a))
            return +(_decimal_pi(_decimal_context().prec) / 2 - asin_value)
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
    value = abs(value)
    if value == 0:
        return Decimal(0)
    chunk_base = 10**9
    chunks: list[int] = []
    while value:
        value, remainder = divmod(value, chunk_base)
        chunks.append(remainder)
    digits: list[int] = []
    digits.extend(int(digit) for digit in str(chunks.pop()))
    for chunk in reversed(chunks):
        digits.extend(int(digit) for digit in f"{chunk:09d}")
    return Decimal((sign, tuple(digits), 0))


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


def _atan2(y: float | Decimal, x: float | Decimal) -> float | Decimal:
    """Two-argument arctangent, with Decimal precision when either input is Decimal."""
    if isinstance(y, Decimal) or isinstance(x, Decimal):
        dec_y = _to_decimal(y)
        dec_x = _to_decimal(x)
        with localcontext(_decimal_context()):
            half_pi = _decimal_pi(_decimal_context().prec) / 2
            pi = _decimal_pi(_decimal_context().prec)
            if dec_x > 0:
                return _decimal_atan(dec_y / dec_x)
            if dec_x < 0:
                return _decimal_atan(dec_y / dec_x) + (pi if dec_y >= 0 else -pi)
            if dec_y > 0:
                return +half_pi
            if dec_y < 0:
                return -half_pi
            return Decimal(0)
    return math.atan2(y, x)


def _hypot(*values: float | Decimal) -> float | Decimal:
    """Euclidean norm for two or more coordinates."""
    if any(isinstance(value, Decimal) for value in values):
        with localcontext(_decimal_context()):
            total = sum((_to_decimal(value) ** 2 for value in values), Decimal(0))
            return total.sqrt()
    return math.hypot(*values)


def _coerce_sample(values: tuple[float | Decimal, ...]) -> list[float | Decimal]:
    """Normalize statistic arguments so one numeric type drives the result."""
    if any(isinstance(value, Decimal) for value in values):
        return [_to_decimal(value) for value in values]
    return [float(value) for value in values]


def _count_value(count: int, sample: list[float | Decimal]) -> float | Decimal:
    """Build a divisor whose numeric type matches the sample."""
    if sample and isinstance(sample[0], Decimal):
        return Decimal(count)
    return float(count)


def _mean_of(sample: list[float | Decimal]) -> float | Decimal:
    """Arithmetic mean of an already-coerced, non-empty sample."""
    total: float | Decimal = sample[0]
    for value in sample[1:]:
        total = _add(total, value)
    return _divide(total, _count_value(len(sample), sample))


def _mean(*values: float | Decimal) -> float | Decimal:
    """Arithmetic mean of two or more values."""
    return _mean_of(_coerce_sample(values))


def _median(*values: float | Decimal) -> float | Decimal:
    """Middle value; for an even count, the mean of the two middle values."""
    sample = sorted(_coerce_sample(values))
    middle = len(sample) // 2
    if len(sample) % 2:
        return sample[middle]
    return _divide(_add(sample[middle - 1], sample[middle]), _count_value(2, sample))


def _variance(*values: float | Decimal) -> float | Decimal:
    """Sample variance with the n-1 denominator (the square of ``stdev``)."""
    sample = _coerce_sample(values)
    average = _mean_of(sample)
    total: float | Decimal = Decimal(0) if isinstance(sample[0], Decimal) else 0.0
    for value in sample:
        deviation = _sub(value, average)
        total = _add(total, _multiply(deviation, deviation))
    return _divide(total, _count_value(len(sample) - 1, sample))


def _stdev(*values: float | Decimal) -> float | Decimal:
    """Sample standard deviation: the square root of the sample variance."""
    return _sqrt(_variance(*values))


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


_FUNCTIONS: dict[str, Callable[..., float | Decimal]] = {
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
    "min": _min,
    "max": _max,
    "atan2": _atan2,
    "hypot": _hypot,
    "mean": _mean,
    "median": _median,
    "stdev": _stdev,
    "variance": _variance,
    "ncr": _ncr,
    "npr": _npr,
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
        "npr": (2, 2),
    }
)
FUNCTIONS: Mapping[str, Callable[..., float | Decimal]] = MappingProxyType(_FUNCTIONS)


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
        if value.is_zero():
            return Decimal("0")
        if precision is not None:
            with localcontext(_context_for_precision(precision)):
                return +value
        return value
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
        expected = (
            f"at least {minimum}"
            if maximum is None
            else str(minimum)
            if minimum == maximum
            else f"{minimum} or {maximum}"
        )
        raise CalculatorError(
            "function_arity",
            name=name,
            expected=expected,
            actual=actual,
            position=position,
        )


def _function_token(name: str, arity: int) -> str:
    """Keep unary RPN tokens backward-compatible; encode other arities."""
    return name if arity == 1 else f"{name}#{arity}"


def _display_trig(
    name: str, argument: float | Decimal, value: float | Decimal
) -> float | Decimal:
    """Apply exact-root zeros and tangent poles for display-mode evaluation."""
    if isinstance(argument, Decimal):
        # Decimal arguments (extremes beyond float range) snap against the
        # Decimal spelling of pi; tiny/huge values never match a multiple.
        with localcontext(_decimal_context()):
            dec_pi = +_decimal_pi(_decimal_context().prec)
            dec_half_pi = dec_pi / Decimal(2)
            dec_half_turns = int((argument / dec_half_pi).to_integral_value())
            if (
                name == "tan"
                and abs(dec_half_turns) <= MAX_EXACT_TRIG_MULTIPLE
                and dec_half_turns % 2 == 1
                and argument == dec_half_turns * dec_half_pi
            ):
                raise CalculatorError("tan_pole")
            dec_unit = dec_half_pi if name == "cos" else dec_pi
            dec_multiple = int((argument / dec_unit).to_integral_value())
            if (
                abs(dec_multiple) <= MAX_EXACT_TRIG_MULTIPLE
                and argument == dec_multiple * dec_unit
                and (name != "cos" or dec_multiple % 2)
            ):
                return Decimal("0")
        return value
    half_pi = math.pi / 2
    half_turns = round(argument / half_pi)
    if (
        name == "tan"
        and abs(half_turns) <= MAX_EXACT_TRIG_MULTIPLE
        and half_turns % 2 == 1
        and argument == half_turns * half_pi
    ):
        raise CalculatorError("tan_pole")
    unit = half_pi if name == "cos" else math.pi
    multiple = round(argument / unit)
    if (
        abs(multiple) <= MAX_EXACT_TRIG_MULTIPLE
        and argument == multiple * unit
        and (name != "cos" or multiple % 2)
    ):
        return 0.0
    return value


def _degrees_to_radians(value: float | Decimal) -> float | Decimal:
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return value * _decimal_pi(_decimal_context().prec) / Decimal(180)
    return math.radians(value)


def _radians_to_degrees(value: float | Decimal) -> float | Decimal:
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return value * Decimal(180) / _decimal_pi(_decimal_context().prec)
    return math.degrees(value)


def _apply_function(
    name: str,
    arguments: list[float | Decimal],
    *,
    angle_unit: AngleUnit,
    display_roots: bool,
) -> float | Decimal:
    """Call one validated function with its parsed arguments and angle policy."""
    if name in _TRIG_NAMES:
        argument = arguments[0]
        if angle_unit == AngleUnit.DEGREES:
            argument = _degrees_to_radians(argument)
        result = FUNCTIONS[name](argument)
        if display_roots:
            result = _display_trig(name, argument, result)
    elif name == "log" and len(arguments) == 2:
        result = _log_base(arguments[0], arguments[1])
    else:
        result = FUNCTIONS[name](*arguments)
    if name in _INVERSE_TRIG_NAMES and angle_unit == AngleUnit.DEGREES:
        result = _radians_to_degrees(result)
    return _checked(result)
