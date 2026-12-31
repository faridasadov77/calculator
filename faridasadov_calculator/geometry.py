"""Offline circle and triangle geometry calculations."""

from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, localcontext
from typing import Literal

from ._calculators import Numeric, decimal_input
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

PI = Decimal("3.1415926535897932384626433832795028841971693993751")
TriangleKind = Literal["equilateral", "isosceles", "scalene"]


# Working-precision guard for the area: four exact-ish factors and a square
# root need a few digits beyond the public precision before the result is
# rounded back to it.
_AREA_GUARD_DIGITS = 8


@dataclass(frozen=True, slots=True)
class CircleResult:
    """Circle measurements in the input radius's unit."""

    radius: Decimal
    diameter: Decimal
    circumference: Decimal
    area: Decimal


@dataclass(frozen=True, slots=True)
class TriangleResult:
    """Perimeter, Heron area, and side-equality classification."""

    side_a: Decimal
    side_b: Decimal
    side_c: Decimal
    perimeter: Decimal
    semiperimeter: Decimal
    area: Decimal
    kind: TriangleKind


def circle_properties(radius: Numeric) -> CircleResult:
    """Calculate diameter, circumference, and area from a nonnegative radius."""
    r = decimal_input(radius, "radius", minimum=0)
    try:
        with localcontext(DECIMAL_CONTEXT):
            diameter = Decimal(2) * r
            circumference = Decimal(2) * PI * r
            area = PI * r * r
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return CircleResult(r, diameter, circumference, area)


def _area_context(a: Decimal, b: Decimal, c: Decimal) -> Context:
    """A working context with guard digits for the widest input."""
    digits = max(len(part.as_tuple().digits) for part in (a, b, c))
    return Context(
        prec=max(DECIMAL_CONTEXT.prec, digits) + _AREA_GUARD_DIGITS,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )


def _triangle_area(a: Decimal, b: Decimal, c: Decimal) -> Decimal:
    """Compute a triangle's area without Heron's cancellation.

    ``sqrt(s(s-a)(s-b)(s-c))`` subtracts nearly equal numbers for a skinny
    triangle: with sides ``1, 1, 2 - 1e-49`` the semiperimeter difference keeps
    no significant digit and the area came out about 41% low. Kahan's
    rearrangement with the sides sorted ``longest >= middle >= shortest``

        16 * area^2 = (a+(b+c)) * (c-(a-b)) * (c+(a-b)) * (a+(b-c))

    turns every factor into a sum or difference of nearby values, which is
    exact or nearly exact, so the area keeps its full precision. The guard
    digits absorb the remaining rounding and the result is rounded back to the
    public context, matching the precision of every other result.
    """
    longest, middle, shortest = sorted((a, b, c), reverse=True)
    with localcontext(_area_context(a, b, c)):
        product = (
            (longest + (middle + shortest))
            * (shortest - (longest - middle))
            * (shortest + (longest - middle))
            * (longest + (middle - shortest))
        )
        area = product.sqrt() / 4
    with localcontext(DECIMAL_CONTEXT):
        return +area


def triangle_properties(
    side_a: Numeric, side_b: Numeric, side_c: Numeric
) -> TriangleResult:
    """Calculate a valid triangle's perimeter and area using Heron's formula."""
    a = decimal_input(side_a, "side_a", minimum=0, minimum_exclusive=True)
    b = decimal_input(side_b, "side_b", minimum=0, minimum_exclusive=True)
    c = decimal_input(side_c, "side_c", minimum=0, minimum_exclusive=True)
    try:
        with localcontext(DECIMAL_CONTEXT):
            if a + b <= c or a + c <= b or b + c <= a:
                raise CalculatorError(
                    "calculator_input",
                    parameter="sides",
                    expected="the strict triangle inequality",
                )
            perimeter = a + b + c
            semiperimeter = perimeter / 2
            area = _triangle_area(a, b, c)
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    if a == b == c:
        kind: TriangleKind = "equilateral"
    elif a in (b, c) or b == c:
        kind = "isosceles"
    else:
        kind = "scalene"
    return TriangleResult(a, b, c, perimeter, semiperimeter, area, kind)
