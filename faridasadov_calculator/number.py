"""Numeric literal and decimal separator policies."""

import math
import re
import sys
import unicodedata
from decimal import Context, Decimal, InvalidOperation
from enum import Enum

from .errors import AmbiguousNumberError, CalculatorError

# Decimal fallback for values outside the binary64 normal range. Floats keep
# their existing semantics (including artifacts such as 0.1 + 0.2) for the
# normal range; subnormal, underflowing and overflowing values are evaluated
# with Decimal instead of raising underflow/overflow or losing precision.
# The exponent range is far beyond any practical expression (a literal needs
# a 10-digit exponent to exceed it), so underflow/overflow now only occur
# for absurd exponents such as 1e1000000000.
DECIMAL_CONTEXT = Context(prec=50, Emax=999999999, Emin=-999999999)
MIN_DECIMAL_PRECISION = 2
MAX_DECIMAL_PRECISION = 1000
_MIN_NORMAL = sys.float_info.min


def validate_precision(precision: int | None) -> int | None:
    """Validate an optional significant-digit precision for Decimal mode."""
    if precision is None:
        return None
    if (
        isinstance(precision, bool)
        or not isinstance(precision, int)
        or not MIN_DECIMAL_PRECISION <= precision <= MAX_DECIMAL_PRECISION
    ):
        raise CalculatorError(
            "precision_range",
            minimum=MIN_DECIMAL_PRECISION,
            maximum=MAX_DECIMAL_PRECISION,
        )
    return precision


def _normalize_decimal_digits(value: str) -> str:
    """Map Unicode decimal digits (category Nd) to ASCII, preserving length."""
    return "".join(
        str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in value
    )


def _normalize_number_text(value: str) -> str:
    """Normalize signs before scanning exponents, keeping offsets one-to-one."""
    return _normalize_decimal_digits(value).replace("−", "-").replace("–", "-")


# After normalization, accept a sign, ASCII digits with at most one dot,
# and an optional exponent. Underscores are allowed as digit separators
# (between digits only, no leading/trailing/consecutive underscores).
_ASCII_NUMBER_RE = re.compile(
    r"[+-]?([0-9][0-9_]*(\.[0-9_]*)?|\.[0-9][0-9_]*)([eE][+-]?[0-9][0-9_]*)?"
)

# Prefixed integer literals: 0b/0B (binary), 0x/0X (hex), 0o/0O (octal).
# Underscores allowed between digits, Python-style.
_PREFIXED_NUMBER_RE = re.compile(
    r"0[bB][01][01_]*|0[xX][0-9a-fA-F][0-9a-fA-F_]*|0[oO][0-7][0-7_]*"
)
# Spellings that float() additionally accepts for NaN/infinity. Used both by
# parse_number (to give dedicated messages instead of the generic format
# error) and by the tokenizer (to recognize nan/inf in an expression as
# invalid numbers rather than unknown function/constant names).
NAN_INF_RE = re.compile(r"[+-]?(nan|inf|infinity)")
# A mantissa that is exactly one thousands group plus one group of three
# digits: "1,000", "12.345", "999,999". Both a thousands-separated integer
# and a plain decimal fit, so the intended value depends on the locale.
_AMBIGUOUS_GROUPING_RE = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")


class NumberStyle(str, Enum):
    """How numeric literals in an expression are read.

    ``AUTO`` accepts both ``.`` and ``,`` as the decimal
    separator and rejects literals whose meaning depends on the locale, such
    as ``1,000``: with a decimal comma it is ``1``, with a thousands
    separator it is ``1000``. Silently picking one of the two readings is the
    failure mode this style exists to prevent.

    ``DECIMAL_POINT`` (the default) accepts only ``.`` as the decimal separator and rejects
    commas. ``DECIMAL_COMMA`` accepts only ``,`` and rejects dots. Thousands
    separators are not supported in either style. ``GROUPED_POINT`` and
    ``GROUPED_COMMA`` explicitly enable comma and dot grouping respectively.
    Both grouped styles use semicolons between function arguments.

    A plain string (``"auto"``, ``"point"``, ``"comma"``) compares equal to
    the matching member, so callers can pass either.
    """

    AUTO = "auto"
    DECIMAL_POINT = "point"
    DECIMAL_COMMA = "comma"
    GROUPED_POINT = "grouped-point"
    GROUPED_COMMA = "grouped-comma"


def _parse_decimal(s: str) -> Decimal:
    """Parse a validated literal as Decimal, rejecting only absurd exponents."""
    exponent_text = s.lower().partition("e")[2]
    try:
        value = Decimal(s)
    except InvalidOperation:
        # Decimal has a hard exponent-field ceiling beyond our configured
        # context. Such exponents cannot be offset by any practical mantissa.
        raise CalculatorError(
            "underflow" if exponent_text.startswith("-") else "overflow"
        ) from None
    if value == 0:
        return Decimal("0")
    if not value.is_finite():
        raise CalculatorError(
            "underflow" if exponent_text.startswith("-") else "overflow"
        )
    adjusted = value.adjusted()
    if adjusted > DECIMAL_CONTEXT.Emax:
        raise CalculatorError("overflow")
    if adjusted < DECIMAL_CONTEXT.Emin:
        raise CalculatorError("underflow")
    return value


def _strip_underscores(s: str) -> str:
    """Remove digit-separator underscores from a validated literal.

    Python's ``int``/``float`` accept underscores as digit separators; the
    calculator's own regex already ensures they only appear between digits.
    """
    return s.replace("_", "")


def _parse_prefixed_literal(s: str) -> int:
    """Parse a ``0b``/``0x``/``0o`` literal using Python's base-0 parser.

    The input is assumed to have been validated by _PREFIXED_NUMBER_RE regex,
    so this function should never raise ValueError.
    """
    stripped = _strip_underscores(s)
    return int(stripped, 0)


def parse_number(s: str, *, precision: int | None = None) -> float | int | Decimal:
    """Parse a numeric literal as a float, or as Decimal at ``precision``.

    The grammar accepts a leading sign, Unicode decimal digits (including the
    usual ASCII digits), at most one dot, an optional exponent, underscore
    digit separators (``1_000``), and prefixed integer literals for binary
    (``0b1010``), hexadecimal (``0xFF``) and octal (``0o17``) bases. Unicode
    digits and minus aliases (including in the exponent) map one-for-one to
    ASCII. Superscript digits and other numeric symbols are rejected. The
    expression tokenizer represents unary signs as separate tokens; a sign is
    mainly useful to standalone callers.

    NaN and infinity spellings are rejected with dedicated messages. By
    default, normal binary64 values remain floats and values outside its normal
    range use the bounded Decimal fallback. Supplying ``precision`` selects
    Decimal evaluation for every literal; it must be between 2 and 1000
    significant digits. Exponents beyond the Decimal range still raise.
    Prefixed integer literals always return integers.
    """
    if not isinstance(s, str):
        raise TypeError("number must be a string")
    precision = validate_precision(precision)
    s = s.strip()
    if not s:
        raise CalculatorError("empty_number")
    normalized = _normalize_number_text(s)

    # Prefixed integer literals (binary/hex/octal).
    if _PREFIXED_NUMBER_RE.fullmatch(normalized):
        int_value = _parse_prefixed_literal(normalized)
        if precision is not None:
            return Decimal(int_value)
        return float(int_value)

    if _ASCII_NUMBER_RE.fullmatch(normalized):
        cleaned = _strip_underscores(normalized)
        if precision is not None:
            return _parse_decimal(cleaned)
        value = float(cleaned)
        if math.isnan(value):
            raise CalculatorError("nan")
        if math.isinf(value):
            # Finite decimal literal too large for float (e.g. 1e400).
            return _parse_decimal(cleaned)
        if value == 0.0:
            if any(ch in "123456789" for ch in cleaned.lower().split("e")[0]):
                # Nonzero mantissa that underflowed float to zero.
                return _parse_decimal(cleaned)
            return 0.0
        if abs(value) >= _MIN_NORMAL:
            return value
        # Subnormal float: keep full precision as Decimal.
        return _parse_decimal(cleaned)
    elif NAN_INF_RE.fullmatch(normalized.lower()):
        # Preserve the dedicated NaN/infinity messages float() used to produce.
        value = float(normalized.lower())
        if math.isnan(value):
            raise CalculatorError("nan")
        raise CalculatorError("infinity")
    else:
        raise CalculatorError("invalid_number", literal=s)


def _decimal_separator_hint(style: NumberStyle, language: str = "tr") -> str:
    """Return the separator advice appropriate for ``style`` and ``language``.

    In a fixed style the other separator is rejected, so suggesting it as
    a decimal separator would be wrong.
    """
    if style == NumberStyle.DECIMAL_COMMA:
        return (
            "use ',' as the decimal separator"
            if language == "en"
            else "ondalık ayırıcı olarak ',' kullanın"
        )
    if style == NumberStyle.DECIMAL_POINT:
        return (
            "use '.' as the decimal separator"
            if language == "en"
            else "ondalık ayırıcı olarak '.' kullanın"
        )
    return (
        "use '.' or ',' as the decimal separator (one per number)"
        if language == "en"
        else "nokta veya virgül ondalık ayırıcıdır"
    )


def normalize_grouped_mantissa(mantissa: str, literal: str, style: NumberStyle) -> str:
    """Validate a grouped-style mantissa and return its ASCII decimal spelling.

    Grouping is optional, but if present every group after the first must have
    exactly three digits. Underscores may be used in ungrouped digit sequences
    and fractions, but not mixed with grouping in the integer part.
    """
    exponent = literal[len(mantissa) :]
    if exponent and not re.fullmatch(r"[eE][+-]?[0-9](?:_?[0-9])*", exponent):
        raise CalculatorError("invalid_number", literal=literal)
    decimal, grouping = (".", ",") if style == NumberStyle.GROUPED_POINT else (",", ".")
    parts = mantissa.split(decimal)
    if len(parts) > 2:
        raise CalculatorError("invalid_number", literal=literal)
    integer = parts[0]
    fraction = parts[1] if len(parts) == 2 else None
    digits = r"[0-9](?:_?[0-9])*"
    if grouping in integer:
        valid_integer = re.fullmatch(
            r"[1-9][0-9]{0,2}(?:" + re.escape(grouping) + r"[0-9]{3})+", integer
        )
    else:
        valid_integer = re.fullmatch(digits, integer) if integer else None
    valid_fraction = (
        fraction is None or fraction == "" or re.fullmatch(digits, fraction)
    )
    if not valid_fraction or (not valid_integer and not (not integer and fraction)):
        raise CalculatorError("invalid_number", literal=literal)
    return integer.replace(grouping, "") + (
        "." + fraction if fraction is not None else ""
    )


def check_literal_style(mantissa: str, literal: str, style: NumberStyle) -> None:
    """Enforce the selected separator policy on a numeric literal.

    ``literal`` is the input as typed (exponent included) and is quoted in
    the messages; ``mantissa`` is the same literal without its exponent,
    which is what the separator checks look at.
    """
    # Two separators can only be a thousands group (unsupported) or a
    # malformed literal such as "2,5,6" — never a supported number. Checking
    # this first also keeps "1,000,000.5" from being silently normalised to
    # 1000000.5 by the comma-to-dot rewrite below.
    if sum(mantissa.count(ch) for ch in ".,") > 1:
        # Only suggest grouping when the literal actually resembles grouped digits.
        if re.fullmatch(r"[1-9][0-9]{0,2}([.,][0-9]{3})+([.,][0-9]+)?", mantissa):
            raise CalculatorError(
                "grouping",
                literal=literal,
                hint=_decimal_separator_hint(style),
                hint_en=_decimal_separator_hint(style, "en"),
            )
        raise CalculatorError("invalid_number", literal=literal)
    if style != NumberStyle.AUTO:
        forbidden = "," if style == NumberStyle.DECIMAL_POINT else "."
        if forbidden in mantissa:
            raise CalculatorError(
                "separator",
                literal=literal,
                separator=forbidden,
                hint=_decimal_separator_hint(style),
                hint_en=_decimal_separator_hint(style, "en"),
            )
        return

    if _AMBIGUOUS_GROUPING_RE.fullmatch(mantissa):
        point = mantissa.replace(",", ".")
        integer, fraction = point.split(".")
        as_thousands = f"{int(integer)}{fraction}"  # 1,000 -> 1000
        as_decimal = point  # 1,000 -> 1.000 -> 1
        raise AmbiguousNumberError(
            "ambiguous", literal=literal, thousands=as_thousands, decimal=as_decimal
        )


def coerce_style(style: NumberStyle | str) -> NumberStyle:
    """Normalize a NumberStyle or its string value, rejecting unknown values."""
    if isinstance(style, NumberStyle):
        return style
    try:
        return NumberStyle(style)
    except ValueError:
        raise CalculatorError("unknown_style", style=style) from None
