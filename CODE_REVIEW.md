# Weakness review — expression calculator

Scope: `faridasadov_calculator/` (core, number, errors, cli), `calculator.py`,
`tests/`, `pyproject.toml`, `.github/workflows/ci.yml`, `README.md`, `CHANGELOG.md`.
Baseline verified first: `pytest` (681 tests) green, `mypy --strict` clean,
`ruff check`/`ruff format --check` clean, branch coverage 99%.

## Follow-up implementation status

This branch implements the guard-rail and consistency fixes from findings
**1–7, 9, 11–16, and 18**: typed-wheel metadata, public `ValueError` contracts,
robust error formatting with bounded message details, exported display APIs,
string input validation, consistent UTF-8 diagnostics, single-source versioning,
more accurate wording, signed-zero normalization, missing-operand diagnostics,
and locale-aware CLI defaults. The README and changelog document the new behavior.

Findings **8, 10, 17, and 19–22** remain follow-up work: a non-exiting injectable
CLI API, `--version`/PyPI metadata, consolidation of display evaluation paths,
the broader CI/test-hygiene items, and the larger numeric-model/feature design
choices. Finding 19 is partially addressed by export tests and a wheel assertion
for `py.typed`; its remaining process and platform recommendations are deferred.

## What is already solid (so the list below is read in context)

- No `eval`/`exec`; parsing is a hand-written tokenizer + shunting-yard + RPN stack.
- Input is bounded (100,000 chars) in every mode, including bounded-chunk draining
  of oversized batch lines.
- Terminal controls are escaped in diagnostics; carets are cell-width aware;
  narrow encodings degrade via `backslashreplace` instead of crashing.
- Every arithmetic result is re-checked (`_checked`, `_check_power`) and all
  evaluation failures are one `ValueError` family (`CalculatorError`).
- 30,000-case garbage fuzz and 20,000-case differential fuzz against CPython
  found **no** non-`CalculatorError` escape and **no** arithmetic disagreement
  for `+ - * / **` in raw mode.
- Coverage is 100% for every module except `__main__.py` (0%).

The findings below are therefore mostly API-contract, packaging, diagnostic and
process weaknesses rather than arithmetic bugs.

---

## Summary

| # | Severity | Finding | Where |
|---|---|---|---|
| 1 | High (packaging) | No `py.typed`; annotations are invisible to consumers | wheel |
| 2 | High (API contract) | `parse_style()` raises `argparse.ArgumentTypeError`, not `ValueError` | `cli.py:125-140` |
| 3 | High (API contract) | `main(..., style="bogus")` escapes as a traceback | `cli.py:514` |
| 4 | High (robustness) | `CalculatorError` raises `KeyError` for unknown code / missing detail | `errors.py:107-131` |
| 5 | Medium | Diagnostics echo unbounded user input (100 KB per line) | `errors.py`, `cli.py:271` |
| 6 | Medium | Documented API (`evaluate_display`, `evaluate_for_display`) is not exported | `__init__.py:20-35` |
| 7 | Medium | Input type is never validated (`bytes` → `AttributeError`) | `core.py:158`, `core.py:747` |
| 8 | Medium | `main()` mutates the host process and calls `sys.exit()` | `cli.py:32-70`, `cli.py:512-560` |
| 9 | Medium | `-e` reports undecodable bytes as `invalid_character`, batch as `invalid_encoding` | `cli.py:355-386` |
| 10 | Medium | No `--version`; no `[project.urls]`/classifiers/keywords | `cli.py:172`, `pyproject.toml` |
| 11 | Medium | Version duplicated in two files, unguarded by tests | `pyproject.toml:7`, `__init__.py:18` |
| 12 | Medium | Library messages contain CLI-only advice and input/result confusion | `errors.py:15-22,33,42-51` |
| 13 | Low | `-0` is `-0.0` from the evaluator but `0.0` from `parse_number` | `core.py:519`, `number.py:83` |
| 14 | Low | `sin()` and `()` say "Invalid expression" instead of missing operand | `core.py:344-352` |
| 15 | Low | Turkish `division_zero` drops the modulo case | `errors.py:66-69` |
| 16 | Low | Default UI language is Turkish even under `LANG=en_US.UTF-8` | `cli.py:139,190,502` |
| 17 | Low | `evaluate_display(..., result)` ignores `result`; `_display_result` is dead production code | `core.py:795-834`, `cli.py:342` |
| 18 | Low | `2e-3` vs `2e - 3` differ silently; `e5` is `5*e` — undocumented | `core.py:235-246` |
| 19 | Low (process) | `__main__.py` 0% covered; no `__all__`/message-table/tests-vs-docs guard; CI is ubuntu-only and pins actions by tag | `tests/`, `.github/workflows/ci.yml` |
| 20 | Design | Two evaluation semantics: CLI default ≠ API (`sin(pi)` is `0` in CLI, `1.22e-16` in API) | `core.py:795-843` |
| 21 | Design | binary64 only; no Decimal/precision/money mode; `%` is C modulo, `round` is half-even | `core.py:415-500` |
| 22 | Design/features | No factorial, 2-arg functions, variables, degrees mode, `×`/`÷`/`π` aliases, JSON output | — |

---

## Details

### 1. Missing `py.typed` (PEP 561)

The project type-checks itself with `mypy --strict` and annotates everything, but
the wheel ships no `py.typed` marker:

```console
$ python -m pip wheel . --no-deps -w /tmp/wheels -q
$ python -m zipfile -l /tmp/wheels/*.whl
faridasadov_calculator/__init__.py        # no py.typed
```

Consumers get no type information at all — the strictness is invisible.

**Fix:** add `faridasadov_calculator/py.typed`, ensure it lands in the wheel
(`[tool.setuptools.package-data]`), and add the assertion to the CI wheel step
(`assert (whl.find("py.typed"))`).

### 2. `parse_style()` breaks the documented exception contract

`parse_style` is exported in `__all__` and documented, but raises
`argparse.ArgumentTypeError`, whose MRO is `(ArgumentTypeError, Exception)` —
**not** `ValueError`:

```console
>>> from faridasadov_calculator import parse_style
>>> parse_style("bogus")
argparse.ArgumentTypeError: geçersiz sayı biçimi: 'bogus' ...   # not a ValueError
```

README ("Errors") promises failures raise `ValueError` so one `except` catches
everything. An embedder doing `try: ... except ValueError:` will crash.

**Fix:** raise `CalculatorError("unknown_style", style=value)` from `parse_style`
and do the `ArgumentTypeError` translation only inside the argparse `type=`
wrapper in `_build_parser` (there is already a wrapper there for English).

### 3. `main(..., style=...)` can escape as a traceback

`style` is a documented keyword for embedders/tests, but the value is coerced
outside any handler:

```console
$ python -c "from faridasadov_calculator import main; main(['-e','1+1'], style='bogus')"
...
faridasadov_calculator.errors.CalculatorError: Bilinmeyen sayı biçimi: 'bogus'
```

The environment-variable path right below it (`cli.py:518-523`) does call
`parser.error(...)`; the `style=` path does not.

**Fix:** route the `style is not None` branch through the same `parser.error`
handling (`coerce_style` inside `try`).

### 4. The error layer raises `KeyError` instead of a usable error

`CalculatorError.__init__` formats its message eagerly (`errors.py:107-131`), so a
code that is not in `MESSAGES`, or a missing template parameter, aborts with
`KeyError` — often *before* the exception you asked for exists:

```console
>>> CalculatorError("custom", foo=1)
KeyError: 'custom'
>>> CalculatorError("unknown_name")          # missing detail
KeyError: 'name'
```

`CalculatorError` is public API. Plugin/embedder-defined codes and hand-built
errors become `KeyError`s, which is exactly the "unexpected exception family"
the CLI is designed not to leak.

**Fix:** (a) validate in `__init__` with a clear `TypeError`/`ValueError`
message, or (b) fall back to `MESSAGES.get(code, (code, code))`, and (c) add an
`ErrorCode` enum so codes are checked at import time instead of at raise time.

### 5. Diagnostics echo unbounded user input

The caret excerpt is windowed to 78 cells, but the *message* embeds the raw
literal/name, which can be the full 100,000-character input:

```console
>>> from faridasadov_calculator import evaluate_expression, CalculatorError
>>> try:
...     evaluate_expression("a" * 100000)
... except CalculatorError as e:
...     len(str(e))
100035
```

Batch mode amplifies this: one input line produces one ~100 KB stderr line (and
`unknown_name`, `invalid_number`, `separator` and `grouping` all echo input).
Given how carefully everything else is bounded, this is an outlier, and it is a
cheap log-flooding/terminal-spam vector for any service wrapping the CLI.

**Fix:** one helper that quotes at most ~40 characters (`'aaa…aaa' (100000 chars)`),
used by every template that interpolates `literal`/`name`/`character`.

### 6. Documented API is not importable

README lines 282-283 describe `evaluate_display` and `evaluate_for_display` as
part of the embedder API, and `CHANGELOG.md` does too, but neither is in
`__all__` nor reachable from the package root; in fact **the CLI's entire display
convention is not reachable through the documented public API**:

```console
>>> import faridasadov_calculator as c
>>> hasattr(c, "evaluate_for_display")   # False
>>> hasattr(c, "evaluate_display")       # False
>>> hasattr(c, "MAX_EXPRESSION_LENGTH")  # False (the documented input limit)
```

`README` also says "Import supported symbols from `faridasadov_calculator` (see
its `__all__`)", so the documentation actively points users away from the only
import that works (`from faridasadov_calculator.core import ...`).

**Fix:** export `evaluate_display`, `evaluate_for_display` and
`MAX_EXPRESSION_LENGTH`; add a test that every name in `__all__` resolves and
that every module-level name referenced in README's API prose is exported.

### 7. Input type is not validated

```console
>>> evaluate_expression(b"1+1")
AttributeError: 'int' object has no attribute 'isspace'
>>> tokenize(b"1+1")
AttributeError: 'int' object has no attribute 'isspace'
>>> tokenize(["1+1"])
TypeError: expected string or bytes-like object, got 'list'
```

`bytes` is a plausible mistake (and would work if decoded), and the failure mode
differs per entry point. **Fix:** `if not isinstance(expr, str): raise TypeError(...)`
in `tokenize`/`_parse_expression` (or accept `bytes` and decode as UTF-8).

### 8. `main()` is hostile to embedding

- `_configure_streams()` (`cli.py:32-53`) permanently rewrites the **host's**
  `sys.stdout.errors`:
  ```console
  before: ('surrogateescape', 'backslashreplace')
  after : ('backslashreplace', 'backslashreplace')
  ```
- `_main` prints a banner, writes to `sys.stdout`/`sys.stderr` directly, calls
  `sys.exit(1)`, and on a broken pipe `dup2`s file descriptor 1 to `/dev/null`
  and exits the interpreter.

There is no API that returns an exit status, so a caller cannot use the CLI from
a notebook/service without `SystemExit` and stream patching (the tests do exactly
that patching, which is a smell).

**Fix:** split into `run(argv, ..., stdout=..., stderr=...) -> int` and a thin
`main()` that applies the process-level plumbing and exits.

### 9. Same bytes, different diagnostic

Batch input has a dedicated `invalid_encoding` diagnostic for undecodable bytes
(`cli.py:378`), but the identical bytes in `-e` (surrogate-escaped by Python's
argv decoding) are reported as an invalid character:

```console
$ calculator -e $'-1\xff'
Hata: Geçersiz karakter: '\udcff'
```

**Fix:** run the `\udc80-\udcff` scan on `args.expression` too, so both paths say
`invalid_encoding` with the byte value.

### 10-11. Version and metadata

- `calculator --version` → `error: unrecognized arguments: --version` (exit 2).
  The version exists only in the library.
- `pyproject.toml` has no `[project.urls]`, `classifiers` or `keywords`, so the
  PyPI page has no repository link and no supported-Python badges.
- `version = "0.2.0"` (`pyproject.toml:7`) and `__version__ = "0.2.0"`
  (`__init__.py:18`) are duplicated and **no test asserts they agree** —
  `CHANGELOG.md:132` claims they match, but nothing enforces it.

**Fix:** single-source the version (e.g. `importlib.metadata.version("faridasadov-expression-calculator")`
or a `_version.py`), add `--version` (careful: `cli` can't import `__init__` —
it would be circular), and add a test comparing the two.

### 12. Messages written for the CLI leak into the library

- `ambiguous` / `grouping` / `separator` tell API users to "use
  `--number-style point`"; the API equivalent is `style=NumberStyle.DECIMAL_POINT`.
  A Jupyter user sees advice for a flag that does not exist there.
- `overflow` says "Result is too large" even when the *input literal* was too
  large (`1e400`), which is the more common case.

**Fix:** phrase advice neutrally ("select a decimal separator explicitly
(`style=NumberStyle.DECIMAL_POINT`, CLI `--number-style point`)") and split
"literal too large" from "result too large" if a distinct code is desirable.

### 13-14. Small semantic/wording inconsistencies

- `evaluate_expression("-0")` → `-0.0`, while `parse_number("-0")` → `0.0`
  (`number.py:83-86` deliberately normalises). The CLI hides it
  (`_format_result`), but API users see two answers for the same literal.
- `sin()` and `()` produce the generic "Invalid expression" with a caret on the
  `)`, where `missing_operand` would be accurate and actionable; `1+` and `2**`
  already get the specific message.

### 15-16. Localization gaps

- TR `division_zero` is "Sıfıra bölme tanımsızdır" (division only) while EN says
  "Division or modulo by zero"; `20 % 0` in Turkish never mentions modulo.
- The default UI language is hard-coded `tr` (`cli.py:139,190,502`) and never
  consults `LANG`/`LC_ALL`/`LANGUAGE`, so:
  ```console
  $ LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 calculator -e '1+1'
  Sonuç: 2
  ```

**Fix:** derive the default from `LANGUAGE`/`LC_ALL`/`LANG` (falling back to `tr`
to preserve current behaviour), or document the choice explicitly.

### 17. Two parallel display paths, one of them dead

`_eval_display_rpn(rpn, raw_result)` (`core.py:795-818`) only tests
`raw_result is None`; the value is never used:

```console
>>> evaluate_display("sin(pi)", NumberStyle.AUTO, 0.0)     # 0.0
>>> evaluate_display("sin(pi)", NumberStyle.AUTO, 1e308)   # 0.0  (same)
```

So the documented "already-computed raw result" is really a boolean flag, and a
caller passing a stale/different result gets no error and no effect.
`cli._display_result` (`cli.py:342`) is used **only by tests**; production uses
`evaluate_for_display` + `_format_result`. Two ways to compute the same thing,
one of which is untested by production use and untestable in the rescue case.

**Fix:** pick one path. Either drop the `result` parameter, or have
`evaluate_display` return `(raw, display)` and let the CLI reuse both.

### 18. `e` is both a constant and a scientific-notation marker

Tokenization consumes `e[+-]?digits` greedily whenever digits follow
(`core.py:235-246`), and `e` is also a constant with implicit multiplication:

```console
'2e-3'   -> 0.002
'2e - 3' -> 2.43656365691809      # one space changes the answer by 1000x
'e5'     -> 13.591409142295225    # 5*e
'2e'     -> 5.43656365691809      # 2*e
```

Python behaves the same for `2e-3`, but this calculator *also* supports `e` as a
constant, so the combination is a genuine trap and is not in "Known limitations".

**Fix:** document it (cheapest), or require explicit `*` before a bare `e`
constant, or reject a bare `e` immediately followed by `+`/`-`/digit in `auto`
style with a targeted diagnostic.

### 19. Test/CI process gaps

- `faridasadov_calculator/__main__.py` is the only uncovered file (0%), so the
  `python -m` entry point is exercised only by the one-off wheel smoke test.
- Nothing asserts `__all__` membership resolves, that `MESSAGES` has no orphan
  codes (I checked manually: all 31 are raised, no raises are missing), or that
  README's prose API names exist — the exact gap that hides finding 6.
- CI is `ubuntu-latest` only, while the most platform-sensitive code is
  fd/pipe/encoding handling (`dup2`, `os.devnull`, `surrogateescape`,
  `PYTHONIOENCODING=ascii`) — none of it runs on Windows (conhost encodings,
  no `fcntl`-style fd assumptions) or macOS.
- Actions are pinned by moving tags (`@v4`, `@v5`), not SHAs; no `concurrency`
  group, no `timeout-minutes`, no pip cache (minor supply-chain/ops hygiene).
- Coverage gate is `--cov-fail-under=95` against an actual 99%, so a 4%
  regression passes CI; no per-file gate (would have caught `__main__.py`).
- Ruff selects `E4,E7,E9,F,I,SIM,TRY` only; `B` (bugbear), `UP` (pyupgrade),
  `RUF`, `S` (bandit), `C4`, `ARG` are off — `ARG`/`B` would flag the unused
  parameter in finding 17.

### 20-22. Design-level weaknesses

**20. Two evaluation semantics.** The CLI default snaps `sin`/`cos`/`tan` results
at exact multiples of `pi`/`pi/2` and treats that as authoritative:

| expression | CLI default | API / `--raw` |
|---|---|---|
| `sin(pi)` | `0` | `1.2246467991473532e-16` |
| `cos(pi/2)` | `0` | `6.123233995736766e-17` |
| `1/sin(pi)` | error `division_zero` | `8165619676597685.0` |
| `0 ** sin(pi)` | `1` | `0` |
| `sqrt(sin(pi) - 1e-320)` | error `sqrt_domain` | `1.1e-8` |

It is documented at length, but the *scriptable* result is the surprising one:
`calculator -e '0 ** sin(pi)'` prints `1`, and reproducing IEEE results requires
knowing about `--raw`. Consider making exact-root snapping opt-in
(`--display-roots`) or making both entry points agree on the error set.

**21. Numeric model.** binary64 only (documented): `0.1+0.2-0.3` ≠ 0,
`1e16+1-1e16 == 0`, `9007199254740993` silently becomes `9007199254740992`, no
grouping or precision control on input/output, `%` is C-style float modulo (not
a percentage operator), `round` is half-to-even. For anything money-shaped the
tool is unusable without an external wrapper.

**22. Feature gaps** that a "calculator" is normally expected to cover:
factorial, two-argument functions (`log(x, base)`, `atan2`, `min`/`max`),
variables/assignment, memory (`M+`/`M-`), angle mode (degrees/gradians — trig is
radians only), Unicode operator aliases (`×`, `÷`, `π`, `√`, `−`), and a
machine-readable output mode (results/diagnostics are localized human strings, so
scripting requires string parsing).

---

## Suggested order of work

1. **Guard rails first** (cheap, no behaviour change): `py.typed` (1), version
   single-source + test (11), `__all__`/message-table/README-API tests (6, 19),
   `parse_style` exception type (2), `main(style=)` error path (3),
   `CalculatorError` fallback (4), input-type check (7), diagnostic truncation (5).
2. **Consistency**: surrogate handling in `-e` (9), `-0` (13), `missing_operand`
   for `sin()`/`()` (14), message wording (12, 15), locale detection (16).
3. **API shape**: `run() -> int` + injectable streams (8), collapse the two
   display paths (17), `--version` (10).
4. **Decide the big trade-offs deliberately**: CLI-vs-API semantics (20),
   Decimal/precision mode (21), degrees mode and the missing functions (22).

The guard-rail and consistency stages are implemented in this branch with
regression tests. The remaining API-shape and design questions are left open for
a separate, deliberately scoped change.
