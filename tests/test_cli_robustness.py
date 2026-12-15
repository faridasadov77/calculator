"""Regression tests for the CLI's output-stream and encoding robustness.

Real command-line processes are used where the behaviour depends on the
interpreter (stdio encodings, closed pipes, signals); in-process tests cover
the helpers that decide what gets printed.
"""

import errno
import io
import os
import selectors
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from faridasadov_calculator import CalculatorError, main
from faridasadov_calculator.cli import (
    _caret_lines,
    _escape_controls,
    _is_unknown_option,
    _text_width,
)


def _run_cli(
    *args: str, env: dict[str, str] | None = None, input_text: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "faridasadov_calculator", *args],
        input=input_text,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=30,
        env={**os.environ, **(env or {})},
        check=False,
    )


# ---------------------------------------------------------------------------
# Option-shaped expression arguments
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "unknown"),
    [
        ("-e", False),
        ("--pi", False),
        ("--2", False),
        ("-2pi", False),
        ("--ans", False),
        ("--nan", False),
        ("-log2(8)", False),
        ("-floor(2.5)", False),
        ("-x", True),
        ("--x", True),
        ("--pi=1", True),
        ("-e=2", True),
        ("-pi2", False),
        ("-e2", False),
        ("-ans2", False),
        ("-ex", True),
    ],
)
def test_unknown_option_detection(value: str, unknown: bool) -> None:
    assert _is_unknown_option(value) is unknown


@pytest.mark.parametrize("value", ["-log2(8)", "-floor(2.5)", "-sqrt(4)"])
def test_negated_function_calls_reach_the_evaluator(value: str) -> None:
    result = _run_cli("--language", "en", "-e", value)
    assert result.returncode == 0
    assert result.stdout.startswith("Result: -")


def test_oversized_shift_exits_without_a_traceback() -> None:
    result = _run_cli("--language", "en", "-e", "1 << 1024")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "Error: Numeric value or result is too large (overflow)\n"
    assert "Traceback" not in result.stderr


# ---------------------------------------------------------------------------
# Narrow / unusual stdout encodings
# ---------------------------------------------------------------------------


def test_turkish_ui_survives_ascii_stdout() -> None:
    result = _run_cli("-e", "1+1", env={"PYTHONIOENCODING": "ascii"})
    assert result.returncode == 0
    assert result.stdout == "Sonu\\xe7: 2\n"
    assert result.stderr == ""


def test_turkish_ui_uses_native_text_when_the_encoding_allows_it() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "faridasadov_calculator", "-e", "1+1"],
        capture_output=True,
        timeout=30,
        env={**os.environ, "PYTHONIOENCODING": "latin-1"},
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.replace(b"\r\n", b"\n") == b"Sonu\xe7: 2\n"
    assert result.stderr == b""


def test_turkish_diagnostics_survive_ascii_stderr() -> None:
    result = _run_cli("-e", "sqrt(-1)", env={"PYTHONIOENCODING": "ascii"})
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Karek\\xf6k" in result.stderr
    assert "Traceback" not in result.stderr


# ---------------------------------------------------------------------------
# Closed downstream pipes and interrupts
# ---------------------------------------------------------------------------


def test_single_expression_broken_pipe_exits_quietly() -> None:
    writer = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "faridasadov_calculator",
            "--language",
            "en",
            "-e",
            "1+1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=False,
    )
    assert writer.stdout is not None
    writer.stdout.close()
    returncode = writer.wait(timeout=30)
    assert writer.stderr is not None
    stderr = writer.stderr.read()
    assert returncode == 1, stderr
    assert b"BrokenPipe" not in stderr
    writer.stderr.close()


def test_batch_broken_pipe_is_not_reported_as_an_input_error() -> None:
    reader, writer = os.pipe()
    os.close(reader)  # the "consumer" is already gone
    process = subprocess.Popen(
        [sys.executable, "-m", "faridasadov_calculator", "--language", "en", "-"],
        stdin=subprocess.PIPE,
        stdout=writer,
        stderr=subprocess.PIPE,
        close_fds=True,
    )
    os.close(writer)
    _, stderr = process.communicate(input=b"1+1\n" * 20000, timeout=60)
    assert process.returncode == 1, stderr
    assert b"Could not read input" not in stderr
    assert b"Traceback" not in stderr


@pytest.mark.skipif(
    os.name == "nt", reason="SIGINT delivery to a subprocess requires a Windows console"
)
@pytest.mark.parametrize("mode", ["batch", "interactive"])
def test_keyboard_interrupt_exits_without_traceback(mode: str) -> None:
    """Ctrl-C while waiting for input is a normal exit, not a crash."""
    args = ["--language", "en"] + (["-"] if mode == "batch" else [])
    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "faridasadov_calculator", *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdin is not None
    process.stdin.write(b"1+1\n")
    process.stdin.flush()
    assert process.stdout is not None
    output = bytearray()
    interactive_prompt = b"Enter expression (e.g. 5 + 3): "
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            if mode == "interactive" and output.count(interactive_prompt) >= 2:
                break
            if mode == "batch" and b"Result: 2\n" in output:
                break
            assert selector.select(timeout=15), (
                f"calculator did not reach the input prompt; output was {output!r}"
            )
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            output.extend(chunk)
    if mode == "interactive":
        assert output.count(interactive_prompt) >= 2, output
        assert b"Result: 2\n" in output
    else:
        assert b"Result: 2\n" in output
    process.send_signal(signal.SIGINT)
    _, stderr = process.communicate(timeout=30)
    if mode == "interactive":
        # Interactive mode catches the interrupt and says goodbye.
        assert process.returncode == 0
    assert b"Traceback" not in stderr
    assert b"KeyboardInterrupt" not in stderr


# ---------------------------------------------------------------------------
# Diagnostic rendering helpers
# ---------------------------------------------------------------------------


def test_escape_controls_keeps_printable_text_and_escapes_controls() -> None:
    assert _escape_controls("2 + 5") == "2 + 5"
    assert _escape_controls("2\t+") == "2\\t+"
    assert _escape_controls("2\x00+") == "2\\x00+"
    assert _escape_controls("\u202e") == "\\u202e"


def test_text_width_counts_wide_and_combining_characters() -> None:
    assert _text_width("") == 0
    assert _text_width("abc") == 3
    assert _text_width("\u65e5\u672c") == 4
    assert _text_width("e\u0301") == 1
    assert _text_width("\\t") == 2  # backslash + t after escaping


def test_caret_aligns_under_wide_characters() -> None:
    error = CalculatorError("invalid_character", character="\uff1f", position=6)
    first, caret = _caret_lines("\u65e5\u672c + \uff1f", error)
    assert first == "  \u65e5\u672c + \uff1f"
    # 2 margin + 2 wide chars (4 cells) + space + plus + space + margin = 11.
    assert caret == " " * 11 + "^"
    assert _text_width(first[: caret.index("^")]) == caret.index("^")


def test_caret_aligns_after_combining_marks() -> None:
    error = CalculatorError("invalid_character", character="?", position=3)
    first, caret = _caret_lines("e\u0301+?", error)
    assert first == "  e\u0301+?"
    assert caret == " " * 4 + "^"


# ---------------------------------------------------------------------------
# Batch file encoding
# ---------------------------------------------------------------------------


def test_failed_stream_reconfiguration_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli

    class Broken:
        def reconfigure(self, **kwargs: object) -> None:
            raise ValueError("closed")

    class NoReconfigure:
        pass

    monkeypatch.setattr(sys, "stdout", Broken())
    monkeypatch.setattr(sys, "stderr", NoReconfigure())
    cli._configure_streams()  # must not raise


def test_exit_after_output_failure_tolerates_missing_fileno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli

    class NoFileno(io.StringIO):
        def fileno(self) -> int:
            raise io.UnsupportedOperation("no fileno")

    monkeypatch.setattr(sys, "stdout", NoFileno())
    with pytest.raises(SystemExit) as raised:
        cli._exit_after_output_failure(7)
    assert raised.value.code == 7


def test_devnull_redirect_ignores_open_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli

    def fail_open(*args: object, **kwargs: object) -> int:
        raise OSError("no /dev/null")

    monkeypatch.setattr(os, "open", fail_open)
    cli._redirect_stdout_to_devnull()  # must not raise
    with pytest.raises(SystemExit) as raised:
        cli._exit_after_output_failure(9)
    assert raised.value.code == 9


def test_batch_file_with_bom_and_crlf(tmp_path: Path) -> None:
    source = tmp_path / "expressions.txt"
    source.write_bytes(b"\xef\xbb\xbf2+3\r\n4*5\r\n")
    result = _run_cli("--language", "en", str(source))
    assert result.returncode == 0
    assert result.stdout == "Result: 5\nResult: 20\n"
    assert result.stderr == ""


def test_batch_file_rejects_overlong_lines(tmp_path: Path) -> None:
    source = tmp_path / "expressions.txt"
    source.write_text("1" * 100_002 + "\n2+2\n", encoding="utf-8")
    result = _run_cli("--language", "en", str(source))
    assert result.returncode == 1
    assert result.stdout == "Result: 4\n"
    assert "Line 1: Error: Expression is too long" in result.stderr


# ---------------------------------------------------------------------------
# main()'s stream failure handling, exercised in-process
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exc", "status"),
    [
        (KeyboardInterrupt(), 130),
        (BrokenPipeError(), 1),
        (UnicodeEncodeError("ascii", "ç", 0, 1, "ordinal not in range(128)"), 1),
    ],
)
def test_main_maps_stream_failures_to_exit_status(
    monkeypatch: pytest.MonkeyPatch, exc: BaseException, status: int
) -> None:
    from faridasadov_calculator import cli

    def boom(argv: object, style: object) -> None:
        raise exc

    monkeypatch.setattr(cli, "_main", boom)
    monkeypatch.setattr(cli, "_configure_streams", lambda: None)
    monkeypatch.setattr(
        cli, "_exit_after_output_failure", lambda code=1: sys.exit(code)
    )
    with pytest.raises(SystemExit) as raised:
        cli.main([])
    assert raised.value.code == status


def test_main_flushes_stdout_inside_the_pipe_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli

    flushed: list[bool] = []

    class Recording(io.StringIO):
        def flush(self) -> None:
            flushed.append(True)
            raise BrokenPipeError

    monkeypatch.setattr(cli, "_main", lambda argv, style: None)
    monkeypatch.setattr(cli, "_configure_streams", lambda: None)
    monkeypatch.setattr(sys, "stdout", Recording())
    monkeypatch.setattr(
        cli, "_exit_after_output_failure", lambda code=1: sys.exit(code)
    )
    with pytest.raises(SystemExit) as raised:
        cli.main([])
    assert raised.value.code == 1
    assert flushed == [True]


@pytest.mark.parametrize(("code", "status"), [(1, 1), (0, 1), (2, 2), (None, 1)])
def test_main_sys_exit_flushes_stdout_inside_the_pipe_handler(
    monkeypatch: pytest.MonkeyPatch, code: int | None, status: int
) -> None:
    """sys.exit() inside _main must flush inside the pipe handler too.

    Without that flush the shutdown flush raises ``Exception ignored``
    BrokenPipeError on a closed pipe and CPython exits with status 120. A
    cut-short success (``--help``, exit 0) becomes status 1 like the
    documented evaluation paths.
    """
    from faridasadov_calculator import cli

    flushed: list[bool] = []

    class Recording(io.StringIO):
        def flush(self) -> None:
            flushed.append(True)
            raise BrokenPipeError

    def exiting(_argv: object, _style: object) -> None:
        raise SystemExit(code)

    monkeypatch.setattr(cli, "_main", exiting)
    monkeypatch.setattr(cli, "_configure_streams", lambda: None)
    monkeypatch.setattr(sys, "stdout", Recording())
    monkeypatch.setattr(
        cli, "_exit_after_output_failure", lambda code=1: sys.exit(code)
    )
    with pytest.raises(SystemExit) as raised:
        cli.main([])
    assert raised.value.code == status
    assert flushed == [True]


def test_batch_file_broken_pipe_is_reraised(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from faridasadov_calculator import cli

    source = tmp_path / "expressions.txt"
    source.write_text("1+1\n", encoding="utf-8")

    def broken(*args: object, **kwargs: object) -> bool:
        raise BrokenPipeError

    monkeypatch.setattr(cli, "_run_batch_file", broken)
    monkeypatch.setattr(cli, "_configure_streams", lambda: None)
    monkeypatch.setattr(
        cli, "_exit_after_output_failure", lambda code=1: sys.exit(code)
    )
    with pytest.raises(SystemExit) as raised:
        cli.main([str(source)])
    assert raised.value.code == 1


def test_session_path_probe_does_not_clobber_dangling_or_inaccessible_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    import faridasadov_calculator.cli as cli

    absent = tmp_path / "absent.json"
    assert cli._session_path_exists(str(absent)) is False
    existing = tmp_path / "existing.json"
    existing.write_text("{}", encoding="utf-8")
    assert cli._session_path_exists(str(existing)) is True

    def missing(_path: str) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(os, "stat", missing)
    monkeypatch.setattr(os.path, "lexists", lambda _path: True)
    assert cli._session_path_exists("dangling.json") is True

    def inaccessible(_path: str) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "stat", inaccessible)
    assert cli._session_path_exists("inaccessible.json") is True


def test_read_bounded_line_reports_undecodable_bytes_at_their_offset() -> None:
    from faridasadov_calculator.cli import _read_bounded_line

    source = io.StringIO("1+1\n\udcff+1\n")
    assert _read_bounded_line(source) == "1+1"
    with pytest.raises(CalculatorError) as error:
        _read_bounded_line(source)
    assert error.value.code == "invalid_encoding"
    assert error.value.details == {"byte": "ff"}
    assert error.value.position == 0


def test_invalid_encoding_error_is_localized() -> None:
    error = CalculatorError("invalid_encoding", byte="ff", position=2)
    assert "UTF-8" in str(error)
    assert "0xff" in error.localized("en")
    assert "0xff" in error.localized("tr")


def test_single_expression_reports_surrogate_bytes_as_encoding_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--language", "en", "-e", "\udcff+1"])
    assert raised.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Invalid UTF-8 byte (0xff)" in captured.err
    assert "Invalid character" not in captured.err


def test_invalid_style_value_is_bounded_in_argparse_diagnostic(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--language", "en", "--number-style", "x" * 100_000])
    assert raised.value.code == 2
    assert len(capsys.readouterr().err) < 500


def test_broken_pipe_exits_without_flushing_errors() -> None:
    """The /dev/null redirect path: exit 1, nothing on stderr."""
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "faridasadov_calculator",
            "--language",
            "en",
            "-e",
            "1+1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    process.stdout.close()
    stderr = process.stderr.read() if process.stderr is not None else ""
    assert process.wait(timeout=30) == 1, stderr
    assert stderr == ""


def test_batch_failure_broken_pipe_exits_quietly(tmp_path: Path) -> None:
    """An already-closed pipe exits 1 quietly, without promising later lines.

    Regression: the ``sys.exit(1)`` path skipped main()'s in-handler flush,
    so the shutdown flush printed ``Exception ignored ... BrokenPipeError``
    and CPython exited with status 120 instead of the documented status 1.
    Depending on stdout buffering, the first result write may fail before the
    second line is evaluated, or the second line's diagnostic may already have
    reached stderr. Both orderings satisfy the broken-pipe contract.
    """
    source = tmp_path / "expressions.txt"
    source.write_text("1+1\n1/0\n", encoding="utf-8")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "faridasadov_calculator",
            "--language",
            "en",
            str(source),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    process.stdout.close()
    stderr = process.stderr.read() if process.stderr is not None else ""
    assert process.wait(timeout=30) == 1, stderr
    assert stderr in {
        "",
        "Line 2: Error: Division or modulo by zero is undefined\n",
    }
    assert "Exception ignored" not in stderr
    assert "BrokenPipe" not in stderr


def test_batch_disconnect_after_error_is_written_exits_quietly() -> None:
    """A consumer can leave after a stderr diagnostic; the next write is quiet."""
    process = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-m",
            "faridasadov_calculator",
            "--language",
            "en",
            "-",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert process.stdin is not None
    assert process.stdout is not None
    assert process.stderr is not None
    try:
        # Hold back the second line until the first error is observable. This
        # removes the race where the child could otherwise finish before the
        # parent closes its read end of stdout.
        process.stdin.write("1/0\n")
        process.stdin.flush()
        assert process.stderr.readline() == (
            "Line 1: Error: Division or modulo by zero is undefined\n"
        )
        process.stdout.close()
        process.stdin.write("1+1\n")
        process.stdin.close()
        remaining_stderr = process.stderr.read()
        assert process.wait(timeout=30) == 1, remaining_stderr
        assert remaining_stderr == ""
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=30)


# ---------------------------------------------------------------------------
# Platform-specific and hard-to-reach failure paths
#
# These branches only run on Windows, or when the interpreter raises an
# OSError at a very specific moment. Simulating them in-process keeps branch
# coverage honest without ``# pragma: no cover`` exclusions.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (OSError(errno.EINVAL, "closed pipe"), BrokenPipeError),
        (OSError(errno.EPIPE, "broken pipe"), OSError),
    ],
)
def test_safe_print_translates_only_windows_einval(
    monkeypatch: pytest.MonkeyPatch, error: OSError, expected: type[BaseException]
) -> None:
    from faridasadov_calculator import cli
    from faridasadov_calculator.cli import _shared

    def failing_print(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(_shared, "builtins", SimpleNamespace(print=failing_print))
    monkeypatch.setattr(os, "name", "nt")
    with pytest.raises(expected) as raised:
        cli._safe_print("hello")
    if expected is BrokenPipeError:
        assert isinstance(raised.value, BrokenPipeError)
        assert raised.value.__cause__ is error
    else:
        assert raised.value is error


def test_windows_shutdown_replaces_stdout_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli

    original = io.StringIO()
    monkeypatch.setattr(sys, "stdout", original)
    monkeypatch.setattr(sys, "__stdout__", original)
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(cli, "_redirect_stdout_to_devnull", lambda: None)

    replacements: list[io.StringIO] = []

    def fake_devnull(*_args: object, **_kwargs: object) -> io.StringIO:
        replacement = io.StringIO()
        replacements.append(replacement)
        return replacement

    monkeypatch.setattr(cli, "open", fake_devnull, raising=False)

    with pytest.raises(SystemExit) as raised:
        cli._exit_after_output_failure(130)
    assert raised.value.code == 130
    current_stdout: object = sys.stdout
    current_original: object = sys.__stdout__
    assert current_stdout is replacements[0]
    assert current_original is replacements[0]
    assert original.closed


def test_language_parser_ignores_empty_messages() -> None:
    from faridasadov_calculator import cli

    out, err = io.StringIO(), io.StringIO()
    parser = cli._LanguageParser(prog="calculator", add_help=False)
    parser.output = out
    parser.errors = err
    parser._print_message(None, sys.stderr)
    assert out.getvalue() == ""
    assert err.getvalue() == ""


def test_run_interactive_eof_with_injected_streams() -> None:
    from faridasadov_calculator import run

    out, err = io.StringIO(), io.StringIO()
    assert run(["--language", "en"], stdin=io.StringIO(""), stdout=out, stderr=err) == 0
    assert "Goodbye!" in out.getvalue()
    assert err.getvalue() == ""


@pytest.mark.parametrize(
    ("exc", "status"),
    [
        (KeyboardInterrupt(), 130),
        (BrokenPipeError(), 1),
        (UnicodeEncodeError("ascii", "ç", 0, 1, "not ascii"), 1),
    ],
)
def test_run_maps_stream_failures_to_statuses(
    monkeypatch: pytest.MonkeyPatch, exc: BaseException, status: int
) -> None:
    from faridasadov_calculator import cli

    def boom(*_args: object, **_kwargs: object) -> None:
        raise exc

    monkeypatch.setattr(cli, "_main", boom)
    assert cli.run([]) == status


@pytest.mark.parametrize(("platform", "handled"), [("nt", True), ("posix", False)])
def test_main_windows_einval_oserror(
    monkeypatch: pytest.MonkeyPatch, platform: str, handled: bool
) -> None:
    from faridasadov_calculator import cli

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError(errno.EINVAL, "closed pipe")

    monkeypatch.setattr(cli, "_main", boom)
    monkeypatch.setattr(cli, "_configure_streams", lambda: None)
    monkeypatch.setattr(os, "name", platform)
    monkeypatch.setattr(
        cli, "_exit_after_output_failure", lambda code=1: sys.exit(code)
    )
    if handled:
        with pytest.raises(SystemExit) as raised:
            cli.main([])
        assert raised.value.code == 1
    else:
        with pytest.raises(OSError):
            cli.main([])
