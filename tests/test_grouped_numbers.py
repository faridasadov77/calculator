"""Explicit grouping never changes legacy parsing or guesses malformed input."""

import json
from decimal import Decimal
from io import StringIO

import pytest
import sympy

from faridasadov_calculator import (
    AmbiguousNumberError,
    CalculatorError,
    CalculatorSession,
    NumberStyle,
    SymbolicSession,
    evaluate_expression,
    parse_symbolic,
)
from faridasadov_calculator.cli import run


@pytest.mark.parametrize(
    ("style", "literal", "expected"),
    [
        ("grouped-point", "1,234,567.89", "1234567.89"),
        ("grouped-comma", "1.234.567,89", "1234567.89"),
        ("grouped-point", "١,٢٣٤.٥e2", "123450"),
        ("grouped-comma", "١.٢٣٤,٥e2", "123450"),
        ("grouped-point", "1234.5", "1234.5"),
        ("grouped-comma", "1234,5", "1234.5"),
        ("grouped-point", "1_234.5_6", "1234.56"),
        ("grouped-comma", "1_234,5_6", "1234.56"),
        ("grouped-point", ".5", "0.5"),
        ("grouped-comma", "1.000", "1000"),
        ("grouped-point", "1.000", "1"),
    ],
)
def test_grouped_literals(style: str, literal: str, expected: str) -> None:
    assert evaluate_expression(literal, style, precision=30) == Decimal(expected)


@pytest.mark.parametrize(
    ("style", "literal"),
    [
        ("grouped-point", "12,34"),
        ("grouped-point", "1,23,456"),
        ("grouped-point", "1234,567"),
        ("grouped-point", "01,234"),
        ("grouped-point", "1,234,56"),
        ("grouped-point", "1,234.5,67"),
        ("grouped-point", "1_2,345"),
        ("grouped-point", "1,234.5__6"),
        ("grouped-point", "1,234e1__2"),
        ("grouped-point", "1,234,"),
        ("grouped-point", "1, 234"),
        ("grouped-comma", ".500"),
        ("grouped-comma", "12.34"),
        ("grouped-comma", "1.23.456"),
        ("grouped-comma", "1.234,5.67"),
        ("grouped-comma", "1,23,4"),
        ("grouped-comma", "1. 234"),
    ],
)
def test_invalid_grouping_is_rejected(style: str, literal: str) -> None:
    with pytest.raises(CalculatorError):
        evaluate_expression(literal, style)


def test_argument_separators_and_error_positions() -> None:
    assert evaluate_expression("max(1,234; 2)", "grouped-point") == 1234
    assert evaluate_expression("max(1.234; 2,5)", "grouped-comma") == 1234
    with pytest.raises(CalculatorError):
        evaluate_expression("max(1,2)", "grouped-point")
    with pytest.raises(CalculatorError):
        evaluate_expression("max(1,2)", "grouped-comma")
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("2 + 12,34", "grouped-point")
    assert error.value.position == 4
    assert error.value.code == "invalid_number"


def test_legacy_meanings_are_unchanged() -> None:
    assert evaluate_expression("1.000") == 1
    assert evaluate_expression("1,000", "comma") == 1
    assert evaluate_expression("max(1,2)", "point") == 2
    with pytest.raises(AmbiguousNumberError):
        evaluate_expression("1,000", "auto")


def test_session_and_symbolic_matrix() -> None:
    session = CalculatorSession(NumberStyle.GROUPED_COMMA)
    session.evaluate("x = 1.234,5")
    assert session.evaluate("x + 1") == 1235.5
    assert parse_symbolic("1.234,5 + x", "grouped-comma") == (
        sympy.Rational(2469, 2) + sympy.Symbol("x")
    )
    assert parse_symbolic("det(((1.000; 2),(3; 4)))", "grouped-comma") == 3994
    assert parse_symbolic("det(((1,000; 2),(3; 4)))", "grouped-point") == 3994
    symbolic_session = SymbolicSession("grouped-comma")
    symbolic_session.evaluate("f(a,b) := a+b")
    assert symbolic_session.evaluate("f(1.000;2,5)") == sympy.Rational(2005, 2)


def test_cli_modes_and_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--number-style", "grouped-comma", "-e", "1.234,5"],
            stdout=out,
            stderr=err,
        )
        == 0
    )
    assert out.getvalue() == "Result: 1234.5\n"
    assert not err.getvalue()
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "grouped-point")
    out, err = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "-"],
            stdin=StringIO("1,000\n2,000\n"),
            stdout=out,
            stderr=err,
        )
        == 0
    )
    assert out.getvalue() == "Result: 1000\nResult: 2000\n"
    assert not err.getvalue()


def test_grouped_json_batch_reports_errors_and_continues() -> None:
    out, err = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--number-style", "grouped-point", "--json", "-"],
            stdin=StringIO("1,000\n1,23\n2,000\n"),
            stdout=out,
            stderr=err,
        )
        == 1
    )
    records = [json.loads(line) for line in out.getvalue().splitlines()]
    assert records[0]["result"] == 1000
    assert records[1]["error"]["code"] == "invalid_number"
    assert records[2]["result"] == 2000
