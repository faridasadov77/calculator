"""Regression tests for default and configurable evaluation work limits."""

import json
from decimal import Decimal, localcontext
from io import StringIO
from pathlib import Path

import pytest

import faridasadov_calculator.cas as cas_module
from faridasadov_calculator import (
    DEFAULT_MAX_OPERATIONS,
    MAX_CAS_NESTING_DEPTH,
    CalculatorError,
    CalculatorSession,
    SymbolicSession,
    eval_rpn,
    evaluate_display,
    evaluate_expression,
    evaluate_for_display,
    parse_symbolic,
    run,
    symbolic_operation,
)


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


def test_cli_operation_budget_single_expression_and_embedded_run() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        [
            "--language",
            "en",
            "--json",
            "-e",
            "1 + 2 * 3",
            "--max-operations",
            "2",
        ],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert json.loads(stdout.getvalue()) == {
        "ok": True,
        "result": 7,
        "number_type": "float",
    }
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1", "--json", "-e", "1+2*3"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert json.loads(stdout.getvalue())["error"]["code"] == "resource_limit"
    assert stderr.getvalue() == ""


def test_cli_zero_budget_accepts_literals_but_counts_function_calls() -> None:
    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--max-operations", "0", "--json", "-e", "42"],
            stdout=stdout,
            stderr=stderr,
        )
        == 0
    )
    assert json.loads(stdout.getvalue())["result"] == 42

    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            [
                "--language",
                "en",
                "--max-operations",
                "0",
                "--json",
                "-e",
                "sqrt(4)",
            ],
            stdout=stdout,
            stderr=stderr,
        )
        == 1
    )
    assert json.loads(stdout.getvalue())["error"]["code"] == "resource_limit"


@pytest.mark.parametrize("input_mode", ["stdin", "file"])
def test_cli_operation_budget_batch_input(input_mode: str, tmp_path: Path) -> None:
    expressions = "answer = 1 + 2 * 3\n42\n"
    if input_mode == "stdin":
        source_arg = "-"
        stdin = StringIO(expressions)
    else:
        source = tmp_path / "expressions.txt"
        source.write_text(expressions, encoding="utf-8")
        source_arg = str(source)
        stdin = StringIO()

    stdout, stderr = StringIO(), StringIO()
    status = run(
        [
            "--language",
            "en",
            "--max-operations",
            "1",
            "--json",
            source_arg,
        ],
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert status == 1
    assert records[0]["error"]["code"] == "resource_limit"
    assert records[0]["line"] == 1
    assert records[1]["result"] == 42
    assert records[1]["line"] == 2
    assert stderr.getvalue() == ""


def test_cli_operation_budget_json_stdin_mode() -> None:
    """Implicit JSON streams behave like batch input: errors exit non-zero."""
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1", "--json"],
        stdin=StringIO("1 + 2 * 3\n42\n"),
        stdout=stdout,
        stderr=stderr,
    )
    records = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert status == 1
    assert records[0]["error"]["code"] == "resource_limit"
    assert records[1]["result"] == 42
    assert stderr.getvalue() == ""


def test_cli_operation_budget_interactive_mode_continues_after_exhaustion() -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", "1"],
        stdin=StringIO("1 + 2 * 3\n42\nq\n"),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert "Evaluation resource limit exceeded (1 operations)" in stdout.getvalue()
    assert "Result: 42" in stdout.getvalue()
    assert stderr.getvalue() == ""


@pytest.mark.parametrize("value", ["-1", "not-an-integer"])
def test_cli_rejects_invalid_operation_budgets(value: str) -> None:
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--max-operations", value, "-e", "42"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 2
    assert "--max-operations" in stderr.getvalue()


def test_numeric_default_budget_bounds_ordinary_arithmetic() -> None:
    assert DEFAULT_MAX_OPERATIONS == 10_000
    at_limit = "+".join(["1"] * (DEFAULT_MAX_OPERATIONS + 1))
    over_limit = "+".join(["1"] * (DEFAULT_MAX_OPERATIONS + 2))

    assert evaluate_expression(at_limit) == DEFAULT_MAX_OPERATIONS + 1
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression(over_limit)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": DEFAULT_MAX_OPERATIONS}

    # Trusted Python callers can still explicitly opt out of the work budget.
    assert (
        evaluate_expression(over_limit, max_operations=None)
        == DEFAULT_MAX_OPERATIONS + 2
    )


def test_rpn_and_session_entry_points_apply_the_default_budget() -> None:
    rpn: list[str | float | Decimal] = [1.0] * (DEFAULT_MAX_OPERATIONS + 1)
    rpn.extend(["+"] * DEFAULT_MAX_OPERATIONS)
    assert eval_rpn(rpn) == DEFAULT_MAX_OPERATIONS + 1
    with pytest.raises(CalculatorError) as caught:
        eval_rpn([*rpn, 1.0, "+"])
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": DEFAULT_MAX_OPERATIONS}

    expression = "+".join(["1"] * (DEFAULT_MAX_OPERATIONS + 2))
    session = CalculatorSession()
    with pytest.raises(CalculatorError) as caught:
        session.evaluate(expression)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": DEFAULT_MAX_OPERATIONS}
    assert session.evaluate(expression, max_operations=None) == (
        DEFAULT_MAX_OPERATIONS + 2
    )


def test_display_validation_and_rendering_share_one_work_budget() -> None:
    raw = evaluate_expression("sin(pi)")
    assert evaluate_display("sin(pi)", result=raw, max_operations=2) == 0.0
    with pytest.raises(CalculatorError) as caught:
        evaluate_display("sin(pi)", result=raw, max_operations=1)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 1}


@pytest.mark.parametrize(
    ("expression", "accepted", "expected"),
    [
        # No trig call: one pass, so the raw result is one operation.
        ("1+1", 1, 2.0),
        # A trig call is validated raw and then re-evaluated with snapped
        # roots, so the cheapest accepted limit is twice its operation count.
        ("sin(pi)", 2, 0.0),
        ("cos(pi/2)", 4, 0.0),
        ("sin(pi)+2", 4, 2),
        ("0**sin(pi)", 4, 1.0),
    ],
)
def test_display_passes_share_one_budget(
    expression: str, accepted: int, expected: object
) -> None:
    """Pin the work cost of the exact-root display convention.

    The display path deliberately does not silently degrade: below its cost
    the run never returns a different value — it reports the raw error when
    there is one (see the next test) and ``resource_limit`` otherwise.
    """
    assert evaluate_for_display(expression, max_operations=accepted) == expected
    with pytest.raises(CalculatorError) as caught:
        evaluate_for_display(expression, max_operations=accepted - 1)
    assert caught.value.code in {"resource_limit", "sqrt_domain", "complex_power"}


@pytest.mark.parametrize(
    ("expression", "code", "failed"),
    [
        # ``sqrt(-sin(pi))`` and ``(-1)**sin(pi)`` fail on the raw value for
        # three operations but display fine once the display pass also fits;
        # between those points the raw error is reported, not the budget.
        ("sqrt(-sin(pi))", "sqrt_domain", (3, 4, 5)),
        ("(-1)**sin(pi)", "complex_power", (3, 4, 5)),
    ],
)
def test_display_keeps_the_raw_error_until_the_display_pass_fits(
    expression: str, code: str, failed: tuple[int, ...]
) -> None:
    for limit in failed:
        with pytest.raises(CalculatorError) as caught:
            evaluate_for_display(expression, max_operations=limit)
        assert caught.value.code == code
        # The display failure is not chained onto the reported raw error.
        assert caught.value.__cause__ is None


def test_huge_decimal_exponent_is_rejected_before_power_work() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("2 ** 1e1000000")
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": DEFAULT_MAX_OPERATIONS}

    # Two tokens do not make a large tower cheap: its Decimal fallback spends
    # additional work units based on the exponent's bit length.
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("9**9**9", max_operations=2)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 2}

    # Ordinary powers and trivial bases retain their cheap behavior.
    assert evaluate_expression("2**3", max_operations=1) == 8.0
    assert evaluate_expression("1 ** 1e1000000") == Decimal(1)


def test_fractional_high_precision_power_consumes_decimal_work() -> None:
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("2 ** 0.5", precision=1000, max_operations=100)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 100}
    with localcontext() as context:
        context.prec = 1000
        expected = Decimal(2).sqrt()
    assert evaluate_expression("2 ** 0.5", precision=1000) == expected


def test_factorial_and_combinatorics_charge_internal_factor_work() -> None:
    assert evaluate_expression("factorial(16)", max_operations=1) == float(
        20_922_789_888_000
    )
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("factorial(17)", max_operations=1)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 1}
    for expression in ("factorial(10000)", "ncr(10000,5000)", "npr(10000,10000)"):
        with pytest.raises(CalculatorError) as caught:
            evaluate_expression(expression, max_operations=100)
        assert caught.value.code == "resource_limit"
        assert caught.value.details == {"limit": 100}

    # The existing maximum factorial fits once, but a short repeated expression
    # cannot hide a second full factorial behind another single function token.
    maximum_factorial = evaluate_expression("10000!")
    assert isinstance(maximum_factorial, Decimal)
    assert maximum_factorial.adjusted() == 35659
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("10000! + 10000!")
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": DEFAULT_MAX_OPERATIONS}


def test_variadic_and_wide_integer_builtins_charge_argument_work() -> None:
    assert evaluate_expression("sum(1,2,3)", max_operations=2) == 6.0
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression("sum(1,2,3)", max_operations=1)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 1}

    wide = "9" * 1000
    with pytest.raises(CalculatorError) as caught:
        evaluate_expression(f"gcd({wide},{wide})", max_operations=50)
    assert caught.value.code == "resource_limit"
    assert caught.value.details == {"limit": 50}


def test_decimal_functions_and_constants_are_budgeted() -> None:
    for expression in ("sin(1)", "stdev(1,2)"):
        with pytest.raises(CalculatorError) as caught:
            evaluate_expression(expression, precision=1000, max_operations=100)
        assert caught.value.code == "resource_limit"
        assert caught.value.details == {"limit": 100}

    # Logical constant work is charged on every resolution, so cache warmth
    # from earlier tests cannot change the result of the same budgeted call.
    for expression in ("pi", "e", "pi", "e"):
        with pytest.raises(CalculatorError) as caught:
            evaluate_expression(expression, precision=1000, max_operations=100)
        assert caught.value.code == "resource_limit"
        assert caught.value.details == {"limit": 100}


def test_cli_default_budget_and_override_apply_to_numeric_mode() -> None:
    expression = "+".join(["1"] * (DEFAULT_MAX_OPERATIONS + 2))
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--json", "-e", expression],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert json.loads(stdout.getvalue()) == {
        "ok": False,
        "error": {
            "code": "resource_limit",
            "message": "Evaluation resource limit exceeded (10000 operations)",
        },
    }
    assert stderr.getvalue() == ""

    stdout, stderr = StringIO(), StringIO()
    status = run(
        [
            "--language",
            "en",
            "--json",
            "--max-operations",
            str(DEFAULT_MAX_OPERATIONS + 1),
            "-e",
            expression,
        ],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert json.loads(stdout.getvalue()) == {
        "ok": True,
        "result": DEFAULT_MAX_OPERATIONS + 2,
        "number_type": "float",
    }
    assert stderr.getvalue() == ""


def test_cli_help_calls_budget_work_not_a_time_limit() -> None:
    stdout, stderr = StringIO(), StringIO()
    assert run(["--language", "en", "--help"], stdout=stdout, stderr=stderr) == 0
    assert "operation/work budget" in stdout.getvalue()
    assert "not a time limit" in stdout.getvalue()
    assert "10000 numeric, 512 CAS" in stdout.getvalue()
    assert stderr.getvalue() == ""


@pytest.mark.parametrize("mode", ["parse", "operation", "session"])
@pytest.mark.parametrize("kind", ["parentheses", "unary_minus", "unary_sqrt"])
def test_symbolic_excessive_nesting_is_a_controlled_limit(mode: str, kind: str) -> None:
    depth = MAX_CAS_NESTING_DEPTH + 1
    if kind == "parentheses":
        source = "(" * depth + "x" + ")" * depth
    elif kind == "unary_minus":
        source = "- " * depth + "1"
    else:
        source = "√" * depth + "x"

    with pytest.raises(CalculatorError) as caught:
        if mode == "parse":
            parse_symbolic(source, max_operations=4096)
        elif mode == "operation":
            symbolic_operation(source, max_operations=4096)
        else:
            SymbolicSession().evaluate(source, max_operations=4096)
    assert caught.value.code == "cas_limit"
    assert caught.value.details == {"limit": MAX_CAS_NESTING_DEPTH}


def test_symbolic_nesting_limit_allows_its_exact_boundary() -> None:
    depth = MAX_CAS_NESTING_DEPTH
    assert parse_symbolic(
        "(" * depth + "x" + ")" * depth, max_operations=0
    ) == parse_symbolic("x")
    assert parse_symbolic("-" * depth + "1", max_operations=depth) == 1


def test_deeply_nested_matrix_cannot_escape_as_recursion_error() -> None:
    # Before the structural guard, 260 nested matrix cells raised a raw
    # RecursionError after recursively re-entering _parse_with_budget.
    source = "x"
    for _ in range(260):
        source = f"(({source},1),(1,2))"
    assert len(source) <= cas_module.MAX_CAS_EXPRESSION_LENGTH
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic(source, max_operations=4096)
    assert caught.value.code == "cas_limit"
    assert caught.value.details == {"limit": MAX_CAS_NESTING_DEPTH}


def test_symbolic_recursion_guard_converts_unexpected_parser_recursion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def recurse(*_args: object, **_kwargs: object) -> None:
        raise RecursionError

    monkeypatch.setattr(cas_module, "_cas_tokens", recurse)
    with pytest.raises(CalculatorError) as caught:
        parse_symbolic("x + 1")
    assert caught.value.code == "cas_limit"
    assert caught.value.details == {"limit": MAX_CAS_NESTING_DEPTH}
    assert caught.value.__cause__ is None


def test_symbolic_nesting_scan_ignores_quoted_datetime_payloads() -> None:
    escaped_quote = "\\" + '"'
    quoted = 'd"' + escaped_quote + " " + "(+-" * 300 + '"'
    cas_module._check_symbolic_nesting(quoted)  # must not raise


def test_cas_cli_reports_nesting_limit_without_a_traceback() -> None:
    depth = MAX_CAS_NESTING_DEPTH + 1
    source = "(" * depth + "x" + ")" * depth
    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--language", "en", "--cas", "-e", source],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 1
    assert stdout.getvalue() == ""
    assert (
        f"Symbolic computation limit exceeded ({MAX_CAS_NESTING_DEPTH})"
        in stderr.getvalue()
    )
    assert "Traceback" not in stderr.getvalue()
    assert "RecursionError" not in stderr.getvalue()
