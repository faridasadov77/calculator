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
