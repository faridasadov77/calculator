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
- Assert on *values*, not just presence: a test that checks only an error code
  or a substring lets a mutated detail, message or boundary slip through.
  Mutation testing found several such gaps; see `tests/test_mutation_gaps.py`.
- Run `make check` and verify packaging changes with a wheel build before
  requesting review.

## Mutation testing

Coverage only shows that code ran. Mutation testing (`mutmut`) rewrites the
source and checks that the suite fails, which is the only way to tell whether
the tests actually pin the behaviour:

```sh
python -m pip install mutmut
make mutation PYTHON=.venv/bin/python        # full run, slow; results cached in mutants/
make mutation-results PYTHON=.venv/bin/python
make mutation-gate PYTHON=.venv/bin/python   # fail if a critical-path mutant survived
```

It is opt-in for pull requests but runs nightly in the `Mutation testing`
workflow (`.github/workflows/mutation.yml`), which posts surviving mutants to
the job summary and then runs `make mutation-gate`: mutants matching
`MUTATION_GATE_GLOBS` (the evaluator, persistence, and JSON-record modules)
must be killed unless they are named in `scripts/mutation_gate_baseline.txt`,
so the nightly job fails when a *new* survivor appears in a critical path.
After a full run, refresh that baseline with `make mutation-baseline` and
review the diff like code — new lines acknowledge survivors, removed lines
tighten the ratchet.

Read surviving mutants with `mutmut show <mutant-name>`: some are equivalent
mutants that no test can kill, but a survivor in user-visible behaviour (a
wrong result, a lost error detail, a boundary that moves) is a missing test.
Add it to `tests/test_mutation_gaps.py` rather than widening an existing
assertion. New or changed tests are automatically re-checked on the next run.

## Scheduled checks

Two workflows run outside the pull-request path because they are slow or
external: `Dependency audit` (weekly) runs `pip-audit` against the runtime
dependencies declared in `pyproject.toml`, and `Mutation testing` (nightly)
reports surviving mutants. Both can be started manually from the Actions tab,
and both fail loudly rather than silently passing. Dependabot
(`.github/dependabot.yml`) opens weekly pull requests for the pinned GitHub
Actions and the `sympy`/`prompt-toolkit` floors so a dependency bump gets the
full CI matrix before it reaches a release.
