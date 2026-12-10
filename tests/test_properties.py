"""Bounded property-based checks for generated arithmetic expressions."""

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


_atom = st.integers(min_value=-4, max_value=4).map(str)
_power = st.tuples(
    st.integers(min_value=-3, max_value=3), st.integers(min_value=0, max_value=4)
).map(lambda pair: f"({pair[0]})**{pair[1]}")
_leaf = st.one_of(_atom, _power)


def _combine(children: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    binary = st.tuples(
        children,
        st.sampled_from(("+", "-", "*")),
        children,
    ).map(lambda parts: f"({parts[0]} {parts[1]} {parts[2]})")
    unary = children.map(lambda child: f"-({child})")
    parenthesized = children.map(lambda child: f"(({child}))")
    functions = st.tuples(children, children).flatmap(
        lambda args: st.sampled_from(
            [
                f"abs({args[0]})",
                f"min({args[0]}, {args[1]})",
                f"max({args[0]}, {args[1]})",
                f"hypot({args[0]}, {args[1]})",
            ]
        )
    )
    return st.one_of(binary, unary, parenthesized, functions)


_expression = st.recursive(_leaf, _combine, max_leaves=8)


@given(_expression)
def test_generated_nested_expressions_are_stable_under_grouping(
    expression: str,
) -> None:
    """Exercise nested unary, precedence, exponentiation, and function parsing."""
    result = evaluate_expression(expression)
    assert evaluate_expression(f"({expression})") == result
    assert evaluate_expression(f"({expression}) + 0") == result


@given(
    st.integers(min_value=0, max_value=10_000),
    st.integers(min_value=0, max_value=99),
)
def test_decimal_point_and_comma_styles_agree(whole: int, fraction: int) -> None:
    point = f"{whole}.{fraction:02d}"
    comma = f"{whole},{fraction:02d}"
    assert evaluate_expression(point, style="point") == evaluate_expression(
        comma, style="comma"
    )
