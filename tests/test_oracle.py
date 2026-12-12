"""Differential tests against CPython's own arithmetic.

`eval` is used deliberately here as an oracle, but only on expression strings
this file generates itself from fixed random seeds — machine-made input, never
user input. Expressions mix grouped and ungrouped operations to exercise precedence and
associativity, and any change that lets an exception outside the documented
`ValueError` family escape shows up as a leak.

A handful of oracle outcomes map to an expected `ValueError` on the
calculator side: `ZeroDivisionError` / `OverflowError` from CPython,
a `complex` result from a negative base with a fractional exponent,
results that overflowed to inf. When CPython silently underflows to `0.0`,
the calculator retains the nonzero Decimal result instead.

Where CPython's binary64 arithmetic is not an authority — high-precision
trigonometry, complex principal values, and range-boundary inputs —
`test_oracle_references.py` differentially tests against mpmath instead.
"""

import math
import random
from decimal import Decimal
from fractions import Fraction

import pytest

from faridasadov_calculator import CalculatorError, NumberStyle, evaluate_expression

_OPS = ("+", "-", "*", "/", "**")
_SEED_ORACLE = 20261208
_SEED_GARBAGE = 4242
_CASES = 2000


def _expression(rng: random.Random, depth: int = 0) -> str:
    """Build a mix of grouped and ungrouped float expressions."""
    if depth >= 4 or rng.random() < 0.3:
        return repr(round(rng.uniform(-100, 100), 3))
    left = _expression(rng, depth + 1)
    op = rng.choice(_OPS)
    right = _expression(rng, depth + 1)
    expr = f"{left} {op} {right}"
    if rng.random() < 0.3:
        expr = f"({expr})"
        if rng.random() < 0.3:
            expr = f"-{expr}"
    return expr


# The generator writes literals with Python's repr, i.e. a decimal point.
# Declaring that locale explicitly keeps "12.345" a decimal instead of an
# ambiguous literal; the default AUTO style would reject it by design.
_PYTHON_NUMBERS = NumberStyle.DECIMAL_POINT


def _evaluate(src: str) -> float | Decimal:
    return evaluate_expression(src, _PYTHON_NUMBERS)  # type: ignore[return-value]


def _fraction_from_decimal(value: Decimal) -> Fraction:
    """Convert a Decimal tuple to a Fraction without int/string shortcuts."""
    sign, digits, exponent = value.as_tuple()
    assert isinstance(exponent, int)
    coefficient = 0
    for digit in digits:
        coefficient = coefficient * 10 + digit
    if sign:
        coefficient = -coefficient
    if exponent >= 0:
        return Fraction(coefficient * 10**exponent)
    return Fraction(coefficient, 10 ** (-exponent))


def _fraction_modulo(a: Decimal, b: Decimal) -> Fraction:
    """Compute the exact Python-style remainder using rational arithmetic."""
    dividend = _fraction_from_decimal(a)
    divisor = _fraction_from_decimal(b)
    return dividend - (dividend // divisor) * divisor


@pytest.mark.parametrize(
    ("left", "right"),
    [
        # Exercise the direct exact construction above its 4,300-digit limit.
        ("123.456", "-7e5000"),
        # Exercise the large exponent-gap q=-1 path and its sign mirror.
        ("123.456", "-7e15000"),
        ("-123.456", "7e15000"),
        # The same wide-gap branch should return the dividend when q is zero.
        ("1.25", "1e15000"),
        # The opposite exponent ordering uses modular exponentiation for q≫1.
        ("1e15000", "-7"),
    ],
)
def test_decimal_modulo_matches_exact_fraction_oracle(left: str, right: str) -> None:
    """Decimal modulo stays exact across wide exponent gaps and quotient sizes."""
    actual = evaluate_expression(f"({left}) % ({right})", _PYTHON_NUMBERS, precision=50)
    assert isinstance(actual, Decimal)
    matches_reference = _fraction_from_decimal(actual) == _fraction_modulo(
        Decimal(left), Decimal(right)
    )
    assert matches_reference, f"Decimal modulo diverged for {left} % {right}"


def test_matches_python_eval_oracle() -> None:
    """Normal float results match Python; Decimal preserves float extremes."""
    rng = random.Random(_SEED_ORACLE)
    for _ in range(_CASES):
        src = _expression(rng)
        try:
            expected = eval(src)
        except (ArithmeticError, ValueError):
            try:
                actual = _evaluate(src)
            except ValueError:
                continue
            # Python may report zero division/overflow only because an
            # intermediate float rounded to zero or infinity. The calculator
            # retains that nonzero finite result as Decimal.
            assert isinstance(actual, Decimal) and actual.is_finite(), src
            continue
        if isinstance(expected, complex):
            with pytest.raises(ValueError):
                _evaluate(src)
            continue
        if not math.isfinite(expected):
            actual = _evaluate(src)
            assert isinstance(actual, Decimal) and actual.is_finite(), src
            continue
        try:
            actual = _evaluate(src)
        except CalculatorError as error:
            # Extremely large intermediate exponents can exceed the configured
            # Decimal range even when later float operations would cancel them.
            # Those cases are outside this normal-range differential oracle.
            assert error.code in {"underflow", "overflow"}, src
            continue
        if isinstance(actual, Decimal):
            if expected == 0.0 and actual != 0:
                # CPython rounded a nonzero result to zero; Decimal preserves it.
                continue
            # Compare the nearest binary64 value when both results are in the
            # normal range; Decimal's extra precision is intentional.
            assert float(actual) == pytest.approx(expected, rel=1e-12, abs=1e-12), src
        else:
            assert actual == expected, src


def test_garbage_inputs_never_leak_other_exceptions() -> None:
    """Random junk must raise only ValueError — or return a finite float."""
    rng = random.Random(_SEED_GARBAGE)
    alphabet = "0123456789+-*/().,^% eEpPsqrtsinco tanlogİ\n\t@#?_&:;'\"`~√²١٩"
    for _ in range(_CASES):
        src = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        try:
            result = _evaluate(src)
        except ValueError:
            continue
        assert (
            result.is_finite() if isinstance(result, Decimal) else math.isfinite(result)
        ), src


@pytest.mark.parametrize(
    "src",
    [
        "2 + 3 * 4",
        "20 - 5 - 3",
        "24 / 4 / 2",
        "2 ** 3 ** 2",
        "-2 ** 2",
        "2 ** -2",
        "(2 + 3) * 4",
    ],
)
def test_precedence_and_associativity(src: str) -> None:
    assert _evaluate(src) == eval(src)


def test_near_valid_inputs_never_leak_other_exceptions() -> None:
    rng = random.Random(_SEED_GARBAGE)
    for _ in range(_CASES):
        src = _expression(rng)
        pos = rng.randrange(len(src) + 1)
        src = src[:pos] + rng.choice(("@", ")", "(", ",", "*", " ")) + src[pos:]
        try:
            result = _evaluate(src)
        except ValueError:
            continue
        assert (
            result.is_finite() if isinstance(result, Decimal) else math.isfinite(result)
        ), src
