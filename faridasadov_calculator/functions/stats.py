"""Descriptive statistics functions used by the expression registry."""

import math
import statistics
from decimal import MAX_EMAX, MIN_EMIN, Decimal, localcontext
from typing import Literal, cast

from . import _MIN_NORMAL, _check_decimal_result, _decimal_context, _divide, _to_decimal


def _coerce_sample(values: tuple[float | Decimal, ...]) -> list[float | Decimal]:
    """Normalize statistic arguments so one numeric type drives the result."""
    if any(isinstance(value, Decimal) for value in values):
        return [_to_decimal(value) for value in values]
    return [float(value) for value in values]


def _decimal_mean(values: list[Decimal]) -> Decimal:
    """Compensated summation keeps small terms when large terms cancel."""
    total = correction = Decimal(0)
    for value in values:
        combined = total + value
        if total.copy_abs() >= value.copy_abs():
            correction += (total - combined) + value
        else:
            correction += (value - combined) + total
        total = combined
    return (total + correction) / len(values)


def _decimal_statistic(
    sample: list[float | Decimal], kind: Literal["mean", "variance", "stdev"]
) -> Decimal:
    # Keep compact exponents compact: statistics.variance on Decimal would
    # expand e.g. 1e999999999 into an enormous rational. Allow room for
    # squares and summation, then round only the requested statistic.
    data = [_to_decimal(value) for value in sample]
    context = _decimal_context()
    with localcontext(context) as work:
        work.prec = 2 * context.prec + 12
        work.Emax = min(MAX_EMAX, 2 * context.Emax + 12)
        work.Emin = max(MIN_EMIN, 2 * context.Emin - 12)
        if kind == "mean":
            result = _decimal_mean(data)
        else:
            # Center before averaging so that a large common offset does
            # not erase the distance between close observations.
            offsets = [value - data[0] for value in data]
            center = _decimal_mean(offsets)
            squares = sum(((x - center) ** 2 for x in offsets), Decimal(0))
            result = squares / (len(data) - 1)
            if kind == "stdev":
                result = result.sqrt()
    with localcontext(context):
        return _check_decimal_result(+result, nonzero_inputs=not result.is_zero())


def _mean_of(sample: list[float | Decimal]) -> float | Decimal:
    """Arithmetic mean of an already-coerced, non-empty sample."""
    if isinstance(sample[0], float):
        try:
            total = math.fsum(sample)
        except OverflowError:
            pass  # The sum may overflow binary64 even when the mean fits.
        else:
            return _divide(total, float(len(sample)))
    return _decimal_statistic(sample, "mean")


def _mean(*values: float | Decimal) -> float | Decimal:
    """Arithmetic mean of two or more values."""
    return _mean_of(_coerce_sample(values))


def _median(*values: float | Decimal) -> float | Decimal:
    """Middle value; for an even count, the mean of the two middle values."""
    sample = sorted(_coerce_sample(values))
    middle = len(sample) // 2
    if len(sample) % 2:
        return sample[middle]
    return _mean_of(sample[middle - 1 : middle + 1])


def _spread(
    values: tuple[float | Decimal, ...], kind: Literal["variance", "stdev"]
) -> float | Decimal:
    sample = _coerce_sample(values)
    if isinstance(sample[0], float):
        try:
            variance = statistics.variance(cast(list[float], sample))
        except OverflowError:
            pass  # Retry extreme samples without squaring in binary64.
        else:
            # Distinct observations cannot have zero variance. Retry values
            # that rounded to zero or into the subnormal range, too.
            if math.isfinite(variance) and (
                variance >= _MIN_NORMAL or min(sample) == max(sample)
            ):
                return math.sqrt(variance) if kind == "stdev" else variance
    return _decimal_statistic(sample, kind)


def _variance(*values: float | Decimal) -> float | Decimal:
    """Sample variance with the n-1 denominator."""
    return _spread(values, "variance")


def _stdev(*values: float | Decimal) -> float | Decimal:
    """Sample standard deviation: the square root of the sample variance."""
    return _spread(values, "stdev")
