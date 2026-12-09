"""Deterministic fuzz tests across all number styles.

``test_oracle.py`` already fuzzes the default (AUTO) style with random junk
and near-valid mutations. These tests extend that coverage to the fixed
styles (where the separator policy differs) and to structured mutations of
valid expressions, using fixed seeds so failures are reproducible without
adding a fuzzing dependency.
"""

import math
import random

import pytest

from faridasadov_calculator import NumberStyle, evaluate_expression

_STYLES = (NumberStyle.AUTO, NumberStyle.DECIMAL_POINT, NumberStyle.DECIMAL_COMMA)
_SEED = 20261209
_CASES = 1500


def test_garbage_inputs_never_leak_other_exceptions_in_any_style() -> None:
    """Random junk must raise only ValueError — or return a finite float."""
    rng = random.Random(_SEED)
    alphabet = "0123456789+-*/().,^% eEpPsqrtsinco tanlogİ\n\t@#?_&:;'\"`~√²١٩"
    for _ in range(_CASES):
        src = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        for style in _STYLES:
            try:
                result = evaluate_expression(src, style)
            except ValueError:
                continue
            assert math.isfinite(result), (src, style)


def test_mutated_valid_expressions_never_leak_other_exceptions() -> None:
    """Single-character mutations of valid expressions stay in the family."""
    rng = random.Random(_SEED + 1)
    seeds = [
        "2 + 3 * 4",
        "(5 + 3) * 2 ** 2",
        "sqrt(25) + log(100)",
        "sin(pi / 2) + 2,5e-3",
        "2pi + 1,5 * (3 - 1)",
        "-2 ** 2 + 5 % 3",
    ]
    mutations = ("@", ")", "(", ",", ".", "*", " ", "e", "x", "9", "-", "+", "/", "^")
    for _ in range(_CASES):
        src = rng.choice(seeds)
        pos = rng.randrange(len(src) + 1)
        src = src[:pos] + rng.choice(mutations) + src[pos:]
        for style in _STYLES:
            try:
                result = evaluate_expression(src, style)
            except ValueError:
                continue
            assert math.isfinite(result), (src, style)


def test_truncated_expressions_never_leak_other_exceptions() -> None:
    """Every prefix of a valid expression is safe to evaluate."""
    seeds = [
        "sqrt(25) + log(100)",
        "sin(pi / 2) * 2,5e-3",
        "(5 + 3) * 2 ** 2 - 1",
    ]
    for seed in seeds:
        for end in range(len(seed) + 1):
            src = seed[:end]
            for style in _STYLES:
                try:
                    result = evaluate_expression(src, style)
                except ValueError:
                    continue
                assert math.isfinite(result), (src, style)


def test_replacing_math_errors_uses_our_own_domain_message() -> None:
    """A math-module error must never surface with CPython's default text."""
    import faridasadov_calculator.core as core

    saved = dict(core.FUNCTIONS)
    try:
        for name in ("asin", "acos", "sqrt", "log", "ln"):
            core.FUNCTIONS[name] = _raise_new_314_math_error
        for expression in ("asin(2)", "acos(-2)", "sqrt(-1)", "log(0)", "ln(-1)"):
            with pytest.raises(ValueError) as excinfo:
                evaluate_expression(expression)
            assert str(excinfo.value) == "Fonksiyonun tanım kümesi dışında"
    finally:
        core.FUNCTIONS.clear()
        core.FUNCTIONS.update(saved)


def _raise_new_314_math_error(_value: float) -> float:
    # CPython 3.14 changed asin/acos' message away from "math domain error";
    # neither wording may reach a user.
    raise ValueError("expected a number in range from -1 up to 1, got 2.0")


@pytest.mark.parametrize("style", _STYLES)
def test_deeply_nested_parentheses_do_not_recurse(style: NumberStyle) -> None:
    """Nesting depth is handled iteratively, not via Python recursion."""
    expr = "(" * 500 + "1" + ")" * 500
    assert evaluate_expression(expr, style) == 1.0
    with pytest.raises(ValueError):
        evaluate_expression("(" * 500 + "1", style)
    with pytest.raises(ValueError):
        evaluate_expression("1" + ")" * 500, style)
