"""Tests for the safe SymPy-backed symbolic calculator."""

from __future__ import annotations

import importlib
import json
import sys
from decimal import Decimal
from fractions import Fraction
from io import StringIO
from types import SimpleNamespace
from typing import Any, Callable, cast

import pytest
import sympy
from prompt_toolkit.formatted_text import FormattedText

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    NumberStyle,
    SymbolicSession,
    evaluate_symbolic,
    format_symbolic_latex,
    format_symbolic_result,
    parse_symbolic,
    symbolic_json_result,
    symbolic_operation,
)
from faridasadov_calculator import cas as cas_module
from faridasadov_calculator import cli as cli_module
from faridasadov_calculator.cas import (
    _CAS_FUNCTION_NAMES,
    MAX_CAS_EXPRESSION_LENGTH,
    MAX_CAS_MATRIX_DIMENSION,
    MAX_CAS_RESULT_LENGTH,
    _check_result_size,
    _exact_number,
    _function_registry,
    _integer_digit_count,
    _matrix,
    _matrix_rows,
    _normalise_assumptions,
    _normalise_names,
    _split_top_level,
    _symbol,
    _to_cas_rpn,
    parse_latex,
)
from faridasadov_calculator.cli import run
from faridasadov_calculator.core import Token, TokenType


def _run_cli(*arguments: str, input_text: str = "") -> tuple[int, str, str]:
    stdout = StringIO()
    stderr = StringIO()
    status = run(
        ["--language", "en", *arguments],
        stdin=StringIO(input_text),
        stdout=stdout,
        stderr=stderr,
    )
    return status, stdout.getvalue(), stderr.getvalue()


def _assert_code(expression: str, code: str) -> None:
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic(expression)
    assert caught.value.code == code


def test_exact_rational_and_decimal_parsing() -> None:
    assert parse_symbolic("1/3 + 0.1") == sympy.Rational(13, 30)
    assert parse_symbolic("50%") == sympy.Rational(1, 2)
    assert parse_symbolic("5 % 2") == 1
    assert parse_symbolic("2x_1 + 3α") == 2 * sympy.Symbol("x_1") + 3 * sympy.Symbol(
        "α"
    )
    assert parse_symbolic("rate + 1", names={"rate": Decimal("0.1")}) == sympy.Rational(
        11, 10
    )
    assert parse_symbolic("rate", names={"rate": Fraction(2, 7)}) == sympy.Rational(
        2, 7
    )


def test_allowlisted_function_registry_is_complete() -> None:
    registry = _function_registry(sympy)
    assert not (_CAS_FUNCTION_NAMES - registry.keys())
    assert parse_symbolic("gamma(3)") == 2
    assert parse_symbolic("besselj(0, 0)") == 1
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("sin(1, 2)")
    assert caught.value.code == "cas_function_arguments"


def test_parser_never_evaluates_python_or_attribute_access() -> None:
    for expression in (
        "__import__(x)",
        "x.__class__",
        "open(1).read()",
        "x = __import__(x)",
    ):
        with pytest.raises(CalculatorError):
            parse_symbolic(expression)
    # Function-looking unknown names remain ordinary symbols/products; they
    # are never resolved from Python globals or executed as calls.
    assert parse_symbolic("open(1)") == sympy.Symbol("open")


def test_assumptions_and_public_names_are_validated() -> None:
    real_x = parse_symbolic("sqrt(x^2)", assumptions={"x": {"real": True}})
    assert real_x == sympy.Abs(sympy.Symbol("x", real=True))
    assert parse_symbolic("x + 1", names={"x": 4}) == 5
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("x", assumptions={"x": {"python": True}})
    assert caught.value.code == "cas_invalid_assumptions"
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("x", names={"sin": 1})
    assert caught.value.code == "cas_reserved_name"


def test_symbolic_operations_cover_algebra_and_calculus() -> None:
    assert symbolic_operation("sin(x)^2 + cos(x)^2") == 1
    assert symbolic_operation("(x + 1)^2", "expand") == x_squared_plus_two_x_plus_one()
    assert symbolic_operation("x^2 - 1", "factor") == (sympy.Symbol("x") - 1) * (
        sympy.Symbol("x") + 1
    )
    x = sympy.Symbol("x")
    assert symbolic_operation("sin(x)*exp(x)", "differentiate") == (
        sympy.exp(x) * sympy.sin(x) + sympy.exp(x) * sympy.cos(x)
    )
    assert symbolic_operation("x*y^3", "differentiate", variable="y", order=2) == (
        6 * sympy.Symbol("x") * sympy.Symbol("y")
    )
    assert symbolic_operation("x^2", "integrate") == sympy.Symbol("x") ** 3 / 3
    assert symbolic_operation("x^2 + 2 = 11", "solve") == [-3, 3]
    assert symbolic_operation("sin(x)/x", "limit") == 1
    assert str(symbolic_operation("exp(x)", "series", order=5)).endswith("O(x**5)")
    assert evaluate_symbolic("sqrt(2)") == sympy.sqrt(2)


def test_rational_integration_rejects_sympys_spurious_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")
    integrand = 1 / (1 + x**8)
    results: list[Any] = []
    original_integrate = cas_module._integrate_with_fallback

    def capture_result(sympy_module: Any, *arguments: Any) -> Any:
        result = original_integrate(sympy_module, *arguments)
        results.append(result)
        return result

    monkeypatch.setattr(cas_module, "_integrate_with_fallback", capture_result)
    status, output, error = _run_cli("--integrate", "-e", "1/(1+x**8)")

    assert status == 0 and output.startswith("Result: ") and not error
    assert output.strip() != "Result: 0"
    assert len(results) == 1
    assert sympy.simplify(sympy.diff(results[0], x) - integrand) == 0


def test_integrate_zero_fallback_is_used_by_api_and_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")
    monkeypatch.setattr(sympy, "integrate", lambda *_args: sympy.S.Zero)

    expected = x**2 / 2
    assert symbolic_operation("x", "integrate") == expected
    assert parse_symbolic("integrate(x,x)") == expected
    assert parse_symbolic("integrate(x,(x,0,1))") == sympy.Rational(1, 2)

    status, output, error = _run_cli("--integrate", "-e", "x")
    assert status == 0 and output.strip() == "Result: x^2/2" and not error


def test_integrate_fallback_supports_definite_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")
    monkeypatch.setattr(sympy, "integrate", lambda *_args: sympy.S.Zero)
    monkeypatch.setattr(
        cas_module,
        "_heurisch_antiderivative",
        lambda _sympy, _expression, variable: variable**2 / 2,
    )

    assert cas_module._integrate_with_fallback(sympy, x, (x, 0, 1)) == sympy.Rational(
        1, 2
    )


@pytest.mark.parametrize("candidate", [None, sympy.S.Zero])
def test_integrate_fallback_keeps_unverified_results_unevaluated(
    candidate: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    x = sympy.Symbol("x")
    monkeypatch.setattr(sympy, "integrate", lambda *_args: sympy.S.Zero)
    monkeypatch.setattr(
        cas_module, "_heurisch_antiderivative", lambda *_args: candidate
    )

    assert cas_module._integrate_with_fallback(sympy, x, x) == sympy.Integral(x, x)


def test_integrate_fallback_keeps_unevaluated_integral_on_sympy_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")
    monkeypatch.setattr(sympy, "integrate", lambda *_args: sympy.S.Zero)

    def fail_heuristic(*_args: Any) -> Any:
        raise RuntimeError("heuristic integration failed")

    monkeypatch.setattr(cas_module, "_heurisch_antiderivative", fail_heuristic)
    assert cas_module._integrate_with_fallback(sympy, x, x) == sympy.Integral(x, x)


def test_integrate_fallback_ignores_unsupported_zero_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x, y = sympy.symbols("x y")
    matrix = sympy.ImmutableMatrix([[1]])
    monkeypatch.setattr(sympy, "integrate", lambda *_args: sympy.S.Zero)

    for arguments in (
        (sympy.S.Zero, x),
        (sympy.true, x),
        (matrix, x),
        (x,),
        (x, x, y),
        (x, "not-a-variable"),
    ):
        assert cas_module._integrate_with_fallback(sympy, *arguments) == 0


def x_squared_plus_two_x_plus_one() -> sympy.Expr:
    x = sympy.Symbol("x")
    return x**2 + 2 * x + 1


def test_symbolic_analysis_reports_useful_properties() -> None:
    analysis = symbolic_operation("x^2", "analyze")
    x = sympy.Symbol("x")
    assert analysis["expression"] == x**2
    assert analysis["simplified"] == x**2
    assert analysis["expanded"] == x**2
    assert analysis["factored"] == x**2
    assert analysis["variables"] == (x,)
    assert "approximation" not in analysis
    assert analysis["derivatives"]["x"] == 2 * x
    assert analysis["integrals"]["x"] == x**3 / 3
    assert analysis["solutions"] == [0]
    assert analysis["series"] == sympy.series(x**2, x, 0, 6)

    sin_analysis = symbolic_operation("sin(x)", "analyze")
    assert sin_analysis["series"] == sympy.series(sympy.sin(x), x, 0, 6)


def test_symbolic_session_query_forwards_context() -> None:
    session = SymbolicSession(style="comma", unit_prefixes=True)
    session.evaluate("a = 2")
    analysis = session.evaluate("a + 1?")
    assert analysis["expression"] == 3
    assert analysis["variables"] == ()

    analysis = session.evaluate("1,5?")
    assert analysis["expression"] == sympy.Rational(3, 2)

    analysis = session.evaluate("2k?")
    assert analysis["expression"] == 2000

    assumed = SymbolicSession(assumptions={"x": {"positive": True}})
    analysis = assumed.evaluate("sqrt(x^2)?")
    assert analysis["simplified"] == sympy.Symbol("x", positive=True)

    limited = SymbolicSession()
    with pytest.raises(CalculatorError) as caught:
        limited.evaluate("x+1?", max_operations=0)
    assert caught.value.code == "resource_limit"

    with pytest.raises(CalculatorError) as caught:
        limited.evaluate("f(x) := x+1", max_operations=0)
    assert caught.value.code == "resource_limit"


def test_matrix_literals_and_matrix_functions_are_exact() -> None:
    matrix = parse_symbolic("((1,2),(3,4))")
    assert matrix == sympy.ImmutableMatrix([[1, 2], [3, 4]])
    assert parse_symbolic("((1,2),(3,4))^2") == sympy.ImmutableMatrix(
        [[7, 10], [15, 22]]
    )
    assert symbolic_operation("det(((1,2),(3,4)))") == -2
    assert symbolic_operation("trace(((1,2),(3,4)))") == 5
    assert parse_symbolic("((1,5;2,5),(3,5;4,5))", "comma") == sympy.ImmutableMatrix(
        [
            [sympy.Rational(3, 2), sympy.Rational(5, 2)],
            [sympy.Rational(7, 2), sympy.Rational(9, 2)],
        ]
    )
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("((1,2),(3,4,5))")
    assert caught.value.code == "cas_matrix_shape"


def test_matrix_cells_and_outer_operations_share_one_budget() -> None:
    expression = "((1+2,3+4),(5+6,7+8))"
    for source, limit in (
        (expression, 1),
        (expression, 3),
        (f"det({expression})", 4),
        (f"{expression} + {expression}", 8),
    ):
        with pytest.raises(CalculatorError) as error:
            parse_symbolic(source, max_operations=limit)
        assert error.value.code == "resource_limit"
        assert error.value.details == {"limit": limit}

    expected = sympy.ImmutableMatrix([[3, 7], [11, 15]])
    assert parse_symbolic(expression, max_operations=4) == expected
    assert parse_symbolic("((3,7),(11,15))", max_operations=0) == expected
    assert parse_symbolic(f"det({expression})", max_operations=5) == -32
    assert (
        parse_symbolic(f"{expression} + {expression}", max_operations=9) == 2 * expected
    )


def test_nested_matrix_cell_is_charged_exactly_once() -> None:
    source = "trace(((det(((1+2,0),(0,1))),0),(0,5)))"
    with pytest.raises(CalculatorError) as error:
        parse_symbolic(source, max_operations=2)
    assert error.value.code == "resource_limit"
    assert parse_symbolic(source, max_operations=3) == 8


def test_symbolic_session_assignments_ans_and_failed_line_isolation() -> None:
    session = SymbolicSession()
    assert session.evaluate("third = 1/3") == sympy.Rational(1, 3)
    assert session.last_assignment == "third"
    assert session.evaluate("2*third + ans") == 1
    assert session.ans == 1
    with pytest.raises(CalculatorError):
        session.evaluate("third = sqrt(-1) +")
    assert session.variables["third"] == sympy.Rational(1, 3)
    assert session.ans == 1
    session.reset()
    assert not session.variables
    assert session.ans is None


def test_result_rendering_keeps_exact_text_and_optional_approximation() -> None:
    rational = sympy.Rational(13, 30)
    assert format_symbolic_result(rational) == "13/30"
    assert format_symbolic_result(sympy.I) == "i"
    assert format_symbolic_result(sympy.sqrt(2)).startswith("sqrt(2) ≈ ")
    assert "≈" not in format_symbolic_result(sympy.Float("2.5", 30))
    payload = symbolic_json_result(sympy.pi + sympy.Rational(1, 3))
    assert payload["result"] == "1/3 + pi"
    assert payload["approx"]
    assert format_symbolic_latex(sympy.Symbol("x") ** 2) == "x^{2}"


def test_symbolic_resource_limits_apply_before_large_results() -> None:
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("1e21000")
    assert caught.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("2^100000")
    assert caught.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("expand((x+y)^1000)")
    assert caught.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("x + y", max_operations=0)
    assert caught.value.code == "resource_limit"
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("x" * (MAX_CAS_EXPRESSION_LENGTH + 1))
    assert caught.value.code == "cas_limit"
    symbols = [f"q{chr(97 + index // 26)}{chr(97 + index % 26)}" for index in range(65)]
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("+".join(symbols))
    assert caught.value.code == "cas_limit"
    assert MAX_CAS_MATRIX_DIMENSION == 32
    assert MAX_CAS_RESULT_LENGTH == 20_000


def test_cli_cas_single_expression_json_latex_and_operation_flags() -> None:
    status, output, error = _run_cli("--cas", "-e", "1/3 + pi")
    assert status == 0
    assert output.startswith("Result: 1/3 + pi ≈ ")
    assert not error

    status, output, error = _run_cli("--cas", "--json", "-e", "1/3 + pi")
    record = json.loads(output)
    assert status == 0 and not error
    assert record["result"] == "1/3 + pi"
    assert record["approx"]

    status, output, error = _run_cli("--cas", "--json", "--latex", "-e", "x^2")
    record = json.loads(output)
    assert status == 0 and not error
    assert record["latex"] == "x^{2}"

    status, output, error = _run_cli(
        "--differentiate", "--wrt", "y", "--order", "2", "-e", "x*y^3"
    )
    assert status == 0 and output.strip() == "Result: 6*x*y" and not error

    status, output, error = _run_cli("--limit", "x", "0", "-e", "sin(x)/x")
    assert status == 0 and output.strip() == "Result: 1" and not error


def test_cli_cas_interactive_and_batch_sessions() -> None:
    status, output, error = _run_cli(
        "--cas", input_text="third = 1/3\n2*third + ans\nq\n"
    )
    assert status == 0 and not error
    assert "third = 1/3" in output
    assert "Result: 1" in output

    status, output, error = _run_cli(
        "--cas", "--json", "-", input_text="x^2 + 2 = 11\nthird=1/3\nx+1\n"
    )
    records = [json.loads(line) for line in output.splitlines()]
    assert status == 0 and not error
    assert [record["result"] for record in records] == [
        ["-3", "3"],
        "1/3",
        "x + 1",
    ]
    assert [record["line"] for record in records] == [1, 2, 3]
    assert records[1]["assignment"] == "third"

    status, output, error = _run_cli("--cas", "-", input_text="third=1/3\nx+1\n")
    assert status == 0 and not error
    assert "third = 1/3" in output
    assert "Result: x + 1" in output


def test_cli_json_batch_records_deep_latex_error_and_continues() -> None:
    deep_latex = "$" + "(" * 165 + "1" + ")" * 165 + "$"
    status, output, error = _run_cli(
        "--cas", "--json", "-", input_text=f"{deep_latex}\n2+3\n"
    )
    records = [json.loads(line) for line in output.splitlines()]

    assert status == 1
    assert records[0]["ok"] is False
    assert records[0]["line"] == 1
    assert records[0]["error"]["code"] == "invalid_expression"
    assert records[1]["ok"] is True
    assert records[1]["line"] == 2
    assert error == ""


def test_numeric_cli_default_remains_unchanged() -> None:
    status, output, error = _run_cli("-e", "2 + 3 * 4")
    assert status == 0 and output.strip() == "Result: 14" and not error


def test_internal_validation_and_exact_value_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import faridasadov_calculator.cas as cas

    with pytest.raises(CalculatorError) as caught:
        _normalise_assumptions(1)  # type: ignore[arg-type]
    assert caught.value.code == "cas_invalid_assumptions"
    for assumptions, code in (
        ({1: {}}, "cas_invalid_name"),
        ({"1x": {}}, "cas_invalid_name"),
        ({"x": []}, "cas_invalid_assumptions"),
        ({"x": {"python": True}}, "cas_invalid_assumptions"),
        ({"x": {"real": 1}}, "cas_invalid_assumptions"),
    ):
        with pytest.raises(CalculatorError) as caught:
            _normalise_assumptions(assumptions)  # type: ignore[arg-type]
        assert caught.value.code == code

    with pytest.raises(CalculatorError) as caught:
        _normalise_names([])  # type: ignore[arg-type]
    assert caught.value.code == "cas_invalid_names"
    for names, code in (
        ({1: 2}, "cas_invalid_name"),
        ({"bad name": 2}, "cas_invalid_name"),
        ({"pi": 2}, "cas_reserved_name"),
    ):
        with pytest.raises(CalculatorError) as caught:
            _normalise_names(names)  # type: ignore[arg-type]
        assert caught.value.code == code

    assert _integer_digit_count(0) == 1
    assert _integer_digit_count(1) == 1
    assert _integer_digit_count(-9) == 2
    assert _integer_digit_count(99) == 3
    assert _integer_digit_count(10**200) == 201
    assert _exact_number(sympy, Decimal("0")) == 0
    assert _exact_number(sympy, Decimal("1.25")) == sympy.Rational(5, 4)
    assert _exact_number(sympy, Fraction(2, 7)) == sympy.Rational(2, 7)
    assert _exact_number(sympy, 0) == 0
    assert _exact_number(sympy, 0.5) == sympy.Rational(1, 2)
    assert _exact_number(sympy, sympy.Symbol("x")) == sympy.Symbol("x")
    assert _exact_number(sympy, sympy.Matrix([[1]])) == sympy.ImmutableMatrix([[1]])
    for value in (
        True,
        Decimal("NaN"),
        Decimal("Infinity"),
        float("nan"),
        float("inf"),
        object(),
    ):
        with pytest.raises(CalculatorError) as caught:
            _exact_number(sympy, value)
        assert caught.value.code == "cas_invalid_value"

    monkeypatch.setattr(cas_module, "MAX_CAS_RESULT_LENGTH", 50)
    with pytest.raises(CalculatorError) as caught:
        _exact_number(sympy, Fraction(10**60, 3))
    assert caught.value.code == "cas_limit"
    monkeypatch.setattr(cas_module, "MAX_CAS_RESULT_LENGTH", 20_000)

    with pytest.raises(CalculatorError) as caught:
        _symbol(sympy, "x", {"x": {"integer": True, "real": False}}, {})
    assert caught.value.code == "cas_invalid_assumptions"
    cache: dict[str, Any] = {}
    assert _symbol(sympy, "x", {}, cache) is _symbol(sympy, "x", {}, cache)

    original_import = importlib.import_module

    def fail_sympy_import(name: str) -> Any:
        if name == "sympy":
            raise ImportError("deliberately unavailable")
        return original_import(name)

    monkeypatch.setattr(importlib, "import_module", fail_sympy_import)
    with pytest.raises(CalculatorError) as caught:
        cas._sympy()
    assert caught.value.code == "cas_unavailable"


def test_rpn_converter_rejects_malformed_internal_tokens() -> None:
    invalid_token_lists = (
        [Token(TokenType.NUMBER, 1.0)],
        [Token(TokenType.ARGSEP, ",")],
        [Token(TokenType.LPAREN, "("), Token(TokenType.ARGSEP, ",")],
        [Token(TokenType.RPAREN, ")")],
        [Token(TokenType.OPERATOR, "?")],
        [Token(cast(TokenType, "invalid"), "?")],
        [Token(TokenType.LPAREN, "(")],
    )
    for tokens in invalid_token_lists:
        with pytest.raises(CalculatorError):
            _to_cas_rpn(tokens)

    assert _to_cas_rpn(
        [
            Token(TokenType.UNARY_PLUS, "+"),
            Token(TokenType.NUMBER, Decimal("2")),
            Token(TokenType.PERCENT, "%"),
        ]
    ) == [Decimal("2"), "percent", "u+"]
    with pytest.raises(CalculatorError) as caught:
        cas_module._cas_tokens("x" * (MAX_CAS_EXPRESSION_LENGTH + 1), "point")
    assert caught.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as caught:
        cas_module._cas_tokens("x" * 100_001, "point")
    assert caught.value.code == "expression_too_long"


def test_matrix_literal_structure_and_placeholder_guards() -> None:
    assert _split_top_level("a,(b,c),d", ",") == ["a", "(b,c)", "d"]
    assert _split_top_level("a,(b,c", ",") == []
    assert _matrix_rows("not a matrix", NumberStyle.DECIMAL_POINT) is None
    assert _matrix(
        sympy, [sympy.Integer(1), sympy.Integer(2)]
    ) == sympy.ImmutableMatrix([[1, 2]])
    existing = sympy.ImmutableMatrix([[1, 2], [3, 4]])
    assert _matrix(sympy, [existing]) == existing
    with pytest.raises(CalculatorError) as caught:
        _matrix(sympy, [sympy.Integer(1)] * (MAX_CAS_MATRIX_DIMENSION + 1))
    assert caught.value.code == "cas_limit"

    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("((1,,2),(3,4))")
    assert caught.value.code == "cas_invalid_matrix"
    too_many_rows = (
        "(" + ",".join("(1)" for _ in range(MAX_CAS_MATRIX_DIMENSION + 1)) + ")"
    )
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic(too_many_rows)
    assert caught.value.code == "cas_limit"
    parsed = parse_symbolic("casmatrix_0 + det(((1,2),(3,4)))")
    assert parsed == sympy.Symbol("casmatrix_0") - 2


def test_rpn_evaluator_errors_and_function_guards() -> None:
    def evaluate(
        tokens: list[Any], *, max_operations: int = 512, names: Any = None
    ) -> Any:
        return cas_module._evaluate_rpn(
            tokens,
            names=names,
            assumptions=None,
            budget=cas_module._OperationBudget(max_operations),
        )

    invalid_rpn = (
        ([object()], "invalid_expression"),
        (["u-"], "invalid_expression"),
        (["percent"], "invalid_expression"),
        (["+"], "invalid_expression"),
        (["function#x"], "invalid_expression"),
        (["unknowncasfunction#1", Decimal("1")], "cas_unknown_function"),
        (["matrix#2", Decimal("1")], "invalid_expression"),
        (["sin#2", Decimal("1"), Decimal("2")], "cas_function_arguments"),
        # Statistics need two or more values (README), so one argument is
        # an arity error rather than a function failure.
        (["x", "median#1"], "cas_function_arguments"),
        (["x", "det#1"], "cas_function_error"),
        ([Decimal("1"), Decimal("2")], "invalid_expression"),
    )
    for tokens, code in invalid_rpn:
        with pytest.raises(CalculatorError) as caught:
            evaluate(tokens)
        assert caught.value.code == code

    with pytest.raises(CalculatorError) as caught:
        evaluate([Decimal("1"), Decimal("2"), "+"], max_operations=0)
    assert caught.value.code == "resource_limit"
    assert evaluate([Decimal("2"), "u+"]) == 2
    assert evaluate([Decimal("2"), "u-"]) == -2
    assert evaluate([Decimal("50"), "percent"]) == sympy.Rational(1, 2)
    assert evaluate(["pi"]) == sympy.pi
    assert evaluate(["rate"], names={"rate": Decimal("0.25")}) == sympy.Rational(1, 4)
    assert evaluate(["x"]) == sympy.Symbol("x")


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (("--simplify", "-e", "sin(x)^2+cos(x)^2"), "Result: 1"),
        (("--solve", "-e", "x^2=4"), "Result: [-2, 2]"),
        (("--integrate", "-e", "x^2"), "Result: x^3/3"),
        (("--factor", "-e", "x^2-1"), "Result: (x - 1)*(x + 1)"),
        (("--expand", "-e", "(x+1)^2"), "Result: x^2 + 2*x + 1"),
        (("--analyze", "-e", "x^2"), "Result: expression: x^2"),
        (("--series", "x", "0", "4", "-e", "exp(x)"), "O(x^4)"),
    ],
)
def test_cli_symbolic_operation_flags(
    arguments: tuple[str, ...], expected: str
) -> None:
    status, output, error = _run_cli(*arguments)
    assert status == 0 and not error
    assert expected in output


def test_cli_cas_assignment_latex_argument_errors_and_string_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status, output, error = _run_cli("--cas", "--latex", "-e", "x^2")
    assert status == 0 and output.strip() == r"Result: x^{2}" and not error

    status, output, error = _run_cli("--cas", "-e", "x=2")
    assert status == 0 and output.strip() == "x = 2" and not error

    status, output, error = _run_cli("--latex", "-e", "x^2")
    assert status == 2 and "--latex requires" in error
    status, output, error = _run_cli("--cas", "--angle-unit", "degrees", "-e", "x")
    assert status == 2 and "does not accept" in error
    status, output, error = _run_cli("--series", "x", "0", "abc", "-e", "x")
    assert status == 2 and "ORDER must be an integer" in error

    monkeypatch.setattr(
        cli_module, "evaluate_complex", lambda *_args, **_kwargs: "symbolic string"
    )
    status, output, error = _run_cli("--complex", "-e", "1")
    assert status == 0 and output.strip() == "Result: symbolic string" and not error
    status, output, error = _run_cli("--complex", "--json", "-e", "1")
    assert (
        status == 0 and json.loads(output)["result"] == "symbolic string" and not error
    )


def test_cli_interactive_json_cas_session_and_tty_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status, output, error = _run_cli("--cas", "--json", input_text="third=1/3\nans+1\n")
    records = [json.loads(line) for line in output.splitlines()]
    assert status == 0 and not error
    assert records[0]["assignment"] == "third"
    assert records[1]["result"] == "4/3"

    import prompt_toolkit

    class FakePromptSession:
        def __init__(self) -> None:
            self.default_buffer = SimpleNamespace(text="2+3")
            self.bottom_toolbar: Callable[[], FormattedText] | None = None

        def prompt(
            self, prompt: str, *, bottom_toolbar: Callable[[], FormattedText]
        ) -> str:
            self.bottom_toolbar = bottom_toolbar
            assert bottom_toolbar() == FormattedText(
                [("class:bottom-toolbar", " Preview: 5 ")]
            )
            return "q"

    monkeypatch.setattr(prompt_toolkit, "PromptSession", FakePromptSession)
    fake_stdin = StringIO()
    fake_stdout = StringIO()
    fake_stderr = StringIO()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    monkeypatch.setattr(sys, "stdout", fake_stdout)
    monkeypatch.setattr(sys, "stderr", fake_stderr)
    monkeypatch.setattr(cli_module, "_is_tty", lambda _stream: True)
    cli_module._main(["--language", "en", "--cas"], None)


def test_cas_preview_reader_handles_incomplete_input_and_missing_prompt_toolkit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import prompt_toolkit

    class FakePromptSession:
        def __init__(self) -> None:
            self.default_buffer = SimpleNamespace(text="x+1")
            self.toolbar: Callable[[], FormattedText] | None = None

        def prompt(
            self, prompt: str, *, bottom_toolbar: Callable[[], FormattedText]
        ) -> str:
            self.toolbar = bottom_toolbar
            return prompt

    created: list[FakePromptSession] = []

    def create_prompt_session() -> FakePromptSession:
        session = FakePromptSession()
        created.append(session)
        return session

    monkeypatch.setattr(prompt_toolkit, "PromptSession", create_prompt_session)
    reader = cli_module._create_symbolic_preview_reader(
        SymbolicSession(), "tr", max_operations=None
    )
    assert reader is not None and reader("prompt") == "prompt"
    assert created[-1].toolbar is not None
    assert created[-1].toolbar() == FormattedText(
        [("class:bottom-toolbar", " Önizleme: x + 1 ")]
    )
    for invalid in ("", "x?", "x+"):
        created[-1].default_buffer.text = invalid
        assert created[-1].toolbar() == FormattedText([])

    limited = cli_module._create_symbolic_preview_reader(
        SymbolicSession(), "en", max_operations=0
    )
    assert limited is not None
    limited("prompt")
    created[-1].default_buffer.text = "x+1"
    assert created[-1].toolbar is not None
    assert created[-1].toolbar() == FormattedText([])

    monkeypatch.setitem(__import__("sys").modules, "prompt_toolkit", None)
    assert (
        cli_module._create_symbolic_preview_reader(
            SymbolicSession(), "en", max_operations=None
        )
        is None
    )


def test_symbolic_function_guards_statistics_and_matrix_formats() -> None:
    assert parse_symbolic("mean(1,2,3)") == 2
    assert parse_symbolic("median(1,3)") == 2
    assert parse_symbolic("median(3,1,2)") == 2
    assert parse_symbolic("median(4,1,2,3)") == sympy.Rational(5, 2)
    assert parse_symbolic("median(5,1,2,3,4)") == 3
    assert parse_symbolic("variance(1,2)") == sympy.Rational(1, 2)
    assert parse_symbolic("variance(1,2,3)") == 1
    assert parse_symbolic("stdev(1,2)") == sympy.sqrt(sympy.Rational(1, 2))
    assert parse_symbolic("stdev(1,2,3)") == 1
    assert parse_symbolic("matrix(1,2)") == sympy.ImmutableMatrix([[1, 2]])
    assert parse_symbolic("matrix(((1,2),(3,4)))") == sympy.ImmutableMatrix(
        [[1, 2], [3, 4]]
    )

    for expression, code in (
        ("median(x)", "cas_function_arguments"),
        ("variance(1)", "cas_function_arguments"),
        ("diff(x,x,33)", "cas_order_range"),
        ("series(x,x,0,0)", "cas_order_range"),
        ("n(sqrt(2),1001)", "cas_limit"),
        ("factorial(5001)", "cas_limit"),
        ("binomial(50001,2)", "cas_limit"),
        ("fibonacci(80001)", "cas_limit"),
    ):
        with pytest.raises(CalculatorError) as caught:
            parse_symbolic(expression)
        assert caught.value.code == code


def test_symbolic_operation_edge_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    x, y = sympy.symbols("x y")
    assert symbolic_operation("x + y", "auto") == x + y
    assert symbolic_operation("x^2", "diff") == 2 * x
    assert symbolic_operation("x/(x+1) - 1/(x+1)", "cancel") == (x - 1) / (x + 1)
    assert symbolic_operation("x/(x+1)", "apart") == 1 - 1 / (x + 1)
    assert symbolic_operation("sin(x)^2 + cos(x)^2", "trigsimp") == 1
    assert symbolic_operation("x^2", "solve") == [0]
    assert symbolic_operation("1=2", "solve") == []
    assert symbolic_operation("x+y=0", "solve", variables=["x", "y"]) == [{x: -y}]
    assert symbolic_operation("x+1", "differentiate", variable="y") == 0
    assert symbolic_operation("x", "limit", point=1) == 1
    assert symbolic_operation("x", "series", point=1, order=3) == sympy.series(
        x, x, 1, 3
    )
    assert symbolic_operation("x^2", "simplify", max_operations=None) == x**2  # type: ignore[arg-type]

    for operation, expression, options, code in (
        ("unknown", "x", {}, "cas_unknown_operation"),
        ("differentiate", "x", {"order": True}, "cas_order_range"),
        ("differentiate", "x", {"order": 33}, "cas_order_range"),
        ("limit", "x", {"direction": "*"}, "cas_invalid_direction"),
        ("series", "x", {"order": 0}, "cas_order_range"),
        ("differentiate", "x", {"variable": "1x"}, "cas_invalid_name"),
    ):
        with pytest.raises(CalculatorError) as caught:
            symbolic_operation(expression, operation, **options)
        assert caught.value.code == code

    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("x" * (MAX_CAS_EXPRESSION_LENGTH + 1))
    assert caught.value.code == "cas_limit"
    with pytest.raises(ValueError):
        parse_symbolic("x", max_operations=-1)

    original_solve = sympy.solve

    def fail_solve(*_arguments: Any, **_keywords: Any) -> Any:
        raise RuntimeError("forced solve failure")

    monkeypatch.setattr(sympy, "solve", fail_solve)
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("x^2=1", "solve")
    assert caught.value.code == "cas_operation_error"
    analysis = symbolic_operation("x", "analyze")
    assert analysis["solutions"] == []
    monkeypatch.setattr(sympy, "solve", original_solve)


def test_analysis_approximation_and_solver_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    numeric = symbolic_operation("pi", "analyze")
    assert numeric["approximation"] == sympy.N(sympy.pi, 16)
    multivariate = symbolic_operation("x+y", "analyze")
    assert "series" not in multivariate
    assert multivariate["variables"] == (sympy.Symbol("x"), sympy.Symbol("y"))

    def fail_numeric(*_arguments: Any, **_keywords: Any) -> Any:
        raise ValueError("forced numeric approximation failure")

    monkeypatch.setattr(sympy, "N", fail_numeric)
    assert "approximation" not in symbolic_operation("pi", "analyze")
    assert format_symbolic_result(sympy.sqrt(2)) == "sqrt(2)"
    assert "approx" not in symbolic_json_result(sympy.sqrt(2))


def test_internal_size_and_registry_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    x = sympy.Symbol("x")
    _check_result_size(sympy, {"x": [x, (x + 1,)], "y": {x}})

    def too_many_ops(_value: Any) -> int:
        return 20_001

    with pytest.raises(CalculatorError) as caught:
        _check_result_size(SimpleNamespace(count_ops=too_many_ops, sstr=str), x)
    assert caught.value.code == "cas_limit"

    with pytest.raises(CalculatorError) as caught:
        _check_result_size(
            SimpleNamespace(
                count_ops=lambda _value: 0, sstr=lambda _value: "x" * 20_001
            ),
            x,
        )
    assert caught.value.code == "cas_limit"

    def fail_count(_value: Any) -> int:
        raise RuntimeError("unrenderable")

    with pytest.raises(CalculatorError) as caught:
        _check_result_size(SimpleNamespace(count_ops=fail_count, sstr=str), x)
    assert caught.value.code == "cas_result_error"

    original_names = cas_module._SYMPY_REGISTRY_NAMES
    monkeypatch.setattr(
        cas_module, "_SYMPY_REGISTRY_NAMES", original_names.replace("factorial ", "")
    )
    assert "factorial" not in _function_registry(sympy)


def test_session_queries_equations_and_reserved_assignments() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("?")
    assert caught.value.code == "empty_expression"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("x==2")
    assert caught.value.code == "cas_invalid_equation"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("x=1=2")
    assert caught.value.code == "cas_invalid_equation"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("=2")
    assert caught.value.code == "cas_invalid_equation"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("pi=2")
    assert caught.value.code == "cas_reserved_name"

    analysis = session.evaluate("x^2?")
    assert analysis["derivatives"]["x"] == 2 * sympy.Symbol("x")
    assert session.last_assignment is None
    assert session.evaluate("x+y=0") == [{sympy.Symbol("x"): -sympy.Symbol("y")}]
    session.evaluate("x_1=3")
    with pytest.raises(TypeError):
        session.variables["new"] = 1  # type: ignore[index]


def test_symbolic_renderers_cover_containers_and_nonfinite_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")
    mapping = {"value": [x, (x + 1,)], "set": {sympy.Integer(1), sympy.Integer(2)}}
    rendered = format_symbolic_result(mapping)
    assert "value:" in rendered and "set:" in rendered
    assert "[x, (x + 1)]" in rendered
    assert format_symbolic_result(sympy.oo) == "oo"
    encoded = symbolic_json_result(mapping)
    assert encoded["result"]["value"] == ["x", ["x + 1"]]

    original_n = sympy.N

    def same_value(value: Any, *_args: Any, **_kwargs: Any) -> Any:
        return value

    monkeypatch.setattr(sympy, "N", same_value)
    assert format_symbolic_result(sympy.pi) == "pi"
    assert "approx" not in symbolic_json_result(sympy.pi)
    monkeypatch.setattr(sympy, "N", original_n)


def test_cas_operation_point_direction_and_variable_helpers() -> None:
    assert symbolic_operation("sin(x)/x", "limit", point=Decimal("0")) == 1
    assert symbolic_operation("exp(x)", "series", point=0.0, order=4).getO() is not None
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("x", "differentiate", variable="bad name")
    assert caught.value.code == "cas_invalid_name"

    assert cas_module._valid_name("x_1")
    assert not cas_module._valid_name("1x")
    assert cas_module._find_variable(sympy, sympy.Symbol("X"), "x") == sympy.Symbol("X")
    assert cas_module._find_variable(sympy, sympy.Symbol("x"), "y") == sympy.Symbol("y")
    with pytest.raises(CalculatorError) as caught:
        cas_module._find_variable(sympy, sympy.Symbol("x"), "1y")
    assert caught.value.code == "cas_invalid_name"


def test_valid_function_guard_bounds_and_rpn_argument_flush() -> None:
    assert parse_symbolic("max(1+2,3*4)") == 12
    assert parse_symbolic("median(1,2,3)") == 2
    assert parse_symbolic("diff(x^3,x,2)") == 6 * sympy.Symbol("x")
    assert parse_symbolic("series(exp(x),x,0,2)").getO() is not None
    assert parse_symbolic("n(sqrt(2),20)").is_Float
    assert parse_symbolic("factorial(5)") == 120
    assert parse_symbolic("binomial(5,2)") == 10
    assert parse_symbolic("fibonacci(10)") == 55
    assert parse_symbolic("2^10") == 1024


def test_symbolic_internal_fallbacks_and_power_limits() -> None:
    class UncertainExpression:
        def is_polynomial(self) -> bool:
            raise TypeError("polynomial check failed")

    fake_sympy = SimpleNamespace(
        simplify=lambda expression: ("simplified", expression),
        expand=lambda expression: ("expanded", expression),
    )
    expression = UncertainExpression()
    assert cas_module._auto_simplify(fake_sympy, expression) == (
        "simplified",
        expression,
    )
    assert cas_module._expanded_term_estimate(sympy, sympy.Symbol("x")) == 1
    x, y = sympy.symbols("x y")
    assert cas_module._expanded_term_estimate(sympy, (x + y) ** -2) == 1
    assert symbolic_operation("(x+1)*(y+1)", "expand") == x * y + x + y + 1
    expansive_product = "*".join(f"(q_{index}+r_{index})" for index in range(15))
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation(expansive_product, "expand")
    assert caught.value.code == "cas_limit"
    cas_module._check_power_size(sympy.Symbol("x"), sympy.Rational(1, 2))
    cas_module._check_power_size(sympy.Integer(1), sympy.Integer(100_000))
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("pi^10001")
    assert caught.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("x^100", "factor")
    assert caught.value.code == "cas_limit"


def test_direct_symbolic_statistic_and_result_size_guards() -> None:
    with pytest.raises(CalculatorError) as caught:
        cas_module._sample_variance(sympy, [sympy.Integer(1)])
    assert caught.value.code == "cas_function_error"
    assert caught.value.details == {"function": "variance"}
    with pytest.raises(CalculatorError) as caught:
        cas_module._median(sympy, [sympy.Symbol("x")])
    assert caught.value.code == "cas_function_error"
    assert caught.value.details == {"function": "median"}
    assert (
        cas_module._sample_variance(
            sympy, [sympy.Integer(1), sympy.Integer(2), sympy.Integer(3)]
        )
        == 1
    )
    assert (
        cas_module._sample_stdev(
            sympy, [sympy.Integer(1), sympy.Integer(2), sympy.Integer(3)]
        )
        == 1
    )
    assert cas_module._median(
        sympy,
        [
            sympy.Integer(4),
            sympy.Integer(1),
            sympy.Integer(2),
            sympy.Integer(3),
        ],
    ) == sympy.Rational(5, 2)
    assert (
        cas_module._median(
            sympy,
            [
                sympy.Integer(5),
                sympy.Integer(1),
                sympy.Integer(2),
                sympy.Integer(3),
                sympy.Integer(4),
            ],
        )
        == 3
    )

    class HugeExpression:
        pass

    with pytest.raises(CalculatorError) as caught:
        _check_result_size(
            SimpleNamespace(
                count_ops=lambda _value: 0, sstr=lambda _value: "x" * 20_001
            ),
            HugeExpression(),
        )
    assert caught.value.code == "cas_limit"


# ---------------------------------------------------------------------------
# Infinite solution sets and the Set-aware result-size guard.
# ---------------------------------------------------------------------------


def test_infinite_set_renderer_handles_recognised_families() -> None:
    from faridasadov_calculator.cas import _render_infinite_set

    assert (
        _render_infinite_set(
            sympy,
            sympy.solveset(
                sympy.Eq(sympy.sin(sympy.Symbol("x")), 0),
                sympy.Symbol("x"),
                domain=sympy.S.Reals,
            ),
        )
        == "{2*n*pi or 2*n*pi + pi | n in Z}"
    )
    assert _render_infinite_set(sympy, sympy.S.Integers) is None


def test_infinite_set_renderer_returns_none_for_unrecognised_sets() -> None:
    from faridasadov_calculator.cas import _render_infinite_set

    n = sympy.Symbol("n", integer=True)
    x = sympy.Symbol("x")
    # Not a Set at all.
    assert _render_infinite_set(sympy, x) is None
    # A finite set is not an infinite family.
    assert _render_infinite_set(sympy, sympy.FiniteSet(1, 2)) is None
    # A union containing a non-ImageSet member.
    mixed = sympy.Union(
        sympy.FiniteSet(1), sympy.ImageSet(sympy.Lambda(n, n), sympy.S.Integers)
    )
    assert _render_infinite_set(sympy, mixed) is None
    # An ImageSet over a non-integer base set.
    real_family = sympy.ImageSet(sympy.Lambda(n, n * sympy.pi), sympy.S.Reals)
    assert _render_infinite_set(sympy, real_family) is None
    # A lambda with two parameters (two base sets keep the signature valid).
    m, k = sympy.symbols("m k", integer=True)
    two_param = sympy.ImageSet(
        sympy.Lambda((m, k), m + k), sympy.S.Integers, sympy.S.Integers
    )
    assert _render_infinite_set(sympy, two_param) is None
    # The empty set has no members to render.
    assert _render_infinite_set(sympy, sympy.S.EmptySet) is None


def test_complete_solution_set_falls_back_to_solve_on_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator.cas import _complete_solution_set

    x = sympy.Symbol("x")
    equation = sympy.Eq(x**2, 4)
    monkeypatch.setattr(
        sympy, "solveset", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    assert _complete_solution_set(sympy, equation, x, [-2, 2]) == [-2, 2]


def test_complete_solution_set_ignores_condition_sets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator.cas import _complete_solution_set

    x = sympy.Symbol("x")
    equation = sympy.Eq(x**2, 4)
    monkeypatch.setattr(
        sympy, "solveset", lambda *_a, **_k: sympy.ConditionSet(x, x > 0, sympy.S.Reals)
    )
    assert _complete_solution_set(sympy, equation, x, [-2, 2]) == [-2, 2]


def test_complete_solution_set_requires_a_single_free_symbol() -> None:
    from faridasadov_calculator.cas import _complete_solution_set

    x, y = sympy.symbols("x y")
    assert _complete_solution_set(sympy, sympy.Eq(x + y, 0), x, [0]) == [0]


def test_check_result_size_counts_sets_without_count_ops() -> None:
    """A ``Union(ImageSet(...))`` hangs ``count_ops``; the guard must not."""
    x = sympy.Symbol("x")
    solution = sympy.solveset(sympy.Eq(sympy.sin(x), 0), x, domain=sympy.S.Reals)
    # Completing (and not raising) proves count_ops never sees the set.
    _check_result_size(sympy, solution)
    _check_result_size(sympy, sympy.Lambda(x, x + 1))


def test_complete_solution_set_maps_empty_set_to_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty complete set is normalised to the ``[]`` list shape."""
    from faridasadov_calculator.cas import _complete_solution_set

    x = sympy.Symbol("x")
    equation = sympy.Eq(x**2, 4)
    monkeypatch.setattr(sympy, "solveset", lambda *_a, **_k: sympy.S.EmptySet)
    assert _complete_solution_set(sympy, equation, x, [-2, 2]) == []


def test_infinite_set_renderer_rejects_a_two_parameter_lambda() -> None:
    from faridasadov_calculator.cas import _render_infinite_set

    n, m = sympy.symbols("n m", integer=True)
    image = sympy.ImageSet(
        sympy.Lambda((n, m), n + m), sympy.S.Integers, sympy.S.Integers
    )
    assert _render_infinite_set(sympy, image) is None


# ---------------------------------------------------------------------------
# Container results from allow-listed functions (solutions, eigen-data, ...)
# ---------------------------------------------------------------------------


def test_solution_lists_are_rendered_instead_of_crashing() -> None:
    """``solve``/``eigenvects``/``nullspace`` return lists, not ``Basic``."""
    session = SymbolicSession()
    assert session.evaluate("solve(x^2 - 4)") == [-2, 2]
    # ``?`` used to raise AttributeError from the size guard.
    assert session.evaluate("solve(x^2 - 4)?")["expression"] == [-2, 2]
    assert session.evaluate("nullspace(((1,2),(2,4)))") == [
        sympy.ImmutableMatrix([[-2], [1]])
    ]
    eigenvalues = session.evaluate("eigenvects(((2,0),(0,3)))")
    assert [value for value, _multiplicity, _vectors in eigenvalues] == [2, 3]
    assert format_symbolic_result([-2, sympy.Integer(2)]) == "[-2, 2]"
    assert symbolic_json_result([sympy.Integer(-2)])["result"] == ["-2"]


def test_cli_and_batch_sessions_survive_container_results(tmp_path: Any) -> None:
    """The CLI catches only ValueError, so containers must not leak a traceback."""
    status, output, error = _run_cli("--cas", "-e", "solve(x^2 - 4)")
    assert status == 0 and output.strip() == "Result: [-2, 2]" and not error

    status, output, error = _run_cli(
        "--cas", "-", input_text="solve(x^2 - 4)\nnullspace(((2,0),(0,3)))\n2+3\n"
    )
    assert status == 0 and not error
    assert output.splitlines()[0] == "Result: [-2, 2]"
    assert output.splitlines()[-1] == "Result: 5"

    # ``--cas -e`` loads the session file only into the symbolic session, so a
    # valid file no longer produces a session-kind warning.
    status, output, error = _run_cli(
        "--cas", "--session-file", str(tmp_path / "cas.json"), "-e", "third = 1/3"
    )
    assert status == 0 and not error
    status, output, error = _run_cli(
        "--cas", "--session-file", str(tmp_path / "cas.json"), "-e", "third + 1"
    )
    assert status == 0 and output.strip() == "Result: 4/3" and not error

    # An interactive session keeps going after a container result, and the
    # session file is still written (it used to be skipped by the crash).
    session_file = tmp_path / "session.json"
    status, output, error = _run_cli(
        "--cas",
        "--session-file",
        str(session_file),
        input_text="third = 1/3\nsolve(x^2 - 4)\n",
    )
    assert status == 0 and not error
    assert json.loads(session_file.read_text(encoding="utf-8"))["variables"] == {
        "third": {"rational": ["1", "3"]}
    }


def test_container_operands_report_calculator_errors() -> None:
    for expression, operation in (
        ("solve(x^2 - 4) + 1", "+"),
        ("solve(x^2 - 4) % 2", "%"),
        ("((1,2),(3,4))^((1,2),(3,4))", "**"),
        ("((1,2),(3,4))+((1,2,3),(4,5,6))", "+"),
        ("((1,2),(3,4))%2", "%"),
    ):
        with pytest.raises(CalculatorError) as caught:
            parse_symbolic(expression)
        assert caught.value.code == "cas_operation_error"
        assert caught.value.details["operation"] == operation
    # Ordinary matrix arithmetic still works, including through the guards.
    matrix = sympy.ImmutableMatrix([[1, 2], [3, 4]])
    assert parse_symbolic("((1,2),(3,4))+((1,2),(3,4))") == 2 * matrix
    assert parse_symbolic("((1,2),(3,4))^2") == matrix**2
    assert parse_symbolic("((1,2),(3,4))/2") == matrix / 2


def test_auto_simplify_keeps_factored_forms_and_simplifies_containers() -> None:
    x = sympy.Symbol("x")
    # A product is already in its most useful shape: expanding would undo
    # ``factor`` and ``factor_terms``.
    assert SymbolicSession().evaluate("factor(x^2 - 1)") == (x - 1) * (x + 1)
    assert SymbolicSession().evaluate("factor_terms(x^2 + x)") == x * (x + 1)
    # Unevaluated input is still expanded, as before.
    assert SymbolicSession().evaluate("(x+1)^3") == x**3 + 3 * x**2 + 3 * x + 1
    # Containers are simplified element-wise.
    assert cas_module._auto_simplify(
        sympy, [sympy.sin(x) ** 2 + sympy.cos(x) ** 2]
    ) == [1]
    assert cas_module._auto_simplify(sympy, (x + x,)) == (2 * x,)
    assert cas_module._auto_simplify(sympy, {x: x + x}) == {x: 2 * x}
    # A value simplify() cannot handle is kept rather than crashing.
    assert cas_module._auto_simplify(sympy, object()).__class__ is object


def test_analysis_of_container_results_is_best_effort() -> None:
    report = SymbolicSession().evaluate("solve(x^2 - 4)?")
    assert report["simplified"] == [-2, 2]
    assert report["expanded"] == [-2, 2]
    assert report["variables"] == ()
    # A container that cannot be transformed is dropped from the report.
    assert cas_module._best_effort(sympy.expand, [object()]) is None
    assert cas_module._best_effort(sympy.expand, {1: object()}) is None
    assert cas_module._best_effort(sympy.expand, {1: (2,)}) == {1: (2,)}
    assert cas_module._best_effort(sympy.expand, {1}) == {1}


# ---------------------------------------------------------------------------
# Equations written inside solver calls: solve(x^2 - 4 = 0)
# ---------------------------------------------------------------------------


def test_equations_inside_solver_calls_are_accepted() -> None:
    session = SymbolicSession()
    assert session.evaluate("solve(x^2 - 4 = 0)") == [-2, 2]
    assert session.evaluate("solve(x^2 - 4 = 0, x)") == [-2, 2]
    # Periodic equations report the whole family in every spelling, so the
    # explicit solver call matches the bare equation instead of returning
    # the finite ``[0, pi]`` sample. (Separate solveset calls bind fresh
    # dummy symbols, so compare the rendered forms.)
    assert format_symbolic_result(
        session.evaluate("solve(sin(x) = 0)")
    ) == format_symbolic_result(session.evaluate("sin(x) = 0"))
    assert session.evaluate("solve(x = 2)") == [2]
    approximate = session.evaluate("nsolve(sin(x) = x/2, x, 1)")
    assert abs(float(approximate) - 1.89549426703398) < 1e-10
    # The equation argument may sit next to ordinary expressions.
    assert parse_symbolic("solve(x^2 = 4) * 0") == []
    assert str(parse_symbolic("solveset(x^2 = 4, x)")) == "{-2, 2}"
    assert symbolic_operation("solve(x^2 - 4 = 0)", "solve") == [-2, 2]


def test_solver_spellings_agree_on_complex_roots_and_families() -> None:
    """The default solution domain is the complex numbers, in every spelling.

    A real-only ``solveset`` pass used to overwrite SymPy's complex roots:
    ``x^2 + 1 = 0`` reported ``[]`` and ``x^3 = 1`` only ``[1]`` through the
    equation entry points while explicit ``solve(...)`` calls returned the
    full answer. Equations with infinitely many solutions report the whole
    family consistently, and a finite real answer (``2^x = 3``) is kept even
    when the complex domain describes a family.
    """
    session = SymbolicSession()
    roots = {sympy.I, -sympy.I}
    for spelling in ("x^2 + 1 = 0", "solve(x^2 + 1 = 0)", "solve(x^2 + 1)"):
        result = session.evaluate(spelling)
        assert isinstance(result, list), spelling
        assert set(result) == roots, spelling
    # The standalone --solve entry point resolves to the same solver.
    assert set(symbolic_operation("x^2 + 1 = 0", "solve")) == roots
    # x^3 = 1 keeps all three roots instead of the single real one.
    cube_roots = {sympy.Integer(1)} | {
        -sympy.Rational(1, 2) + sign * sympy.sqrt(3) * sympy.I / 2 for sign in (-1, 1)
    }
    for spelling in ("x^3 = 1", "solve(x^3 = 1)"):
        result = session.evaluate(spelling)
        assert isinstance(result, list) and set(result) == cube_roots, spelling
    # Periodic equations render identically across spellings.
    rendered = {
        format_symbolic_result(session.evaluate(spelling))
        for spelling in ("sin(x) = 0", "solve(sin(x) = 0)", "solve(sin(x))")
    }
    assert rendered == {"{2*n*pi or 2*n*pi + pi | n in Z}"}
    # A finite real answer stays a list; exp(x) = 1 has a real root.
    assert session.evaluate("2^x = 3") == [sympy.log(3) / sympy.log(2)]
    assert session.evaluate("exp(x) = 1") == [0]
    # Tautologies and contradictions keep the documented [] shape.
    assert symbolic_operation("1 = 1", "solve") == []
    assert symbolic_operation("2 = 3", "solve") == []


def test_equations_inside_solver_calls_keep_argument_separators() -> None:
    assert parse_symbolic("solve(x^2 = 4, x)", "point") == [-2, 2]
    assert parse_symbolic("solve(x^2 - 4 = 0, x)", "point") == [-2, 2]
    # A decimal-comma session keeps ',' decimal and separates arguments with
    # ';', including inside the rewritten equation.
    comma = SymbolicSession("comma")
    assert comma.evaluate("solve(x^2 - 4 = 0)") == [-2, 2]
    assert parse_symbolic("solve(x^2 - 4 = 0; x)", "comma") == [-2, 2]
    assert parse_symbolic("((1,5;2,5),(3,5;4,5))", "comma") == sympy.ImmutableMatrix(
        [
            [sympy.Rational(3, 2), sympy.Rational(5, 2)],
            [sympy.Rational(7, 2), sympy.Rational(9, 2)],
        ]
    )


def test_malformed_equations_inside_solver_calls_are_reported() -> None:
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("solve(x^2 =)")
    assert caught.value.code == "cas_invalid_equation"
    # The caret points at the '=' of the broken equation, not at the call.
    assert caught.value.position == 10
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("solve(= 4)")
    assert caught.value.code == "cas_invalid_equation"
    # ``=`` outside a solver call is still rejected by the grammar, at the
    # same code and position as before (the argument rewrite leaves it alone).
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("sin(x = 1)")
    assert caught.value.code == "invalid_character"
    assert caught.value.position == 6


def test_decimal_comma_latex_matrix_uses_semicolon_cells() -> None:
    """``\\begin{pmatrix}`` must follow the session's cell separator."""
    matrix = r"\begin{pmatrix}1&2\\3&4\end{pmatrix}"
    assert parse_latex(matrix) == sympy.ImmutableMatrix([[1, 2], [3, 4]])
    assert parse_latex(matrix, "comma") == sympy.ImmutableMatrix([[1, 2], [3, 4]])
    assert SymbolicSession("comma").evaluate(f"${matrix}$") == sympy.ImmutableMatrix(
        [[1, 2], [3, 4]]
    )


def test_nested_equality_errors_keep_their_codes() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("sin(x = 1)")
    assert caught.value.code == "invalid_character"
    # A malformed outer equation that hides a nested solver argument.
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("solve(x = 1) = 1")
    assert caught.value.code == "cas_operation_error"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("solve(x^2 - 4) = 1")
    assert caught.value.code == "cas_operation_error"


def test_solver_calls_are_not_assignments_in_the_session() -> None:
    """``solve(...)`` is not an assignment even with an inner ``=``."""
    session = SymbolicSession()
    session.evaluate("solve(x^2 - 4 = 0)")
    assert dict(session.variables) == {}
    assert session.last_assignment is None
    assert session.ans == [-2, 2]


def test_equation_call_arguments_helper_edge_cases() -> None:
    assert cas_module._top_level_equals("x = 1") == 2
    assert cas_module._top_level_equals("f(x = 1)") == -1
    assert cas_module._top_level_equals("f(x) = 1") == 5
    assert cas_module._top_level_equals("x") == -1
    for source in ("solve x = 1", "solve(x = 1", "solve(x)"):
        # A head that cannot be a direct call, an unbalanced call, and a call
        # with no equation argument are all left exactly as they are.
        assert cas_module._equation_call_arguments(
            source,
            NumberStyle.DECIMAL_POINT,
            names=None,
            parse_cell=parse_symbolic,
        ) == ({}, source)


def test_equation_call_arguments_propagate_parser_failures() -> None:
    def broken(_source: str) -> Any:
        raise RuntimeError("parser exploded")

    # The equation half is parsed recursively; a failure inside it escapes
    # unchanged so the real diagnostic is never masked.
    with pytest.raises(RuntimeError, match="parser exploded"):
        cas_module._equation_call_arguments(
            "solve(x = 1)",
            NumberStyle.DECIMAL_POINT,
            names=None,
            parse_cell=broken,
        )


def test_nested_equation_is_rejected_outside_solver_calls() -> None:
    with pytest.raises(CalculatorError) as caught:
        cas_module._split_equation("sin(x = 1)")
    assert caught.value.code == "cas_invalid_equation"
    assert caught.value.position == 6
    assert cas_module._split_equation("solve(x = 1)", allow_nested=True) is None
    assert cas_module._split_equation("sin(x) + 1") is None


def test_auto_simplify_errors_and_matrix_results() -> None:
    class Exploding:
        def is_polynomial(self) -> bool:
            return False

    fake_sympy = SimpleNamespace(
        simplify=lambda _value: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    # A value simplify() cannot handle is returned unchanged.
    exploding = Exploding()
    assert cas_module._auto_simplify(fake_sympy, exploding) is exploding

    # simplify() raising is not propagated: the value is kept as it is.
    def reject(_value: Any) -> Any:
        raise CalculatorError("cas_limit", limit=1)

    rejected = Exploding()
    assert (
        cas_module._auto_simplify(SimpleNamespace(simplify=reject), rejected)
        is rejected
    )

    # Matrix cells are simplified through the container branch.
    matrix = parse_symbolic("((sin(x)^2+cos(x)^2,0),(0,1))")
    assert cas_module._auto_simplify(sympy, matrix) == sympy.ImmutableMatrix(
        [[1, 0], [0, 1]]
    )


def test_guarded_matrix_operators_all_map_to_calculator_errors() -> None:
    from faridasadov_calculator.cas import _binary

    matrix = sympy.ImmutableMatrix([[1, 2], [3, 4]])
    shapes = sympy.ImmutableMatrix([[1, 2, 3], [4, 5, 6]])
    for operator, other in (
        ("-", shapes),
        ("*", sympy.ImmutableMatrix([[1, 2], [3, 4], [5, 6]])),
        ("/", matrix),
        ("%", matrix),
    ):
        with pytest.raises(CalculatorError) as caught:
            _binary(sympy, operator, matrix, other)
        assert caught.value.code == "cas_operation_error"
        assert caught.value.details["operation"] == operator
    # Valid matrix arithmetic still succeeds through the guard.
    assert _binary(sympy, "*", matrix, shapes) == matrix * shapes
    assert _binary(sympy, "-", matrix, matrix) == sympy.zeros(2, 2)


def test_guarded_matrix_modulo_and_shape_errors() -> None:
    from faridasadov_calculator.cas import _binary, _guarded_operand

    matrix = sympy.ImmutableMatrix([[1, 2], [3, 4]])
    with pytest.raises(CalculatorError) as caught:
        _binary(sympy, "%", matrix, sympy.Integer(2))
    assert caught.value.code == "cas_operation_error"
    guarded = _guarded_operand(sympy, matrix)
    with pytest.raises(CalculatorError) as caught:
        guarded % sympy.ImmutableMatrix([[1], [2]])
    assert caught.value.code == "cas_operation_error"
    # A guarded operand unwraps a guarded counterpart, so matrix products of
    # matching shapes keep working.
    assert _binary(sympy, "*", matrix, matrix) == matrix * matrix


def test_analysis_rejects_invalid_operands_safely() -> None:
    x = sympy.Symbol("x")
    # Container results are analysed element-wise instead of crashing.
    report = cas_module._analyse(sympy, {x: sympy.Integer(1)})
    assert report["simplified"] == {x: 1}
    assert report["expanded"] == report["factored"] == {x: 1}


def test_analysis_raises_when_nothing_can_be_expanded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")

    def reject(*_arguments: Any, **_keywords: Any) -> Any:
        raise RuntimeError("expand failed")

    # The report keeps its element-wise fallback when ``factor`` fails, and
    # omits a view it cannot compute (here: the expanded one).
    monkeypatch.setattr(sympy, "factor", reject)
    report = cas_module._analyse(sympy, [x + x, x**2 - 1])
    assert report["simplified"] == [2 * x, x**2 - 1]
    assert "factored" not in report
    assert report["expanded"] == [2 * x, x**2 - 1]


def test_analysis_drops_a_view_it_cannot_compute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = sympy.Symbol("x")

    def reject(*_arguments: Any, **_keywords: Any) -> Any:
        raise RuntimeError("expand failed")

    monkeypatch.setattr(sympy, "factor", reject)
    # A container keeps its other views; only the failing one is omitted.
    report = cas_module._analyse(sympy, [x + x, x**2 - 1])
    assert report["expanded"] == [2 * x, x**2 - 1]
    assert "factored" not in report
    # A plain expression whose factor view fails omits the key entirely.
    assert "factored" not in cas_module._analyse(sympy, x**2 + x)


def test_auto_simplify_expand_products_flag_keeps_simplify_expanding() -> None:
    x = sympy.Symbol("x")
    product = (x - 1) * (x + 1)
    # ``--simplify`` and ``?`` keep their fully expanded polynomial form.
    assert symbolic_operation("(x - 1)*(x + 1)", "simplify") == x**2 - 1
    assert cas_module._auto_simplify(sympy, product) == x**2 - 1
    assert cas_module._analyse(sympy, product)["simplified"] == x**2 - 1
    # Only the generic in-session ``evaluate`` path keeps the product.
    assert cas_module._auto_simplify(sympy, product, expand_products=False) == product
    assert cas_module._auto_simplify(sympy, [product], expand_products=False) == [
        product
    ]


def test_cas_query_policy_records_the_value_it_returns_a_report_about() -> None:
    """``?`` changes only the returned value; the session records the value.

    A queried assignment still assigns, a queried equation still solves, and
    a plain expression records the same canonical value the non-query input
    records — so ``ans`` stays usable and history holds values, not report
    dicts (issue 8, Policy B).
    """
    session = SymbolicSession()

    report = session.evaluate("42?")
    assert isinstance(report, dict)
    assert report["expression"] == 42
    assert session.ans == 42
    assert session.last_query is True
    # ``ans + 1`` is arithmetic on the value, never on the report dict.
    assert session.evaluate("ans + 1") == 43

    report = session.evaluate("x=2?")
    assert isinstance(report, dict) and report["expression"] == 2
    assert session.variables["x"] == 2
    assert session.ans == 2
    assert session.last_assignment == "x"

    # ``x`` is already bound to 2 above, so the equation uses a fresh name.
    report = session.evaluate("y^2=4?")
    assert isinstance(report, dict)
    assert sorted(report["expression"]) == [-2, 2]
    assert session.ans == [-2, 2]
    # History records the solutions the non-query equation records.
    assert session.history[-1] == [-2, 2]

    # A fresh evaluation is not a query again.
    session.evaluate("1")
    assert session.last_query is False


def test_numeric_query_policy_records_the_value_it_returns_a_report_about() -> None:
    """The numeric session records values under ``?`` exactly as without it.

    ``ans + 1`` keeps working after ``42?``, an assignment still assigns,
    and history holds the value rather than the report dict (issue 8).
    """
    session = CalculatorSession()

    report = session.evaluate("42?")
    assert isinstance(report, dict)
    assert report["value"] == 42
    assert session.ans == 42
    assert session.last_query is True
    assert session.evaluate("ans + 1") == 43

    report = session.evaluate("x=2?")
    assert isinstance(report, dict)
    assert session.variables["x"] == 2
    assert session.ans == 2
    assert session.last_assignment == "x"
    # A queried equation returns the rendered roots; the session records
    # them (``x`` is bound above, so the equation uses a fresh name).
    report = session.evaluate("y^2=4?")
    assert isinstance(report, dict) and report["value"] == "[-2, 2]"
    assert session.ans == "[-2, 2]"
    assert session.history[-1] == "[-2, 2]"
    session.evaluate("1")
    assert session.last_query is False


# ---------------------------------------------------------------------------
# Coverage: inner guards that public entry points normally pre-check.
# ---------------------------------------------------------------------------


def test_permutation_cycle_literal_rejects_oversized_degrees() -> None:
    """The cycle-literal decoder bounds the degree before building cycles."""
    with pytest.raises(CalculatorError) as error:
        cas_module.parse_symbolic("(0 99999)")
    assert error.value.code == "cas_limit"


def test_cycle_function_rejects_oversized_degrees() -> None:
    """``cycle(...)`` bounds the degree inside the value decoder."""
    with pytest.raises(CalculatorError) as error:
        cas_module.parse_symbolic("cycle(0, 99999)")
    assert error.value.code == "cas_limit"


def test_parse_with_budget_rejects_oversized_input_directly() -> None:
    """The inner parser refuses oversized input even without a pre-check."""
    from faridasadov_calculator.number import NumberStyle

    with pytest.raises(CalculatorError) as error:
        cas_module._parse_with_budget(
            "1+" * 3000 + "1",
            NumberStyle.DECIMAL_POINT,
            names=None,
            assumptions=None,
            unit_prefixes=False,
            budget=cas_module._OperationBudget(10),
        )
    assert error.value.code == "cas_limit"


def test_exp_negative_one_yields_complex_solution_family() -> None:
    """``exp(x) = -1`` is solvable over the default complex domain."""
    session = cas_module.SymbolicSession()
    assert (
        cas_module.format_symbolic_result(session.evaluate("exp(x) = -1"))
        == "{I*(2*n*pi + pi) | n in Z}"
    )


def test_solve_with_no_values_returns_empty_list_direct_call() -> None:
    """The solver's empty-input guard covers direct (non-registry) callers."""
    assert cas_module._cas_solve(cas_module._sympy(), []) == []


def test_solve_dict_style_results_are_returned_unchanged() -> None:
    """``solve(x*y)`` yields dict-style system solutions, not a variable."""
    result = cas_module.parse_symbolic("solve(x*y)")
    assert isinstance(result, list)
    assert result and all(isinstance(item, dict) for item in result)


def test_solve_returns_result_for_non_basic_equation() -> None:
    """A matrix/tuple argument is not a single Basic equation to resolve."""
    assert cas_module.parse_symbolic("solve(((1,2),(3,4)), x)") == []


def test_solve_returns_result_for_container_equation() -> None:
    """A python list equation is not a single Basic equation to resolve."""
    sympy = cas_module._sympy()
    x = sympy.Symbol("x")
    assert cas_module._cas_solve(sympy, [[x**2 - 1], x]) == [(-1,), (1,)]


def test_solve_skips_variable_resolution_without_free_symbols() -> None:
    """``solve(5)`` has no free symbol to isolate."""
    assert cas_module.parse_symbolic("solve(5)") == []


def test_solve_skips_variable_resolution_for_multi_equation_calls() -> None:
    """Three equations take the fallback branch and keep sympy's result."""
    assert cas_module.parse_symbolic("solve(x, y, z)") == []


def test_query_rejects_reserved_symbol_names() -> None:
    """``?`` queries validate the assignment name like normal assignments."""
    session = cas_module.SymbolicSession()
    with pytest.raises(CalculatorError) as error:
        session.evaluate("_1 = 5?")
    assert error.value.code == "cas_reserved_name"
    with pytest.raises(CalculatorError) as error:
        session.evaluate("pi = 5?")
    assert error.value.code == "cas_reserved_name"


# ---------------------------------------------------------------------------
# Exact rounding and bit formatting: one rule for numeric and symbolic modes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("round(5/2)", 2),
        ("round(7/2)", 4),
        ("round(-5/2)", -2),
        ("round(pi)", 3),
        ("round(sqrt(2))", 1),
        ("round(2)", 2),
    ],
)
def test_round_is_half_to_even_and_exact(expression: str, expected: int) -> None:
    """``round`` used to stay unevaluated ("round(5/2)") in the CAS.

    The README documents half-to-even rounding, the same rule the numeric
    side implements, so exact arguments now produce an exact integer.
    """
    from faridasadov_calculator.cas import parse_symbolic as _parse

    result = _parse(expression)
    assert result == expected
    assert result.is_Integer


def test_round_passes_through_non_finite_specials_and_rejects_symbols() -> None:
    from faridasadov_calculator.cas import parse_symbolic as _parse

    assert _parse("round(oo)") is sympy.oo
    assert _parse("round(nan)") is sympy.nan
    assert _parse("round(i)") is sympy.I
    assert _parse("round(zoo)") is sympy.zoo
    with pytest.raises(CalculatorError) as caught:
        _parse("round(x)")
    assert caught.value.code == "cas_function_error"
    assert caught.value.details == {"function": "round"}


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("to_binary(5)", "0b101"),
        ("to_binary(0)", "0b0"),
        ("to_hex(255)", "0xff"),
        ("to_octal(8)", "0o10"),
        ("bytes_to_hex(0)", "00"),
        ("bytes_to_hex(65)", "41"),
        ("to_signed(128, 8)", -128),
        ("to_signed(1, 8)", 1),
        ("twos_complement(1, 8)", 255),
        ("twos_complement(0, 4)", 0),
    ],
)
def test_bit_formatting_helpers_match_the_numeric_session(
    expression: str, expected: object
) -> None:
    from faridasadov_calculator.cas import parse_symbolic as _parse

    assert _parse(expression) == expected


def test_bit_formatting_helpers_keep_symbolic_arguments_unevaluated() -> None:
    from faridasadov_calculator.cas import parse_symbolic as _parse

    assert str(_parse("to_binary(x)")) == "to_binary(x)"
    assert str(_parse("to_signed(x, 8)")) == "to_signed(x, 8)"
    assert sympy.latex(_parse("to_signed(x, 8)")) == (
        r"\operatorname{to}_{signed}{\left(x,8 \right)}"
    )
    # A named exact value is substituted, so this is no longer symbolic.
    assert _parse("to_binary(x)", names={"x": 0}) == "0b0"


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("to_binary(2.5)", "integer_expected"),
        ("to_signed(1.5, 8)", "integer_expected"),
        ("to_signed(1, 0)", "domain"),
        ("bytes_to_hex(-1)", "domain"),
        ("to_signed(1, 1025)", "overflow"),
    ],
)
def test_bit_formatting_helper_input_errors(expression: str, code: str) -> None:
    from faridasadov_calculator.cas import parse_symbolic as _parse

    with pytest.raises(CalculatorError) as caught:
        _parse(expression)
    assert caught.value.code == code


def test_bit_formatting_text_is_bounded_before_it_is_rendered() -> None:
    from faridasadov_calculator.cas import parse_symbolic as _parse

    # 20,003 binary digits: the guard rejects it as a result length instead of
    # handing a huge literal to the renderer's size check.
    with pytest.raises(CalculatorError) as caught:
        _parse("to_binary(2^10000 * 2^10000)")
    assert caught.value.code == "cas_limit"
    assert caught.value.details == {"limit": 20000}


def test_text_results_are_not_operands() -> None:
    session = SymbolicSession()
    assert session.evaluate("to_binary(5)") == "0b101"
    with pytest.raises(CalculatorError) as caught:
        session.evaluate("to_binary(5) + 1")
    assert caught.value.code == "integer_expected"
    # A stored text value is not algebra either: referencing it sees a symbol.
    session.evaluate("b = to_binary(5)")
    assert session.evaluate("b + 1") == sympy.Symbol("b") + 1


def test_text_result_reports_have_no_algebraic_views() -> None:
    """``to_binary(5)?`` reports the text, not ``5`` from sympify."""
    session = SymbolicSession()
    report = session.evaluate("to_binary(5)?")
    assert report["expression"] == "0b101"
    assert report["simplified"] == "0b101"
    assert set(report) == {"expression", "simplified", "variables"}
    assert report["variables"] == ()


# ---------------------------------------------------------------------------
# Public-boundary error normalisation.
# ---------------------------------------------------------------------------

# ``zoo`` (ComplexInfinity) is a valid input that reaches SymPy code paths
# whose exceptions were raised outside every best-effort guard: the Risch
# integrator fails with ``AttributeError`` and an asymptotic series with
# ``PoleError``. Both escaped the public API as raw tracebacks.
_BACKEND_FAILURE_CASES: list[tuple[str, str, dict[str, Any]]] = [
    ("zoo**x", "integrate", {}),
    ("zoo**x", "analyze", {}),
    ("binomial(zoo,x)", "series", {"point": "0", "order": 3}),
]


@pytest.mark.parametrize(("expression", "operation", "options"), _BACKEND_FAILURE_CASES)
def test_public_cas_boundary_translates_backend_failures(
    expression: str, operation: str, options: dict[str, Any]
) -> None:
    """A backend exception must never escape as anything but CalculatorError."""
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation(expression, operation, **options)
    error = caught.value
    assert error.code == "cas_backend_error"
    assert set(error.details) == {"operation", "error"}
    assert error.details["operation"] == "symbolic operation"
    assert "could not process" in error.localized("en")
    assert "işleyemedi" in error.localized("tr")


def test_solver_and_session_translate_sympy_key_errors() -> None:
    """``i**x = y`` used to leak SymPy's internal ``KeyError: zoo``.

    ``KeyError`` was missing from the expected-error set, so the solver's own
    guard let it through and the CLI printed a traceback and exited 1.
    """
    with pytest.raises(CalculatorError) as caught:
        symbolic_operation("i**x = y", "solve")
    assert caught.value.code == "cas_operation_error"

    session = SymbolicSession()
    with pytest.raises(CalculatorError):
        session.evaluate("i**x = y")


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        (["--integrate", "-e", "zoo**x"], "cas_backend_error"),
        (["--series", "x", "0", "3", "-e", "binomial(zoo,x)"], "cas_backend_error"),
        (["--analyze", "-e", "zoo**x"], "cas_backend_error"),
        (["-e", "i**x = y"], "cas_operation_error"),
    ],
)
def test_cli_reports_backend_failures_without_a_traceback(
    arguments: list[str], code: str
) -> None:
    """The CLI turns a backend failure into its normal one-line error."""
    stdout, stderr = StringIO(), StringIO()
    status = cli_module.run(
        ["--language", "en", *arguments], stdout=stdout, stderr=stderr
    )
    assert status == 1
    assert stdout.getvalue() == ""
    rendered = stderr.getvalue()
    assert "Traceback" not in rendered
    assert "Error: " in rendered
    assert "__main__" not in rendered


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        (["--integrate", "-e", "zoo**x"], "cas_backend_error"),
        (["-e", "i**x = y"], "cas_operation_error"),
    ],
)
def test_json_mode_encodes_backend_failures(arguments: list[str], code: str) -> None:
    stdout, stderr = StringIO(), StringIO()
    status = cli_module.run(
        ["--language", "en", "--json", *arguments],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    record = json.loads(stdout.getvalue())
    assert record["ok"] is False
    assert record["error"]["code"] == code
    assert "Traceback" not in stderr.getvalue()


def test_equation_placeholders_avoid_user_names_and_source_text() -> None:
    """Solver ``=`` placeholders must not shadow names in scope or in source."""
    for expression in (
        "solve(x - 1 = 0) + caseq_1",
        "caseq_1 + solve(x - 1 = 0)",
        "solve(x - 1 = 0, y - 2 = 0) + caseq_3",
        "solve(caseq_1 - 1 = 0)",
    ):
        replacements, rewritten = cas_module._equation_call_arguments(
            expression,
            NumberStyle.DECIMAL_POINT,
            names=None,
            parse_cell=lambda text: text,
        )
        assert replacements
        assert all(name not in expression.casefold() for name in replacements), (
            rewritten
        )
    replacements, rewritten = cas_module._equation_call_arguments(
        "solve(x - 1 = 0) + caseq_1",
        NumberStyle.DECIMAL_POINT,
        names={"caseq_0": 5, "caseq_1": 7},
        parse_cell=lambda text: text,
    )
    assert all(name not in {"caseq_0", "caseq_1"} for name in replacements)
    assert "caseq_1" in rewritten
    assert parse_symbolic("solve(caseq_1 - 1 = 0)") == [1]


@pytest.mark.parametrize(
    "expression",
    [
        "ans = 5",
        "ans = 5?",
        "who = 5",
        "who_ls = 5",
        "symbols(ans)",
        "symbols(who)",
        "symbols(who_ls)",
        "f(ans) := ans + 1",
        "f(who) := 1",
        "f(who_ls) := 1",
    ],
)
def test_cas_reserved_names_are_consistent_across_definitions(expression: str) -> None:
    """Assignment, ``:=`` definitions, and ``symbols()`` share one reserved set."""
    session = SymbolicSession()
    with pytest.raises(CalculatorError) as error:
        session.evaluate(expression)
    assert error.value.code == "cas_reserved_name"
    assert session.evaluate("who") == ""


def test_cas_who_never_duplicates_ans() -> None:
    session = SymbolicSession()
    session.evaluate("1 + 1")
    session._variables["ans"] = sympy.Integer(2)
    assert session.evaluate("who") == "ans"
