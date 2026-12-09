"""Differential tests against CPython's own arithmetic.

`eval` is used deliberately here as an oracle, but only on expression strings
this file generates itself from fixed random seeds — machine-made input, never
user input. Expressions mix grouped and ungrouped operations to exercise precedence and
associativity, and any change that lets an exception outside the documented
`ValueError` family escape shows up as a leak.

A handful of oracle outcomes map to an expected `ValueError` on the
calculator side: `ZeroDivisionError` / `OverflowError` from CPython,
a `complex` result from a negative base with a fractional exponent,
results that overflowed to inf, and operations CPython silently underflows
to `0.0` (which the calculator reports as `underflow`).
"""

import math
import random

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


def _evaluate(src: str) -> float:
    return evaluate_expression(src, _PYTHON_NUMBERS)


def _allow_underflow_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore CPython's silent underflow-to-zero in the operator table only."""
    import operator

    import faridasadov_calculator.core as core

    def raw_divide(a: float, b: float) -> float:
        if b == 0:
            raise CalculatorError("division_zero")
        return core._checked(a / b)

    def raw_power(a: float, b: float) -> float:
        try:
            result = a**b
        except OverflowError:
            raise CalculatorError("overflow") from None
        except ZeroDivisionError:
            raise CalculatorError("zero_power") from None
        if isinstance(result, complex):
            raise CalculatorError("complex_power")  # noqa: TRY004
        return core._checked(result)

    monkeypatch.setitem(
        core._OPERATORS, "*", lambda a, b: core._checked(operator.mul(a, b))
    )
    monkeypatch.setitem(core._OPERATORS, "/", raw_divide)
    monkeypatch.setitem(core._OPERATORS, "**", raw_power)
    monkeypatch.setitem(core._FUNCTIONS, "exp", math.exp)


def test_matches_python_eval_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every generated expression equals Python's result, or stops at underflow."""
    rng = random.Random(_SEED_ORACLE)
    for _ in range(_CASES):
        src = _expression(rng)
        try:
            expected = eval(src)
        except (ArithmeticError, ValueError):
            # Overflow, zero division, or a negative base with a fractional
            # exponent: the calculator must report its own ValueError.
            with pytest.raises(ValueError):
                _evaluate(src)
            continue
        if isinstance(expected, complex) or not math.isfinite(expected):
            with pytest.raises(ValueError):
                _evaluate(src)
            continue
        try:
            actual = _evaluate(src)
        except CalculatorError as error:
            # An intermediate result (e.g. 9.975 ** -1e65) underflowing to 0.0
            # aborts evaluation instead of continuing with a rounded zero.
            # With only that guard lifted, CPython's exact result must return.
            assert error.code == "underflow", src
            with monkeypatch.context() as relaxed:
                _allow_underflow_to_zero(relaxed)
                assert _evaluate(src) == expected, src
            continue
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
        assert math.isfinite(result), src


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
        assert math.isfinite(result), src
