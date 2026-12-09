"""Regression coverage for embedding and package entry points."""

import io
import runpy
import sys

import pytest

import faridasadov_calculator as calculator
from faridasadov_calculator import evaluate_display, run


def test_run_injected_streams_and_statuses() -> None:
    out, err = io.StringIO(), io.StringIO()
    assert (
        run(
            ["--language", "en", "-"],
            stdin=io.StringIO("1+1\n1/0\nans+1\n"),
            stdout=out,
            stderr=err,
        )
        == 1
    )
    assert out.getvalue() == "Result: 2\nResult: 3\n"
    assert "division" in err.getvalue().lower()
    assert run(["--bad-option"], stdout=out, stderr=err) == 2
    assert "unrecognized arguments" in err.getvalue()
    assert (
        run(["--language", "en", "-e", "1"], style="bad", stdout=out, stderr=err) == 2
    )


def test_run_interactive_and_version() -> None:
    out, err = io.StringIO(), io.StringIO()
    assert (
        run(["--language", "en"], stdin=io.StringIO("2+2\nq\n"), stdout=out, stderr=err)
        == 0
    )
    assert "Result: 4" in out.getvalue()
    out.seek(0)
    out.truncate()
    assert run(["--version"], stdout=out, stderr=err) == 0
    assert calculator.__version__ in out.getvalue()


def test_display_rejects_stale_result() -> None:
    with pytest.raises(ValueError, match="does not match"):
        evaluate_display("sin(pi)", result=99.0)
    with pytest.raises(ValueError, match="does not match"):
        evaluate_display("1+1", result=4.0)


def test_module_entrypoint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["calculator", "--language", "en", "-e", "2+2"])
    runpy.run_module("faridasadov_calculator", run_name="__main__")
    assert capsys.readouterr().out == "Result: 4\n"
