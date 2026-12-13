"""Offline circle and triangle geometry calculations."""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from typing import Literal

from ._calculators import Numeric, decimal_input
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

PI = Decimal("3.1415926535897932384626433832795028841971693993751")
TriangleKind = Literal["equilateral", "isosceles", "scalene"]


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
            area = (
                semiperimeter
                * (semiperimeter - a)
                * (semiperimeter - b)
                * (semiperimeter - c)
            ).sqrt()
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    if a == b == c:
        kind: TriangleKind = "equilateral"
    elif a in (b, c) or b == c:
        kind = "isosceles"
    else:
        kind = "scalene"
    return TriangleResult(a, b, c, perimeter, semiperimeter, area, kind)
