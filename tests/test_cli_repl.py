"""Direct coverage for the extracted batch-mode driver."""

from decimal import Decimal
from io import StringIO

import pytest

from faridasadov_calculator import CalculatorSession, NumberStyle
from faridasadov_calculator.cli.repl import _run_batch


def test_run_batch_creates_numeric_and_symbolic_sessions() -> None:
    numeric_out = StringIO()
    numeric_err = StringIO()
    assert _run_batch(
        StringIO("2 + 2\n"),
        NumberStyle.DECIMAL_POINT,
        "en",
        stdout=numeric_out,
        stderr=numeric_err,
    )
    assert numeric_out.getvalue() == "Result: 4\n"
    assert numeric_err.getvalue() == ""

    symbolic_out = StringIO()
    symbolic_err = StringIO()
    assert _run_batch(
        StringIO("1 / 3\n"),
        NumberStyle.DECIMAL_POINT,
        "en",
        cas=True,
        stdout=symbolic_out,
        stderr=symbolic_err,
    )
    assert symbolic_out.getvalue() == "Result: 1/3\n"
    assert symbolic_err.getvalue() == ""


def test_run_batch_reports_radix_display_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = CalculatorSession()
    oversized_integer = Decimal(2) ** 5000

    def oversized_result(
        _expression: str, *, raw: bool = False, max_operations: int | None = None
    ) -> Decimal:
        del raw, max_operations
        return oversized_integer

    monkeypatch.setattr(session, "evaluate", oversized_result)
    stdout = StringIO()
    stderr = StringIO()
    succeeded = _run_batch(
        StringIO("1\n"),
        NumberStyle.DECIMAL_POINT,
        "en",
        session=session,
        bases=True,
        bit_width=8,
        stdout=stdout,
        stderr=stderr,
    )
    assert succeeded is False
    assert stdout.getvalue() == ""
    assert "Line 1: Error:" in stderr.getvalue()
    assert "rendering limit" in stderr.getvalue().lower()
