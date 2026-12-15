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

Ordinary numeric evaluation was previously unlimited unless callers supplied
`max_operations`. It now defaults to `DEFAULT_MAX_OPERATIONS` (**10,000
abstract work units per expression**) across `evaluate_expression`,
`eval_rpn`, display evaluators, `CalculatorSession.evaluate`, complex mode, and
the CLI. The CAS retains its separate default of 512 operations; automatic
equation solving from an otherwise default numeric session still uses that CAS
budget.

`max_operations` remains the configuration keyword and `--max-operations N` is
the CLI control for `-e`, batch files, stdin, and interactive input. Ordinary
operators still cost one unit, but expensive work inside a valid expression is
now charged as well: large Decimal powers, factorials and combinatorics,
variadic/wide-integer built-ins, and high-precision Decimal functions can
exhaust a budget before their syntax-token count reaches `N`. Callers that used
a very small `max_operations` as a literal token count may therefore need to
raise it for trusted expensive calculations. Exhaustion raises the structured
`CalculatorError` (`code == "resource_limit"`, `details["limit"] == N`).

Trusted Python callers that require the old unlimited numeric behavior must now
pass `max_operations=None` **explicitly**; omitting the argument selects the
10,000-unit default. The CLI always has a finite default. Budgets reset per
expression, so they do not cap an entire batch.

An operation/work count is **not a time deadline** or a memory limit. Safe
allow-listed parsing prevents Python code execution, not resource exhaustion.
For untrusted or service-provided input, enforce a smaller request/batch cap,
start with a tighter budget such as 512–2,000 units, fix modest Decimal
precision (for example 50 digits), and evaluate in an isolated worker with a
wall-clock timeout and OS CPU/memory limits. See
[README: Numerical behavior and input safety](README.md#numerical-behavior-and-input-safety).

## calcpy-compatible syntax and solving

Four features ported from [calcpy](https://github.com/idanpa/calcpy) change
inputs that previously failed or behaved differently:

- Superscript exponents are now exponentiation: `2²` evaluates to `4`
  (it used to raise `invalid_character`), and `10⁻²` is `0.01`. The postfix
  factorial `5!`, the prefix radical `√x`, the degree sign `°` (degrees to
  radians), and the Unicode multiplication dots `⋅`, `∙`, `•` are newly
  accepted; `5!=3` still fails because `!=` is not part of the grammar.
- `CalculatorSession.evaluate` (batch, interactive, and `-e`) now solves an
  equation automatically when the left side of `=` is not a bare name:
  `1x = 2` returns `"[2]"` where it used to raise `unknown_name`, and
  `x + 1 = 0` returns `"[-1]"`. Assignments (`x = 5`), the empty-target
  guard (`= 1` stays `invalid_character`), and the multi-`=` guard
  (`invalid_assignment`) are unchanged.
- Equation solving no longer substitutes a variable that is already bound in
  the session: after `x = 5`, `x + 1 = 0` returns `"[-1]"` (it used to return
  `"[]"`). Periodic equations now report their complete solution family
  (`sin(x) = 0` is `"{2*n*pi or 2*n*pi + pi | n in Z}"`) rather than the
  two-value sample `[0, pi]`.
- Binary size abbreviations `KB`, `MB`, `GB`, `TB` (2^10…2^40) are always-on
  numeric constants, and the new `--unit-prefixes` flag (API:
  `unit_prefixes=True`) enables the engineering prefixes
  `k`, `M`, `G`, `m`, `u`/`µ`/`μ`, `n`, `p` (10^3…10^-12). Prefix letters
  were previously unknown names, so `2k` used to raise `unknown_name` and now
  evaluates to `2000` only with the flag; in CAS mode a prefix without the
  flag stays a free symbol (`2*k`). Products with sizes or prefixes bind
  tighter than `*` and `/`, so `1 / 2MB` is `1 / (2 * MB)` and
  `(34MB - 1024KB) / 1MB` is `33`.
- Symbolic sessions accept limited function definitions written as
  `f(a, b) := a^2 + b^2`. The body is parsed with the safe CAS grammar and
  stored as a substitution function — never as executable Python — and
  calling it applies the stored body (`f(3, 4)` is `25`). Malformed
  definitions raise `cas_invalid_function_definition`, `cas_invalid_name`,
  or `cas_reserved_name`; wrong call arity raises `cas_function_arguments`.
  In numeric (non-CAS) sessions `:=` remains a character error.
