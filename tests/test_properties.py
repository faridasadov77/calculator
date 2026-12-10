"""Small property-based checks for arithmetic identities."""

from hypothesis import given
from hypothesis import strategies as st

from faridasadov_calculator import evaluate_expression


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_adding_zero_preserves_integer_value(value: int) -> None:
    assert evaluate_expression(f"({value}) + 0") == evaluate_expression(str(value))


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_multiplication_by_one_preserves_integer_value(value: int) -> None:
    assert evaluate_expression(f"({value}) * 1") == evaluate_expression(str(value))


@given(st.integers(min_value=-(10**6), max_value=10**6))
def test_parentheses_preserve_integer_expression(value: int) -> None:
    assert evaluate_expression(f"(({value}))") == value
