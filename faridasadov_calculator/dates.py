"""Offline date arithmetic for ages, calendar offsets, and day counts."""

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ._calculators import integer_input
from .errors import CalculatorError


@dataclass(frozen=True, slots=True)
class AgeResult:
    """Calendar age at a given date plus the exact elapsed-day count."""

    years: int
    months: int
    days: int
    total_days: int


def _valid_date(value: date, parameter: str) -> date:
    """Require a calendar date, excluding datetime's date subclass."""
    if not isinstance(value, date) or isinstance(value, datetime):
        raise CalculatorError(
            "calculator_input", parameter=parameter, expected="a datetime.date"
        )
    return value


def _add_months(value: date, months: int) -> date:
    """Add calendar months, clamping the day to the target month's last day."""
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    month = zero_based_month + 1
    if not 1 <= year <= 9999:
        raise CalculatorError("overflow")
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def age_on(birth_date: date, as_of: date | None = None) -> AgeResult:
    """Return completed years, remaining calendar months/days, and total days.

    If a birth date falls on February 29, its anniversary in a non-leap year
    is treated as February 28. ``as_of`` defaults to the machine's local
    calendar date and must not precede the birth date.
    """
    birth = _valid_date(birth_date, "birth_date")
    reference = _valid_date(date.today() if as_of is None else as_of, "as_of")
    if reference < birth:
        raise CalculatorError(
            "calculator_input", parameter="as_of", expected="on or after birth_date"
        )

    years = reference.year - birth.year
    anniversary = _add_months(birth, years * 12)
    if anniversary > reference:
        years -= 1
        anniversary = _add_months(birth, years * 12)

    months = (
        (reference.year - anniversary.year) * 12 + reference.month - anniversary.month
    )
    month_mark = _add_months(anniversary, months)
    if month_mark > reference:
        months -= 1
        month_mark = _add_months(anniversary, months)
    days = (reference - month_mark).days
    return AgeResult(years, months, days, (reference - birth).days)


def days_between(start: date, end: date) -> int:
    """Return signed elapsed days from ``start`` to ``end`` (not inclusive)."""
    first = _valid_date(start, "start")
    last = _valid_date(end, "end")
    return (last - first).days


def add_date_interval(
    value: date,
    *,
    years: int = 0,
    months: int = 0,
    weeks: int = 0,
    days: int = 0,
) -> date:
    """Add calendar years/months and elapsed weeks/days to a date.

    Year and month offsets are applied together first, with month-end
    clamping (January 31 plus one month becomes the last day of February).
    Week and day offsets are then applied as exact elapsed days.
    """
    start = _valid_date(value, "value")
    year_delta = integer_input(years, "years", minimum=-1_000_000, maximum=1_000_000)
    month_delta = integer_input(
        months, "months", minimum=-12_000_000, maximum=12_000_000
    )
    week_delta = integer_input(
        weeks, "weeks", minimum=-1_000_000_000, maximum=1_000_000_000
    )
    day_delta = integer_input(
        days, "days", minimum=-7_000_000_000, maximum=7_000_000_000
    )
    try:
        shifted = _add_months(start, year_delta * 12 + month_delta)
        return shifted + timedelta(weeks=week_delta, days=day_delta)
    except OverflowError as error:
        raise CalculatorError("overflow") from error
