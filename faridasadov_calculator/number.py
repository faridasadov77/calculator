"""Numeric literal and decimal separator policies."""

import math
import re
import sys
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
_MIN_NORMAL = sys.float_info.min

# The only numeric literal grammar the calculator accepts: an optional sign,
# ASCII digits with at most one dot, and an optional exponent. float() on its
# own additionally takes underscores ("1_000") and non-ASCII digits ("١٢"),
# which the expression tokenizer rejects — parse_number() must not let them
# slip in through the back door.
_ASCII_NUMBER_RE = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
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
    separators are not supported in either style.

    A plain string (``"auto"``, ``"point"``, ``"comma"``) compares equal to
    the matching member, so callers can pass either.
    """

    AUTO = "auto"
    DECIMAL_POINT = "point"
    DECIMAL_COMMA = "comma"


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


def parse_number(s: str) -> float | Decimal:
    """Parse a string to float or Decimal with validation.

    Accepts the calculator's ASCII number grammar — an optional leading sign,
    ASCII digits with at most one dot, and an optional exponent (``5``,
    ``-2.5``, ``.5``, ``5.``, ``1e5``, ``2.5e-3``) — plus surrounding
    whitespace. Everything ``float()`` would take on top of that, such as
    underscores as digit separators (``1_000``) and non-ASCII digits
    (``١٢``), is rejected with the same ``ValueError`` as any other invalid
    format. The expression tokenizer never passes a sign — unary minus is a
    separate token — so the sign here is a convenience of the standalone API.

    NaN and infinity spellings (``nan``, ``inf``, ``infinity``, case-insensitive)
    are rejected with dedicated messages.

    Values in the binary64 normal range return ``float``. Subnormal,
    underflowing (``1e-400``) and overflowing (``1e400``) literals return
    ``Decimal`` instead of raising ``underflow``/``overflow`` or losing
    precision; only exponents beyond the Decimal range (``1e1000000000``)
    still raise those errors. An all-zero mantissa is an exact zero.
    """
    if not isinstance(s, str):
        raise TypeError("number must be a string")
    s = s.strip()
    if not s:
        raise CalculatorError("empty_number")

    if _ASCII_NUMBER_RE.fullmatch(s):
        value = float(s)
        if math.isnan(value):
            raise CalculatorError("nan")
        if math.isinf(value):
            # Finite decimal literal too large for float (e.g. 1e400).
            return _parse_decimal(s)
        if value == 0.0:
            if any(ch in "123456789" for ch in s.lower().split("e")[0]):
                # Nonzero mantissa that underflowed float to zero.
                return _parse_decimal(s)
            return 0.0
        if abs(value) >= _MIN_NORMAL:
            return value
        # Subnormal float: keep full precision as Decimal.
        return _parse_decimal(s)
    elif NAN_INF_RE.fullmatch(s.lower()):
        # Preserve the dedicated NaN/infinity messages float() used to produce.
        value = float(s.lower())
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
