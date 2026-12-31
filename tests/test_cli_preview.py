"""Tests for live expression previews in the interactive CLI."""

import io
import sys
from decimal import Decimal
from types import SimpleNamespace
from typing import Callable

import pytest

from faridasadov_calculator import CalculatorSession, SymbolicSession, cli
from faridasadov_calculator.cli import (
    _create_preview_reader,
    _create_symbolic_preview_reader,
    _is_tty,
    _NumericPreviewSession,
    _preview_history_names,
    _preview_result,
    _preview_solves_equation,
    _read_interactive_with_preview,
)


def test_preview_evaluates_valid_current_buffer() -> None:
    session = CalculatorSession()

    assert _preview_result("2 + 3 * 4", session) == 14
    assert _preview_result("sqrt(81)", session) == 9


def test_incomplete_or_invalid_prefix_has_no_preview() -> None:
    session = CalculatorSession()

    assert _preview_result("", session) is None
    assert _preview_result("2 +", session) is None
    assert _preview_result("sqrt(", session) is None
    assert _preview_result("1 / 0", session) is None


def test_preview_of_a_display_function_has_no_numeric_representation() -> None:
    # A text result reaches the toolbar's "no representation" branch.
    assert _preview_result("to_binary(5)", CalculatorSession()) is None


@pytest.mark.parametrize(
    ("expression", "solves"),
    [
        ("2 + 3", False),
        ("= 5", False),
        ("_1 = 3", False),
        ("x = 5", False),
        ("1 = 2", True),
        ("x + 1 = 0", True),
        ("sin(x) = x/2", True),
        ("f(x) = 1", True),
    ],
)
def test_preview_equation_detection_mirrors_the_session(
    expression: str, solves: bool
) -> None:
    """Only a plain-identifier left side is an assignment; the rest solves."""
    assert _preview_solves_equation(expression) is solves


def test_preview_skips_equation_and_query_buffers_without_evaluating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Equation and ``?`` buffers must not reach the evaluator at all.

    Both return shapes the toolbar never displays (solved text or a report
    dict), but solving an equation costs a full CAS run per keystroke — a
    cost regression here would otherwise pass CI silently.
    """

    def unexpected_evaluate(self: object, *_args: object, **_kwargs: object) -> object:
        raise AssertionError("preview must not evaluate equations or queries")

    monkeypatch.setattr(_NumericPreviewSession, "evaluate", unexpected_evaluate)
    session = CalculatorSession()
    for buffer in (
        "x + 1 =",
        "x + 1 = 0",
        "sin(x) = x/2",
        "f(x) = 1",
        "2+3?",
        "2 + 3 ? ",
    ):
        assert _preview_result(buffer, session) is None


def test_preview_uses_session_state_without_committing_changes() -> None:
    session = CalculatorSession()
    session.evaluate("rate = 2")
    session.evaluate("rate + 3")
    variables_before = dict(session.variables)
    ans_before = session.ans
    assignment_before = session.last_assignment

    assert _preview_result("rate + ans", session) == 7
    assert _preview_result("nextrate = rate * 2", session) == 4
    assert dict(session.variables) == variables_before
    assert session.ans == ans_before
    assert session.last_assignment == assignment_before


def test_preview_history_lookup_ignores_invalid_and_unreferenced_slots() -> None:
    session = CalculatorSession()
    session.evaluate("2 + 0")
    session.evaluate("4 + 0")

    assert _preview_history_names(
        session,
        {"_", "_1", "_2", "_0", "_text", "_123456789", "ordinary"},
    ) == {"_": 4.0, "_1": 2.0, "_2": 4.0}


def test_preview_honors_decimal_precision_and_operation_budget() -> None:
    session = CalculatorSession(precision=40)

    result = _preview_result("1 / 3", session)

    assert isinstance(result, Decimal)
    assert result == Decimal("0." + "3" * 40)
    assert _preview_result("1 + 2", session, max_operations=0) is None


def test_preview_skips_text_over_the_expression_limit() -> None:
    from faridasadov_calculator.core import MAX_EXPRESSION_LENGTH

    assert (
        _preview_result("1" * (MAX_EXPRESSION_LENGTH + 1), CalculatorSession()) is None
    )


def test_interactive_reader_delegates_and_resets_preview_context() -> None:
    def fake_reader(prompt: str) -> str:
        assert cli._LIVE_PREVIEW_READER.get() is fake_reader
        return f"read: {prompt}"

    assert _read_interactive_with_preview("expression?", fake_reader) == (
        "read: expression?"
    )
    assert cli._LIVE_PREVIEW_READER.get() is None


@pytest.mark.parametrize("exception", [AttributeError(), OSError(), ValueError()])
def test_is_tty_handles_stream_errors(exception: Exception) -> None:
    class BrokenStream(io.StringIO):
        def isatty(self) -> bool:
            raise exception

    assert not _is_tty(BrokenStream())


def test_preview_reader_updates_english_and_turkish_toolbar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import prompt_toolkit
    from prompt_toolkit.formatted_text import FormattedText

    class FakePromptSession:
        def __init__(self) -> None:
            self.default_buffer = SimpleNamespace(text="2 + 3")

        def prompt(
            self,
            prompt: str,
            *,
            bottom_toolbar: Callable[[], FormattedText],
        ) -> str:
            self.prompt_text = prompt
            self.bottom_toolbar = bottom_toolbar
            return "2 + 3"

    created: list[FakePromptSession] = []

    def fake_prompt_session() -> FakePromptSession:
        session = FakePromptSession()
        created.append(session)
        return session

    monkeypatch.setattr(prompt_toolkit, "PromptSession", fake_prompt_session)

    for language, expected_label in (("en", "Preview"), ("tr", "Önizleme")):
        reader = _create_preview_reader(
            CalculatorSession(), language, raw=False, max_operations=None
        )
        assert reader is not None
        assert reader("expression: ") == "2 + 3"
        assert created[-1].prompt_text == "expression: "
        assert created[-1].bottom_toolbar() == FormattedText(
            [("class:bottom-toolbar", f" {expected_label}: 5 ")]
        )

    created[-1].default_buffer.text = "2 +"
    assert created[-1].bottom_toolbar() == FormattedText([])


def test_symbolic_preview_uses_ans_and_history_without_mutating_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import prompt_toolkit
    from prompt_toolkit.formatted_text import FormattedText

    class FakePromptSession:
        def __init__(self) -> None:
            self.default_buffer = SimpleNamespace(text="x + ans + _1")

        def prompt(
            self,
            prompt: str,
            *,
            bottom_toolbar: Callable[[], FormattedText],
        ) -> str:
            self.bottom_toolbar = bottom_toolbar
            return str(self.default_buffer.text)

    created: list[FakePromptSession] = []

    def fake_prompt_session() -> FakePromptSession:
        session = FakePromptSession()
        created.append(session)
        return session

    monkeypatch.setattr(prompt_toolkit, "PromptSession", fake_prompt_session)
    source = SymbolicSession()
    source.evaluate("x = 3")
    before = (dict(source.variables), source.ans, source.history)

    reader = _create_symbolic_preview_reader(source, "en", max_operations=None)
    assert reader is not None
    assert reader("expression: ") == "x + ans + _1"
    prompt_session = created[-1]
    assert prompt_session.bottom_toolbar() == FormattedText(
        [("class:bottom-toolbar", " Preview: 9 ")]
    )
    prompt_session.default_buffer.text = ""
    assert prompt_session.bottom_toolbar() == FormattedText([])
    prompt_session.default_buffer.text = "x?"
    assert prompt_session.bottom_toolbar() == FormattedText([])
    prompt_session.default_buffer.text = "x +"
    assert prompt_session.bottom_toolbar() == FormattedText([])
    assert (dict(source.variables), source.ans, source.history) == before


def test_preview_reader_falls_back_when_dependency_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "prompt_toolkit", None)

    assert (
        _create_preview_reader(
            CalculatorSession(), "en", raw=False, max_operations=None
        )
        is None
    )


class _TTYInput(io.StringIO):
    def isatty(self) -> bool:
        return True


class _TTYOutput(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_main_uses_live_reader_only_for_terminal_interactive_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expressions = iter(["2 + 3", "quit"])
    prompts: list[str] = []
    stdin = _TTYInput("")
    stdout = _TTYOutput()
    stderr = _TTYOutput()

    def make_reader(
        session: CalculatorSession,
        language: str,
        *,
        raw: bool,
        max_operations: int | None,
    ) -> Callable[[str], str]:
        assert session.style.value == "point"
        assert language == "en"
        assert raw is False
        assert max_operations is None

        def read(prompt: str) -> str:
            prompts.append(prompt)
            return next(expressions)

        return read

    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setattr(cli, "_create_preview_reader", make_reader)

    assert cli.run(["--language", "en"]) == 0
    assert len(prompts) == 2
    assert "Result: 5" in stdout.getvalue()
    assert "Goodbye!" in stdout.getvalue()


def test_json_terminal_input_does_not_create_preview_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdin = _TTYInput("2 + 3\n")
    stdout = _TTYOutput()
    stderr = _TTYOutput()

    def unexpected_reader(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("JSON mode must not enable the live preview")

    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setattr(cli, "_create_preview_reader", unexpected_reader)

    assert cli.run(["--language", "en", "--json"]) == 0
    assert stdout.getvalue().strip() == ('{"ok":true,"result":5,"number_type":"float"}')


def test_symbolic_preview_skips_equations_and_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CAS toolbar must not run the solver on every keystroke.

    The numeric preview already skipped equation buffers; the symbolic preview
    evaluated everything that did not end in ``?``, so typing an equation ran a
    full solve (and its expensive SymPy transforms) for a text result the
    toolbar never displays.
    """
    import prompt_toolkit
    from prompt_toolkit.formatted_text import FormattedText

    from faridasadov_calculator import cas

    class FakePromptSession:
        def __init__(self) -> None:
            self.default_buffer = SimpleNamespace(text="i**x = y")

        def prompt(
            self, prompt: str, *, bottom_toolbar: Callable[[], FormattedText]
        ) -> str:
            self.bottom_toolbar = bottom_toolbar
            return str(self.default_buffer.text)

    fake = FakePromptSession()
    monkeypatch.setattr(prompt_toolkit, "PromptSession", lambda: fake)

    evaluated: list[str] = []
    original_evaluate = cas.SymbolicSession.evaluate

    def spy(self: cas.SymbolicSession, expression: str, **kwargs: object) -> object:
        evaluated.append(expression)
        return original_evaluate(self, expression, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cas.SymbolicSession, "evaluate", spy)
    source = SymbolicSession()

    reader = _create_symbolic_preview_reader(source, "en", max_operations=None)
    assert reader is not None
    assert reader("expression: ") == "i**x = y"
    assert fake.bottom_toolbar() == FormattedText([])
    assert evaluated == []

    fake.default_buffer.text = "x^2 = 4"
    assert fake.bottom_toolbar() == FormattedText([])
    assert evaluated == []

    fake.default_buffer.text = "x^2?"
    assert fake.bottom_toolbar() == FormattedText([])
    assert evaluated == []

    fake.default_buffer.text = "x + ans"
    assert fake.bottom_toolbar() == FormattedText(
        [("class:bottom-toolbar", " Preview: ans + x ")]
    )
    assert evaluated == ["x + ans"]
