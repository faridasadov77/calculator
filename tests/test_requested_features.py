"""Regression tests for expanded parsing, state, precision, and JSON CLI support."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import textwrap
from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest

from faridasadov_calculator import (
    MAX_DECIMAL_PRECISION,
    AngleUnit,
    CalculatorError,
    CalculatorSession,
    evaluate_expression,
    evaluate_for_display,
    parse_number,
    run,
    to_rpn,
    tokenize,
)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("min(5, 2, -1)", -1.0),
        ("max(1, max(3, 4), 2)", 4.0),
        ("log(8, 2)", 3.0),
        ("hypot(3, 4)", 5.0),
        ("atan2(1, 0)", math.pi / 2),
        ("atan2(sin(pi/2), cos(0))", math.pi / 4),
    ],
)
def test_multi_argument_functions(expression: str, expected: float) -> None:
    assert evaluate_expression(expression) == pytest.approx(expected)


def test_multi_argument_function_rpn_and_decimal_comma_syntax() -> None:
    rpn = to_rpn(tokenize("hypot(3, 4)"))
    assert rpn == [3.0, 4.0, "hypot#2"]
    assert evaluate_expression("min(1,5; 2,5)", "comma") == 1.5
    assert evaluate_expression("log(100; 10)", "comma") == 2.0
    assert evaluate_expression("max(1, 2)", "auto") == 2.0
    # In auto mode, an adjacent comma between digits remains a number literal.
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("sqrt(1,000)", "auto")
    assert error.value.code == "ambiguous"


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("min(1)", "function_arity"),
        ("atan2(1)", "function_arity"),
        ("atan2(1, 2, 3)", "function_arity"),
        ("log(10, 1)", "domain"),
        ("hypot(1,)", "missing_operand"),
    ],
)
def test_function_arity_and_domain_errors(expression: str, expected: str) -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression(expression)
    assert error.value.code == expected


def test_unicode_decimal_digits_and_operator_aliases_keep_source_positions() -> None:
    assert parse_number("１２.٥") == 12.5
    assert evaluate_expression("−١ × ２ + ٢") == 0.0
    tokens = tokenize(" ١ + ٢")
    assert [token.position for token in tokens] == [1, 3, 5]
    assert evaluate_expression("−6 ÷ 2") == -3.0
    # Superscript exponents are the Unicode form of "**".
    assert evaluate_expression("2²") == 4.0
    assert evaluate_expression("10⁻²") == 0.01


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("sin(30)", 0.5),
        ("cos(180)", -1.0),
        ("asin(0.5)", 30.0),
        ("atan2(1, 1)", 45.0),
    ],
)
def test_degree_angle_mode(expression: str, expected: float) -> None:
    assert evaluate_expression(
        expression, angle_unit=AngleUnit.DEGREES
    ) == pytest.approx(expected)


def test_degree_display_roots_and_invalid_angle_unit() -> None:
    assert evaluate_for_display("sin(180)", angle_unit="degrees") == 0.0
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("1", angle_unit="grad")
    assert error.value.code == "unknown_angle_unit"


def test_decimal_precision_mode_uses_decimal_constants_and_math() -> None:
    result = evaluate_expression("0.1 + 0.2", precision=50)
    assert result == Decimal("0.3")
    assert isinstance(result, Decimal)
    third = evaluate_expression("1 / 3", precision=50)
    assert isinstance(third, Decimal)
    assert len(third.as_tuple().digits) == 50
    pi = evaluate_expression("pi", precision=60)
    assert isinstance(pi, Decimal)
    assert str(pi).startswith("3.14159265358979323846264338327950288419716939937510")
    assert evaluate_expression("sin(pi)", precision=50) == Decimal(0)
    large_sine = evaluate_expression("sin(1e20)", precision=50)
    square_root = evaluate_expression("sqrt(2)", precision=50)
    assert isinstance(large_sine, Decimal) and large_sine.is_finite()
    assert isinstance(square_root, Decimal) and square_root.is_finite()
    assert parse_number("٠.٢٥", precision=30) == Decimal("0.25")
    assert MAX_DECIMAL_PRECISION == 1000


@pytest.mark.parametrize("precision", [0, 1, 1001, True, 1.5])
def test_decimal_precision_validation(precision: object) -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("1 + 1", precision=precision)  # type: ignore[arg-type]
    assert error.value.code == "precision_range"


def test_decimal_precision_rejects_absurd_trig_range() -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("sin(1e999999999)", precision=50)
    assert error.value.code == "trig_precision"


def test_factorial_uses_decimal_above_binary64_and_has_a_work_limit() -> None:
    result = evaluate_expression("factorial(171)")
    assert isinstance(result, Decimal)
    assert result == Decimal("1.2410180702176678234248405241031039926166055775017e309")
    assert evaluate_expression("factorial(5)") == 120.0
    assert isinstance(evaluate_expression("factorial(10000)"), Decimal)
    assert isinstance(evaluate_expression("factorial(1234)", precision=2), Decimal)
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("factorial(10001)")
    assert error.value.code == "overflow"


def _assert_factorial_child_succeeds(script: str) -> None:
    """Run a factorial check in a killable child process.

    A regression can spend minutes inside math.floor(), which an in-process
    pytest timeout cannot reliably interrupt on every supported platform.
    """
    try:
        result = subprocess.run(
            [sys.executable, "-S", "-c", textwrap.dedent(script)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        pytest.fail(f"factorial child process hung: {error}")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_factorial_huge_decimal_exponents_are_rejected_promptly() -> None:
    """A short huge-exponent literal must not expand into a giant integer."""
    _assert_factorial_child_succeeds(
        """
        from decimal import Decimal

        from faridasadov_calculator import CalculatorError, evaluate_expression
        from faridasadov_calculator.core import _factorial

        def error_code(call):
            try:
                call()
            except CalculatorError as error:
                return error.code
            raise AssertionError("expected CalculatorError")

        cases = (
            (lambda: evaluate_expression("factorial(1e1000000)"), "overflow"),
            (
                lambda: evaluate_expression(
                    "factorial(1e999999999)", precision=1000
                ),
                "overflow",
            ),
            (
                lambda: evaluate_expression("factorial(-1e999999999)"),
                "domain",
            ),
            (lambda: _factorial(Decimal("1e999999999")), "overflow"),
        )
        for call, expected in cases:
            assert error_code(call) == expected
        print("ok")
        """
    )


def test_factorial_large_result_works_with_pure_python_decimal() -> None:
    """Python 3.15 CI builds without _decimal; Decimal(int) hits str's limit."""
    _assert_factorial_child_succeeds(
        """
        import sys

        sys.modules["_decimal"] = None
        from decimal import Decimal

        assert "_pydecimal" in sys.modules
        from faridasadov_calculator import evaluate_expression

        result = evaluate_expression("factorial(10000)")
        assert isinstance(result, Decimal)
        assert result.adjusted() == 35659
        named_default = evaluate_expression("x", names={"x": 10**5000})
        assert isinstance(named_default, Decimal)
        assert named_default.adjusted() == 5000
        named = evaluate_expression("x", names={"x": 10**5000}, precision=50)
        assert isinstance(named, Decimal)
        assert named.adjusted() == 5000
        print("ok")
        """
    )


def test_large_integer_named_values_are_supported_with_and_without_precision() -> None:
    value = 10**5000
    result = evaluate_expression("x", names={"x": value})
    assert isinstance(result, Decimal)
    assert result.adjusted() == 5000

    precise = evaluate_expression("x", names={"x": value}, precision=50)
    assert isinstance(precise, Decimal)
    assert precise.adjusted() == 5000
    assert len(precise.as_tuple().digits) == 50


def test_session_unicode_identifiers_normalize_and_casefold_consistently() -> None:
    session = CalculatorSession()
    session.evaluate("İ = 7")
    assert session.evaluate("i\u0307") == 7.0
    assert session.evaluate("i\u0307 = 8") == 8.0
    assert session.evaluate("İ") == 8.0

    session.evaluate("Straße = 9")
    assert session.evaluate("STRASSE") == 9.0
    session.evaluate("ΟΣ = 11")
    assert session.evaluate("οσ") == 11.0
    assert session.evaluate("ος") == 11.0


def test_session_operation_budget_and_assignment_rollback() -> None:
    session = CalculatorSession()
    session.evaluate("x = 10")
    previous_ans = session.ans
    with pytest.raises(CalculatorError) as error:
        session.evaluate("x = 1 + 2", max_operations=0)
    assert error.value.code == "resource_limit"
    assert session.variables["x"] == 10.0
    assert session.ans == previous_ans

    with pytest.raises(CalculatorError) as raw_error:
        session.evaluate("1 + 2", raw=True, max_operations=0)
    assert raw_error.value.code == "resource_limit"
    with pytest.raises(ValueError, match="max_operations"):
        session.evaluate("1", max_operations=-1)
    assert session.evaluate("x + 1", max_operations=1) == 11.0


def test_reserved_assignment_error_points_at_name_after_leading_whitespace() -> None:
    with pytest.raises(CalculatorError) as error:
        CalculatorSession().evaluate("  pi = 4")
    assert error.value.code == "reserved_name"
    assert error.value.position == 2


def test_session_variables_assignments_are_isolated_and_transactional() -> None:
    session = CalculatorSession()
    assert session.evaluate("count2 = 6 * 7") == 42.0
    assert session.last_assignment == "count2"
    assert session.evaluate("COUNT2 / 2") == 21.0
    assert session.evaluate("ans + count2") == 63.0
    assert session.variables["count2"] == 42.0
    previous_ans = session.ans
    with pytest.raises(CalculatorError) as error:
        session.evaluate("count2 = 1 / 0")
    assert error.value.code == "division_zero"
    assert session.variables["count2"] == 42.0
    assert session.ans == previous_ans
    other = CalculatorSession()
    with pytest.raises(CalculatorError) as unknown:
        other.evaluate("count2")
    assert unknown.value.code == "unknown_name"
    with pytest.raises(TypeError):
        session.variables["count2"] = 3.0  # type: ignore[index]
    session.reset()
    assert session.variables == {}
    assert session.ans is None


@pytest.mark.parametrize("name", ["pi", "sin", "ans"])
def test_session_cannot_shadow_builtins(name: str) -> None:
    with pytest.raises(CalculatorError) as error:
        CalculatorSession().evaluate(f"{name} = 3")
    assert error.value.code == "reserved_name"


def test_session_assignment_errors_keep_original_source_offsets() -> None:
    session = CalculatorSession()
    with pytest.raises(CalculatorError) as error:
        session.evaluate("x = missing + 1")
    assert error.value.position == 4
    with pytest.raises(CalculatorError) as invalid:
        session.evaluate("x = 1 = 2")
    assert invalid.value.code == "invalid_assignment"


def test_cli_degree_precision_json_single_expression() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--angle-unit", "degrees", "--json", "-e", "sin(30)"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    record = json.loads(stdout.getvalue())
    assert record["ok"] is True
    assert record["result"] == pytest.approx(0.5)
    assert record["number_type"] == "float"
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--json", "--precision", "50", "-e", "0.1 + 0.2"],
        stdout=stdout,
        stderr=stderr,
    )
    record = json.loads(stdout.getvalue(), parse_float=Decimal)
    assert status == 0
    assert record["result"] == Decimal("0.3")
    assert record["number_type"] == "decimal"
    assert stderr.getvalue() == ""


def test_cli_json_batch_reports_structured_errors_and_persists_assignments() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json", "-"],
        stdin=StringIO("x = 2\nx + 1\n1 / 0\nans + x\n"),
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert status == 1
    assert [record["line"] for record in records] == [1, 2, 3, 4]
    assert records[0]["assignment"] == "x"
    assert records[1]["result"] == 3
    assert records[2]["error"]["code"] == "division_zero"
    assert records[3]["result"] == 5
    assert stderr.getvalue() == ""


def test_cli_json_stream_without_file_is_machine_readable() -> None:
    stdout, stderr = StringIO(), StringIO()
    # JSON streams read to EOF (no REPL quit words), so ``q`` below would be
    # an ordinary expression; the input simply ends instead.
    status = run(
        ["--json"],
        stdin=StringIO("x=4\nx*2\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [record["result"] for record in records] == [4, 8]
    assert stderr.getvalue() == ""
