# Changelog

## Unreleased

- Added opt-in `max_operations` budgeting for Python expression evaluation, with
  a structured `resource_limit` error.
- Replaced timing-based Ctrl-C test delay with subprocess output synchronization.
- Expanded Windows/macOS CI and added resource, performance smoke, and
  property-based test coverage.
- Added contributor setup, API integration examples, and migration guidance.

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Unicode identifiers now use full case folding while keeping composed and
  decomposed Turkish dotted-I names equivalent. Large integer values supplied
  through `names=` now use the safe Decimal conversion path when needed.
- `CalculatorSession.evaluate()` now accepts the same optional
  `max_operations` budget as stateless evaluation; failed assignments remain
  transactional when the budget is exceeded.
- Local `make test` now enforces the CI 95% branch-and-statement coverage gate.
- Tiny and huge values now use a bounded-precision `Decimal` fallback when
  binary64 floats would underflow to zero, become subnormal, or overflow. Normal
  range operations remain floats, preserving established results such as
  `0.1 + 0.2 == 0.30000000000000004`; the README no longer lists underflow as
  a limitation.
- **Breaking:** The CLI and Python expression APIs now default to decimal point
  instead of `auto`. Use `--number-style comma` or `style="comma"` for decimal
  commas; explicitly select `auto` to retain the previous ambiguity checks.
  Thousands separators remain unsupported. Comma mode accepts whitespace around
  the decimal comma (for example, `2 , 5`).

### Added

- A non-exiting `run()` CLI API with injectable text streams and `--version`.
- Distribution metadata, entry-point tests, and macOS/Windows CI coverage.
- Validation of the legacy raw-result argument to `evaluate_display`.

- PEP 561 typing support (`py.typed`) in built wheels.
- Public exports for `evaluate_display`, `evaluate_for_display`, and
  `MAX_EXPRESSION_LENGTH`; package and build metadata now share one version
  source.
- Regression coverage for the public export surface, API type errors,
  bounded diagnostics, locale selection, and error-construction fallbacks.
- `invalid_encoding` diagnostics are consistent for surrogate-escaped `-e`
  arguments and undecodable batch input, localized in both languages and
  naming the offending byte (`0xff`) and its line where applicable.
- `tests/test_cli_robustness.py` covering option-shaped expression arguments,
  narrow output encodings, broken pipes, Ctrl-C, wide-character carets and
  batch file encoding. Platform-specific and rare stream-failure paths are now
  simulated in-process, bringing statement and branch coverage to 100% without
  `# pragma: no cover` exclusions.
- `--raw` selects API-compatible floating-point semantics in all CLI modes,
  while keeping the existing exact-root display behavior as the default.
- A 100,000-character expression limit with localized diagnostics protects the
  expression parser against unbounded input.
- CI now measures branch coverage as well as statement coverage.
- `ans` holds the previous successful result in interactive and batch sessions;
  failed inputs leave it unchanged. Embedders get the same capability through
  the keyword-only `names=` mapping on `evaluate_expression`, `tokenize`,
  `to_rpn`, `evaluate_display` and `evaluate_for_display` (stateless by default;
  non-finite, boolean and non-numeric values raise `invalid_name_value`).
- New functions `cbrt` (real cube root on Python 3.10–3.15, including negative
  arguments), `log2`, `round` (half-to-even) and `trunc`, and the constant
  `tau`. Trailing digits complete a registered function name (`log2`) while
  keeping `pi2` as `pi * 2`.
- Read-only `CONSTANTS` mapping exported alongside `FUNCTIONS` and `OPERATORS`.
- Source offsets on tokens (`Token.position`, excluded from equality) and on
  `CalculatorError.position`; single-expression, batch and interactive CLI
  errors show a windowed caret excerpt when an offset is known.
- Batch diagnostics carry 1-based line numbers (`Satır N:` / `Line N:`).
- Localized `tan_pole` (display-mode odd multiples of `pi/2`) and
  `trig_precision` (`sin`/`cos`/`tan` arguments with float ULP >= pi, such as
  `sin(1e20)`) errors.
- `tests/test_hardening.py` covering underflow/trig guards, `to_rpn` hardening,
  source positions and carets, stream separation, batch length checks and `ans`.

### Improved

- `CalculatorError` now renders safe fallback messages for unknown codes or
  missing details, and shortens long user-controlled details in text while
  preserving the original values in `error.details`.
- The CLI's default language follows `LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, and
  `LANG` (English or Turkish), falling back to Turkish for unsupported locales.
- The Python API validates string inputs explicitly, and its evaluator now
  normalizes signed zero consistently with `parse_number` and CLI output.
- Batch files are read as UTF-8 with a stripped BOM (`utf-8-sig`) and
  per-line surrogate escapes: one undecodable byte is reported for its line
  instead of discarding every other line in the file.
- Diagnostics are positioned by terminal cell width, so carets line up under
  double-width (CJK) and combining characters, and output streams switch to a
  backslash-escaping error handler, so the Turkish UI no longer crashes with
  `UnicodeEncodeError` under an ASCII locale.
- A closed downstream pipe (`calculator -e 1+1 | head -0`) and Ctrl-C during
  batch input exit quietly (status 1 and 130) without tracebacks or
  "Exception ignored" noise; a broken pipe is no longer misreported as
  "Could not read input".

- CLI raw and exact-root evaluations share one validated RPN parse, including
  error-recovery paths, instead of tokenizing and parsing twice.
- Expressions without `sin`/`cos`/`tan` evaluate only once in display mode, and
  `_display_result` / `evaluate_display` use the same single-parse evaluator
  and can reuse a precomputed raw result instead of re-parsing.
- Test modules moved under `tests/`; pytest and mypy now target explicit
  package/test paths instead of scanning the repository root.
- README documents common pitfalls (`%` vs percent, `1 / 2pi` vs `1 / (2pi)`,
  `cbrt(-8)` vs `(-8) ** (1/3)`, `2e-3` vs `2e - 3`, and stderr redirection).

### Changed

- Ambiguous-number advice now covers both the Python `style=` argument and CLI
  `--number-style` option; overflow and modulo-by-zero wording is accurate in
  Turkish and English. Empty calls such as `sin()` report `missing_operand`.
- Single-expression (`-e`) and batch evaluation errors now print to **standard
  error** instead of standard output, so `calculator -e '1/0' >out` leaves
  `out` empty and batch stdout contains only `Result:`/`Sonuç:` lines. Exit
  codes are unchanged, and interactive mode keeps its transcript on stdout.
- Nonzero results of `*`, `/`, `**` and `exp` that underflow all the way to
  `0.0` now raise `underflow` instead of silently returning zero; exact zeros
  (for example `0 * 1e-300`) still return `0.0`.
- In CLI display mode, when raw evaluation succeeds, the exact-root convention
  is authoritative: `1 / sin(pi)` reports `division_zero` (consistent with
  `sin(pi)` displaying as `0` and with `1 / sin(pi - pi)`) instead of falling
  back to `8.16561967659768e+15`, and `tan(pi / 2)` reports `tan_pole` instead
  of displaying `1.63312393531954e+16`. Raw-error rescue (`(-1) ** sin(pi)`
  displaying as `1`) and `--raw` / Python API float semantics are unchanged.

### Fixed

- `factorial` checked integrality with `math.floor()` before applying its
  10,000 work cap, so a short literal such as `factorial(1e1000000)` first
  materialized a million-digit integer and could hang. Decimal arguments now
  use the compact `to_integral_value()` comparison and are rejected as
  `overflow` (or `domain` for negative values) without expanding the exponent;
  a subprocess-timeout regression test covers the largest supported exponent.
  Large accepted results are also converted to Decimal in small chunks, so
  `factorial(10000)` works with the pure-Python decimal module on Python 3.15
  instead of hitting the 4,300-digit integer-to-string conversion limit.
- A closed downstream pipe printed `Exception ignored ... BrokenPipeError`
  during interpreter shutdown (with CPython's flush-failure status 120) when
  the CLI exited through `sys.exit()` after a failed `-e` expression or a
  failed batch line: those paths skipped the stdout flush inside `main()`'s
  pipe handler. All exit paths now flush inside the handler, keeping the
  documented quiet exit with status 1 and the diagnostic on stderr.
- `-e -log2(8)` and `-e -floor(2.5)` were rejected as unknown options because
  only names without expression punctuation were treated as expressions.
  A token containing `(`/`)`/`.`/operators is now always attached to `-e`,
  while `-x`/`--pi=1` still get argparse's unknown-option diagnostics.

- The 100,000-character limit now applies to whitespace-only input too: more
  than that many spaces previously reported `empty_expression` instead of
  `expression_too_long`, because the blank-input check ran before the length
  check. Both checks now share one limit helper, so the error matches the
  README's statement that the limit includes whitespace.
- Unknown bare options after `-e`/`--expression` are left for argparse to
  diagnose instead of being evaluated as expressions. Valid double-unary forms
  such as `--2` and `--pi` continue to work; `-e=--name` forces evaluation of an
  option-like string.
- Public `FUNCTIONS` and `OPERATORS` dispatch tables are read-only mappings, so
  callers cannot accidentally mutate process-wide evaluator behavior.
- CLI display evaluation now applies exact trig roots before reporting raw
  domain or complex-power errors. For example, `(-1) ** sin(pi)` displays as `1`;
  the Python API retains its documented raw floating-point behavior.
- Batch mode stripped leading and trailing whitespace before evaluating, so a
  line padded past 100,000 characters bypassed the documented whitespace-
  inclusive length limit; only `\r`/`\n` line endings are removed now.
- English `separator` and `grouping` errors dropped the structured
  `separator` and `hint` details that Turkish showed, and told comma-style
  users to "check --number-style" without naming the separator to use; both
  languages now give style-specific advice, with a graceful fallback for
  hand-constructed errors that omit `hint_en`.
- `to_rpn` silently gave unknown operator strings precedence 0, forwarded
  unknown function names and non-finite or non-numeric `NUMBER` tokens into
  RPN, and trusted parenthesis token text over `TokenType`. It now validates
  all of these up front and resolves `pi`/`e`/`tau` from one read-only table.

## [0.2.0] - 2026-12-09

### Migration and fixes

- The installed Python API is now `faridasadov_calculator`; replace imports
  from `calculator`. The `calculator` command and checkout script remain.
- Set the CLI default via `CALCULATOR_NUMBER_STYLE`, overridden by the CLI
  option or `main(style=...)`; the Python API default remains `auto`.
- Localized errors use stable codes and details; malformed decimals and numeric
  overflow have more accurate diagnostics.
- CLI display corrects exact trig roots within larger expressions, falling
  back to the raw result if the display-only evaluation fails.
- CI coverage now measures the entire package and mypy discovers new tests.

### Added

- `faridasadov_calculator.__version__` (currently `0.2.0`, matching `pyproject.toml`).
- `test_english.py`: exhaustive tests for the English CLI surface —
  every `_english_error` translation branch, English single/batch/interactive
  modes, and the trig display fix-up. This closes the previous coverage gap
  in `faridasadov_calculator/cli.py` (91% → 100%).
- `test_fuzz.py`: deterministic fuzz tests across all three number styles
  (garbage input, mutated and truncated valid expressions, deep nesting).

### Fixed

- **Raw English error text leaked to users on Python 3.14+.** `asin` and
  `acos` relied on `math` raising `ValueError("math domain error")`, whose
  message CPython changed in 3.14 to `expected a number in range from -1 up
  to 1, got …`. The evaluator compared the string exactly, so on 3.14 and
  3.15 the untranslated English message was printed instead of the usual
  Turkish message (and, in English mode, instead of
  "Argument is outside the function's domain"). Out-of-range arguments are
  now rejected by explicit guards, and any unexpected `ValueError` from a
  math function is reported as a domain error rather than passed through.
  The Turkish messages for `sqrt`, `log` and `ln` are unchanged.

### Changed

- Removed the private `_validate_tokens` re-export from the public
  `calculator` facade. It remains available as
  `faridasadov_calculator.core._validate_tokens`; `test_internals.py` now imports
  it from there. Public imports (`evaluate_expression`, `NumberStyle`,
  `Token`, `main`, …) are unaffected.
- Documented that `eval_rpn` deliberately accepts `int` operands (for
  hand-built RPN lists) in addition to the `float` values the tokenizer
  emits.

## [0.1.0] - 2026-12-09

- Initial release: expression calculator with Python API and Turkish/English
  CLI, shunting-yard parser, locale-aware number handling, and full test
  coverage (342 tests, 97% total coverage).
