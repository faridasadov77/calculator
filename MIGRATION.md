# Migration guide

## Legacy `calculator` module

The supported package import is `faridasadov_calculator`:

```python
from faridasadov_calculator import CalculatorSession, evaluate_expression
```

The top-level `calculator.py` file is retained for repository/legacy compatibility
but is not included as an installed top-level module. Update imports when moving
to an installed distribution. The command-line executable remains `calculator`.

## Resource budgets

`evaluate_expression` accepts optional `max_operations`. It counts arithmetic
operators and function invocations, rejecting further work with a structured
`CalculatorError` (`code == "resource_limit"`) once the configured limit would
be exceeded. The default `None` preserves prior behavior. This is an operation
count, not a time deadline.

For release-specific changes, see [CHANGELOG.md](CHANGELOG.md).
