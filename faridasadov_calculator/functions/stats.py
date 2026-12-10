"""Descriptive statistics functions used by the expression registry."""

from decimal import Decimal

from . import _add, _divide, _multiply, _sqrt, _sub, _to_decimal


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
