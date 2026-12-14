"""Regression tests for opt-in evaluation resource limits."""

import json
from io import StringIO
from pathlib import Path

import pytest

from faridasadov_calculator import CalculatorError, evaluate_expression, run


def test_operation_budget_allows_exact_budget() -> None:
    assert evaluate_expression("1+2*3", max_operations=2) == 7


def test_operation_budget_rejects_next_operation() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("1+2*3", max_operations=1)
    assert caught.value.code == "resource_limit"
    assert caught.value.details["limit"] == 1


@pytest.mark.parametrize("limit", [-1, True, 1.5])
def test_operation_budget_must_be_nonnegative_integer_or_none(limit: object) -> None:
    with pytest.raises(ValueError, match="max_operations"):
        evaluate_expression("1+1", max_operations=limit)  # type: ignore[arg-type]


def test_operation_budget_can_be_zero_for_literal() -> None:
    assert evaluate_expression("42", max_operations=0) == 42


def test_zero_budget_rejects_arithmetic() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("1+1", max_operations=0)
    assert caught.value.code == "resource_limit"


def test_cli_operation_budget_single_expression_and_embedded_run() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        [
            "--language",
            "en",
            "--json",
            "-e",
            "1 + 2 * 3",
            "--max-operations",
            "2",
        ],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert json.loads(stdout.getvalue()) == {
        "ok": True,
        "result": 7,
        "number_type": "float",
    }
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1", "--json", "-e", "1+2*3"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert json.loads(stdout.getvalue())["error"]["code"] == "resource_limit"
    assert stderr.getvalue() == ""


def test_cli_zero_budget_accepts_literals_but_counts_function_calls() -> None:
    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--max-operations", "0", "--json", "-e", "42"],
            stdout=stdout,
            stderr=stderr,
        )
        == 0
    )
    assert json.loads(stdout.getvalue())["result"] == 42

    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            [
                "--language",
                "en",
                "--max-operations",
                "0",
                "--json",
                "-e",
                "sqrt(4)",
            ],
            stdout=stdout,
            stderr=stderr,
        )
        == 1
    )
    assert json.loads(stdout.getvalue())["error"]["code"] == "resource_limit"


@pytest.mark.parametrize("input_mode", ["stdin", "file"])
def test_cli_operation_budget_batch_input(input_mode: str, tmp_path: Path) -> None:
    expressions = "answer = 1 + 2 * 3\n42\n"
    if input_mode == "stdin":
        source_arg = "-"
        stdin = StringIO(expressions)
    else:
        source = tmp_path / "expressions.txt"
        source.write_text(expressions, encoding="utf-8")
        source_arg = str(source)
        stdin = StringIO()

    stdout, stderr = StringIO(), StringIO()
    status = run(
        [
            "--language",
            "en",
            "--max-operations",
            "1",
            "--json",
            source_arg,
        ],
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert status == 1
    assert records[0]["error"]["code"] == "resource_limit"
    assert records[0]["line"] == 1
    assert records[1]["result"] == 42
    assert records[1]["line"] == 2
    assert stderr.getvalue() == ""


def test_cli_operation_budget_json_stdin_mode() -> None:
    """Implicit JSON streams behave like batch input: errors exit non-zero."""
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1", "--json"],
        stdin=StringIO("1 + 2 * 3\n42\n"),
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert status == 1
    assert records[0]["error"]["code"] == "resource_limit"
    assert records[1]["result"] == 42
    assert stderr.getvalue() == ""


def test_cli_operation_budget_interactive_mode_continues_after_exhaustion() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1"],
        stdin=StringIO("1 + 2 * 3\n42\nq\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert "Evaluation resource limit exceeded (1 operations)" in stdout.getvalue()
    assert "Result: 42" in stdout.getvalue()
    assert stderr.getvalue() == ""


@pytest.mark.parametrize("value", ["-1", "not-an-integer"])
def test_cli_rejects_invalid_operation_budgets(value: str) -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", value, "-e", "42"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 2
    assert "--max-operations" in stderr.getvalue()
