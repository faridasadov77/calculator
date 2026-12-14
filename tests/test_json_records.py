"""Regressions for the machine-readable ``--json`` record contract.

Every mode that writes JSON (single ``-e``, file/stdin batch, interactive
stream) must emit one RFC-8259 object per input line, with a stable
``number_type`` tag. These tests assert on parsed values rather than on the
raw text so a shape change cannot slip through as a formatting tweak.
"""

from __future__ import annotations

import json
from decimal import Decimal
from io import StringIO
from typing import cast

import pytest

from faridasadov_calculator import run
from faridasadov_calculator.cli import (
    _format_result,
    _json_number,
    _json_success,
    _result_number_type,
)


def _run(
    arguments: list[str], stdin: str | None = None
) -> tuple[int, list[dict[str, object]], str]:
    """Run the CLI and return (status, parsed JSON records, stderr text)."""
    stdout, stderr = StringIO(), StringIO()
    status = run(
        arguments,
        stdin=None if stdin is None else StringIO(stdin),
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    return status, records, stderr.getvalue()


# ---------------------------------------------------------------------------
# String results from display functions (to_hex and friends).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["single", "batch", "interactive"])
def test_display_function_results_are_json_strings_in_every_mode(mode: str) -> None:
    """``to_hex(255)`` used to emit ``'0xff'`` — invalid JSON with stray quotes."""
    if mode == "single":
        status, records, stderr = _run(
            ["--language", "en", "--json", "-e", "to_hex(255)"]
        )
    elif mode == "batch":
        status, records, stderr = _run(
            ["--language", "en", "--json", "-"], "to_hex(255)\n"
        )
    else:
        status, records, stderr = _run(["--language", "en", "--json"], "to_hex(255)\n")
    assert status == 0
    assert stderr == ""
    expected: dict[str, object] = {
        "ok": True,
        "result": "0xff",
        "number_type": "string",
    }
    if mode == "batch":
        expected["line"] = 1  # batch records carry the 1-based line number
    assert records == [expected]


@pytest.mark.parametrize(
    "expression", ["to_hex(255)", "to_binary(5)", "to_octal(15)", "bytes_to_hex(255)"]
)
def test_every_display_function_is_tagged_string(expression: str) -> None:
    status, records, _ = _run(["--language", "en", "--json", "-e", expression])
    assert status == 0
    record = records[0]
    assert record["number_type"] == "string"
    assert isinstance(record["result"], str)
    # A numeric display result is not CAS output, so it must not be "symbolic".
    number_type = cast(object, record["number_type"])
    assert number_type == "string"


def test_batch_and_single_agree_on_number_type_for_display_functions() -> None:
    """The same expression must not change ``number_type`` between modes."""
    single = _run(["--language", "en", "--json", "-e", "to_hex(255)"])[1][0]
    batch = _run(["--language", "en", "--json", "-"], "to_hex(255)\n")[1][0]
    assert single["result"] == batch["result"] == "0xff"
    assert single["number_type"] == batch["number_type"] == "string"


def test_text_mode_display_function_has_no_repr_quotes() -> None:
    """``Result: '0xff'`` leaked Python repr quoting into user output."""
    stdout = StringIO()
    assert run(["--language", "en", "-e", "to_hex(255)"], stdout=stdout) == 0
    assert stdout.getvalue() == "Result: 0xff\n"


def test_batch_text_mode_display_function_has_no_repr_quotes() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "-"], stdin=StringIO("to_hex(255)\n"), stdout=stdout
    )
    assert (status, stderr.getvalue()) == (0, "")
    assert stdout.getvalue() == "Result: 0xff\n"


def test_assigned_display_result_prints_without_quotes() -> None:
    stdout, _ = StringIO(), StringIO()
    assert run(["--language", "en", "-e", "h = to_hex(255)"], stdout=stdout) == 0
    assert stdout.getvalue() == "h = 0xff\n"


# ---------------------------------------------------------------------------
# Decimal magnitudes that overflow binary64.
# ---------------------------------------------------------------------------


def test_huge_decimal_result_is_emitted_as_a_string() -> None:
    """A number token like ``1e+999999999`` parses as ``inf`` for most readers."""
    status, records, _ = _run(["--language", "en", "--json", "-e", "1e999999999"])
    assert status == 0
    record = records[0]
    assert record["number_type"] == "decimal"
    assert record["result"] == "1e+999999999"
    # Round-tripping through stdlib json must be lossless and finite-checkable.
    assert json.dumps(record)  # no ValueError for Infinity


def test_in_range_decimal_result_stays_a_json_number() -> None:
    """Only out-of-range Decimals become strings; normal ones stay numbers."""
    _, records, _ = _run(
        ["--language", "en", "--json", "-e", "1/3", "--precision", "10"]
    )
    assert records[0]["result"] == pytest.approx(0.3333333333)
    assert isinstance(records[0]["result"], float)
    assert records[0]["number_type"] == "decimal"


def test_float_result_uses_short_form_not_a_trailing_zero() -> None:
    _, records, _ = _run(["--language", "en", "--json", "-e", "2+3"])
    assert records[0]["result"] == 5
    assert records[0]["number_type"] == "float"


# ---------------------------------------------------------------------------
# Direct helper coverage.
# ---------------------------------------------------------------------------


def test_json_success_string_and_number_shapes() -> None:
    assert json.loads(_json_success("0b101")) == {
        "ok": True,
        "result": "0b101",
        "number_type": "string",
    }
    assert json.loads(_json_success(Decimal("2.5"))) == {
        "ok": True,
        "result": 2.5,
        "number_type": "decimal",
    }
    assert json.loads(_json_success(7, assignment="x", line=3)) == {
        "ok": True,
        "result": 7,
        "number_type": "float",
        "assignment": "x",
        "line": 3,
    }


def test_result_number_type_tags() -> None:
    assert _result_number_type("text") == "string"
    assert _result_number_type(Decimal("1")) == "decimal"
    assert _result_number_type(1.0) == "float"


def test_json_number_falls_back_to_string_when_binary64_cannot_hold_it() -> None:
    """Overflow and underflow both lose the exact value as a number token."""
    assert _json_number(Decimal("1E+999999999")) == '"1e+999999999"'
    assert _json_number(Decimal("-1E+999999999")) == '"-1e+999999999"'
    assert _json_number(Decimal("1E-999999999")) == '"1e-999999999"'
    assert _json_number(Decimal("1e-400")) == '"1e-400"'


def test_json_number_keeps_in_range_decimals_as_numbers() -> None:
    assert _json_number(Decimal("0")) == "0"
    assert _json_number(Decimal("2.5")) == "2.5"
    assert _json_number(Decimal("1e308")) == "1e+308"
    assert _json_number(0.0) == "0"
    assert _json_number(-0.0) == "0"


def test_format_result_passes_strings_through_untouched() -> None:
    assert _format_result("0xff") == "0xff"
    assert _format_result(5.0) == "5"
    assert _format_result(Decimal("1E+3")) == "1000"


def test_decimal_result_in_batch_json_is_still_stable() -> None:
    _, records, _ = _run(["--language", "en", "--json", "-"], "1/3\n2+2\n")
    assert [record["number_type"] for record in records] == ["float", "float"]


def test_error_record_shape_is_unchanged() -> None:
    """An input that fails still produces the structured error record."""
    status, records, stderr = _run(["--language", "en", "--json", "-e", "to_hex('x')"])
    assert status == 1
    assert stderr == ""
    assert records[0]["ok"] is False
    error = records[0]["error"]
    assert isinstance(error, dict) and error["code"] == "invalid_character"


def test_json_number_rejects_a_value_float_cannot_convert() -> None:
    """A Decimal subclass whose float() raises must still yield valid JSON."""

    class Unconvertible(Decimal):
        def __float__(self) -> float:
            raise OverflowError("too large")

    assert _json_number(Unconvertible("1.5")) == '"1.5"'


def test_an_overflowing_decimal_keeps_its_decimal_type_but_becomes_a_string() -> None:
    """`number_type` reports the origin; the JSON type reports the encoding."""
    status, records, _ = _run(["--language", "en", "--json", "-e", "10^999999999"])
    assert status == 0
    record = records[0]
    # A bare number here would be read back as `inf` by most JSON parsers.
    assert isinstance(record["result"], str)
    assert record["result"] == "1e+999999999"
    assert record["number_type"] == "decimal"


# ---------------------------------------------------------------------------
# Defensive report serialisation: exotic values keep the record valid JSON.
# ---------------------------------------------------------------------------


def test_report_with_non_finite_float_is_string_tagged() -> None:
    """`describe_number(inf)` must not emit a bare `Infinity` token."""
    from faridasadov_calculator import describe_number

    record = json.loads(_json_success(describe_number(float("inf"))))
    result = cast(dict[str, object], record["result"])
    assert result["value"] == "inf"
    assert result["type"] == "float"


def test_report_with_finite_decimal_value_stays_a_json_number() -> None:
    """A round-trippable Decimal report value stays a JSON number token."""
    from faridasadov_calculator import describe_number

    record = json.loads(_json_success(describe_number(Decimal("1.5"))))
    result = cast(dict[str, object], record["result"])
    assert result["value"] == 1.5
    assert result["type"] == "decimal"


def test_report_item_falls_back_to_string_for_other_values() -> None:
    """Anything json.dumps refuses (opaque objects) becomes a string tag."""
    from faridasadov_calculator.cli._shared import _json_report_item

    assert json.loads(_json_report_item(object())) is not None
    assert isinstance(json.loads(_json_report_item(object())), str)
