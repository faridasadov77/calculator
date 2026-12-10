"""Regression tests for opt-in evaluation resource limits."""

import pytest

from faridasadov_calculator import CalculatorError, evaluate_expression


def test_operation_budget_allows_exact_budget() -> None:
    assert evaluate_expression("1+2*3", max_operations=2) == 7


def test_operation_budget_rejects_next_operation() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("1+2*3", max_operations=1)
    assert caught.value.code == "resource_limit"
    assert caught.value.details["limit"] == 1


@pytest.mark.parametrize("limit", [-1, True, 1.5])
def test_operation_budget_must_be_nonnegative_integer_or_none(limit: object) -> None:
    with pytest.raises(ValueError, match="max_operations"):
        evaluate_expression("1+1", max_operations=limit)  # type: ignore[arg-type]


def test_operation_budget_can_be_zero_for_literal() -> None:
    assert evaluate_expression("42", max_operations=0) == 42


def test_zero_budget_rejects_arithmetic() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("1+1", max_operations=0)
    assert caught.value.code == "resource_limit"
