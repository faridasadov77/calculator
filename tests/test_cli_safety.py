"""Regression tests for safe diagnostics, bounded input and exact display."""

import io
import math
import sys

import pytest

from faridasadov_calculator import CalculatorError
from faridasadov_calculator.cli import _caret_lines, _format_result, main
from faridasadov_calculator.core import MAX_EXPRESSION_LENGTH


class TrackingInput(io.StringIO):
    """Fail if the CLI attempts an unbounded read."""

    def readline(self, size: int = -1) -> str:  # type: ignore[override]
        assert 0 < size <= MAX_EXPRESSION_LENGTH + 2
        return super().readline(size)


def test_diagnostic_escapes_terminal_controls_and_bidi(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "stdin", TrackingInput("1 + \x1b]0;title\x07\u202e\n2+2\n")
    )
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "-"])
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == "Result: 4\n"
    assert "\x1b" not in captured.err
    assert "\x07" not in captured.err
    assert "\u202e" not in captured.err
    assert "\\x1b" in captured.err
    assert "\\x07" in captured.err
    assert "\\u202e" in captured.err


def test_caret_accounts_for_escaped_controls() -> None:
    error = CalculatorError("invalid_character", character="?", position=3)
    excerpt, caret = _caret_lines("1\t+?", error)
    assert excerpt == "  1\\t+?"
    assert excerpt[caret.index("^")] == "?"


def test_argparse_error_escapes_controls(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--language", "en", "--number-style", "bad\x1b[2J", "-e", "1"])
    err = capsys.readouterr().err
    assert "\x1b" not in err
    assert "\\x1b" in err


def test_batch_drains_oversized_lines_and_preserves_ans(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = TrackingInput("7\n" + "1" * (3 * MAX_EXPRESSION_LENGTH) + "\nans+1\n")
    monkeypatch.setattr(sys, "stdin", source)
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "-"])
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == "Result: 7\nResult: 8\n"
    assert "Line 2: Error: Expression is too long" in captured.err


def test_interactive_recovers_after_oversized_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "stdin", TrackingInput(" " * (MAX_EXPRESSION_LENGTH + 1) + "\n2+2\nq\n")
    )
    main(["--language", "en"])
    output = capsys.readouterr().out
    assert "Error: Expression is too long" in output
    assert "Result: 4" in output
    assert "Goodbye!" in output


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_exact_limit_is_accepted(
    ending: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "stdin", TrackingInput(" " * (MAX_EXPRESSION_LENGTH - 1) + "1" + ending)
    )
    main(["--language", "en", "-"])
    assert capsys.readouterr().out == "Result: 1\n"


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_one_over_limit_is_rejected(
    ending: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "stdin", TrackingInput("1" * (MAX_EXPRESSION_LENGTH + 1) + ending)
    )
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "-"])
    assert error.value.code == 1
    assert "Line 1: Error: Expression is too long" in capsys.readouterr().err


def test_ans_and_display_agree(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", TrackingInput("1.0000000000000002\nans-1\n"))
    main(["--language", "en", "-"])
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["Result: 1.0000000000000002", "Result: 2.220446049250313e-16"]
    assert float(lines[0].split(": ")[1]) - 1 == float(lines[1].split(": ")[1])


@pytest.mark.parametrize("value", [1 / 3, 1.0000000000000002, math.pi, 5e-324, 1e20])
def test_display_round_trips(value: float) -> None:
    assert float(_format_result(value)) == value


def test_oversized_final_line_without_newline(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", TrackingInput("1" * (MAX_EXPRESSION_LENGTH + 2)))
    with pytest.raises(SystemExit):
        main(["--language", "en", "-"])
    assert "Line 1: Error: Expression is too long" in capsys.readouterr().err


def test_interactive_eof_exits_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", TrackingInput(""))
    main(["--language", "en"])
    assert "Goodbye!" in capsys.readouterr().out
