.PHONY: test lint typecheck format-check check

test:
	python -m pytest --cov=faridasadov_calculator --cov-branch --cov-report=term-missing

lint:
	python -m ruff check .

typecheck:
	python -m mypy

format-check:
	python -m ruff format --check .

check: test lint typecheck format-check
