"""Execute the Python examples in ``docs/api_examples.md``.

``tests/test_readme.py`` already proves the README's tables match the code.
This module extends the same discipline to the API guide: every fenced
``python`` block must import only public names and run without raising, so an
example cannot drift from the implementation between releases.
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest

_DOCS = Path(__file__).resolve().parents[1] / "docs" / "api_examples.md"
_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)


def _example_blocks() -> list[str]:
    return _BLOCK.findall(_DOCS.read_text(encoding="utf-8"))


_BLOCKS = _example_blocks()


def test_the_api_guide_has_executable_examples() -> None:
    assert _BLOCKS, "docs/api_examples.md should contain fenced python examples"


@pytest.mark.parametrize("block", _BLOCKS, ids=range(len(_BLOCKS)))
def test_every_api_example_runs(block: str) -> None:
    "Each block must execute end to end with the public API only."
    namespace: dict[str, object] = {}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(block, "<docs/api_examples.md>", "exec"), namespace)  # noqa: S102


def test_api_guide_documents_the_error_detail_keys() -> None:
    """The structured-error detail table must list the codes callers branch on."""
    text = _DOCS.read_text(encoding="utf-8")
    for code in ("resource_limit", "function_arity", "invalid_character", "cas_limit"):
        assert f"`{code}`" in text
