"""Offline date arithmetic for ages, calendar offsets, and day counts."""

import calendar
import math
import re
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


# ---------------------------------------------------------------------------
# Safe natural-language date/duration parsing (no eval, dictionary based).
# ---------------------------------------------------------------------------

_MONTHS = {
    # English full and abbreviated names.
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    # Turkish month names.
    "ocak": 1,
    "şubat": 2,
    "subat": 2,
    "mart": 3,
    "nisan": 4,
    "mayıs": 5,
    "mayis": 5,
    "haziran": 6,
    "temmuz": 7,
    "ağustos": 8,
    "agustos": 8,
    "eylül": 9,
    "eylul": 9,
    "ekim": 10,
    "kasım": 11,
    "kasim": 11,
    "aralık": 12,
    "aralik": 12,
}

# Monday=0 .. Sunday=6, matching date.weekday().
_WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "pazartesi": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "salı": 1,
    "sali": 1,
    "wednesday": 2,
    "wed": 2,
    "çarşamba": 2,
    "carsamba": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "perşembe": 3,
    "persembe": 3,
    "friday": 4,
    "fri": 4,
    "cuma": 4,
    "saturday": 5,
    "sat": 5,
    "cumartesi": 5,
    "sunday": 6,
    "sun": 6,
    "pazar": 6,
}

# Unit word -> timedelta factory parameter (days are exact; weeks = 7 days).
_DURATION_UNITS = {
    "day": "days",
    "days": "days",
    "gün": "days",
    "gun": "days",
    "week": "weeks",
    "weeks": "weeks",
    "hafta": "weeks",
    "hour": "hours",
    "hours": "hours",
    "saat": "hours",
    "minute": "minutes",
    "minutes": "minutes",
    "min": "minutes",
    "dakika": "minutes",
    "second": "seconds",
    "seconds": "seconds",
    "sec": "seconds",
    "saniye": "seconds",
    "millisecond": "milliseconds",
    "milliseconds": "milliseconds",
    "ms": "milliseconds",
    "milisaniye": "milliseconds",
}

_DURATION_PART_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([a-zçğıöşü]+)", re.IGNORECASE)
_NUMERIC_DATE_RE = re.compile(
    r"^\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})(?:[ T]+(.+))?$"
)
_ISO_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]+(.+))?$")


def _fold(text: str) -> str:
    """Lowercase for matching, keeping Turkish letters comparable."""
    return text.strip().casefold().replace("i̇", "i")


def _invalid_date() -> CalculatorError:
    return CalculatorError(
        "calculator_input", parameter="date", expected="a date, datetime, or duration"
    )


def _invalid_offset() -> CalculatorError:
    return CalculatorError(
        "calculator_input",
        parameter="date",
        expected="a timezone offset ±HH:MM with HH in 00..23 and MM in 00..59",
    )


def parse_duration_text(text: str) -> timedelta:
    """Parse a duration such as ``"3 days"`` or ``"2 hours 30 minutes"``.

    Supports day/week/hour/minute/second units in English and Turkish
    (``gün``, ``hafta``, ``saat``, ``dakika``, ``saniye``). Months and years
    are deliberately excluded — they need calendar arithmetic; use
    ``add_date_interval`` or relative dates like ``"next month"`` instead.
    """
    if not isinstance(text, str):
        raise CalculatorError("calculator_input", parameter="duration", expected="text")
    folded = _fold(text)
    if not folded:
        raise _invalid_date()
    parts: dict[str, float] = {}
    covered = 0
    for match in _DURATION_PART_RE.finditer(folded):
        value_text, unit_text = match.groups()
        unit = _DURATION_UNITS.get(unit_text)
        if unit is None:
            raise _invalid_date()
        if folded[covered : match.start()].strip(" ,"):
            raise _invalid_date()
        try:
            amount = float(value_text)
        except (OverflowError, ValueError):
            raise _invalid_date() from None
        if not math.isfinite(amount):
            raise _invalid_date()
        total = parts.get(unit, 0.0) + amount
        if not math.isfinite(total):
            raise _invalid_date()
        parts[unit] = total
        covered = match.end()
    if not parts or folded[covered:].strip(" ,"):
        raise _invalid_date()
    try:
        return timedelta(**parts)
    except (OverflowError, TypeError, ValueError):
        raise _invalid_date() from None


def _parse_time_part(text: str) -> tuple[int, int, int]:
    """Parse ``14:30``, ``14.30``, ``2:30pm``, ``2pm`` -> (hour, minute, second)."""
    folded = _fold(text)
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?", folded)
    dotted = re.fullmatch(r"(\d{1,2})\.(\d{2})(?:\.(\d{2}))?", folded)
    if match is None and dotted is None:
        raise _invalid_date()
    if dotted is not None:
        hour_text, minute_text, second_text = dotted.groups()
        marker = None
    else:
        assert match is not None
        hour_text, minute_text, second_text, marker = match.groups()
    hour = int(hour_text)
    minute = int(minute_text) if minute_text else 0
    second = int(second_text) if second_text else 0
    if marker is not None and not 1 <= hour <= 12:
        raise _invalid_date()
    if marker == "pm" and hour < 12:
        hour += 12
    elif marker == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59 or second > 59:
        raise _invalid_date()
    return hour, minute, second


def _make_datetime(year: int, month: int, day: int, time_text: str | None) -> datetime:
    hour = minute = second = 0
    microsecond = 0
    tz_suffix = ""
    if time_text and time_text.strip():
        body = time_text.strip()
        if re.search(r"(?:z|[+-]\d{2}:?\d{2})\s*$", body, re.IGNORECASE):
            tz_part = re.search(r"(z|[+-]\d{2}:?\d{2})\s*$", body, re.IGNORECASE)
            assert tz_part is not None
            tz_suffix = tz_part.group(1)
            body = body[: tz_part.start()].strip()
        hour, minute, second = _parse_time_part(body)
    try:
        value = datetime(year, month, day, hour, minute, second, microsecond)
        return _apply_tz(value, tz_suffix) if tz_suffix else value
    except CalculatorError:
        raise
    except (OverflowError, ValueError):
        raise _invalid_date() from None


def _apply_tz(value: datetime, suffix: str) -> datetime:
    from datetime import timezone

    if suffix.casefold() == "z":
        return value.replace(tzinfo=timezone.utc)
    # Validate the offset explicitly instead of letting an out-of-range value
    # escape as datetime's raw ValueError (or minutes silently normalize):
    # ``+99:00`` must raise a stable calculator error, ``+00:99`` must not
    # become ``+01:39``, and legal offsets like ``+05:45`` must parse as
    # written rather than by the accident of a colon being stripped.
    offset_match = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", suffix)
    if offset_match is None:
        raise _invalid_offset()
    sign_text, hour_text, minute_text = offset_match.groups()
    hours = int(hour_text)
    minutes = int(minute_text)
    if hours > 23 or minutes > 59:
        raise _invalid_offset()
    sign = 1 if sign_text == "+" else -1
    offset = sign * timedelta(hours=hours, minutes=minutes)
    return value.replace(tzinfo=timezone(offset))


def _month_name_date(folded: str) -> datetime:
    """``15 January 2026``, ``January 15, 2026``, ``15 Ocak 2026 14:30``."""
    day_first = re.fullmatch(
        r"(\d{1,2})\s+([a-zçğıöşü]+)\s+(\d{4})(?:\s+(.+))?", folded
    )
    month_first = re.fullmatch(
        r"([a-zçğıöşü]+)\s+(\d{1,2}),?\s+(\d{4})(?:\s+(.+))?", folded
    )
    if day_first is not None:
        day_text, month_text, year_text, time_text = day_first.groups()
    elif month_first is not None:
        month_text, day_text, year_text, time_text = month_first.groups()
    else:
        raise _invalid_date()
    month = _MONTHS.get(month_text)
    if month is None:
        raise _invalid_date()
    return _make_datetime(int(year_text), month, int(day_text), time_text)


def _relative_datetime(folded: str, now: datetime) -> datetime | None:
    """``today``, ``in 3 days``, ``3 days ago``, ``next friday`` and kin."""
    today_words = {"today", "bugün", "bugun"}
    if folded in today_words:
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if folded == "now" or folded == "şimdi" or folded == "simdi":
        return now
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if folded in {"tomorrow", "yarın", "yarin"}:
        return midnight + timedelta(days=1)
    if folded in {"yesterday", "dün", "dun"}:
        return midnight - timedelta(days=1)
    if folded in {"next week", "a week", "gelecek hafta", "bir hafta"}:
        return midnight + timedelta(weeks=1)
    if folded in {"last week", "geçen hafta", "gecen hafta"}:
        return midnight - timedelta(weeks=1)
    if folded in {"next month", "gelecek ay", "bir ay"}:
        return datetime.combine(_add_months(now.date(), 1), now.time()).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    if folded in {"last month", "geçen ay", "gecen ay"}:
        return datetime.combine(_add_months(now.date(), -1), now.time()).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

    in_match = re.fullmatch(r"(?:in|after)\s+(.+)", folded)
    ago_match = re.fullmatch(r"(.+?)\s+(?:ago|önce|once)", folded)
    sonra_match = re.fullmatch(r"(.+?)\s+sonra", folded)
    for node, sign in ((in_match, 1), (ago_match, -1), (sonra_match, 1)):
        if node is None:
            continue
        body = node.group(1).strip()
        if body in {"a", "an", "bir"}:
            body = "1 day"
        try:
            delta = parse_duration_text(body)
        except CalculatorError:
            delta = None
        if delta is not None:
            # ``in 3 days`` names a calendar day and keeps the midnight
            # anchor (so does ``in a`` -> 1 day). Every other offset — the
            # sub-day ones users trust most — must be measured from ``now``:
            # adding ``in 3 hours`` to midnight silently threw the time of
            # day away (14:30 + 3h came out as 03:00 instead of 17:30).
            whole_days = delta > timedelta(0) and not delta % timedelta(days=1)
            return (midnight if whole_days else now) + sign * delta
        return None

    weekday_match = re.fullmatch(r"(next|last|gelecek|geçen)\s+([a-zçğıöşü]+)", folded)
    if weekday_match is not None:
        direction, day_text = weekday_match.groups()
        weekday = _WEEKDAYS.get(day_text)
        if weekday is not None:
            forward = direction in {"next", "gelecek"}
            if forward:
                delta_days = (weekday - now.weekday()) % 7 or 7
            else:
                delta_days = -((now.weekday() - weekday) % 7 or 7)
            return now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
                days=delta_days
            )
    return None


def parse_datetime_text(text: str, *, now: datetime | None = None) -> datetime:
    """Parse a date/datetime string locally (offline, no eval, no network).

    Accepts ISO forms (``2026-01-15``, ``2026-01-15 14:30``, trailing ``Z``
    or ``±HH:MM`` offsets), dotted/slashed day-first dates (``15.01.2026``),
    English and Turkish month names (``January 15, 2026``, ``15 Ocak 2026``),
    bare times (``14:30``, ``2:30pm``, today), and relative phrases
    (``today``, ``tomorrow``, ``in 3 days``, ``3 gün önce``, ``next friday``,
    ``next month``). ``now`` anchors relative phrases and defaults to the
    local current time. Anything unrecognized raises ``calculator_input``.

    Relative phrases anchor by span: sub-day offsets (``in 3 hours``,
    ``3 hours ago``, ``now``) are measured from ``now`` and keep its time of
    day — 14:30 plus three hours is 17:30. Whole-day offsets and day names
    (``in 3 days``, ``3 days ago``, ``in a``/``in an``/``in bir`` — which mean
    one day, not one hour — ``tomorrow``, ``yesterday``, ``today``, ``next
    friday``, ``next month``) name calendar days instead and snap to midnight,
    so ``3 days ago`` at 14:30 is 00:00 three days before the date, not 14:30.
    """
    if not isinstance(text, str) or not text.strip():
        raise _invalid_date()
    if now is not None and not isinstance(now, datetime):
        raise CalculatorError(
            "calculator_input", parameter="now", expected="a datetime"
        )
    reference = now if now is not None else datetime.now()
    folded = _fold(text)

    try:
        relative = _relative_datetime(folded, reference)
    except CalculatorError:
        raise
    except (OverflowError, ValueError):
        raise _invalid_date() from None
    if relative is not None:
        return relative

    iso_match = _ISO_DATE_RE.match(text.strip())
    if iso_match is not None:
        year_text, month_text, day_text, time_text = iso_match.groups()
        return _make_datetime(int(year_text), int(month_text), int(day_text), time_text)

    numeric_match = _NUMERIC_DATE_RE.match(text.strip())
    if numeric_match is not None:
        day_text, month_text, year_text, time_text = numeric_match.groups()
        year = int(year_text)
        if year < 100:
            year += 2000 if year < 70 else 1900
        return _make_datetime(year, int(month_text), int(day_text), time_text)

    try:
        return _month_name_date(folded)
    except CalculatorError:
        pass

    # A bare time means today at that time.
    try:
        hour, minute, second = _parse_time_part(folded)
    except CalculatorError:
        raise _invalid_date() from None
    return reference.replace(hour=hour, minute=minute, second=second, microsecond=0)
