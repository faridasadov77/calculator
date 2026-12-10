"""Default decimal style and explicit alternatives across public entry points."""

import io
from collections.abc import Callable

import pytest

from faridasadov_calculator import (
    AmbiguousNumberError,
    CalculatorError,
    evaluate_display,
    evaluate_expression,
    evaluate_for_display,
    run,
    tokenize,
)


@pytest.mark.parametrize(
    "evaluate", [evaluate_expression, evaluate_display, evaluate_for_display]
)
def test_default_point_and_explicit_styles(evaluate: Callable[..., float]) -> None:
    assert evaluate("1.000e2 + 12.345") == pytest.approx(112.345)
    with pytest.raises(CalculatorError):
        evaluate("2,5")
    assert evaluate("1,000 + 2,5", "comma") == 3.5
    with pytest.raises(CalculatorError):
        evaluate("1.000", "comma")
    with pytest.raises(AmbiguousNumberError):
        evaluate("1.000", "auto")
    assert evaluate("2,5", "auto") == 2.5


def test_tokenize_default_style() -> None:
    assert tokenize("1.000")[0].value == 1.0
    with pytest.raises(CalculatorError):
        tokenize("2,5")
    assert tokenize("2,5", "comma")[0].value == 2.5


@pytest.mark.parametrize(
    "args,input_text,expected",
    [
        (["-e", "1.000e2"], "", "100"),
        (["--number-style", "comma", "-e", "1,000"], "", "1"),
        (["-"], "12.345\n", "12.345"),
        (["--number-style", "comma", "-"], "2,5\n", "2.5"),
        ([], "1.000\nq\n", "1"),
    ],
)
def test_cli_styles(
    monkeypatch: pytest.MonkeyPatch, args: list[str], input_text: str, expected: str
) -> None:
    monkeypatch.delenv("CALCULATOR_NUMBER_STYLE", raising=False)
    stdout, stderr = io.StringIO(), io.StringIO()
    assert run(args, stdin=io.StringIO(input_text), stdout=stdout, stderr=stderr) == 0
    assert f"{expected}\n" in stdout.getvalue()
    assert not stderr.getvalue()


def test_cli_auto_is_still_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CALCULATOR_NUMBER_STYLE", raising=False)
    stdout, stderr = io.StringIO(), io.StringIO()
    assert (
        run(["--number-style", "auto", "-e", "1.000"], stdout=stdout, stderr=stderr)
        == 1
    )
    assert "Belirsiz" in stderr.getvalue() or "Ambiguous" in stderr.getvalue()
