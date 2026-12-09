"""Coverage for extended expression syntax and CLI localization."""

import math
import subprocess
import sys
from pathlib import Path

import pytest

import calculator
from calculator import NumberStyle, evaluate_expression, main


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("+5", 5),
        ("5 + +3", 8),
        ("+-2**2", -4),
        ("2**+3", 8),
        ("2**-+2", 0.25),
        ("-5 % 3", 1),
        ("5 % -3", -1),
        ("2+7%4*3", 11),
        ("2pi", 2 * math.pi),
        ("2e", 2 * math.e),
        ("2e3", 2000),
        ("2(3+4)", 14),
        ("(1+2)(3+4)", 21),
        ("2sin(pi/2)", 2),
        ("sqrt(4)3", 6),
        ("2pi^2", 2 * math.pi**2),
        ("abs(-2)", 2),
        ("asin(1)", math.pi / 2),
        ("acos(0)", math.pi / 2),
        ("atan(1)", math.pi / 4),
        ("exp(1)", math.e),
        ("floor(-2.5)", -3),
        ("ceil(-2.5)", -2),
    ],
)
def test_extended_expressions(expression: str, expected: float) -> None:
    assert evaluate_expression(expression) == pytest.approx(expected)


@pytest.mark.parametrize(
    "expression", ["5 3", "pie", "asin(2)", "acos(-2)", "exp(1000)", "5%0", "2sin 3"]
)
def test_invalid_extended_expressions(expression: str) -> None:
    with pytest.raises(ValueError):
        evaluate_expression(expression)


def test_implicit_multiplication_respects_number_style() -> None:
    assert evaluate_expression("2,5pi", NumberStyle.DECIMAL_COMMA) == pytest.approx(
        2.5 * math.pi
    )
    with pytest.raises(ValueError):
        evaluate_expression("1,000pi")


def test_public_wildcard_namespace() -> None:
    namespace: dict[str, object] = {}
    exec("from calculator import *", namespace)  # noqa: S102
    assert set(namespace) - {"__builtins__"} == set(calculator.__all__)
    assert "math" not in namespace and "argparse" not in namespace


def test_english_interactive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inputs = iter(["sin(pi)", "1/0", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    main(["--language", "en"])
    out = capsys.readouterr().out
    assert "Calculator" in out and "Result: 0" in out
    assert "Error: Division or modulo by zero is undefined" in out
    assert "Goodbye!" in out


def run_cli(*args: str, input_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(Path(__file__).with_name("calculator.py")), *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )


def test_english_batch_and_help() -> None:
    result = run_cli("--language", "en", "-", input_text="2pi\n1/0\n1,000\n")
    assert result.returncode == 1
    assert "Result: 6.28318530717959" in result.stdout
    assert (
        "Error: Division" in result.stdout
        and "Error: Ambiguous number" in result.stdout
    )
    assert "1000" in result.stdout and "1.000" in result.stdout
    help_result = run_cli("--language", "en", "--help")
    assert (
        help_result.returncode == 0 and "Expression calculator." in help_result.stdout
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("sin(pi)", "0"),
        ("tan(2pi)", "0"),
        ("cos(pi/2)", "0"),
        ("sin(1e-20)", "1e-20"),
        ("1e-20", "1e-20"),
    ],
)
def test_display_precision(expression: str, expected: str) -> None:
    result = run_cli("--language", "en", "-e", expression)
    assert result.returncode == 0
    assert result.stdout == f"Result: {expected}\n"


def test_api_keeps_raw_float() -> None:
    assert evaluate_expression("sin(pi)") == math.sin(math.pi) != 0
