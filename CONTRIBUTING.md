# Contributing

Thanks for helping improve the calculator. Please open an issue for substantial
behavior changes, then submit a focused pull request with a regression test.

## Development setup

Use Python 3.10 or newer and install the project in editable mode with all test
and quality dependencies. On Linux or macOS (or another POSIX shell with
`make`):

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
make verify
```

`make verify` runs the complete Python test/quality suite (`make check`) and
builds a wheel into `dist/` (`make wheel`). Set `PYTHON=.venv/bin/python` when
invoking `make` without activating the environment, or `WHEEL_DIR=...` to
choose another wheel destination.

`make check` is deliberately Node-optional, so it does not cover the browser
port. When you touch `web/**` — or anything the web port mirrors — run
`make check-all` instead: it adds the web test suite, the parity harness, and
the publishable-asset check to `make check`. It needs Node 22+ and the Python
engine installed (`python -m pip install -e .`).

On Windows PowerShell, create and activate the environment with native paths:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

(For Command Prompt, activate with `.venv\Scripts\activate.bat` instead.) If
`make` is unavailable—on Windows or any other platform—run the full equivalent
suite and packaging check explicitly:

```sh
python -m pytest --cov=faridasadov_calculator --cov-branch --cov-report=term-missing --cov-fail-under=100
python -m ruff check .
python -m mypy
python -m ruff format --check .
python -m pip wheel . --wheel-dir dist
```

Always install `.[test]` (included in `.[dev]`) before attributing a collection
error to the code: Hypothesis, pytest-cov, and the independent `mpmath` oracle
are test dependencies, not runtime dependencies. CI's **Clean checkout** job
mirrors this document in a fresh virtual environment: editable `.[dev]`
installation followed by `make verify`. This distinguishes incomplete local
setup from genuine test, quality, or packaging failures.

## Web version checks

The browser port in `web/` has its own test suite (Node only, no
`npm install` needed) and a differential parity harness that runs the
corpus in `web/tests/parity-corpus.json` through both engines and compares
values and error codes:

```sh
make web-test                                # node --test web/tests/*.test.mjs
make web-parity PYTHON=.venv/bin/python      # python3 web/tests/parity_check.py
make site-assets                             # node web/tests/site-assets.mjs web
make check-all PYTHON=.venv/bin/python       # check + all three web checks
```

`make site-assets` parses `web/index.html`, follows every local `src`/`href`
and relative `import`, and fails when a referenced file is missing — the same
check the Pages workflow runs against the staged `_site` artifact, so a new
module cannot be silently left out of a deployment.
When changing engine behavior that the web port mirrors, update the JS
tests (and the parity corpus when an expression's expected equivalence
changes) in the same pull request. Intentional JS/Python differences are
listed in `KNOWN_DIVERGENCES` in `web/tests/parity_check.py` and in
`web/README.md`; add new ones there rather than weakening the comparison.
CI runs these checks in the **Web engine tests and parity** job, and the Pages
workflow (`pages.yml`) repeats them before publishing to `main`.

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
- Run `make verify` (or the explicit commands above, including the wheel build)
  before requesting review. Add `make check-all` when the change touches
  `web/**`.

## Mutation testing

Coverage only shows that code ran. Mutation testing (`mutmut`) rewrites the
source and checks that the suite fails, which is the only way to tell whether
the tests actually pin the behaviour:

```sh
python -m pip install mutmut
make mutation PYTHON=.venv/bin/python        # full run, slow; results cached in mutants/
make mutation-results PYTHON=.venv/bin/python
make mutation-gate PYTHON=.venv/bin/python   # fail if a critical-path mutant survived
make mutation-advisory PYTHON=.venv/bin/python  # run+report cas/tokenizer/functions, never fails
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

A second, non-blocking job covers `MUTATION_ADVISORY_GLOBS` (`cas.*`,
`tokenizer.*`, `functions.*` — the security-relevant modules that have no
reviewed survivor baseline yet) with `make mutation-advisory`: it runs
mutmut scoped to those globs and prints survivors via
`scripts/mutation_gate.py --advisory` without failing. Promote a module
into the hard gate by adding it to `MUTATION_GATE_GLOBS` and refreshing the
baseline across both glob sets.

Read surviving mutants with `mutmut show <mutant-name>`: some are equivalent
mutants that no test can kill, but a survivor in user-visible behaviour (a
wrong result, a lost error detail, a boundary that moves) is a missing test.
Add it to `tests/test_mutation_gaps.py` rather than widening an existing
assertion. New or changed tests are automatically re-checked on the next run.

## Scheduled checks

Two workflows run outside the pull-request path because they are slow or
external: `Dependency audit` (weekly) runs `pip-audit` against the runtime
dependencies declared in `pyproject.toml`, and `Mutation testing` (nightly)
reports surviving mutants — its hard-gate job fails loudly rather than
silently passing, while the advisory job (cas/tokenizer/functions) reports
survivors without blocking. Both can be started manually from the Actions
tab. Dependabot (`.github/dependabot.yml`) opens weekly pull requests for
the pinned GitHub Actions and the `sympy`/`prompt-toolkit` floors so a
dependency bump gets the full CI matrix before it reaches a release.
