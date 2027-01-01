"""Integration checks for the parsing pipeline and real command-line process."""

import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from faridasadov_calculator import (
    NumberStyle,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    to_rpn,
    tokenize,
)
from faridasadov_calculator.cli import _expression_args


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
    assert tokenize(" -SİN(PI) + 2,5e-2 ^ 3 ", "comma") == [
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
        [sys.executable, "-m", "faridasadov_calculator", *args],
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
    assert "Hata: Sıfıra bölme veya mod alma tanımsızdır" in result.stdout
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


@pytest.mark.parametrize("flag", ["-e", "--expression"])
@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("-2**2", "-4"),
        ("-(2+3)", "-5"),
        ("-sin(pi/2)", "-1"),
        ("--2", "2"),
        ("--pi", f"{math.pi}"),
        ("-e", f"{-math.e}"),
    ],
)
def test_cli_negative_expression(flag: str, expression: str, expected: str) -> None:
    result = _run_cli(flag, expression)
    assert result.returncode == 0
    assert result.stdout == f"Sonuç: {expected}\n"
    assert result.stderr == ""


@pytest.mark.parametrize(
    "args",
    [
        ("-e",),
        ("-e", "--number-style", "point"),
        ("-e", "--bogus"),
        ("--expression", "--bogus"),
        ("-e", "--pi=1"),
        ("-e", "-x"),
        ("-e", "--session-file"),
    ],
)
def test_cli_missing_expression(args: tuple[str, ...]) -> None:
    result = _run_cli(*args)
    assert result.returncode == 2
    assert "expected one argument" in result.stderr


def test_cli_attached_option_like_expression_is_still_evaluated() -> None:
    result = _run_cli("-e=--bogus")
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Bilinmeyen fonksiyon veya sabit: 'bogus'" in result.stderr


def test_expression_args_distinguishes_options_from_double_unary_names() -> None:
    assert _expression_args(["-e", "--pi=1"]) == ["-e", "--pi=1"]
    assert _expression_args(["-e", "--pi"]) == ["-e=--pi"]


def test_expression_args_keeps_every_parser_option_out_of_expression_values() -> None:
    """The non-expression set is derived from the parser, so it cannot drift.

    A hand-maintained copy silently missed options such as ``--session-file``;
    only ``-e`` itself may be consumed as the ``-e`` value.
    """
    from faridasadov_calculator.cli import _build_parser

    options = set(_build_parser("tr")._option_string_actions)
    for option in sorted(options - {"-e"}):
        assert _expression_args(["-e", option]) == ["-e", option]


def test_expression_args_skips_reprocessing_of_value_option_values() -> None:
    """Value tokens pass through untouched instead of being re-interpreted.

    Without the pairwise entry a value such as ``-e`` would be re-read by
    the expression branch and rewritten to ``-e=...``; the five value
    options added here (``--config``, ``--session-file``, ``--bit-width``,
    ``--wrt``, ``--order``) used to be missing from that list.
    """
    assert _expression_args(["--session-file", "-e", "2+2"]) == [
        "--session-file",
        "-e",
        "2+2",
    ]
    assert _expression_args(["--wrt", "-e", "x"]) == ["--wrt", "-e", "x"]
    assert _expression_args(["--bit-width", "-8"]) == ["--bit-width", "-8"]
    # A real option after a value-taking option is left for argparse to
    # diagnose, and a missing value at end of argv keeps that diagnostic.
    assert _expression_args(["--session-file", "--json"]) == [
        "--session-file",
        "--json",
    ]
    assert _expression_args(["--session-file"]) == ["--session-file"]


@pytest.mark.parametrize("filename", ["expressions.txt", "-"])
def test_cli_rejects_conflicting_input_modes(filename: str) -> None:
    result = _run_cli("-e", "2+2", filename)
    assert result.returncode == 2
    assert "birlikte kullanılamaz" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_cli_file_read_errors(tmp_path: Path, kind: str) -> None:
    source = tmp_path / "expressions.txt"
    if kind == "directory":
        source.mkdir()
    result = _run_cli(str(source))
    assert result.returncode == 1
    assert "Hata: Girdi okunamadı:" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_cli_file_with_bad_bytes_reports_the_line_and_keeps_going(
    tmp_path: Path,
) -> None:
    """One undecodable byte must not discard the rest of the file."""
    source = tmp_path / "expressions.txt"
    source.write_bytes(b"2+3\n\xff\n4*5\n")
    result = _run_cli(str(source))
    assert result.returncode == 1
    assert result.stdout == "Sonuç: 5\nSonuç: 20\n"
    assert "Satır 2: Hata: Geçersiz UTF-8 baytı (0xff)" in result.stderr
    assert "Traceback" not in result.stderr


def test_cli_file_with_bom_is_read_normally(tmp_path: Path) -> None:
    source = tmp_path / "expressions.txt"
    source.write_bytes(b"\xef\xbb\xbf2+3\n")
    result = _run_cli(str(source))
    assert result.returncode == 0
    assert result.stdout == "Sonuç: 5\n"
    assert result.stderr == ""


def test_cli_end_of_options_preserves_filename(tmp_path: Path) -> None:
    source = tmp_path / "expressions.txt"
    source.write_text("2+3\n", encoding="utf-8")
    result = _run_cli("--", str(source))
    assert result.returncode == 0
    assert result.stdout == "Sonuç: 5\n"


def test_cli_batch_exits_nonzero_after_reporting_line_errors() -> None:
    result = _run_cli("-", input_text="2 + 3\n1 / 0\n4 * 5\n")
    assert result.returncode == 1
    assert result.stdout == "Sonuç: 5\nSonuç: 20\n"
    assert result.stderr == "Satır 2: Hata: Sıfıra bölme veya mod alma tanımsızdır\n"


def test_cli_rejects_duplicate_expression_and_abbreviations() -> None:
    duplicate = _run_cli("-e", "1+1", "-e", "2+2")
    assert duplicate.returncode == 2
    assert "yalnızca bir kez belirtilebilir" in duplicate.stderr

    abbreviated = _run_cli("--expr", "2+2")
    assert abbreviated.returncode == 2
    assert "unrecognized arguments" in abbreviated.stderr


def test_expression_args_skips_values_of_every_value_taking_option() -> None:
    """Every parser option that takes a value keeps all of its value tokens.

    Value tokens that look like ``-e`` must not be re-read as the expression
    flag, while a real ``-e`` after them is still attached as ``-e=...``.
    The option list is read from the parser, so a new value option is covered
    without editing this test.
    """
    from faridasadov_calculator.cli import _build_parser

    parser = _build_parser("tr")
    value_actions = [
        action
        for action in parser._actions
        if action.option_strings
        and action.nargs != 0
        and type(action).__name__ == "_StoreAction"
        and "-e" not in action.option_strings
    ]
    assert value_actions, "parser should expose value-taking options"
    for action in value_actions:
        option = action.option_strings[0]
        count = action.nargs if isinstance(action.nargs, int) else 1
        values = ["-e"] * count
        assert _expression_args([option, *values, "2+2"]) == [
            option,
            *values,
            "2+2",
        ], option
        assert _expression_args([option, *values, "-e", "2+2"]) == [
            option,
            *values,
            "-e=2+2",
        ], option
