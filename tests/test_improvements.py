"""Regression tests for shared parsing, resource limits and raw CLI mode."""

import contextlib
import io
import math
from decimal import Decimal
from typing import Callable
from unittest.mock import patch

import pytest

from faridasadov_calculator import CalculatorError, NumberStyle, evaluate_expression
from faridasadov_calculator.cli import main
from faridasadov_calculator.core import (
    MAX_EXPRESSION_LENGTH,
    evaluate_display,
    evaluate_for_display,
    tokenize,
)


@pytest.mark.parametrize("mode", ["expression", "batch", "interactive"])
def test_raw_cli_modes(mode: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--language", "en", "--raw"]
    if mode == "expression":
        main([*args, "-e", "0 ** sin(pi)"])
    elif mode == "batch":
        with patch("sys.stdin", io.StringIO("0 ** sin(pi)\n")):
            main([*args, "-"])
    else:
        with patch(
            "faridasadov_calculator.cli._read_interactive",
            side_effect=["0 ** sin(pi)", "q"],
        ):
            main(args)
    assert "Result: 0" in capsys.readouterr().out


def test_raw_preserves_domain_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "--raw", "-e", "(-1) ** sin(pi)"])
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "fractional exponent" in captured.err


def test_display_parses_once() -> None:
    with patch("faridasadov_calculator.evaluator.tokenize", wraps=tokenize) as parser:
        assert evaluate_for_display("sin(pi)+2", NumberStyle.AUTO) == 2
    parser.assert_called_once()


@pytest.mark.parametrize("expression", ["2+2", "1/0", "(-1)**sin(pi)"])
def test_display_error_paths_parse_once(expression: str) -> None:
    with (
        patch("faridasadov_calculator.evaluator.tokenize", wraps=tokenize) as parser,
        contextlib.suppress(CalculatorError),
    ):
        evaluate_for_display(expression, NumberStyle.AUTO)
    parser.assert_called_once()


@pytest.mark.parametrize("language", ["en", "tr"])
def test_length_limit_localized(language: str) -> None:
    with pytest.raises(CalculatorError) as error:
        tokenize(" " * (MAX_EXPRESSION_LENGTH + 1))
    assert error.value.code == "expression_too_long"
    assert str(MAX_EXPRESSION_LENGTH) in error.value.localized(language)


def test_length_limit_boundary() -> None:
    assert evaluate_expression("1" + " " * (MAX_EXPRESSION_LENGTH - 1)) == 1
    with pytest.raises(CalculatorError, match="100000"):
        evaluate_expression("1" + " " * MAX_EXPRESSION_LENGTH)


@pytest.mark.parametrize("blank", [" ", "\t", "\n", "\u3000"])
def test_length_limit_applies_to_whitespace_only_expressions(blank: str) -> None:
    """An oversized blank expression is too long, not empty.

    The limit includes whitespace, so it must be checked before the blank
    check in ``_parse_expression``; otherwise this input would be reported as
    ``empty_expression`` while the same text one character shorter is not.
    """
    oversized = blank * (MAX_EXPRESSION_LENGTH + 1)
    for evaluate in (
        evaluate_expression,
        lambda expr: evaluate_for_display(expr, NumberStyle.AUTO),
        lambda expr: evaluate_display(expr, NumberStyle.AUTO),
        tokenize,
    ):
        with pytest.raises(CalculatorError) as error:
            evaluate(oversized)
        assert error.value.code == "expression_too_long"


def test_whitespace_only_expression_at_the_limit_is_still_empty() -> None:
    assert MAX_EXPRESSION_LENGTH == 100_000  # README documents this number
    for evaluate in (
        evaluate_expression,
        lambda expr: evaluate_for_display(expr, NumberStyle.AUTO),
        lambda expr: evaluate_display(expr, NumberStyle.AUTO),
    ):
        with pytest.raises(CalculatorError) as error:
            evaluate(" " * MAX_EXPRESSION_LENGTH)
        assert error.value.code == "empty_expression"


def test_oversized_blank_expression_reports_the_documented_cli_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The single-expression CLI path surfaces the localized limit message."""
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "-e", " " * (MAX_EXPRESSION_LENGTH + 1)])
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Expression is too long" in captured.err
    assert str(MAX_EXPRESSION_LENGTH) in captured.err


def test_display_without_raw_result_propagates_error() -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_display("1/0", NumberStyle.AUTO)
    assert error.value.code == "division_zero"


@pytest.mark.parametrize("expression", ["1/sin(pi)", "1%cos(pi/2)", "log(sin(pi))"])
def test_display_reports_operations_undefined_at_snapped_roots(
    expression: str,
) -> None:
    """Displaying sin(pi) as 0 while 1/sin(pi) prints 8.16e15 was incoherent."""
    assert math.isfinite(evaluate_expression(expression))  # type: ignore[arg-type]
    evaluators: list[Callable[[], float | Decimal]] = [
        lambda: evaluate_for_display(expression, NumberStyle.AUTO),  # type: ignore[list-item,return-value]
        lambda: evaluate_display(  # type: ignore[list-item,return-value]
            expression, NumberStyle.AUTO, evaluate_expression(expression)
        ),
    ]
    for evaluate in evaluators:
        with pytest.raises(CalculatorError):
            evaluate()
