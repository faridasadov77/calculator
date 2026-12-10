"""Statistics and combinatorics functions: values, types, and error paths."""

from __future__ import annotations

import math
from decimal import Decimal
from io import StringIO

import pytest

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    evaluate_expression,
    evaluate_for_display,
    run,
    to_rpn,
    tokenize,
)
from faridasadov_calculator.core import _ncr, _npr


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("mean(2, 4, 9)", 5.0),
        ("mean(1, 2)", 1.5),
        ("median(3, 1, 2)", 2.0),
        ("median(4, 1)", 2.5),
        ("median(1, 2, 3, 4)", 2.5),
        ("stdev(1, 1)", 0.0),
        ("stdev(3, 3, 3)", 0.0),
        ("ncr(5, 2)", 10.0),
        ("ncr(5, 0)", 1.0),
        ("ncr(5, 5)", 1.0),
        ("ncr(0, 0)", 1.0),
        ("ncr(5, 7)", 0.0),
        ("ncr(10000, 10000)", 1.0),
        ("npr(5, 2)", 20.0),
        ("npr(5, 5)", 120.0),
        ("npr(4, 0)", 1.0),
        ("npr(10000, 1)", 10000.0),
        ("ncr(5, 2) + npr(4, 2)", 22.0),
        ("NCR(5, 2)", 10.0),
        ("Mean(2, 4)", 3.0),
        ("MEDIAN(1, 2, 3)", 2.0),
    ],
)
def test_statistics_and_combinatorics_values(expression: str, expected: float) -> None:
    assert evaluate_expression(expression) == pytest.approx(expected)


def test_spread_functions_match_the_sample_formulas() -> None:
    assert evaluate_expression("stdev(2, 4, 4, 4, 5, 5, 7, 9)") == pytest.approx(
        math.sqrt(32 / 7)
    )
    assert evaluate_expression("variance(2, 4, 4, 4, 5, 5, 7, 9)") == pytest.approx(
        32 / 7
    )
    assert evaluate_expression("variance(1, 2, 3, 4)") == pytest.approx(5 / 3)
    assert evaluate_expression("stdev(1, 2, 3, 4)") == pytest.approx(math.sqrt(5 / 3))
    # The sample divisor is n - 1, so a two-value sample divides by one.
    assert evaluate_expression("variance(1, 3)") == 2.0
    assert evaluate_expression("stdev(1, 3)") == pytest.approx(math.sqrt(2))


def test_ncr_and_npr_match_python_combinatorics() -> None:
    for n, r in ((10, 3), (20, 7), (50, 25), (100, 50)):
        assert evaluate_expression(f"ncr({n}, {r})") == float(math.comb(n, r))
        assert evaluate_expression(f"npr({n}, {r})") == float(math.perm(n, r))


def test_statistics_keep_their_type_in_precision_mode() -> None:
    mean = evaluate_expression("mean(1, 2)", precision=50)
    assert isinstance(mean, Decimal) and mean == Decimal("1.5")
    median = evaluate_expression("median(1, 2, 3, 4)", precision=50)
    assert isinstance(median, Decimal) and median == Decimal("2.5")
    stdev = evaluate_expression("stdev(1, 2, 3)", precision=50)
    assert isinstance(stdev, Decimal) and stdev == Decimal(1)
    ncr = evaluate_expression("ncr(5, 2)", precision=50)
    assert isinstance(ncr, Decimal) and ncr == Decimal(10)
    exact = evaluate_expression("ncr(50, 25)", precision=50)
    assert exact == Decimal(math.comb(50, 25))


def test_decimal_and_float_arguments_mix_in_one_evaluation() -> None:
    mean = evaluate_expression("mean(factorial(171), 1)")
    assert isinstance(mean, Decimal)
    median = evaluate_expression("median(factorial(171), factorial(171))")
    rounded = evaluate_expression("factorial(171)")
    assert isinstance(median, Decimal) and median == rounded
    # A Decimal operand sends the combinatorics result down the Decimal path.
    assert evaluate_expression("ncr(5, factorial(171))") == 0
    assert evaluate_expression("ncr(5, 7)") == 0.0


def test_ncr_beyond_binary64_is_returned_as_decimal() -> None:
    result = evaluate_expression("ncr(10000, 5000)")
    assert isinstance(result, Decimal)
    exact_digits = len(str(math.comb(10000, 5000)))
    assert result.adjusted() == exact_digits - 1
    # Results that fit binary64 stay floats, like factorial(170).
    assert isinstance(evaluate_expression("ncr(1000, 500)"), float)


def test_extreme_float_spread_falls_back_to_decimal() -> None:
    result = evaluate_expression("stdev(1e308, -1e308)")
    assert isinstance(result, Decimal)
    expected = math.sqrt(2) * 1e308
    assert float(result) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("mean(1)", "function_arity"),
        ("median(1)", "function_arity"),
        ("stdev(1)", "function_arity"),
        ("variance(1)", "function_arity"),
        ("ncr(5)", "function_arity"),
        ("npr(5)", "function_arity"),
        ("ncr(5, 2, 1)", "function_arity"),
        ("npr(1, 2, 3)", "function_arity"),
        ("ncr(-1, 2)", "domain"),
        ("ncr(-2, 1)", "domain"),
        ("npr(5, -1)", "domain"),
        ("ncr(5.5, 2)", "domain"),
        ("npr(5, 1.5)", "domain"),
        ("ncr(-1.5, 2)", "domain"),
        ("ncr(10001, 2)", "overflow"),
        ("npr(10001, 10000)", "overflow"),
    ],
)
def test_statistics_and_combinatorics_error_codes(expression: str, code: str) -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression(expression)
    assert error.value.code == code


def test_huge_decimal_operands_are_rejected_before_big_integer_work() -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("ncr(1e999999999, 2)", precision=50)
    assert error.value.code == "overflow"
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("npr(1e999999999, 1e999999999)", precision=50)
    assert error.value.code == "overflow"
    for expression in ("ncr(1.5, 2)", "ncr(-1, 2)", "npr(2, -1.5)"):
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(expression, precision=50)
        assert error.value.code == "domain"
    # Signed zero is a valid zero operand.
    assert evaluate_expression("ncr(-0, 0)", precision=50) == Decimal(1)


def test_ncr_rejects_non_finite_operands_from_hand_built_calls() -> None:
    with pytest.raises(CalculatorError) as error:
        _ncr(float("nan"), 2)
    assert error.value.code == "domain"
    with pytest.raises(CalculatorError) as error:
        _npr(float("inf"), 0)
    assert error.value.code == "domain"
    with pytest.raises(CalculatorError) as error:
        _ncr(Decimal("Infinity"), 0)
    assert error.value.code == "domain"


def test_statistics_names_are_reserved_in_sessions() -> None:
    for name in ("mean", "median", "stdev", "variance", "ncr", "npr"):
        with pytest.raises(CalculatorError) as error:
            CalculatorSession().evaluate(f"{name} = 3")
        assert error.value.code == "reserved_name"


def test_statistics_and_combinatorics_rpn_uses_encoded_arities() -> None:
    assert to_rpn(tokenize("mean(1, 2)")) == [1.0, 2.0, "mean#2"]
    assert to_rpn(tokenize("ncr(5, 2)")) == [5.0, 2.0, "ncr#2"]
    assert to_rpn(tokenize("median(1, 2, 3)")) == [1.0, 2.0, 3.0, "median#3"]


def test_statistics_accept_semicolon_separators_in_comma_style() -> None:
    assert evaluate_expression("mean(1;5)", "comma") == 3.0
    assert evaluate_expression("median(1;2;3;4)", "comma") == 2.5


def test_display_mode_does_not_adjust_statistics() -> None:
    assert evaluate_for_display("stdev(1, 2, 3)") == 1.0
    assert evaluate_for_display("ncr(5, 2)") == 10.0


def test_cli_evaluates_statistics_and_combinatorics() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "-e", "ncr(5, 2) + mean(1, 3)"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue().strip() == "Result: 12"
    assert stderr.getvalue() == ""
