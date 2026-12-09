"""Integration checks for the parsing pipeline and real command-line process."""

import math
import os
import subprocess
import sys

import pytest

from calculator import (
    NumberStyle,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    to_rpn,
    tokenize,
)


@pytest.mark.parametrize(
    ("expression", "expected_rpn", "expected"),
    [
        ("-2^2", [2.0, 2.0, "**", "u-"], -4.0),
        ("2^-2^2", [2.0, 2.0, 2.0, "**", "u-", "**"], 0.0625),
        ("sqrt(9)+sin(pi/2)", [9.0, "sqrt", math.pi, 2.0, "/", "sin", "+"], 4.0),
        ("10-3-2", [10.0, 3.0, "-", 2.0, "-"], 5.0),
    ],
)
def test_tokenize_to_rpn_to_result(
    expression: str, expected_rpn: list[str | float], expected: float
) -> None:
    rpn = to_rpn(tokenize(expression))
    assert rpn == expected_rpn
    assert eval_rpn(rpn) == pytest.approx(expected)
    assert evaluate_expression(expression) == pytest.approx(expected)


def test_tokenizer_normalizes_aliases_and_preserves_unary_minus() -> None:
    assert tokenize(" -SİN(PI) + 2,5e-2 ^ 3 ") == [
        Token(TokenType.UNARY_MINUS, "-"),
        Token(TokenType.FUNCTION, "sin"),
        Token(TokenType.LPAREN, "("),
        Token(TokenType.CONSTANT, "pi"),
        Token(TokenType.RPAREN, ")"),
        Token(TokenType.OPERATOR, "+"),
        Token(TokenType.NUMBER, 0.025),
        Token(TokenType.OPERATOR, "**"),
        Token(TokenType.NUMBER, 3.0),
    ]


@pytest.mark.parametrize("style", [NumberStyle.AUTO, NumberStyle.DECIMAL_COMMA])
def test_comma_and_point_expressions_agree_when_unambiguous(style: NumberStyle) -> None:
    comma = "(2,5 + 0,25) * 1,2e2"
    point = comma.replace(",", ".")
    assert evaluate_expression(comma, style) == evaluate_expression(
        point, NumberStyle.DECIMAL_POINT
    )


def _run_cli(*args: str, input_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "calculator", *args],
        input=input_text,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=10,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )


def test_cli_process_recovers_from_error_and_exits_on_eof() -> None:
    result = _run_cli(input_text="1/0\n2^3\n")
    assert result.returncode == 0
    assert result.stderr == ""
    assert "Hata: Sıfıra bölme tanımsızdır" in result.stdout
    assert "Sonuç: 8" in result.stdout
    assert result.stdout.index("Hata:") < result.stdout.index("Sonuç: 8")
    assert result.stdout.rstrip().endswith("Güle güle!")


def test_cli_process_respects_number_style() -> None:
    result = _run_cli("--number-style", "comma", input_text="1,000\n1.000\nquit\n")
    assert result.returncode == 0
    assert "Sonuç: 1" in result.stdout
    assert "Hata:" in result.stdout
    assert result.stdout.index("Sonuç: 1") < result.stdout.index("Hata:")
    assert result.stdout.rstrip().endswith("Güle güle!")


@pytest.mark.parametrize(
    ("style", "invalid", "valid"),
    [("point", "2,5 + 1,5", "2.5 + 1.5"), ("comma", "2.5 + 1.5", "2,5 + 1,5")],
)
def test_cli_fixed_style_rejects_other_decimal_and_recovers(
    style: str, invalid: str, valid: str
) -> None:
    result = _run_cli("--number-style", style, input_text=f"{invalid}\n{valid}\nquit\n")
    assert result.returncode == 0
    assert "Hata:" in result.stdout
    assert "Sonuç: 4" in result.stdout
    assert result.stdout.index("Hata:") < result.stdout.index("Sonuç: 4")


def test_cli_process_rejects_invalid_option_before_starting() -> None:
    result = _run_cli("--number-style", "unknown")
    assert result.returncode == 2
    assert "geçersiz sayı biçimi" in result.stderr
    assert "Hesap Makinesi" not in result.stdout


def test_cli_process_help_does_not_start_interactive_loop() -> None:
    result = _run_cli("--help")
    assert result.returncode == 0
    assert "--number-style" in result.stdout
    assert "İşlem girin" not in result.stdout
    assert result.stderr == ""
