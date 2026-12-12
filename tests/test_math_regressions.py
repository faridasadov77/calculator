"""Regression tests for numerical identities and expression round trips."""

import json
import math
from decimal import Decimal
from io import StringIO

import pytest

from faridasadov_calculator import (
    MAX_DECIMAL_PRECISION,
    CalculatorError,
    CalculatorSession,
    eval_rpn,
    evaluate_expression,
    evaluate_for_display,
    parse_number,
    run,
    tokenize,
)


@pytest.mark.parametrize("precision", [None, 6, 50])
def test_exact_cube_roots_survive_integer_functions(precision: int | None) -> None:
    # A tolerance on cbrt alone would miss results just below an integer.
    for n in range(1, 101):
        cube = n**3
        assert evaluate_expression(f"floor(cbrt({cube}))", precision=precision) == n
        assert evaluate_expression(f"cbrt(-{cube})", precision=precision) == -n
    assert evaluate_expression("factorial(cbrt(64))", precision=precision) == 24


def test_decimal_cube_root_scales_and_does_not_snap_neighbours() -> None:
    for exponent in (-999999999, -300, 300, 999999999):
        assert evaluate_expression(f"cbrt(1e{exponent})", precision=2) == Decimal(
            f"1e{exponent // 3}"
        )
    assert evaluate_expression("cbrt(-0.125)", precision=3) == Decimal("-0.5")
    assert evaluate_expression("floor(cbrt(63.999999999999))", precision=30) == 3
    assert evaluate_expression("ceil(cbrt(64.000000000001))", precision=30) == 5


@pytest.mark.parametrize("angle", [90, 270])
def test_decimal_degree_poles_at_every_precision(angle: int) -> None:
    for precision in range(2, MAX_DECIMAL_PRECISION + 1):
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(
                f"tan({angle})", angle_unit="degrees", precision=precision
            )
        assert error.value.code == "tan_pole", precision


@pytest.mark.parametrize("precision", [2, 6, 15, 50, MAX_DECIMAL_PRECISION])
def test_exact_decimal_degree_quadrants(precision: int) -> None:
    for expression, expected in (
        ("sin(180)", 0),
        ("cos(90)", 0),
        ("tan(-360)", 0),
        ("sin(-270)", 1),
        ("cos(-180)", -1),
    ):
        assert evaluate_expression(
            expression, angle_unit="degrees", precision=precision
        ) == Decimal(expected)
    with pytest.raises(CalculatorError) as error:
        evaluate_for_display("1/cos(90)", angle_unit="degrees", precision=precision)
    assert error.value.code == "division_zero"


def test_degree_reduction_preserves_period_and_argument_limit() -> None:
    # 10**100 is exactly 280 modulo 360; converting the whole angle to
    # radians first loses the quadrant even at 50 significant digits.
    for name in ("sin", "cos", "tan"):
        assert evaluate_expression(
            f"{name}(1e100)", angle_unit="degrees", precision=50
        ) == evaluate_expression(f"{name}(280)", angle_unit="degrees", precision=50)
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("sin(1e999999999)", angle_unit="degrees", precision=50)
    assert error.value.code == "trig_precision"


def test_tangent_rounds_after_division() -> None:
    # The six-digit sine and cosine give -9.28056 when rounded separately.
    actual = evaluate_expression("tan(-83.85)", angle_unit="degrees", precision=6)
    assert actual == Decimal("-9.28058")


def test_float_degree_display_uses_original_angle_but_raw_stays_binary64() -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_for_display("tan(990)", angle_unit="degrees")
    assert error.value.code == "tan_pole"
    assert evaluate_expression("tan(990)", angle_unit="degrees") == math.tan(
        math.radians(990)
    )
    assert evaluate_for_display("tan(89.99999)", angle_unit="degrees") > 0  # type: ignore[operator]
    assert evaluate_for_display("tan(90.00001)", angle_unit="degrees") < 0  # type: ignore[operator]


@pytest.mark.parametrize("precision", [2, 6, 50, MAX_DECIMAL_PRECISION])
def test_identical_samples_keep_their_value_and_zero_spread(precision: int) -> None:
    value = "9" * precision
    for name in ("mean", "median", "variance", "stdev"):
        expected = Decimal(value) if name in ("mean", "median") else Decimal(0)
        assert (
            evaluate_expression(f"{name}({value}, {value})", precision=precision)
            == expected
        )


def test_spread_is_independent_of_a_large_common_offset() -> None:
    assert evaluate_expression("variance(10, 11)", precision=2) == Decimal("0.5")
    assert evaluate_expression("stdev(999998, 999999)", precision=6) == Decimal(
        "0.707107"
    )
    assert evaluate_expression("variance(1e16, 10000000000000002)") == 2.0
    assert evaluate_expression("variance(0.1, 0.1, 0.1)") == 0.0
    assert evaluate_expression("mean(1e16, 1, -1e16)") == 1 / 3


def test_statistics_preserve_extreme_values_without_expanding_exponents() -> None:
    assert evaluate_expression("mean(1e308, 1e308)") == Decimal("1e308")
    assert evaluate_expression("mean(9e999999999, 9e999999999)") == Decimal(
        "9e999999999"
    )
    assert evaluate_expression("mean(1e600, 1, -1e600)", precision=6) == Decimal(
        "0.333333"
    )
    assert evaluate_expression("variance(0, 1e-200)") == Decimal("5e-401")
    # The variance is out of range, but its square root still fits.
    assert evaluate_expression("stdev(0, 1e999999999)", precision=6) == Decimal(
        "7.07107e999999998"
    )
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("variance(0, 1e-999999999)")
    assert error.value.code == "underflow"


@pytest.mark.parametrize("minus", ["−", "–"])
def test_exponent_accepts_the_same_minus_signs_as_subtraction(minus: str) -> None:
    assert evaluate_expression(f"2e{minus}3") == 0.002
    assert evaluate_expression(f"٢,٥E{minus}３", "comma", precision=8) == Decimal(
        "0.0025"
    )
    assert parse_number(f"2e{minus}3", precision=8) == Decimal("0.002")
    assert evaluate_expression(f"2e {minus} 3") == 2 * math.e - 3
    assert tokenize(f"2e{minus}3 + 4")[1].position == 5


def test_mixed_alphanumeric_names_take_priority_only_when_bound() -> None:
    session = CalculatorSession()
    session.evaluate("x = 3")
    session.evaluate("y = 4")
    assert session.evaluate("x2y") == 24
    assert session.evaluate("x2y = 17") == 17
    assert session.evaluate("X2Y") == 17
    assert session.evaluate("x2y = x2y + 1") == 18
    assert session.evaluate("2x2y") == 36
    assert session.evaluate("x 2 y") == 24
    assert session.evaluate("İ2b3 = 7") == 7
    assert session.evaluate("i\u03072B3") == 7
    assert evaluate_expression("x2e3", names={"x": 4, "x2e3": 11}) == 11
    assert evaluate_expression("x2e3", names={"x": 4}) == 8000


def test_decimal_operand_overflow_is_a_positioned_calculator_error() -> None:
    huge = Decimal("9.99e999999999")
    for source in ("  9.99e999999999", "  x"):
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(source, precision=2, names={"x": huge})
        assert error.value.code == "overflow"
        assert error.value.position == 2
    with pytest.raises(CalculatorError) as error:
        eval_rpn([huge], precision=2)
    assert error.value.code == "overflow"
    assert error.value.position is None
    assert evaluate_expression("9.99e999999999", precision=3) == huge


def test_rounding_a_nonzero_named_operand_to_zero_reports_underflow() -> None:
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("1 + x", precision=2, names={"x": Decimal("1e-1000000100")})
    assert error.value.code == "underflow"
    assert error.value.position == 4


def test_rounding_overflow_does_not_abort_batch_or_change_session_state() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--json", "--precision", "2", "-"],
        stdin=StringIO("x = 7\nx = 9.99e999999999\nans + x\n"),
        stdout=stdout,
        stderr=stderr,
    )
    first, failure, last = map(json.loads, stdout.getvalue().splitlines())
    assert status == 1 and stderr.getvalue() == ""
    assert first["result"] == 7
    assert failure["line"] == 2 and failure["ok"] is False
    assert failure["error"]["code"] == "overflow"
    assert failure["error"]["position"] == 4
    assert last["line"] == 3 and last["result"] == 14
