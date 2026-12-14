.PHONY: test lint typecheck format-check check mutation mutation-results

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

# Mutation testing. Line/branch coverage can be 100% while the tests still
# fail to notice changed behaviour; mutmut edits the source and checks that
# the suite fails. Slow (it runs pytest once per surviving candidate), so it
# is a separate, opt-in target rather than part of `make check`.
#
# PYTHONPATH: some tests spawn `python -S ...` child processes, which skip
# site-packages; the mutated modules import mutmut's trampoline, so make that
# importable for the children too.
mutation:
	PYTHONPATH="$$($(PYTHON) -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
		$(PYTHON) -m mutmut run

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

mutation-gate:
	$(PYTHON) -m mutmut results --all true | \
		$(PYTHON) scripts/mutation_gate.py --globs '$(MUTATION_GATE_GLOBS)' \
			--baseline '$(MUTATION_GATE_BASELINE)'

# Refresh the accepted-survivors baseline from the last run's verdicts.
# Run this only after a FULL `make mutation` and review the diff: new
# entries acknowledge survivors, removed entries tighten the ratchet.
# Refuses to write when gated mutants were never checked (a partial run).
mutation-baseline:
	$(PYTHON) -m mutmut results --all true | \
		$(PYTHON) scripts/mutation_gate.py --globs '$(MUTATION_GATE_GLOBS)' \
			--baseline '$(MUTATION_GATE_BASELINE)' --write-baseline
