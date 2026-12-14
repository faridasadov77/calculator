"""Focused regression tests for Decimal, parser and CLI safety edge paths."""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import (
    Decimal,
    InvalidOperation,
)
from decimal import (
    DivisionByZero as DecimalDivisionByZero,
)
from decimal import (
    Overflow as DecimalOverflow,
)
from decimal import (
    Underflow as DecimalUnderflow,
)
from io import StringIO
from typing import Type
from unittest.mock import Mock, patch

import pytest

import faridasadov_calculator.core as core
from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    NumberStyle,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    parse_number,
    run,
    to_rpn,
    tokenize,
)
from faridasadov_calculator.cli import (
    _evaluate_for_display,
    _format_result,
    _json_error,
)
from faridasadov_calculator.core import MAX_EXPRESSION_LENGTH
from faridasadov_calculator.functions import _decimal_from_int
from faridasadov_calculator.number import _parse_decimal


class InterruptingInput(StringIO):
    """Input stream that simulates Ctrl-C at the next bounded read."""

    def readline(self, size: int = -1) -> str:  # type: ignore[override]
        raise KeyboardInterrupt


def _error_code(action: Callable[[], object]) -> str:
    """Invoke a zero-argument callable and return its calculator error code."""
    with pytest.raises(CalculatorError) as error:
        action()
    return error.value.code


def test_decimal_constants_named_values_and_number_token_validation() -> None:
    decimal_e = evaluate_expression("e", precision=35)
    assert isinstance(decimal_e, Decimal)
    assert decimal_e.as_tuple().digits[:5] == (2, 7, 1, 8, 2)
    tau = evaluate_expression("tau", precision=35)
    assert isinstance(tau, Decimal)
    assert tau == evaluate_expression("pi * 2", precision=35)
    assert (
        _error_code(lambda: core._constant_value("unknown", 20)) == "unknown_constant"
    )

    assert core._named_value("zero", Decimal("-0")) == Decimal(0)
    assert core._named_value("rounded", Decimal("1.23456"), precision=4) == Decimal(
        "1.235"
    )
    assert core._named_value("integer", 12345, precision=3) == Decimal("1.23e4")
    assert core._named_value("float", 1.23456, precision=4) == Decimal("1.235")
    assert (
        _error_code(lambda: core._named_value("infinite", float("inf"), precision=8))
        == "invalid_name_value"
    )

    assert core._number_token_value(Decimal("-0"), 2) == Decimal(0)
    assert core._number_token_value(12345, 0, precision=3) == Decimal("1.23e4")
    assert core._number_token_value(1.23456, 0, precision=4) == Decimal("1.235")
    assert (
        _error_code(lambda: core._number_token_value(Decimal("NaN"), 7))
        == "invalid_expression"
    )
    assert (
        _error_code(lambda: core._number_token_value(float("inf"), 7, precision=8))
        == "invalid_expression"
    )
    assert (
        _error_code(lambda: core._number_token_value(True, 7)) == "invalid_expression"
    )


def test_numeric_result_guards_and_float_power_fallbacks() -> None:
    assert _error_code(lambda: core._checked(float("nan"))) == "overflow"
    assert (
        _error_code(
            lambda: core._check_decimal_result(
                Decimal("Infinity"), nonzero_inputs=False
            )
        )
        == "overflow"
    )
    assert core._check_decimal_result(Decimal(0), nonzero_inputs=False) == 0

    # These float operations underflow or become subnormal, so the public
    # operator dispatch retries them with Decimal rather than losing the value.
    assert core.OPERATORS["**"](1e-200, 2.0) == Decimal("1e-400")
    assert core.OPERATORS["**"](1e-320, 1.0) == Decimal("1e-320")


def test_decimal_trig_inverse_trig_and_angle_conversion_paths() -> None:
    # Non-special angles exercise each Taylor-series quadrant adjustment.
    for angle, quadrant in (("2", 1), ("3.2", 2), ("4.8", 3)):
        sine, cosine = core._decimal_trig_pair(Decimal(angle))
        assert sine.is_finite() and cosine.is_finite()
        assert (
            int((Decimal(angle) / (core._decimal_pi(50) / 2)).to_integral_value()) % 4
            == quadrant
        )

    assert evaluate_expression("atan(0)", precision=30) == Decimal(0)
    assert evaluate_expression("atan(2)", precision=30) > Decimal("1.1")  # type: ignore[operator]
    assert evaluate_expression("atan(-0.5)", precision=30) < 0  # type: ignore[operator]
    assert (
        _error_code(lambda: core._decimal_atan(Decimal("1e2100"))) == "trig_precision"
    )

    assert evaluate_expression("asin(1)", precision=30) > Decimal("1.5")  # type: ignore[operator]
    assert evaluate_expression("asin(-1)", precision=30) < Decimal("-1.5")  # type: ignore[operator]
    assert evaluate_expression("acos(-1)", precision=30) > Decimal("3.1")  # type: ignore[operator]
    assert (
        _error_code(lambda: evaluate_expression("tan(pi/2)", precision=30))
        == "tan_pole"
    )

    degree_sine = evaluate_expression("sin(30)", precision=40, angle_unit="degrees")
    degree_atan = evaluate_expression("atan(1)", precision=40, angle_unit="degrees")
    assert isinstance(degree_sine, Decimal) and abs(
        degree_sine - Decimal("0.5")
    ) < Decimal("1e-38")
    assert isinstance(degree_atan, Decimal) and abs(
        degree_atan - Decimal("45")
    ) < Decimal("1e-37")


def test_decimal_multi_argument_functions_and_extreme_float_exp_fallbacks() -> None:
    assert evaluate_expression("log(8, 2)", precision=35) == Decimal(3)
    assert evaluate_expression("hypot(3, 4, 12)", precision=35) == Decimal(13)
    assert evaluate_expression("atan2(1, 1)", precision=35) > Decimal("0.7")  # type: ignore[operator]
    assert evaluate_expression("atan2(1, -1)", precision=35) > Decimal("2.3")  # type: ignore[operator]
    assert evaluate_expression("atan2(-1, -1)", precision=35) < Decimal("-2.3")  # type: ignore[operator]
    assert evaluate_expression("atan2(1, 0)", precision=35) > Decimal("1.5")  # type: ignore[operator]
    assert evaluate_expression("atan2(-1, 0)", precision=35) < Decimal("-1.5")  # type: ignore[operator]
    assert evaluate_expression("atan2(0, 0)", precision=35) == Decimal(0)

    for argument in (1000.0, -1000.0, -745.0):
        result = core._exp(argument)
        assert isinstance(result, Decimal)
        assert result.is_finite() and result > 0


def test_factorial_domain_validation_and_decimal_result() -> None:
    invalid_values: tuple[float | Decimal, ...] = (
        Decimal("NaN"),
        float("inf"),
        -1.0,
        1.5,
        Decimal("10000.5"),
    )
    for invalid in invalid_values:
        with pytest.raises(CalculatorError) as error:
            core._factorial(invalid)
        assert error.value.code == "domain"
    assert _error_code(lambda: core._factorial(10001.0)) == "overflow"
    assert core._factorial(Decimal(5)) == Decimal(120)


@pytest.mark.parametrize(
    "value",
    [
        0,
        1,
        -1,
        999_999_999,
        1_000_000_000,
        1_000_000_001,
        -9_876_543_210,
        123_456_789_012_345,
    ],
)
def test_decimal_from_int_matches_decimal_constructor(value: int) -> None:
    assert _decimal_from_int(value) == Decimal(value)


def test_decimal_from_int_avoids_large_int_string_conversion() -> None:
    assert _decimal_from_int(10**5000) == Decimal("1e5000")


def test_shunting_yard_rejects_bad_separators_and_rpn_function_tags() -> None:
    assert to_rpn(tokenize("max(1 + 2, 3)")) == [1.0, 2.0, "+", 3.0, "max#2"]
    assert (
        _error_code(
            lambda: core._validate_tokens([Token(TokenType.ARGSEP, ",", position=4)])
        )
        == "invalid_expression"
    )
    assert (
        _error_code(lambda: to_rpn([Token(TokenType.ARGSEP, ",", position=4)]))
        == "invalid_expression"
    )
    assert _error_code(lambda: eval_rpn([1.0, "sin#bad"])) == "invalid_expression"


def test_eval_rpn_translates_decimal_function_signals() -> None:
    cases: tuple[tuple[Type[BaseException], str], ...] = (
        (DecimalOverflow, "overflow"),
        (DecimalUnderflow, "underflow"),
        (DecimalDivisionByZero, "division_zero"),
        (InvalidOperation, "domain"),
        (OverflowError, "overflow"),
    )
    for exception_type, expected_code in cases:
        with patch(
            "faridasadov_calculator.evaluator._apply_function",
            side_effect=exception_type,
        ):
            assert _error_code(lambda: eval_rpn([1.0, "sin"])) == expected_code


def test_eval_rpn_translates_operator_arithmetic_errors() -> None:
    cases: tuple[tuple[Type[BaseException], str], ...] = (
        (DecimalOverflow, "overflow"),
        (OverflowError, "overflow"),
        (DecimalUnderflow, "underflow"),
        (DecimalDivisionByZero, "division_zero"),
        (ZeroDivisionError, "division_zero"),
        (InvalidOperation, "domain"),
    )
    for exception_type, expected_code in cases:
        with patch.dict(
            core._OPERATORS,
            {"+": Mock(side_effect=exception_type)},
        ):
            assert _error_code(lambda: eval_rpn([1.0, 2.0, "+"])) == expected_code


def test_assignment_invalid_target_and_empty_rhs_are_reported() -> None:
    session = CalculatorSession()
    # An unparseable assignment target now auto-solves instead: "1x = 2"
    # becomes solve(1*x - 2 = 0) -> [2].
    assert session.evaluate("1x = 2") == "[2]"
    assert _error_code(lambda: session.evaluate("name =  ")) == "missing_operand"


def test_decimal_literal_internal_zero_and_nonfinite_validation() -> None:
    assert _parse_decimal("0.000") == Decimal(0)
    assert parse_number("١٢.٥") == 12.5
    assert _error_code(lambda: _parse_decimal("NaN")) == "overflow"


def test_cli_json_errors_display_dispatch_and_decimal_formatting() -> None:
    plain_error = json.loads(_json_error(ValueError("unexpected"), "en"))
    assert plain_error == {
        "ok": False,
        "error": {"code": "error", "message": "unexpected"},
    }
    positioned_error = json.loads(
        _json_error(
            CalculatorError("unknown_name", name="missing", position=3), "en", line=2
        )
    )
    assert positioned_error["error"]["position"] == 3
    assert positioned_error["line"] == 2

    raw = _evaluate_for_display("0.1 + 0.2", NumberStyle.DECIMAL_POINT, raw=True)
    displayed = _evaluate_for_display("0.1 + 0.2", NumberStyle.DECIMAL_POINT)
    assert raw == displayed == 0.30000000000000004

    formatted = {
        Decimal("0"): "0",
        Decimal("1200.5000"): "1200.5",
        Decimal("1200"): "1200",
        Decimal("12.34"): "12.34",
        Decimal("0.0001"): "0.0001",
        Decimal("0.00001"): "1e-05",
        Decimal("1.2300e16"): "1.23e+16",
    }
    for value, expected in formatted.items():
        assert _format_result(value) == expected


def test_cli_single_expression_errors_and_assignment_output() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json", "-e", "1 / 0"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert json.loads(stdout.getvalue())["error"]["code"] == "division_zero"
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "-e", "answer = 6 * 7"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == "answer = 42\n"
    assert stderr.getvalue() == ""


def test_cli_batch_json_oversize_and_non_json_assignment_output() -> None:
    oversized = "1" * (MAX_EXPRESSION_LENGTH + 1) + "\n"
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json", "-"],
        stdin=StringIO(oversized),
        stdout=stdout,
        stderr=stderr,
    )
    record = json.loads(stdout.getvalue())
    assert status == 1
    assert record["error"]["code"] == "expression_too_long"
    assert record["line"] == 1
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "-"],
        stdin=StringIO("answer = 42\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == "answer = 42\n"
    assert stderr.getvalue() == ""


def test_cli_invalid_precision_and_json_input_open_failure() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--precision", "1001", "-e", "1"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 2
    assert "Decimal precision must be between" in stderr.getvalue()

    stdout, stderr = StringIO(), StringIO()
    with patch(
        "faridasadov_calculator.cli._run_batch_file", side_effect=OSError("unreadable")
    ):
        status = run(
            ["--language", "en", "--json", "missing.txt"],
            stdout=stdout,
            stderr=stderr,
        )
    assert status == 1
    assert json.loads(stdout.getvalue())["error"]["code"] == "input_error"
    assert stderr.getvalue() == ""


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Decimal precision: 25 digits"),
        ("tr", "Decimal hassasiyeti: 25 basamak"),
    ],
)
def test_cli_precision_banner(language: str, expected: str) -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", language, "--precision", "25"],
        stdin=StringIO("q\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert expected in stdout.getvalue()
    assert stderr.getvalue() == ""


def test_cli_json_interactive_error_eof_and_interrupt_paths() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json"],
        stdin=StringIO("1 / 0\n"),
        stdout=stdout,
        stderr=stderr,
    )
    # A JSON stream reads to EOF like batch input: an evaluation failure
    # still emits its record on stdout but must exit non-zero.
    assert status == 1
    assert json.loads(stdout.getvalue())["error"]["code"] == "division_zero"
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json"],
        stdin=InterruptingInput(),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == ""
    assert stderr.getvalue() == ""


def test_cli_interactive_assignment_and_eof() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en"],
        stdin=StringIO("answer = 42\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert "answer = 42" in stdout.getvalue()
    assert "Goodbye!" in stdout.getvalue()
    assert stderr.getvalue() == ""
