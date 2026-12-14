"""Shared CLI formatting, diagnostics, and bounded-input helpers.

Kept separate from the CLI package initializer so the batch loop can depend on
these helpers without importing the initializer back through a circular edge.
"""

from __future__ import annotations

import builtins
import json
import math
import unicodedata
from decimal import Decimal
from typing import Any, TextIO

from ..cas import format_symbolic_latex, format_symbolic_result, symbolic_json_result
from ..errors import CalculatorError
from ..tokenizer import MAX_EXPRESSION_LENGTH

_CARET_WINDOW = 78


def _safe_print(*values: object, **kwargs: Any) -> None:
    """Translate Windows' EINVAL on a closed output pipe into BrokenPipeError."""
    try:
        builtins.print(*values, **kwargs)
    except OSError as error:
        import errno
        import os

        if os.name == "nt" and error.errno == errno.EINVAL:
            raise BrokenPipeError(*error.args) from error
        raise


def _english_error(error: Exception) -> str:
    """Localize known calculator errors; retain unexpected error details."""
    return error.localized("en") if isinstance(error, CalculatorError) else str(error)


def _error_text(error: ValueError, language: str, *, line: int | None = None) -> str:
    location = (
        (f"Line {line}: " if language == "en" else f"Satır {line}: ")
        if line is not None
        else ""
    )
    label = "Error" if language == "en" else "Hata"
    message = _english_error(error) if language == "en" else str(error)
    return f"{location}{label}: {message}"


def _char_width(ch: str) -> int:
    """Approximate the terminal-cell width of one Unicode character."""
    if unicodedata.combining(ch) or unicodedata.category(ch) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1


def _text_width(text: str) -> int:
    """Display width of already-escaped diagnostic text."""
    return sum(_char_width(ch) for ch in text)


def _escape_controls(text: str) -> str:
    """Render terminal controls visibly while keeping printable Unicode intact."""
    return "".join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in text)


def _caret_lines(expr: str, error: ValueError) -> list[str]:
    """Return an escaped excerpt and caret for an error with a source offset."""
    position = error.position if isinstance(error, CalculatorError) else None
    if (
        position is None
        or "\n" in expr
        or "\r" in expr
        or position < 0
        or position > len(expr)
    ):
        return []
    if len(expr) <= _CARET_WINDOW:
        start = 0
    else:
        start = max(0, min(position - _CARET_WINDOW // 2, len(expr) - _CARET_WINDOW))
    end = min(len(expr), start + _CARET_WINDOW)
    before = "..." if start > 0 else ""
    after = "..." if end < len(expr) else ""
    body = _escape_controls(expr[start:end])
    column = (
        2 + _text_width(before) + _text_width(_escape_controls(expr[start:position]))
    )
    return [f"  {before}{body}{after}", " " * column + "^"]


def _print_diagnostic(
    error: ValueError,
    language: str,
    stream: TextIO,
    *,
    expr: str | None = None,
    line: int | None = None,
) -> None:
    print(_escape_controls(_error_text(error, language, line=line)), file=stream)
    if expr is not None:
        for row in _caret_lines(expr, error):
            print(row, file=stream)


def _format_decimal(result: Decimal) -> str:
    """Format Decimal with float-repr's fixed/scientific notation thresholds."""
    if result.is_zero():
        return "0"
    parts = result.as_tuple()
    digits = list(parts.digits)
    exponent = int(parts.exponent)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1

    coefficient = "".join(str(digit) for digit in digits)
    adjusted = len(coefficient) + exponent - 1
    sign = "-" if parts.sign else ""
    if adjusted >= 16 or adjusted <= -5:
        mantissa = coefficient[0]
        if len(coefficient) > 1:
            mantissa += "." + coefficient[1:]
        exponent_text = f"{adjusted:+d}"
        exponent_sign = exponent_text[0]
        exponent_digits = exponent_text[1:].zfill(2)
        return f"{sign}{mantissa}e{exponent_sign}{exponent_digits}"

    point = len(coefficient) + exponent
    if point <= 0:
        body = "0." + "0" * -point + coefficient
    elif point >= len(coefficient):
        body = coefficient + "0" * (point - len(coefficient))
    else:
        body = coefficient[:point] + "." + coefficient[point:]
    return sign + body


def _format_result(result: Any) -> str:
    """Format a numeric, report, or display-string result for the CLI."""
    if isinstance(result, dict):
        return "\n".join(
            f"{key}: {_format_result(value)}" for key, value in result.items()
        )
    if isinstance(result, str):
        return result
    if isinstance(result, Decimal):
        return _format_decimal(result)
    if result == 0:
        result = 0.0
    text = repr(result)
    return text[:-2] if text.endswith(".0") else text


def _is_integral_result(result: Any) -> bool:
    """True when a numeric or exact integer result can be displayed in bases."""
    if isinstance(result, bool):
        return False
    if isinstance(result, Decimal):
        return result.is_finite() and result == result.to_integral_value()
    if isinstance(result, int):
        return True
    if isinstance(result, float):
        return math.isfinite(result) and result.is_integer()
    return bool(getattr(result, "is_Integer", False))


def _decimal_is_number_token(value: Decimal) -> bool:
    """Whether a Decimal round-trips through a finite IEEE-754 JSON number."""
    if value.is_zero():
        return True
    try:
        as_float = float(value)
    except (OverflowError, ValueError):
        return False
    if not math.isfinite(as_float):
        return False
    return as_float != 0.0


def _json_number(value: float | Decimal) -> str:
    """Render a numeric value as a JSON token without rounding Decimals."""
    if isinstance(value, Decimal):
        if not _decimal_is_number_token(value):
            return json.dumps(_format_decimal(value), ensure_ascii=True)
        return "0" if value.is_zero() else _format_decimal(value)
    return _format_result(value)


def _result_number_type(result: float | Decimal | str) -> str:
    """Return the stable ``number_type`` tag for one real result."""
    if isinstance(result, str):
        return "string"
    return "decimal" if isinstance(result, Decimal) else "float"


def _json_report_item(item: Any) -> str:
    """Serialize one ``describe_number`` field as a JSON value token.

    The report mixes strings, booleans, integers, a possibly-huge Decimal
    ``value``, and the ``factorint`` map (integer keys), none of which fit
    the plain number path — ``json.dumps`` of a Decimal or of raw multiline
    text is what used to break the record.
    """
    if isinstance(item, bool):
        return "true" if item else "false"
    if isinstance(item, str):
        return json.dumps(item, ensure_ascii=True)
    if isinstance(item, dict):
        pairs = ",".join(
            f"{json.dumps(str(key))}:{_json_report_item(value)}"
            for key, value in item.items()
        )
        return "{" + pairs + "}"
    if isinstance(item, (Decimal, float)):
        if isinstance(item, float) and not math.isfinite(item):
            # ``inf``/``nan`` are not JSON number tokens; string-tag them
            # like an out-of-range Decimal so the record always parses.
            return json.dumps(str(item), ensure_ascii=True)
        return _json_number(item)
    if isinstance(item, int):
        return str(item)
    return json.dumps(str(item), ensure_ascii=True)


def _json_report(report: dict[str, Any]) -> str:
    """Render a numeric ``?`` analysis report as one JSON object."""
    fields = ",".join(
        f"{json.dumps(key)}:{_json_report_item(value)}" for key, value in report.items()
    )
    return "{" + fields + "}"


def _json_success(
    result: float | Decimal | str | dict[str, Any],
    *,
    assignment: str | None = None,
    line: int | None = None,
) -> str:
    """Render one JSON Lines numeric success record.

    A ``?`` analysis report (a ``describe_number`` dictionary) is serialized
    as a structured object tagged ``"report"``; every other result keeps the
    plain number/string shapes.
    """
    if isinstance(result, dict):
        rendered = _json_report(result)
        number_type = "report"
    else:
        rendered = (
            json.dumps(result, ensure_ascii=True)
            if isinstance(result, str)
            else _json_number(result)
        )
        number_type = _result_number_type(result)
    fields = [
        '"ok":true',
        f'"result":{rendered}',
        f'"number_type":{json.dumps(number_type)}',
    ]
    if assignment is not None:
        fields.append(f'"assignment":{json.dumps(assignment, ensure_ascii=True)}')
    if line is not None:
        fields.append(f'"line":{line}')
    return "{" + ",".join(fields) + "}"


def _json_symbolic_success(
    result: Any,
    *,
    precision: int | None = None,
    assignment: str | None = None,
    line: int | None = None,
    latex: bool = False,
) -> str:
    """Render a JSON Lines symbolic success record."""
    payload = symbolic_json_result(result, precision=precision or 15)
    if isinstance(result, dict):
        # A ``?`` analysis report: same tag the numeric session uses, so a
        # consumer can find reports by ``number_type`` in either mode.
        payload["number_type"] = "report"
    if assignment is not None:
        payload["assignment"] = assignment
    if line is not None:
        payload["line"] = line
    if latex:
        payload["latex"] = format_symbolic_latex(result)
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def _format_symbolic_cli(
    result: Any, *, precision: int | None = None, latex: bool = False
) -> str:
    """Format one symbolic CLI value or its LaTeX representation."""
    if latex:
        return format_symbolic_latex(result)
    if isinstance(result, dict):
        return "\n".join(
            f"{key}: {format_symbolic_result(value, precision=precision or 15)}"
            for key, value in result.items()
        )
    return format_symbolic_result(result, precision=precision or 15)


def _json_error(error: ValueError, language: str, *, line: int | None = None) -> str:
    """Render a structured JSON error record with stable code and source offset."""
    if isinstance(error, CalculatorError):
        code = error.code
        message = error.localized("en") if language == "en" else str(error)
        position = error.position
    else:
        code = "error"
        message = str(error)
        position = None
    details: dict[str, object] = {"code": code, "message": message}
    if position is not None:
        details["position"] = position
    record: dict[str, object] = {"ok": False, "error": details}
    if line is not None:
        record["line"] = line
    return json.dumps(record, ensure_ascii=True, separators=(",", ":"))


def _check_expression_encoding(expr: str) -> None:
    """Reject surrogate-escaped input bytes as stable UTF-8 errors."""
    for offset, ch in enumerate(expr):
        if "\udc80" <= ch <= "\udcff":
            raise CalculatorError(
                "invalid_encoding", byte=f"{ord(ch) - 0xDC00:02x}", position=offset
            )


def _read_bounded_line(source: TextIO) -> str | None:
    """Read one line without retaining more than the expression limit."""
    chunk_size = MAX_EXPRESSION_LENGTH + 2
    line = source.readline(chunk_size)
    if not line:
        return None
    if not line.endswith("\n") and len(line) == chunk_size:
        while True:
            chunk = source.readline(chunk_size)
            if not chunk or chunk.endswith("\n"):
                break
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)
    expr = line.rstrip("\r\n")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)
    _check_expression_encoding(expr)
    return expr
