"""Test-environment defaults independent of the machine's configured locale."""

import pytest


@pytest.fixture(autouse=True)
def default_cli_language(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep legacy Turkish-default assertions deterministic.

    Individual locale-selection tests clear or override this value to exercise
    the real environment-precedence logic.
    """
    monkeypatch.setenv("LANGUAGE", "tr")
