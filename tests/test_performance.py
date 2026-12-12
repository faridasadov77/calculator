"""Non-timing-sensitive performance smoke cases.

These guard against accidental algorithmic regressions without brittle wall-clock
thresholds; run with `python -m pytest tests/test_performance.py`.
"""

from faridasadov_calculator import evaluate_expression


def test_ten_thousand_term_expression() -> None:
    expression = "+".join(["1"] * 10_000)
    assert evaluate_expression(expression, max_operations=9_999) == 10_000


def test_deeply_nested_parentheses() -> None:
    expression = "(" * 500 + "7" + ")" * 500
    assert evaluate_expression(expression, max_operations=0) == 7


def test_batch_of_independent_expressions() -> None:
    assert sum(evaluate_expression("sin(pi/2)+1") for _ in range(250)) == 500  # type: ignore[misc]
