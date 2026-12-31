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

## Session persistence and calculator defaults

Save and restore a numeric session with its settings, variables, `ans`, and
history. The symbolic session offers the same `save_to` / `load_from` methods
and also persists symbol assumptions. The JSON format uses explicit allowed
tags rather than pickle; malformed input is rejected before the existing
session is changed. Session files are limited to 5 MiB and config files to
1 MiB. Writes use an atomic replacement.

```python
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from faridasadov_calculator import (
    CalculatorConfig,
    CalculatorSession,
    load_config,
    save_config,
)

with TemporaryDirectory() as directory:
    session_path = Path(directory) / "session.json"
    original = CalculatorSession(style="comma", precision=40, bit_width=16)
    original.evaluate("rate = 1,25")
    original.save_to(session_path)

    restored = CalculatorSession()
    restored.load_from(session_path)
    assert restored.evaluate("rate + 1") == Decimal("2.25")
    assert restored.precision == 40
    assert restored.bit_width == 16

    config_path = Path(directory) / "config.json"
    config = CalculatorConfig(
        style="comma", precision=40, angle_unit="degrees", unit_prefixes=True
    )
    save_config(config, config_path)
    assert load_config(config_path) == config
```

`load_config()` and `save_config()` use
`$XDG_CONFIG_HOME/calculator/config.json` (or `~/.config/calculator/config.json`)
when no path is supplied. The CLI reads a config only when passed `--config
PATH`; explicit CLI options take precedence over the config defaults. Unknown
JSON config keys are retained in `CalculatorConfig.extra` for forward
compatibility, while known fields and saved values are strictly type-checked.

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

## Standalone offline calculators

The package includes deterministic calculators for common finance, health,
date, geometry, network, and travel tasks. These APIs use supplied values and
local standard-library formulas; they do not fetch tax tables, exchange rates,
or other live data. Financial values use Decimal and round currency amounts to
cents with half-up rounding. BMI/BMR/TDEE are estimates, not medical advice.

```python
from datetime import date, time
from decimal import Decimal

from faridasadov_calculator import (
    age_on,
    body_mass_index,
    convert_units,
    loan_amortization,
    time_duration,
)

loan = loan_amortization(1000, 0, 3)
assert loan.total_paid == Decimal("1000.00")
assert loan.schedule[-1].payment == Decimal("333.34")

bmi = body_mass_index(70, 1.75)
assert bmi.value == Decimal("22.86")
assert bmi.category == "normal"

age = age_on(date(2000, 2, 29), date(2021, 2, 28))
assert (age.years, age.months, age.days) == (21, 0, 0)

shift = time_duration(time(22), time(6, 30), overnight=True)
assert (shift.hours, shift.minutes, shift.crosses_midnight) == (8, 30, True)

assert convert_units(1, "acre", "m2") == Decimal("4046.8564224")
```

Install the `calculator-tools` entry point to use the same functions from a
JSON CLI, for example `calculator-tools loan 250000 6.25 360 --schedule`,
`calculator-tools calories 70 175 30 male moderate`,
`calculator-tools time-duration 22:00 06:30 --overnight`, or
`calculator-tools subnet 192.168.1.42/24`. Use `calculator-tools --help` for
all command arguments. Decimal values are encoded as JSON strings to avoid
lossy float conversion; calculation errors go to stderr as structured JSON.

`CalculatorError` is also used for invalid standalone-calculator inputs. Its
`calculator_input` code includes `parameter` and `expected` in `details`.

## Structured errors

Every failure the calculator can attribute to the input, the settings, or a
limit raises `CalculatorError` (a `ValueError` subclass) with a stable `code`,
an optional zero-based `position` into the input, and a `details` mapping whose
keys depend on the code. Never parse the human-readable message; branch on
`code` and read the documented detail keys.

That includes the symbolic layer: symbolic operations, LaTeX input, and
symbolic sessions translate anything the SymPy backend raises (for example
`KeyError`, `PoleError`, or `AttributeError` from an unsupported
transformation) into `cas_backend_error`, so a valid expression never escapes
the API as a raw backend traceback. Session files are covered too: a value that
cannot be rebuilt reports `calculator_input` with `parameter="session file"`
instead of a deserialisation error. An exception outside `CalculatorError`
therefore means a bug in the calculator rather than bad input — do not use it
as a signal for user errors.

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
| `calculator_input` | `parameter`, `expected` |
| `resource_limit` | `limit` (the `max_operations` value) |
| `expression_too_long` | `limit` (characters) |
| `display_limit` | `limit` (the bit ceiling for radix rendering) |
| `precision_range` | `minimum`, `maximum` |
| `bit_width_range` | `minimum`, `maximum` |
| `function_arity` | `name`, `minimum`, `maximum`, `actual` (the message's `expected` phrase is derived from the bounds per language) |
| `unknown_name`, `unknown_constant`, `reserved_name`, `unknown_unit` | `name` |
| `invalid_number` | `literal` |
| `grouping`, `separator` | `literal`, `separator` (separator only), `hint`, `hint_en` |
| `ambiguous` | `literal`, `thousands`, `decimal` |
| `invalid_character` | `character` |
| `invalid_encoding` | `byte` (hex, e.g. `"ff"`) |
| `incompatible_units` | `source`, `target` |
| `cas_limit` | `limit` |
| `cas_operation_error` | `operation` |
| `cas_backend_error` | `operation` (which CAS entry point), `error` (backend exception type) |
| `cas_unknown_function` | `function` |

`error.localized("en")` and `error.localized("tr")` render the message in the
requested language; `str(error)` is always Turkish for backward compatibility.
`position` is `None` when the failure has no single offending character (for
example, division by zero).

## Numeric precision and resource budgets

Ordinary evaluation uses binary floating point. For high precision, specify
Decimal precision. Numeric evaluation has a default budget of
`DEFAULT_MAX_OPERATIONS == 10_000` abstract work units per expression. Ordinary
operators cost one unit; expensive powers, factorials, combinatorics,
variadic/wide-integer built-ins, and high-precision Decimal operations consume
additional units. Override it with `max_operations=N`. Trusted Python callers
can explicitly pass `max_operations=None` for unlimited work, but omitting the
argument no longer means unlimited.

Safe parsing prevents Python code execution; it does not guarantee a wall-clock
deadline or memory ceiling. The budget is a deterministic work count, not a
timer. Isolate untrusted workloads in a killable process with OS resource
limits when a hard deadline is required.

```python
from faridasadov_calculator import evaluate_expression

approximate = evaluate_expression("0.1 + 0.2")
precise = evaluate_expression("1/7", precision=80, max_operations=100)
```

A budget exhaustion raises `CalculatorError` with code `resource_limit` and
`details["limit"] == N`. The existing expression-length bound and
function-specific limits remain in force. The CLI has the same 10,000-unit
numeric default and accepts `--max-operations N` in single-expression,
file/stdin batch, JSON stdin, and interactive modes. CAS mode retains its
512-operation default (plus 4,096-character and 192-level nesting limits). The
embedded `run()` accepts the flag through its normal `argv` argument:

```python
from faridasadov_calculator import run

status = run(["--language", "en", "--max-operations", "100", "-e", "1 + 2"])
```

Like the API budget, this counts abstract work rather than elapsed time and
resets for every expression; use process isolation or a timeout when a hard
deadline or whole-batch bound is needed.

## Minimal web endpoint sketch

Validate request size (for example, at most 4,096 characters) and batch counts
at the HTTP layer. For untrusted numeric expressions, start with a tighter
budget such as 512–2,000 units and fix modest precision (such as 50 digits)
instead of accepting user-selected precision. Run this code inside a worker
with wall-clock and memory limits, translate calculator errors to client
errors, and avoid returning internal tracebacks.

```python
from faridasadov_calculator import CalculatorError, evaluate_expression


def calculate(expression: str) -> dict[str, object]:
    if len(expression) > 4_096:
        return {"error": "expression_too_long", "message": "Maximum 4096 characters"}
    try:
        result = evaluate_expression(expression, max_operations=512, precision=50)
        return {"result": str(result)}
    except CalculatorError as error:
        return {
            "error": error.code,
            "message": error.localized("en"),
            "position": error.position,
        }
    except Exception:  # a calculator bug must not become a 500 or a traceback
        return {"error": "internal_error", "message": "Calculation failed"}
```

Return the same opaque `internal_error` for anything outside `CalculatorError`:
the calculator translates its own expected failures, so a remaining exception is
a defect and its message must not reach the client. Log it server-side instead.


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
