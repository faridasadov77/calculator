"""Numeric literal and decimal separator policies."""

import math
import re
from enum import Enum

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
_NAN_INF_RE = re.compile(r"[+-]?(nan|inf|infinity)")
# A mantissa that is exactly one thousands group plus one group of three
# digits: "1,000", "12.345", "999,999". Both a thousands-separated integer
# and a plain decimal fit, so the intended value depends on the locale.
_AMBIGUOUS_GROUPING_RE = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")


class NumberStyle(str, Enum):
    """How numeric literals in an expression are read.

    ``AUTO`` (the default) accepts both ``.`` and ``,`` as the decimal
    separator and rejects literals whose meaning depends on the locale, such
    as ``1,000``: with a decimal comma it is ``1``, with a thousands
    separator it is ``1000``. Silently picking one of the two readings is the
    failure mode this style exists to prevent.

    ``DECIMAL_POINT`` accepts only ``.`` as the decimal separator and rejects
    commas. ``DECIMAL_COMMA`` accepts only ``,`` and rejects dots. Thousands
    separators are not supported in either style.

    A plain string (``"auto"``, ``"point"``, ``"comma"``) compares equal to
    the matching member, so callers can pass either.
    """

    AUTO = "auto"
    DECIMAL_POINT = "point"
    DECIMAL_COMMA = "comma"


class AmbiguousNumberError(ValueError):
    """A literal whose value depends on the assumed decimal separator.

    A ``ValueError`` subclass, so existing ``except ValueError`` handlers keep
    working while callers that want to react to ambiguity specifically (and
    not to other malformed input) can catch this class.
    """


def parse_number(s: str) -> float:
    """Parse a string to float with validation.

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
    """
    s = s.strip()
    if not s:
        raise ValueError("Boş sayı girişi")

    if _ASCII_NUMBER_RE.fullmatch(s):
        value = float(s)
    elif _NAN_INF_RE.fullmatch(s.lower()):
        # Preserve the dedicated NaN/infinity messages float() used to produce.
        value = float(s.lower())
    else:
        raise ValueError(f"Geçersiz sayı formatı: '{s}'")

    if math.isnan(value):
        raise ValueError("NaN (Not a Number) geçersizdir")
    if math.isinf(value):
        raise ValueError("Sonsuz değer geçersizdir")

    if value == 0.0 and any(ch in "123456789" for ch in s.lower().split("e")[0]):
        raise ValueError("Sayı sıfıra yuvarlanacak kadar küçük (alt taşma)")

    # Normalise negative zero to 0.0 so the standalone API agrees with the
    # expression-result formatting, which also shows negative zero as 0.
    if value == 0.0:
        value = 0.0

    return value


def _decimal_separator_hint(style: NumberStyle) -> str:
    """Return the separator advice appropriate for ``style``.

    In a fixed style the other separator is rejected, so suggesting it as
    a decimal separator would be wrong.
    """
    if style == NumberStyle.DECIMAL_COMMA:
        return "ondalık ayırıcı olarak ',' kullanın"
    if style == NumberStyle.DECIMAL_POINT:
        return "ondalık ayırıcı olarak '.' kullanın"
    return "nokta veya virgül ondalık ayırıcıdır"


def _check_literal_style(mantissa: str, literal: str, style: NumberStyle) -> None:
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
        raise ValueError(
            f"Geçersiz sayı formatı: '{literal}' — binlik ayırıcı desteklenmez; "
            + _decimal_separator_hint(style)
        )
    if style != NumberStyle.AUTO:
        forbidden = "," if style == NumberStyle.DECIMAL_POINT else "."
        if forbidden in mantissa:
            raise ValueError(
                f"Geçersiz sayı formatı: '{literal}' — onaylanmayan ayırıcı '{forbidden}'; "
                "binlik ayırıcı desteklenmez; " + _decimal_separator_hint(style)
            )
        return

    if _AMBIGUOUS_GROUPING_RE.fullmatch(mantissa):
        point = mantissa.replace(",", ".")
        integer, fraction = point.split(".")
        as_thousands = f"{int(integer)}{fraction}"  # 1,000 -> 1000
        as_decimal = point  # 1,000 -> 1.000 -> 1
        raise AmbiguousNumberError(
            f"Belirsiz sayı: '{literal}' — binlik ayırıcı olarak {as_thousands}, "
            f"ondalık ayırıcı olarak {as_decimal} demek. "
            "Ondalık ayırıcı olarak nokta için --number-style point, "
            "virgül için --number-style comma kullanın; "
            "binlik ayırıcı desteklenmez."
        )


def _coerce_style(style: NumberStyle | str) -> NumberStyle:
    """Normalize a NumberStyle or its string value, rejecting unknown values."""
    if isinstance(style, NumberStyle):
        return style
    try:
        return NumberStyle(style)
    except ValueError:
        raise ValueError(f"Bilinmeyen sayı biçimi: '{style}'") from None
