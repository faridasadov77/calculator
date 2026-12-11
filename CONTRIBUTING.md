# Contributing

Thanks for helping improve the calculator. Please open an issue for substantial
behavior changes, then submit a focused pull request with a regression test.

## Development setup

Use Python 3.10 or newer and install the project in editable mode with its
quality tools:

```sh
python -m venv .venv
. .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -e ".[dev]"
make check
```

If `make` is unavailable, run the same checks individually, including the CI
coverage gate:

```sh
python -m pytest --cov=faridasadov_calculator --cov-branch --cov-report=term-missing --cov-fail-under=100
python -m ruff check .
python -m mypy
python -m ruff format --check .
```

## Making changes

- Keep parsing, numeric operations, and CLI presentation concerns separated.
- Never use Python `eval()` to evaluate expressions.
- Add or update localized entries in both languages when adding calculator
  errors; preserve stable error codes and structured details.
- Add focused regression tests for behavior changes, including boundary and
  malformed-input cases where relevant.
- For new mathematical functions, update function registration, arity/domain
  behavior, documentation, and tests together.
- Update README/API examples and user-facing documentation for user-visible
  changes.
- Run `make check` and verify packaging changes with a wheel build before
  requesting review.
