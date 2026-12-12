"""Coverage for extended expression syntax and CLI localization."""

import io
import math
import subprocess
import sys
from importlib.metadata import version as distribution_version
from pathlib import Path

import pytest

import faridasadov_calculator as calculator
from faridasadov_calculator import NumberStyle, evaluate_expression, main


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
    "expression", ["5 3", "pie", "asin(2)", "acos(-2)", "5%0", "2sin 3"]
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
    exec("from faridasadov_calculator import *", namespace)  # noqa: S102
    assert set(namespace) - {"__builtins__"} == set(calculator.__all__)
    assert "math" not in namespace and "argparse" not in namespace
    assert {
        "MAX_EXPRESSION_LENGTH",
        "evaluate_display",
        "evaluate_for_display",
    } <= set(calculator.__all__)


def test_version_is_sourced_once_from_build_metadata() -> None:
    assert distribution_version("faridasadov-expression-calculator") == (
        calculator.__version__
    )


def test_english_interactive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inputs = iter(["sin(pi)", "1/0", "q"])
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(inputs)
    )
    main(["--language", "en"])
    out = capsys.readouterr().out
    assert "Calculator" in out and "Result: 0" in out
    assert "Error: Division or modulo by zero is undefined" in out
    assert "Goodbye!" in out


def run_cli(*args: str, input_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "calculator.py"),
            *args,
        ],
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )


def test_english_batch_and_help() -> None:
    result = run_cli(
        "--language",
        "en",
        "--number-style",
        "auto",
        "-",
        input_text="2pi\n1/0\n1,000\n",
    )
    assert result.returncode == 1
    assert result.stdout == "Result: 6.283185307179586\n"
    assert "Line 2: Error: Division" in result.stderr
    assert "Line 3: Error: Ambiguous number" in result.stderr
    assert "1000" in result.stderr and "1.000" in result.stderr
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
    assert evaluate_expression("0 ** sin(pi)") == 0.0
    with pytest.raises(calculator.CalculatorError):
        evaluate_expression("(-1) ** sin(pi)")


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("(-1) ** sin(pi)", "1"),
        ("sqrt(-sin(pi))", "0"),
        ("0 ** sin(pi)", "1"),
    ],
)
def test_cli_display_roots_apply_before_reporting_errors(
    expression: str, expected: str
) -> None:
    result = run_cli("--language", "en", "-e", expression)
    assert result.returncode == 0
    assert result.stdout == f"Result: {expected}\n"
    assert result.stderr == ""


def test_cli_display_rescue_does_not_hide_genuine_domain_errors() -> None:
    result = run_cli("--language", "en", "-e", "sqrt(-1)")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == ("Error: Square root of a negative number is undefined\n")


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("-sin(pi)", "0"),
        ("2*sin(pi)", "0"),
        ("1+2*sin(pi)", "1"),
        ("sin(pi)+1e-20", "1e-20"),
        ("abs(cos(pi/2))", "0"),
        ("sin(pi+1e-10)", None),
    ],
)
def test_nested_trig_display(expression: str, expected: str | None) -> None:
    from faridasadov_calculator.cli import _display_result

    result = evaluate_expression(expression)
    displayed = _display_result(expression, result, NumberStyle.AUTO)  # type: ignore[arg-type]
    if expected is None:
        assert float(displayed) == pytest.approx(result)
        assert float(displayed) != 0
    else:
        assert displayed == expected


def test_display_rejects_division_by_snapped_root_with_precomputed_raw() -> None:
    from faridasadov_calculator.cli import _display_result

    expression = "1/sin(pi)"
    result = evaluate_expression(expression)
    with pytest.raises(calculator.CalculatorError) as error:
        _display_result(expression, result, NumberStyle.AUTO)  # type: ignore[arg-type]
    assert error.value.code == "division_zero"
    assert evaluate_expression("sin(pi)") != 0.0


def test_environment_style_precedence(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "point")
    main(["-e", "3.142"])
    assert "3.142" in capsys.readouterr().out
    # Explicit option wins over environment; explicit API argument wins over both.
    main(["--number-style", "comma", "-e", "1,414"])
    assert "1.414" in capsys.readouterr().out
    main(["--number-style", "comma", "-e", "9.807"], style="point")
    assert "9.807" in capsys.readouterr().out
    assert (
        evaluate_expression("3.142") == 3.142
    )  # Environment does not alter the Python API.
    with pytest.raises(ValueError):
        evaluate_expression("3,142")


def test_environment_style_invalid_and_override(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "invalid")
    with pytest.raises(SystemExit) as excinfo:
        main(["--language", "en", "-e", "1"])
    assert excinfo.value.code == 2
    assert "Unknown number style: 'invalid'" in capsys.readouterr().err
    main(["--number-style", "point", "-e", "3.142"])
    assert "3.142" in capsys.readouterr().out
    main(["-e", "3.142"], style="point")
    assert "3.142" in capsys.readouterr().out


def test_environment_style_batch_and_interactive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "comma")
    inputs = iter(["1,414", "q"])
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(inputs)
    )
    main([])
    assert "1.414" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO("9,807\n"))
    main(["-"])
    assert "9.807" in capsys.readouterr().out


def test_error_codes_and_diagnostics() -> None:
    from faridasadov_calculator import CalculatorError, parse_number

    with pytest.raises(CalculatorError) as error:
        evaluate_expression("5.2.3")
    assert error.value.code == "invalid_number"
    assert "binlik" not in str(error.value)
    assert error.value.localized("en") == "Invalid number format: '5.2.3'"
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("1,000,000")
    assert error.value.code == "grouping"
    assert "thousands separators" in error.value.localized("en")
    for literal, code in [("1e1000000000", "overflow"), ("inf", "infinity")]:
        with pytest.raises(CalculatorError) as error:
            parse_number(literal)
        assert error.value.code == code


def test_environment_option_can_restore_auto(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "point")
    with pytest.raises(SystemExit) as excinfo:
        main(["--number-style", "auto", "-e", "3.142"])
    assert excinfo.value.code == 1
    assert "Belirsiz" in capsys.readouterr().err


def test_file_batch_uses_environment(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "point")
    path = tmp_path / "expressions.txt"
    path.write_text("3.142\n1.414\n", encoding="utf-8")
    main([str(path)])
    assert capsys.readouterr().out.splitlines() == ["Sonuç: 3.142", "Sonuç: 1.414"]
