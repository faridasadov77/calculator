"""Tests for the installed-style offline calculator command."""

import argparse
import json
import runpy
import subprocess
import sys
import warnings
from datetime import date, time
from decimal import Decimal
from io import StringIO

import pytest

from faridasadov_calculator.tools_cli import (
    _date_argument,
    _dispatch,
    _json_default,
    _time_argument,
    main,
)


def invoke(argv: list[str]) -> tuple[int, dict[str, object] | None, str, str]:
    """Run the tools CLI against in-memory streams and decode successful JSON."""
    stdout = StringIO()
    stderr = StringIO()
    status = main(argv, stdout=stdout, stderr=stderr)
    output = stdout.getvalue()
    decoded = json.loads(output) if output else None
    return status, decoded, output, stderr.getvalue()


def test_loan_cli_can_omit_or_include_the_schedule() -> None:
    status, summary, _, error = invoke(["loan", "1000", "0", "3"])
    assert status == 0 and error == ""
    assert summary is not None
    assert summary["monthly_payment"] == "333.33"
    assert "schedule" not in summary
    status, detailed, _, error = invoke(["loan", "1000", "0", "3", "--schedule"])
    assert status == 0 and error == ""
    assert detailed is not None
    assert isinstance(detailed["schedule"], list)
    assert len(detailed["schedule"]) == 3


def test_finance_cli_subcommands_emit_decimal_strings() -> None:
    cases = [
        (
            ["compound", "1000", "5", "1", "--compounds-per-year", "1"],
            "future_value",
            "1050.00",
        ),
        (["simple-interest", "1000", "5", "3"], "future_value", "1150.00"),
        (["sales-tax", "100", "8.25"], "total", "108.25"),
        (["discount", "100", "10"], "final_price", "90.00"),
        (["tip", "80", "20", "--people", "4"], "per_person", "24.00"),
    ]
    for args, key, expected in cases:
        status, result, _, error = invoke(args)
        assert status == 0 and error == ""
        assert result is not None and result[key] == expected


def test_health_date_geometry_and_fuel_cli_subcommands() -> None:
    cases = [
        (["bmi", "70", "1.75"], "category", "normal"),
        (
            ["calories", "70", "175", "30", "male", "moderate"],
            "tdee_kcal_per_day",
            "2556",
        ),
        (["age", "2000-02-29", "--as-of", "2021-02-28"], "years", 21),
        (["days-between", "2024-01-01", "2024-01-31"], "days", 30),
        (
            ["time-duration", "23:45", "00:15", "--overnight"],
            "total_seconds",
            "1800",
        ),
        (["date-add", "2024-01-31", "--months", "1"], "date", "2024-02-29"),
        (["circle", "2"], "diameter", "4"),
        (["triangle", "3", "4", "5"], "area", "6"),
        (["fuel", "450", "8", "1.65"], "total_cost", "59.40"),
    ]
    for args, key, expected in cases:
        status, result, _, error = invoke(args)
        assert status == 0 and error == ""
        assert result is not None and result[key] == expected


def test_subnet_password_and_random_cli_subcommands() -> None:
    status, subnet, _, error = invoke(["subnet", "192.168.1.1/24"])
    assert status == 0 and error == ""
    assert subnet is not None
    assert subnet["network"] == "192.168.1.0/24"
    status, password, _, error = invoke(["password", "--length", "16", "--symbols"])
    assert status == 0 and error == ""
    assert isinstance(password, str) and len(password) == 16
    status, random_result, _, error = invoke(["random", "4", "4", "--count", "3"])
    assert status == 0 and error == ""
    assert random_result == {"values": [4, 4, 4]}


def test_tools_cli_structured_errors_are_sent_to_stderr() -> None:
    status, result, output, error = invoke(["bmi", "0", "1.75"])
    assert status == 1 and result is None and output == ""
    record = json.loads(error)
    assert record["error"]["code"] == "calculator_input"
    assert record["error"]["details"]["parameter"] == "weight_kg"
    assert "weight_kg" in record["error"]["message"]


def test_tools_cli_argparse_and_json_helpers() -> None:
    assert _date_argument("2024-02-29") == date(2024, 2, 29)
    assert _time_argument("12:34") == time(12, 34)
    with pytest.raises(argparse.ArgumentTypeError, match="HH:MM"):
        _time_argument("25:00")
    with pytest.raises(argparse.ArgumentTypeError, match="YYYY-MM-DD"):
        _date_argument("2024-02-30")
    with pytest.raises(argparse.ArgumentTypeError, match="YYYY-MM-DD"):
        _date_argument("20240229")
    assert _json_default(Decimal("1.25")) == "1.25"
    assert _json_default(date(2024, 2, 29)) == "2024-02-29"
    with pytest.raises(TypeError, match="unsupported JSON value"):
        _json_default(object())
    with pytest.raises(AssertionError, match="unhandled calculator tool"):
        _dispatch(argparse.Namespace(command="not-a-command"))


def test_tools_cli_module_entrypoint_runs_without_network() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "faridasadov_calculator.tools_cli",
            "sales-tax",
            "100",
            "5",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(completed.stdout)["total"] == "105.00"
    assert completed.stderr == ""


def test_tools_cli_main_guard_returns_the_command_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["calculator-tools", "sales-tax", "100", "5"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_module("faridasadov_calculator.tools_cli", run_name="__main__")
    assert exit_info.value.code == 0
    assert json.loads(capsys.readouterr().out)["total"] == "105.00"


@pytest.mark.parametrize(
    "invalid", ["abc", "12.3.4", "1e", "NaN", "sNaN", "Infinity", "-Infinity", "--"]
)
@pytest.mark.parametrize(
    "args",
    [
        ["loan", "VALUE", "5", "12"],
        ["loan", "100", "5", "12", "--extra-monthly-payment", "VALUE"],
        ["compound", "100", "5", "1", "--contribution-per-period", "VALUE"],
        ["simple-interest", "100", "5", "VALUE"],
        ["sales-tax", "VALUE", "5"],
        ["discount", "100", "VALUE"],
        ["tip", "VALUE", "5"],
        ["bmi", "VALUE", "2"],
        ["calories", "70", "VALUE", "30", "male", "moderate"],
        ["circle", "VALUE"],
        ["triangle", "3", "VALUE", "5"],
        ["fuel", "100", "8", "VALUE"],
    ],
)
def test_invalid_decimal_arguments_are_argparse_errors(
    invalid: str, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main([invalid if arg == "VALUE" else arg for arg in args])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "error:" in captured.err
    assert "Traceback" not in captured.err
