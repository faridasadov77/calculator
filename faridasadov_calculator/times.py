"""Offline duration calculations for clock times without timezone data."""

from dataclasses import dataclass
from datetime import time
from decimal import Decimal, localcontext

from ._calculators import boolean_input, quantize
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

_MICROSECONDS_PER_SECOND = 1_000_000
_MICROSECONDS_PER_DAY = 86_400 * _MICROSECONDS_PER_SECOND


@dataclass(frozen=True, slots=True)
class TimeDurationResult:
    """Elapsed time split into clock components and decimal totals."""

    hours: int
    minutes: int
    seconds: int
    microseconds: int
    total_seconds: Decimal
    total_hours: Decimal
    crosses_midnight: bool


def _clock_microseconds(value: time, parameter: str) -> int:
    """Convert a naive wall-clock time to microseconds after midnight."""
    if not isinstance(value, time):
        raise CalculatorError(
            "calculator_input", parameter=parameter, expected="a datetime.time"
        )
    if value.tzinfo is not None:
        raise CalculatorError(
            "calculator_input", parameter=parameter, expected="a timezone-naive time"
        )
    whole_seconds = (value.hour * 60 + value.minute) * 60 + value.second
    return whole_seconds * _MICROSECONDS_PER_SECOND + value.microsecond


def time_duration(
    start: time, end: time, *, overnight: bool = False
) -> TimeDurationResult:
    """Return elapsed time between naive wall-clock readings.

    If ``end`` is earlier than ``start``, set ``overnight=True`` to interpret
    the end as the following day. Equal times mean zero elapsed time, even
    when ``overnight`` is enabled. No timezone or daylight-saving rules are
    inferred.
    """
    start_us = _clock_microseconds(start, "start")
    end_us = _clock_microseconds(end, "end")
    allow_overnight = boolean_input(overnight, "overnight")
    crosses_midnight = end_us < start_us
    if crosses_midnight:
        if not allow_overnight:
            raise CalculatorError(
                "calculator_input",
                parameter="end",
                expected="not earlier than start, or enable overnight",
            )
        end_us += _MICROSECONDS_PER_DAY
    duration_us = end_us - start_us
    whole_seconds, microseconds = divmod(duration_us, _MICROSECONDS_PER_SECOND)
    hours, remaining_seconds = divmod(whole_seconds, 3600)
    minutes, seconds = divmod(remaining_seconds, 60)
    with localcontext(DECIMAL_CONTEXT):
        total_seconds = Decimal(duration_us) / _MICROSECONDS_PER_SECOND
        total_hours = quantize(total_seconds / 3600, Decimal("0.0001"))
    return TimeDurationResult(
        hours,
        minutes,
        seconds,
        microseconds,
        total_seconds,
        total_hours,
        crosses_midnight,
    )
