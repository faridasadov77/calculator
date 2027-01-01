.PHONY: test lint typecheck format-check check check-all wheel verify web-test web-parity site-assets mutation mutation-results mutation-gate mutation-advisory mutation-baseline

# Interpreter used by the targets. Override on the command line if needed,
# e.g. `make mutation PYTHON=.venv/bin/python`.
PYTHON ?= python

test:
	$(PYTHON) -m pytest --cov=faridasadov_calculator --cov-branch --cov-report=term-missing --cov-fail-under=100

lint:
	$(PYTHON) -m ruff check .

typecheck:
	$(PYTHON) -m mypy

format-check:
	$(PYTHON) -m ruff format --check .

check: test lint typecheck format-check

# Web engine (web/js) tests and the JS/Python differential parity check.
# Kept out of `check` so the Python-only verify path does not require Node.
web-test:
	node --test web/tests/*.test.mjs

web-parity:
	$(PYTHON) web/tests/parity_check.py

# Every local check, Python and web. `check` stays Node-optional so the
# Python-only verify path keeps working without Node, but that also means a
# web regression can pass `make check` unnoticed. Contributors touching
# `web/**` (or anything the port mirrors) should run this target instead.
check-all: check web-test web-parity site-assets

# The Pages workflow stages index.html plus the whole js/ tree; this verifies
# that every local asset and relative import in web/ actually resolves.
site-assets:
	node web/tests/site-assets.mjs web

# Packaging verification mirrors the contributor guide and clean-checkout CI.
# Override WHEEL_DIR to keep build artifacts somewhere else.
WHEEL_DIR ?= dist
wheel:
	$(PYTHON) -m pip wheel . --wheel-dir "$(WHEEL_DIR)"

verify: check wheel

# Mutation testing. Line/branch coverage can be 100% while the tests still
# fail to notice changed behaviour; mutmut edits the source and checks that
# the suite fails. Slow (it runs pytest once per surviving candidate), so it
# is a separate, opt-in target rather than part of `make check`.
#
# PYTHONPATH: some tests spawn `python -S ...` child processes, which skip
# site-packages; the mutated modules import mutmut's trampoline, so make that
# importable for the children too.
#
# MUTATION_GLOBS scopes which mutants are run (mutmut accepts fnmatch
# patterns as mutant names). It defaults to the gate globs to reduce the
# nightly workload; a full
# 20k-mutant inventory run is opt-in via `MUTATION_GLOBS=` (empty) or an
# explicit glob list, e.g.:
#   make mutation MUTATION_GLOBS='faridasadov_calculator.cas.*'
MUTATION_GLOBS ?= $(MUTATION_GATE_GLOBS)
# MUTMUT_MAX_CHILDREN caps mutmut's parallel worker pool (its default is one
# child per CPU). Useful on shared or memory-constrained machines; the nightly
# workflow keeps jobs short by splitting the gate into small legs (long
# single mutation steps on hosted runners get reaped mid-run — see
# actions/runner#4632) and sets this to 3 on evaluator legs, whose batteries
# spike ~4 GB per child. Empty means mutmut's own default.
MUTMUT_MAX_CHILDREN ?=
mutation:
	set -f; PYTHONPATH="$$($(PYTHON) -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
		$(PYTHON) -m mutmut run $(if $(MUTMUT_MAX_CHILDREN),--max-children $(MUTMUT_MAX_CHILDREN)) $$MUTATION_GLOBS

# Summarize survived/not-checked mutants from the last run.
mutation-results:
	$(PYTHON) -m mutmut results

# Targeted mutation gate. `mutmut run` exits 0 even when mutants survive,
# so this target re-reads the last run's verdicts (`mutmut results --all true`)
# through scripts/mutation_gate.py and fails when a mutant matching one of
# MUTATION_GATE_GLOBS was not killed and is not named in the accepted-
# survivors baseline. Globs are fnmatch patterns over mutmut's dotted mutant
# names (e.g. `faridasadov_calculator.evaluator.*`); they are quoted so the
# shell cannot expand them. Override to gate a different set, such as the
# files changed on a branch:
#   make mutation-gate MUTATION_GATE_GLOBS='faridasadov_calculator.cas.*'
MUTATION_GATE_GLOBS ?= faridasadov_calculator.evaluator.* faridasadov_calculator.persistence.* faridasadov_calculator.cli._shared.*
MUTATION_GATE_BASELINE ?= scripts/mutation_gate_baseline.txt

# Advisory globs: the largest security-relevant modules that are not yet in
# the hard gate (the SymPy allowlist and `:=` parser in cas.py, the
# tokenizer, and the function tables) because they have no reviewed survivor
# baseline. `make mutation-advisory` runs mutmut scoped here and reports
# survivors without failing; promote a module into MUTATION_GATE_GLOBS —
# refreshing the baseline with both glob sets — once its survivors are
# reviewed:
#   make mutation-baseline MUTATION_GATE_GLOBS='$(MUTATION_GATE_GLOBS) $(MUTATION_ADVISORY_GLOBS)'
MUTATION_ADVISORY_GLOBS ?= faridasadov_calculator.cas.* faridasadov_calculator.tokenizer.* faridasadov_calculator.functions.*

# Export only after every `?=` above is defined: GNU make's `export NAME`
# on an undefined name creates it as empty, which would turn a later
# `?=` into a no-op and silently drop the globs from recipe environments.
export MUTATION_GLOBS MUTATION_GATE_GLOBS MUTATION_GATE_BASELINE MUTATION_ADVISORY_GLOBS

mutation-gate:
	$(PYTHON) -m mutmut results --all true | \
		$(PYTHON) scripts/mutation_gate.py --globs "$$MUTATION_GATE_GLOBS" \
			--baseline "$$MUTATION_GATE_BASELINE"

# Run mutmut on the advisory paths and report their survivors; never fails
# for survivors (only for a run that matched nothing). The nightly workflow
# runs this as a separate, non-blocking job.
mutation-advisory:
	$(MAKE) mutation MUTATION_GLOBS='$(MUTATION_ADVISORY_GLOBS)'
	$(PYTHON) -m mutmut results --all true | \
		$(PYTHON) scripts/mutation_gate.py --globs "$$MUTATION_ADVISORY_GLOBS" \
			--baseline "$$MUTATION_GATE_BASELINE" --advisory

# Refresh the accepted-survivors baseline from the last run's verdicts.
# Run this only after a `make mutation` that covered every gated mutant
# (the default gate-glob run qualifies) and review the diff: new
# entries acknowledge survivors, removed entries tighten the ratchet.
# Refuses to write when gated mutants were never checked (a partial run).
mutation-baseline:
	$(PYTHON) -m mutmut results --all true | \
		$(PYTHON) scripts/mutation_gate.py --globs "$$MUTATION_GATE_GLOBS" \
			--baseline "$$MUTATION_GATE_BASELINE" --write-baseline
