"""Regression coverage for aggregate, percent, complex, symbolic and unit APIs."""

import json
from decimal import Decimal, localcontext
from io import StringIO

import pytest

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    convert_units,
    eval_rpn,
    evaluate_complex,
    evaluate_expression,
    run,
    simplify_polynomial,
    to_rpn,
    tokenize,
)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("gcd(-36, 0, 48)", 12),
        ("gcd(0, 0)", 0),
        ("lcm(-8, 6, 10)", 120),
        ("lcm(3, 0, -7)", 0),
        ("sum(2)", 2),
        ("sum(1, 2*3, -1)", 6),
        ("product(2, -3, 4)", -24),
        ("20%", 0.2),
        ("200+10%", 220),
        ("200−10%", 180),
        ("200+(-10%)", 180),
        ("(200+10%)+10%", 242),
        ("200*(10%)", 20),
        ("50%*200", 100),
        ("200×(5+5)%", 20),
        ("50%^2", 0.25),
        ("sum(10%, 20%)", 0.3),
        ("7%4", 3),
        ("5 % -3", -1),
        ("10%+3", 1),
        ("10%(3+1)", 2),
        ("(10%)+3", 3.1),
    ],
)
def test_advanced_real_math(expression: str, expected: float) -> None:
    assert evaluate_expression(expression) == pytest.approx(expected)


def test_precision_and_rpn() -> None:
    assert evaluate_expression("sum(0,1;0,2)", "comma", precision=20) == Decimal("0.3")
    assert evaluate_expression("product(1e250, 1e250)") == Decimal("1e500")
    assert evaluate_expression("gcd(9007199254740993, 3)", precision=20) == Decimal(3)
    assert evaluate_expression("lcm(9007199254740992, 3)") == Decimal(27021597764222976)
    assert evaluate_expression("gcd(1e400, 5)") == Decimal(5)
    assert evaluate_expression("12,5%", "comma", precision=20) == Decimal("0.125")
    assert to_rpn(tokenize("40+50%")) == [40.0, 50.0, "percent", "+"]
    assert eval_rpn([40.0, 50.0, "percent", "+"]) == 60
    session = CalculatorSession(precision=20)
    assert session.evaluate("total=200+10%") == Decimal(220)
    assert session.evaluate("ans*10%") == Decimal(22)


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("gcd(1)", "function_arity"),
        ("gcd(1.5, 2)", "domain"),
        ("gcd(1e-350, 1)", "domain"),
        ("lcm(1e1000, 1)", "overflow"),
        ("lcm(1e999, 1e999+1)", "overflow"),
        ("product()", "function_arity"),
        ("10%%", "invalid_expression"),
        ("%", "invalid_expression"),
        ("1e-999999999%", "underflow"),
    ],
)
def test_real_errors(expression: str, code: str) -> None:
    # High precision here also retains the +1 in the pair of coprime integers.
    precision = (
        1000 if expression.startswith("lcm") else 2 if code == "underflow" else None
    )
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression(expression, precision=precision)
    assert exc.value.code == code


def test_percent_consumes_operation() -> None:
    with pytest.raises(CalculatorError, match="1 işlem"):
        evaluate_expression("200+10%", max_operations=1)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("(1 + 2i)^2", -3 + 4j),
        ("sqrt(-4)", 2j),
        ("(-1)^0.5", 1j),
        ("(1+i)/(1-i)", 1j),
        ("ln(-1)", 3.141592653589793j),
        ("abs(3-4i)", 5 + 0j),
        ("exp(pi*i)", -1 + 0j),
        ("+I", 1j),
    ],
)
def test_complex_math(expression: str, expected: complex) -> None:
    assert evaluate_complex(expression) == pytest.approx(expected)
    assert evaluate_complex("1,5i", "comma") == 1.5j


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("1/(i-i)", "division_zero"),
        ("ln(0)", "domain"),
        ("exp(1000i+1000)", "overflow"),
        ("1e500", "overflow"),
        ("1e-500", "underflow"),
        ("max(i, 2)", "complex_unsupported"),
        ("(i+)", "missing_operand"),
    ],
)
def test_complex_errors(expression: str, code: str) -> None:
    with pytest.raises(CalculatorError) as exc:
        evaluate_complex(expression)
    assert exc.value.code == code


def test_complex_is_opt_in() -> None:
    with pytest.raises(CalculatorError, match="Karekök"):
        evaluate_expression("sqrt(-4)")
    with pytest.raises(CalculatorError, match="0 işlem"):
        evaluate_complex("i^2", max_operations=0)
    assert CalculatorSession().evaluate("i=2") == 2


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("4G/3.2n", 4e9 / 3.2e-9 + 0j),
        ("2k*i", 2000j),
        ("1+2k*i", 1 + 2000j),
        ("2m*i", 0.002j),
    ],
)
def test_complex_with_unit_prefixes(expression: str, expected: complex) -> None:
    assert evaluate_complex(expression, unit_prefixes=True) == pytest.approx(expected)
    with pytest.raises(CalculatorError) as exc:
        evaluate_complex(expression)
    assert exc.value.code == "unknown_name"


def test_complex_cli_with_unit_prefixes() -> None:
    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--unit-prefixes", "--complex", "-e", "4G/3.2n"],
            stdout=stdout,
            stderr=stderr,
        )
        == 0
    )
    assert stdout.getvalue().startswith("Result: 1.2499999999999997e+18")
    assert not stderr.getvalue()

    stdout, stderr = StringIO(), StringIO()
    assert (
        run(
            ["--language", "en", "--complex", "-e", "4G/3.2n"],
            stdout=stdout,
            stderr=stderr,
        )
        == 1
    )
    assert "Unknown function or constant: 'g'" in stderr.getvalue()


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("(x-1)^2", "x^2 - 2*x + 1"),
        ("-(x+1) + +(x-1)", "-2"),
        ("(x^2-1) / 3", "1/3*x^2 - 1/3"),
        ("(x+1)(x-1)", "x^2 - 1"),
        ("x^0 + 0x", "1"),
        ("x - x", "0"),
        ("(x + 1) * (x - 1) - x^2", "-1"),
        ("-x - x^3", "-x^3 - x"),
    ],
)
def test_exact_polynomials(expression: str, expected: str) -> None:
    assert simplify_polynomial(expression) == expected
    assert simplify_polynomial(expected) == expected


def test_polynomial_derivative_and_locale() -> None:
    assert simplify_polynomial("(x+1)^3", derivative=True) == "3*x^2 + 6*x + 3"
    assert simplify_polynomial("5/2", derivative=True) == "0"
    assert simplify_polynomial("0,1x + 0,2x", "comma") == "3/10*x"
    assert simplify_polynomial("x/3 + x/3 - 2x/3") == "0"


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("1/(x-x)", "division_zero"),
        ("1/x", "symbolic_unsupported"),
        ("x^-1", "symbolic_unsupported"),
        ("x^0.5", "symbolic_unsupported"),
        ("x^33", "symbolic_limit"),
        ("x^32*x", "symbolic_limit"),
        ("1e513", "symbolic_limit"),
        ("(1e300)^3", "symbolic_limit"),
        ("x" * 513, "expression_too_long"),
        ("sin(x)", "symbolic_unsupported"),
        ("pi*x", "symbolic_unsupported"),
    ],
)
def test_polynomial_errors(expression: str, code: str) -> None:
    with pytest.raises(CalculatorError) as exc:
        simplify_polynomial(expression)
    assert exc.value.code == code


def test_polynomial_respects_operation_limit() -> None:
    with pytest.raises(CalculatorError, match="0 işlem"):
        simplify_polynomial("x+1", max_operations=0)


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (1.5, "km", "m", "1500"),
        (1, "in", "cm", "2.54"),
        (1, "lb", "g", "453.59237"),
        (2, "h", "min", "120"),
        (1, " m³ ", "l", "1000"),
        (36, "km/h", "m/s", "10"),
        (Decimal("32"), "°F", "°C", "0"),
        (100, "C", "F", "212"),
        (-40, "F", "C", "-40"),
        (0, "K", "C", "-273.15"),
    ],
)
def test_units(
    value: int | float | Decimal, source: str, target: str, expected: str
) -> None:
    assert convert_units(value, source, target) == Decimal(expected)


def test_unit_precision_and_bounds() -> None:
    with localcontext() as context:
        context.prec = 2
        assert convert_units(1, "m", "ft", precision=8) == Decimal("3.2808399")
        assert convert_units(32, "F", "C", precision=2) == Decimal(0)
        assert convert_units(Decimal("1e999999999"), "m", "m") == Decimal("1e999999999")
    cases: list[tuple[int | float | Decimal, str, str, str]] = [
        (1, "unknown", "m", "unknown_unit"),
        (1, "m", "s", "incompatible_units"),
        (True, "m", "cm", "domain"),
        (float("inf"), "m", "cm", "domain"),
        (Decimal("1e999999999"), "km", "m", "overflow"),
        (Decimal("1e-1000000100"), "m", "km", "underflow"),
    ]
    for value, source, target, code in cases:
        with pytest.raises(CalculatorError) as exc:
            convert_units(value, source, target)
        assert exc.value.code == code


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["--complex", "-e", "(1-i)^2"], "Result: 0-2i"),
        (
            ["--complex", "--json", "-e=-i"],
            {"ok": True, "result": {"real": 0, "imag": -1}, "number_type": "complex"},
        ),
        (["--simplify", "-e", "(x+1)^2"], "Result: x^2 + 2*x + 1"),
        (["--convert", "K", "C", "--precision", "2", "-e", "273.15"], "Result: 0"),
        (
            ["--differentiate", "--json", "-e", "x^2"],
            {"ok": True, "result": "2*x", "number_type": "symbolic"},
        ),
        (
            ["--convert", "km", "m", "--number-style", "comma", "-e", "1,5 + 0,5"],
            "Result: 2000",
        ),
    ],
)
def test_advanced_cli(arguments: list[str], expected: str | dict[str, object]) -> None:
    stdout, stderr = StringIO(), StringIO()
    assert run(["--language", "en", *arguments], stdout=stdout, stderr=stderr) == 0
    assert not stderr.getvalue()
    text = stdout.getvalue().strip()
    assert (text if isinstance(expected, str) else json.loads(text)) == expected


@pytest.mark.parametrize(
    ("arguments", "status", "error_text"),
    [
        (["--complex"], 2, "require -e"),
        (["--simplify", "-e", "x", "--precision", "20"], 2, "do not support"),
        (["--complex", "-e", "i", "--angle-unit", "degrees"], 2, "do not support"),
        (["--convert", "m", "s", "-e", "1"], 1, "Incompatible units"),
    ],
)
def test_advanced_cli_errors(
    arguments: list[str], status: int, error_text: str
) -> None:
    stdout, stderr = StringIO(), StringIO()
    assert run(["--language", "en", *arguments], stdout=stdout, stderr=stderr) == status
    assert error_text in stderr.getvalue()
    assert not stdout.getvalue()
