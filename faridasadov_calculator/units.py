"""Conversions between explicitly supported, dimension-compatible units.

Also carries the size abbreviations and engineering prefixes that the
tokenizer resolves into plain numeric constants for direct arithmetic
(``4MB - 32KB``, and with ``unit_prefixes=True`` also ``4G/3.2n``).
"""

import math
from decimal import Context, Decimal, Overflow, Underflow, localcontext
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from .errors import CalculatorError
from .functions import _context_for_precision, _decimal_from_int
from .number import validate_precision

# Binary size abbreviations, matched case-sensitively exactly as written.
SIZE_ABBREVIATIONS: Mapping[str, int] = MappingProxyType(
    {"KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
)

# Decimal engineering prefixes, matched case-sensitively ("k" is kilo while
# "M" is mega), and opt-in through ``unit_prefixes=True``. ``u`` and the two
# micro signs are all accepted for micro.
ENGINEERING_PREFIXES: Mapping[str, float] = MappingProxyType(
    {
        "k": 1e3,
        "M": 1e6,
        "G": 1e9,
        "m": 1e-3,
        "u": 1e-6,
        "µ": 1e-6,
        "μ": 1e-6,
        "n": 1e-9,
        "p": 1e-12,
    }
)

# Units map to a shared reference unit by value * scale + offset.
_LINEAR_UNITS = {
    "length": {
        "mm": "0.001",
        "cm": "0.01",
        "m": "1",
        "km": "1000",
        "in": "0.0254",
        "ft": "0.3048",
        "yd": "0.9144",
        "mi": "1609.344",
    },
    "mass": {
        "mg": "0.000001",
        "g": "0.001",
        "kg": "1",
        "oz": "0.028349523125",
        "lb": "0.45359237",
    },
    "time": {"ms": "0.001", "s": "1", "min": "60", "h": "3600", "day": "86400"},
    "volume": {"mL": "0.001", "L": "1", "m3": "1000", "gal_us": "3.785411784"},
    "speed": {"m/s": "1", "km/h": "5/18", "mph": "0.44704"},
}
_UNIT_DATA = {
    unit: (dimension, Fraction(scale), Fraction(0))
    for dimension, units in _LINEAR_UNITS.items()
    for unit, scale in units.items()
}
_UNIT_DATA.update(
    {
        "K": ("temperature", Fraction(1), Fraction(0)),
        "C": ("temperature", Fraction(1), Fraction("273.15")),
        "F": ("temperature", Fraction(5, 9), Fraction("459.67") * Fraction(5, 9)),
    }
)
_ALIASES = {"°C": "C", "°F": "F", "l": "L", "ml": "mL", "m³": "m3"}


def _unit(name: str) -> tuple[str, Fraction, Fraction]:
    canonical = name.strip()
    try:
        return _UNIT_DATA[_ALIASES.get(canonical, canonical)]
    except KeyError:
        raise CalculatorError("unknown_unit", unit=name) from None


def convert_units(
    value: int | float | Decimal,
    source: str,
    target: str,
    *,
    precision: int | None = None,
) -> Decimal:
    """Convert a finite real value using exact unit definitions.

    Names are case-sensitive. The result uses the requested significant digits
    (or the calculator's default Decimal context) independently of the ambient
    Decimal context. Temperature values are converted as absolute readings.
    """
    context = _context_for_precision(validate_precision(precision))
    source_dimension, source_scale, source_offset = _unit(source)
    target_dimension, target_scale, target_offset = _unit(target)
    if source_dimension != target_dimension:
        raise CalculatorError("incompatible_units", source=source, target=target)
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise CalculatorError("domain")  # noqa: TRY004
    number = (
        _decimal_from_int(value)
        if isinstance(value, int)
        else Decimal(str(value))
        if isinstance(value, float)
        else value
    )
    if not number.is_finite():
        raise CalculatorError("domain")
    scale = source_scale / target_scale
    offset = (source_offset - target_offset) / target_scale
    denominator = math.lcm(scale.denominator, offset.denominator)
    factor = scale.numerator * (denominator // scale.denominator)
    shift = offset.numerator * (denominator // offset.denominator)
    # Form the affine numerator in one operation, so e.g. 32 F -> 0 C
    # cancels exactly instead of subtracting rounded Kelvin values.
    work: Context = context.copy()
    work.prec += 24
    work.Emax += 24
    work.Emin -= 24
    try:
        with localcontext(work):
            converted = number.fma(Decimal(factor), Decimal(shift)) / denominator
        result = context.plus(converted)
    except Overflow:
        raise CalculatorError("overflow") from None
    except Underflow:
        raise CalculatorError("underflow") from None
    if result.is_zero() and (not converted.is_zero() or (not shift and number)):
        raise CalculatorError("underflow")
    return Decimal(0) if result.is_zero() else result
