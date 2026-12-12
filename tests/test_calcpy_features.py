"""Tests for the four features ported from calcpy.

Postfix/Unicode math symbols (`5!`, `√x`, `x²`, `°`, superscripts, extra
multiplication dots), limited safe function definitions (`f(a) := ...`),
automatic equation solving, and size abbreviations with engineering prefixes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from decimal import Decimal
from io import StringIO

import pytest
import sympy

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    SymbolicSession,
    evaluate_complex,
    evaluate_expression,
    parse_symbolic,
    run,
    simplify_polynomial,
    symbolic_operation,
    to_rpn,
    tokenize,
)
from faridasadov_calculator.cli import _preview_result
from faridasadov_calculator.tokenizer import TokenType


def _code(action: Callable[[], object]) -> str:
    """Invoke a zero-argument callable and return its calculator error code."""
    with pytest.raises(CalculatorError) as error:
        action()
    return error.value.code


# ---------------------------------------------------------------------------
# Feature 1: postfix factorial, radicals, superscripts, degree, dot aliases.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("5!", 120.0),
        ("3! + 1", 7.0),
        ("2 * 5!", 240.0),
        ("5! - 1", 119.0),
        ("(1 + 1)!", 2.0),
        ("5! + √9", 123.0),
        ("√9", 3.0),
        ("√81 + √4", 11.0),
        ("√(1 + 8)", 3.0),
        ("√2 * 3", 3 * 2**0.5),
        ("2√4", 4.0),
        ("√√16", 2.0),
        ("sin(√4)", math.sin(2)),
        ("√2 ** 3", 2**1.5),
        ("min(√4, 9)", 2.0),
        ("2²", 4.0),
        ("(1 + 1)²", 4.0),
        ("10⁻²", 0.01),
        ("2³ + 10⁻²", 8.01),
        ("2⁰", 1.0),
        ("90°", 1.5707963267948966),
        ("180°", 3.141592653589793),
        ("(90)°", 1.5707963267948966),
        ("50%°", 0.5 * 3.141592653589793 / 180),
        ("2⋅3 + 4∙5 + 1•6", 32.0),
        ("−6 × 2∙3", -36.0),
    ],
)
def test_postfix_and_unicode_math_symbols(expression: str, expected: float) -> None:
    assert evaluate_expression(expression) == pytest.approx(expected)


def test_math_symbol_rpn_markers() -> None:
    assert to_rpn(tokenize("5!")) == [5.0, "factorial"]
    assert to_rpn(tokenize("√9")) == [9.0, "sqrt"]
    assert to_rpn(tokenize("90°")) == [90.0, "degree"]
    tokens = tokenize("4MB")
    assert [(token.type, token.value) for token in tokens] == [
        (TokenType.NUMBER, 4.0),
        (TokenType.CONSTANT, "MB"),
    ]


def test_superscripts_respect_precision_mode_and_overflow() -> None:
    assert evaluate_expression("2²", precision=30) == Decimal("4")
    assert evaluate_expression("10⁻²", precision=30) == Decimal("0.01")
    # An exponent too large for binary64 overflows like any other literal.
    assert _code(lambda: evaluate_expression("2" + "²" * 310)) == "overflow"


def test_postfix_symbol_error_paths() -> None:
    assert _code(lambda: evaluate_expression("√")) == "missing_operand"
    assert _code(lambda: evaluate_expression("!")) == "invalid_expression"
    assert _code(lambda: evaluate_expression("°")) == "invalid_expression"
    # "!=" keeps its meaning: "!" is not a factorial before "=".
    assert _code(lambda: evaluate_expression("5!=3")) == "invalid_character"
    assert _code(lambda: evaluate_expression("10⁻")) == "invalid_character"
    assert _code(lambda: evaluate_expression("√-4")) == "sqrt_domain"


def test_complex_mode_supports_new_symbols_except_factorial() -> None:
    assert evaluate_complex("√-4") == 2j
    assert evaluate_complex("2²") == 4 + 0j
    assert evaluate_complex("10⁻²") == 0.01 + 0j
    assert evaluate_complex("4MB/1MB") == 4 + 0j
    assert _code(lambda: evaluate_complex("5!")) == "complex_unsupported"


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("4G/3.2n", 4e9 / 3.2e-9 + 0j),
        ("2k", 2000 + 0j),
        ("2k*i", 2000j),
        ("1+2k*i", 1 + 2000j),
        ("2m*i", 0.002j),
        ("2M*i", 2e6j),
        ("2µ*i", 2e-6j),
        ("2μ*i", 2e-6j),
        ("2u*i", 2e-6j),
        ("1p*i", 1e-12j),
        ("k*i", 1000j),
        ("sqrt(-4k)", (4000**0.5) * 1j),
    ],
)
def test_complex_mode_supports_engineering_prefixes(
    expression: str, expected: complex
) -> None:
    assert evaluate_complex(expression, unit_prefixes=True) == pytest.approx(expected)


def test_complex_prefixes_require_the_flag() -> None:
    assert _code(lambda: evaluate_complex("2k")) == "unknown_name"
    assert _code(lambda: evaluate_complex("4G/3.2n")) == "unknown_name"
    assert _code(lambda: evaluate_complex("2k*i")) == "unknown_name"


# ---------------------------------------------------------------------------
# Feature 4: size abbreviations and engineering prefixes.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("4MB - 32KB", 4161536.0),
        ("(34MB - 1024KB) / 1MB", 33.0),
        ("1TB / 1GB", 1024.0),
        ("10MB / 1MB", 10.0),
        ("1KB", 1024.0),
        ("1GB", 2**30),
        ("1TB", 2**40),
        ("1 / 2MB", 1 / (2 * 1024**2)),
        ("2k + 1", 2001.0),
        ("2k / 2", 1000.0),
        ("4G / 3.2n", 4e9 / 3.2e-9),
        ("1.5m", 0.0015),
        ("2µ", 2e-6),
        ("2μ", 2e-6),
        ("1p", 1e-12),
        ("2M", 2e6),
    ],
)
def test_sizes_are_always_on_and_prefixes_need_the_flag(
    expression: str, expected: float
) -> None:
    assert evaluate_expression(expression, unit_prefixes=True) == pytest.approx(
        expected, rel=1e-12
    )


@pytest.mark.parametrize("expression", ["4MB - 32KB", "1TB / 1GB", "1KB"])
def test_sizes_work_without_the_flag(expression: str) -> None:
    assert evaluate_expression(expression) == evaluate_expression(
        expression, unit_prefixes=True
    )


def test_prefix_letters_are_unknown_names_without_the_flag() -> None:
    assert _code(lambda: evaluate_expression("2k")) == "unknown_name"
    assert _code(lambda: tokenize("2k")) == "unknown_name"
    assert _code(lambda: evaluate_expression("4Mx")) == "unknown_name"
    # The prefix spelling is case-sensitive: "m" and "M" differ.
    assert evaluate_expression("2m", unit_prefixes=True) == pytest.approx(0.002)
    assert evaluate_expression("2M", unit_prefixes=True) == pytest.approx(2e6)


def test_bound_names_win_over_prefixes() -> None:
    session = CalculatorSession(unit_prefixes=True)
    session.evaluate("k = 5")
    assert session.evaluate("2k") == 10.0
    # Without the session flag the same input is still an unknown name.
    assert _code(lambda: CalculatorSession().evaluate("2k")) == "unknown_name"


def test_size_constants_resolve_in_symbolic_polynomials() -> None:
    assert simplify_polynomial("x² + KB") == "x^2 + 1024"


def test_cas_sizes_and_prefixes() -> None:
    assert SymbolicSession().evaluate("4MB - 32KB") == 4161536
    assert SymbolicSession().evaluate("(34MB - 1024KB) / 1MB") == 33
    assert SymbolicSession(unit_prefixes=True).evaluate("2k") == 2000
    # Without the flag a prefix letter becomes a free symbol in CAS mode.
    assert str(SymbolicSession().evaluate("2k")) == "2*k"
    assert parse_symbolic("2k", unit_prefixes=True) == 2000
    assert symbolic_operation("4G/3.2n", "evaluate", unit_prefixes=True) == (
        1250000000000000000
    )


def test_cas_supports_the_new_math_symbols_exactly() -> None:
    session = SymbolicSession()
    assert session.evaluate("√9") == 3
    assert session.evaluate("5!") == 120
    assert session.evaluate("2²") == 4
    assert session.evaluate("10⁻²") == sympy.Rational(1, 100)
    assert session.evaluate("90°") == sympy.pi / 2
    assert session.evaluate("180°") == sympy.pi
    assert session.evaluate("√2 ** 3") == sympy.sqrt(2) ** 3


# ---------------------------------------------------------------------------
# Feature 3: automatic equation solving.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("x + 1 = 0", "[-1]"),
        ("2*x - 6 = 0", "[3]"),
        ("(x + 1)*(x - 3) = 0", "[-1, 3]"),
        ("2*x = 1MB", "[524288]"),
    ],
)
def test_equations_auto_solve(expression: str, expected: str) -> None:
    session = CalculatorSession()
    assert session.evaluate(expression) == expected
    # Solving does not create session variables.
    assert dict(session.variables) == {}


def test_bare_name_left_side_is_still_an_assignment() -> None:
    session = CalculatorSession()
    assert session.evaluate("x = 5") == 5.0
    assert session.last_assignment == "x"
    assert session.variables["x"] == 5.0
    assert session.evaluate("x + 1") == 6.0


def test_assignment_guards_are_unchanged() -> None:
    session = CalculatorSession()
    assert _code(lambda: session.evaluate("= 1")) == "invalid_character"
    assert _code(lambda: session.evaluate("5 =")) == "cas_invalid_equation"
    assert _code(lambda: session.evaluate("x <= 5")) == "cas_invalid_equation"
    assert _code(lambda: session.evaluate("x = 1 = 2")) == "invalid_assignment"
    assert _code(lambda: session.evaluate("name =  ")) == "missing_operand"


def test_string_session_values_are_left_to_the_solver_as_symbols() -> None:
    session = CalculatorSession()
    session.evaluate("b = to_binary(5)")
    assert session.evaluate("x + b = 1") == "[{b: 1 - x}]"


def test_auto_solve_result_has_no_numeric_preview() -> None:
    assert _preview_result("x + 1 = 0", CalculatorSession()) is None
    assert _preview_result("2 + 3", CalculatorSession()) == 5


# ---------------------------------------------------------------------------
# Feature 2: limited, safe := function definitions.
# ---------------------------------------------------------------------------


def test_define_and_call_a_two_parameter_function() -> None:
    session = SymbolicSession()
    function = session.evaluate("f(a, b) := a^2 + b^2")
    assert isinstance(function, sympy.Lambda)
    assert session.last_assignment == "f"
    assert session.ans is function
    assert session.evaluate("f(3, 4)") == 25
    assert session.evaluate("f(1, 2) + 1") == 6


def test_single_and_zero_parameter_definitions() -> None:
    session = SymbolicSession()
    session.evaluate("g(x) := x * 2")
    assert session.evaluate("g(5)") == 10
    session.evaluate("k() := 42")
    assert session.evaluate("k()") == 42


def test_definitions_compose_with_earlier_functions() -> None:
    session = SymbolicSession()
    session.evaluate("f(a, b) := a^2 + b^2")
    session.evaluate("h(x) := f(x, x)")
    assert session.evaluate("h(3)") == 18


def test_parameters_shadow_session_values_only_inside_the_body() -> None:
    session = SymbolicSession()
    session.evaluate("a = 5")
    session.evaluate("f(a) := a * 2")
    assert session.evaluate("f(3)") == 6


def test_stateless_call_of_a_lambda_passed_through_names() -> None:
    function = sympy.Lambda(
        (sympy.Symbol("a"), sympy.Symbol("b")),
        sympy.Symbol("a") ** 2 + sympy.Symbol("b") ** 2,
    )
    assert parse_symbolic("f(3, 4)", names={"f": function}) == 25


@pytest.mark.parametrize(
    ("expression", "expected_code"),
    [
        ("x := 5", "cas_invalid_function_definition"),
        ("f(a) :=", "cas_invalid_function_definition"),
        ("f(a) :== 5", "cas_invalid_function_definition"),
        ("g(a)(b) := 1", "cas_invalid_function_definition"),
        ("f(a, a) := a", "cas_invalid_function_definition"),
        ("f(1) := 1", "cas_invalid_name"),
        ("_f(a) := 1", "cas_invalid_name"),
        ("f(pi) := pi", "cas_reserved_name"),
        ("pi(x) := x", "cas_reserved_name"),
        ("sqrt(x) := x", "cas_reserved_name"),
        ("ans(x) := x", "cas_reserved_name"),
    ],
)
def test_malformed_definitions_are_rejected(
    expression: str, expected_code: str
) -> None:
    assert _code(lambda: SymbolicSession().evaluate(expression)) == expected_code


def test_calling_with_the_wrong_arity_is_rejected() -> None:
    session = SymbolicSession()
    session.evaluate("f(a, b) := a + b")
    assert _code(lambda: session.evaluate("f(1)")) == "cas_function_arguments"
    assert _code(lambda: session.evaluate("f(1, 2, 3)")) == "cas_function_arguments"


def test_numeric_sessions_still_reject_the_colon_syntax() -> None:
    # The numeric parser falls back to the equation solver, where ":"
    # remains a character error.
    assert _code(lambda: CalculatorSession().evaluate("f(x):=x")) == (
        "invalid_character"
    )


# ---------------------------------------------------------------------------
# CLI wiring for the new features.
# ---------------------------------------------------------------------------


def test_cli_evaluates_symbols_sizes_and_solving_in_batch() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "-"],
        stdin=StringIO("5!\n√9\n2²\n4MB - 32KB\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == ("Result: 120\nResult: 3\nResult: 4\nResult: 4161536\n")
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(["--language", "en", "-e", "x + 1 = 0"], stdout=stdout, stderr=stderr)
    assert status == 0
    assert stdout.getvalue() == "Result: [-1]\n"


def test_cli_unit_prefixes_flag() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "-e", "4G / 3.2n"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue().startswith("Result: 1.2499999999999997e+18")
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(["--language", "en", "-e", "4G / 3.2n"], stdout=stdout, stderr=stderr)
    assert status == 1
    assert stdout.getvalue() == ""
    assert "Unknown function or constant: 'g'" in stderr.getvalue()

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "-"],
        stdin=StringIO("2k\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == "Result: 2000\n"

    # The flag also reaches the standalone symbolic operations.
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "--simplify", "-e", "2k"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == "Result: 2000\n"


def test_cli_complex_unit_prefixes_flag() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "--complex", "-e", "4G/3.2n"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue().startswith("Result: 1.2499999999999997e+18")
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "--complex", "-e", "2k*i"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == "Result: 0+2000i\n"
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--unit-prefixes", "--complex", "--json", "-e", "2k*i"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert json.loads(stdout.getvalue()) == {
        "ok": True,
        "result": {"real": 0, "imag": 2000},
        "number_type": "complex",
    }
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--complex", "-e", "4G/3.2n"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert stdout.getvalue() == ""
    assert "Unknown function or constant: 'g'" in stderr.getvalue()


def test_cli_help_lists_the_unit_prefixes_flag() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(["--help"], stdout=stdout, stderr=stderr)
    assert status == 0
    assert "--unit-prefixes" in stdout.getvalue()


def test_cli_cas_batch_defines_and_calls_functions() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--cas", "-"],
        stdin=StringIO("f(a, b) := a^2 + b^2\nf(3, 4)\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert stdout.getvalue() == ("f = Lambda((a, b), a^2 + b^2)\nResult: 25\n")
    assert stderr.getvalue() == ""


def test_cli_json_reports_solved_equations_as_text() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json", "-e", "x + 1 = 0"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    record = json.loads(stdout.getvalue())
    assert record["ok"] is True
    assert record["result"] == "[-1]"


# ---------------------------------------------------------------------------
# Regression: solving must not substitute a bound session variable.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value", "expression", "expected"),
    [
        ("x", 5.0, "x + 1 = 0", "[-1]"),
        ("x", 5.0, "2*x - 6 = 0", "[3]"),
        ("x", 5.0, "x^2 = 4", "[-2, 2]"),
        ("a", 3.0, "a^2 - 9 = 0", "[-3, 3]"),
        ("x", 5.0, "1 = 1", "[]"),
        ("x", 5.0, "2 = 3", "[]"),
    ],
)
def test_solving_ignores_bound_session_values(
    name: str, value: float, expression: str, expected: str
) -> None:
    """A session variable is a name to solve for, not a value to substitute.

    Binding ``x = 5`` and then asking ``x + 1 = 0`` used to substitute 5 into
    both sides, find no free symbol, and silently return ``[]`` ("no
    solutions"). Equation solving stays independent of session state.
    """
    session = CalculatorSession()
    assert session.evaluate(f"{name} = {value}") == value
    assert session.evaluate(expression) == expected
    # Solving still never creates or mutates variables.
    assert dict(session.variables) == {name: value}


def test_solving_uses_pi_and_size_constants_from_the_grammar() -> None:
    session = CalculatorSession()
    assert session.evaluate("2*x = 1MB") == "[524288]"
    assert session.evaluate("x^2 = 2*pi") != "[]"


# ---------------------------------------------------------------------------
# Regression: periodic equations return the complete solution set.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("sin(x)=0", "{2*n*pi or 2*n*pi + pi | n in Z}"),
        ("tan(x)=0", "{n*pi | n in Z}"),
        ("sin(x)=1", "{2*n*pi + pi/2 | n in Z}"),
    ],
)
def test_periodic_equations_report_infinite_families(
    expression: str, expected: str
) -> None:
    """``sin(x)=0`` used to report the two-value sample ``[0, pi]``."""
    from faridasadov_calculator import format_symbolic_result

    assert format_symbolic_result(symbolic_operation(expression, "solve")) == expected


def test_periodic_equation_json_matches_text_family() -> None:
    from faridasadov_calculator import symbolic_json_result

    payload = symbolic_json_result(symbolic_operation("tan(x)=0", "solve"))
    assert payload["result"] == "{n*pi | n in Z}"
    assert payload["number_type"] == "symbolic"


def test_finite_equations_keep_list_form() -> None:
    assert symbolic_operation("x^2 + 2 = 11", "solve") == [-3, 3]
    assert symbolic_operation("x^3-x=0", "solve") == [-1, 0, 1]


def test_contradiction_and_tautology_stay_empty_lists() -> None:
    assert symbolic_operation("2 = 3", "solve") == []
    assert symbolic_operation("1 = 1", "solve") == []
