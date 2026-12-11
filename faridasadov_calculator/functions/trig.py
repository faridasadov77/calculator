"""Trigonometric functions and angle-unit helpers."""

import math
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import cast

from ..errors import CalculatorError
from ..number import DECIMAL_CONTEXT, MAX_DECIMAL_PRECISION
from . import (
    MAX_EXACT_TRIG_MULTIPLE,
    _decimal_context,
    _decimal_pi,
    _divide,
    _to_decimal,
)


def _same_decimal_digits(left: Decimal, right: Decimal) -> bool:
    """True when two Decimals have identical sign-stripped digit tuples.

    Plain value equality at context precision is too weak for the exact
    multiple test: for a huge short-digit angle (e.g. 2e54) the rounded
    product ``full_turns * pi`` lands back on the angle and compares equal
    even though the angle is not a multiple of pi, snapping sin/cos to an
    exact 0 or ±1 with an O(1) error. Genuine multiples are produced by
    this same full-precision multiplication, so their digit tuples match
    exactly, while a coincidental decimal keeps its own shorter tuple.
    """
    return left.copy_abs().as_tuple() == right.copy_abs().as_tuple()


_QUADRANTS = (
    (Decimal(0), Decimal(1)),
    (Decimal(1), Decimal(0)),
    (Decimal(0), Decimal(-1)),
    (Decimal(-1), Decimal(0)),
)


def _pi_quadrant(angle: Decimal, context: Context) -> int | None:
    """Recognize the calculator's rounded multiples of pi/2 in radians."""
    precision = context.prec
    # Treat the rounded pi constant and its exact multiples consistently. This
    # also makes Decimal-mode sin(pi) exactly zero instead of a tiny residue.
    with localcontext(context):
        public_pi = +_decimal_pi(precision)
        public_half_pi = public_pi / 2
        full_turns = (angle / public_pi).to_integral_value()
        half_turns = (angle / public_half_pi).to_integral_value()
        # At context precision a huge angle loses the quotient's fraction,
        # so the rounded turn count can land on a different integer than
        # the exact one and the digit-tuple test below would pass by
        # coincidence (sin(2e54) used to return exactly 0). Recompute both
        # counts at enough digits to resolve them and require agreement;
        # genuine multiples of the rounded pi agree at every magnitude.
        resolved_precision = max(precision, angle.adjusted() + 8)
        if resolved_precision > precision:
            resolved_context = Context(
                prec=resolved_precision, Emax=context.Emax, Emin=context.Emin
            )
            with localcontext(resolved_context):
                resolved_full = (angle / public_pi).to_integral_value()
                resolved_half = (angle / public_half_pi).to_integral_value()
            turns_agree = full_turns == resolved_full and half_turns == resolved_half
        else:
            turns_agree = True
        exact_full_turn = turns_agree and _same_decimal_digits(
            angle, full_turns * public_pi
        )
        exact_half_turn = (
            turns_agree
            and int(half_turns) % 2 == 1
            and _same_decimal_digits(angle, half_turns * public_half_pi)
        )
        if exact_full_turn:
            return (2 * int(full_turns)) % 4
        if exact_half_turn:
            return int(half_turns) % 4
        return None


def _decimal_trig_pair(
    angle: Decimal, *, degrees: bool = False
) -> tuple[Decimal, Decimal]:
    """Keep guard digits in both components until the final operation.

    In particular, tangent must divide before rounding sine and cosine.
    """
    context = _decimal_context()
    precision = context.prec
    adjusted = max(0, angle.adjusted()) if angle else 0
    work_precision = precision + adjusted + 12
    if work_precision > MAX_DECIMAL_PRECISION * 2 + 64:
        raise CalculatorError("trig_precision")

    if not degrees:
        exact = _pi_quadrant(angle, context)
        if exact is not None:
            return _QUADRANTS[exact]

    work_context = Context(
        prec=work_precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(work_context):
        # Reduce in the input unit. Converting a full degree angle first
        # can move 90 or 270 off a pole or lose the entire fractional turn.
        quarter = Decimal(90) if degrees else _decimal_pi(work_precision + 4) / 2
        turns = (angle / quarter).to_integral_value(rounding=ROUND_HALF_EVEN)
        quadrant = int(turns) % 4
        reduced = angle - turns * quarter
        if degrees:
            if reduced.is_zero():
                return _QUADRANTS[quadrant]
            reduced = cast(Decimal, _degrees_to_radians(reduced))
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
        if quadrant == 1:
            sine, cosine = cosine, -sine
        elif quadrant == 2:
            sine, cosine = -sine, -cosine
        elif quadrant == 3:
            sine, cosine = -cosine, sine
    return sine, cosine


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


def _check_angle(a: float, *, degrees: bool = False) -> float:
    """Return a float angle, rejecting arguments whose binary64 quadrant is lost."""
    if degrees:
        a = cast(float, _degrees_to_radians(a))
    if math.ulp(a) >= math.pi:
        raise CalculatorError("trig_precision")
    return a


def _sin(a: float | Decimal, *, degrees: bool = False) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return +_decimal_trig_pair(a, degrees=degrees)[0]
    return math.sin(_check_angle(a, degrees=degrees))


def _cos(a: float | Decimal, *, degrees: bool = False) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return +_decimal_trig_pair(a, degrees=degrees)[1]
    return math.cos(_check_angle(a, degrees=degrees))


def _tan(a: float | Decimal, *, degrees: bool = False) -> float | Decimal:
    if isinstance(a, Decimal):
        sine, cosine = _decimal_trig_pair(a, degrees=degrees)
        if cosine == 0:
            raise CalculatorError("tan_pole")
        return _divide(sine, cosine)
    return math.tan(_check_angle(a, degrees=degrees))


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


def _display_trig(
    name: str,
    argument: float | Decimal,
    value: float | Decimal,
    *,
    degrees: bool = False,
) -> float | Decimal:
    """Apply exact-root zeros and tangent poles for display-mode evaluation."""
    if isinstance(argument, Decimal):
        if degrees:
            # _decimal_trig_pair already resolved exact degree quadrants.
            return value
        # Decimal arguments (extremes beyond float range) snap against the
        # Decimal spelling of pi; tiny/huge values never match a multiple.
        with localcontext(_decimal_context()):
            dec_pi = +_decimal_pi(_decimal_context().prec)
            dec_half_pi = dec_pi / Decimal(2)
            dec_half_turns = int((argument / dec_half_pi).to_integral_value())
            dec_unit = dec_half_pi if name == "cos" else dec_pi
            dec_multiple = int((argument / dec_unit).to_integral_value())
            # Huge arguments lose the quotient's fraction at context
            # precision; only trust a snap when the turn counts still
            # resolve to the same integers with enough digits.
            precision = _decimal_context().prec
            resolved_precision = max(precision, argument.adjusted() + 8)
            if resolved_precision > precision:
                resolved_context = Context(
                    prec=resolved_precision,
                    Emax=_decimal_context().Emax,
                    Emin=_decimal_context().Emin,
                )
                with localcontext(resolved_context):
                    turns_agree = dec_half_turns == int(
                        (argument / dec_half_pi).to_integral_value()
                    ) and dec_multiple == int((argument / dec_unit).to_integral_value())
            else:
                turns_agree = True
            if (
                name == "tan"
                and abs(dec_half_turns) <= MAX_EXACT_TRIG_MULTIPLE
                and dec_half_turns % 2 == 1
                and turns_agree
                and _same_decimal_digits(argument, dec_half_turns * dec_half_pi)
            ):
                raise CalculatorError("tan_pole")
            if (
                abs(dec_multiple) <= MAX_EXACT_TRIG_MULTIPLE
                and turns_agree
                and _same_decimal_digits(argument, dec_multiple * dec_unit)
                and (name != "cos" or dec_multiple % 2)
            ):
                return Decimal("0")
        return value
    quarter = 90.0 if degrees else math.pi / 2
    quarter_turns = round(argument / quarter)
    if (
        name == "tan"
        and abs(quarter_turns) <= MAX_EXACT_TRIG_MULTIPLE
        and quarter_turns % 2 == 1
        and argument == quarter_turns * quarter
    ):
        raise CalculatorError("tan_pole")
    unit = quarter if name == "cos" else 2 * quarter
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
        # Only the residual (at most 45 degrees) reaches this conversion.
        with localcontext(_decimal_context()) as work:
            work.prec += 12
            return value * _decimal_pi(work.prec) / Decimal(180)
    return math.radians(value)


def _radians_to_degrees(value: float | Decimal) -> float | Decimal:
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return value * Decimal(180) / _decimal_pi(_decimal_context().prec)
    return math.degrees(value)
