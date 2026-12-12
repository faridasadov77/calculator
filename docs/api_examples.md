# API integration examples

Install the package with `python -m pip install faridasadov-expression-calculator`.

## Independent user sessions

Create one `CalculatorSession` per user or request context; do not share a
session between users unless shared variables are intended.

```python
from faridasadov_calculator import CalculatorError, CalculatorSession

alice = CalculatorSession(precision=40)
bob = CalculatorSession()
alice.evaluate("rate = 1/7", max_operations=100)
print(alice.evaluate("rate * 7", max_operations=100))
print(bob.variables)  # {}

# Failed assignments do not update the variable or previous answer.
try:
    alice.evaluate("rate = 1 + 2", max_operations=0)
except CalculatorError as error:
    assert error.code == "resource_limit"
```

## Named numeric values

Named constants accept integers, floats, and finite `Decimal` values. Integer
inputs are included in the public type annotations; very large integers remain
supported without forcing Python's integer-to-string conversion limit.

```python
from faridasadov_calculator import evaluate_expression

TAX_RATE = 20
subtotal = evaluate_expression(
    "price * (1 + tax / 100)", names={"price": 125, "tax": TAX_RATE}
)
```

## Structured errors

Every failure raises `CalculatorError` (a `ValueError` subclass) with a stable
`code`, an optional zero-based `position` into the input, and a `details`
mapping whose keys depend on the code. Never parse the human-readable message;
branch on `code` and read the documented detail keys.

```python
from faridasadov_calculator import CalculatorError, evaluate_expression

try:
    evaluate_expression("1 / 0")
except CalculatorError as error:
    response = {
        "code": error.code,
        "message": error.localized("en"),
        "details": error.details,
        "position": error.position,
    }
```

The most useful detail keys, by code:

| Code | `details` keys |
| --- | --- |
| `resource_limit` | `limit` (the `max_operations` value) |
| `expression_too_long` | `limit` (characters) |
| `precision_range` | `minimum`, `maximum` |
| `bit_width_range` | `minimum`, `maximum` |
| `function_arity` | `name`, `expected`, `actual` |
| `unknown_name`, `unknown_constant`, `reserved_name`, `unknown_unit` | `name` |
| `invalid_number` | `literal` |
| `grouping`, `separator` | `literal`, `separator` (separator only), `hint`, `hint_en` |
| `ambiguous` | `literal`, `thousands`, `decimal` |
| `invalid_character` | `character` |
| `invalid_encoding` | `byte` (hex, e.g. `"ff"`) |
| `incompatible_units` | `source`, `target` |
| `cas_limit` | `limit` |
| `cas_operation_error` | `operation` |
| `cas_unknown_function` | `function` |

`error.localized("en")` and `error.localized("tr")` render the message in the
requested language; `str(error)` is always Turkish for backward compatibility.
`position` is `None` when the failure has no single offending character (for
example, division by zero).

## Numeric precision and resource budgets

Ordinary evaluation uses binary floating point. For high precision, specify
Decimal precision. When evaluating user-provided expressions, set an operation
budget to bound the number of arithmetic operators and function calls. This is
not a wall-clock timeout; isolate untrusted workloads in a process if a hard
deadline is required.

```python
from faridasadov_calculator import evaluate_expression

approximate = evaluate_expression("0.1 + 0.2")
precise = evaluate_expression("1/7", precision=80, max_operations=100)
```

A budget exhaustion raises `CalculatorError` with code `resource_limit`. The
existing expression-length bound and function-specific limits remain in force.
The CLI provides the same per-expression budget as `--max-operations N` in
single-expression, file/stdin batch, JSON stdin, and interactive modes. The
embedded `run()` accepts it through its normal `argv` argument:

```python
from faridasadov_calculator import run

status = run(["--language", "en", "--max-operations", "100", "-e", "1 + 2"])
```

Like the API budget, this counts operations rather than elapsed time; use
process isolation or a timeout when a hard deadline is needed.

## Minimal web endpoint sketch

Validate request size at the HTTP layer as well as passing an operation budget
to the evaluator. Translate calculator errors to client errors; avoid returning
internal tracebacks.

```python
from faridasadov_calculator import CalculatorError, evaluate_expression


def calculate(expression: str) -> dict[str, object]:
    try:
        return {"result": str(evaluate_expression(expression, max_operations=2_000))}
    except CalculatorError as error:
        return {
            "error": error.code,
            "message": error.localized("en"),
            "position": error.position,
        }
```

## Statistics and combinatorics

`mean`, `median`, `stdev` and `variance` take two or more values and compute
sample statistics (`stdev` and `variance` divide by n − 1). `ncr(n, r)` and
`npr(n, r)` take exactly two non-negative integers; results beyond binary64
are returned as `Decimal`, like `factorial`.

```python
from faridasadov_calculator import evaluate_expression

score = evaluate_expression("mean(72, 84, 90)")  # 82.0
spread = evaluate_expression("stdev(72, 84, 90)")  # 9.16515138991168
hands = evaluate_expression("ncr(52, 5)")  # 2598960.0
```
