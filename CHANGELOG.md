# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `--raw` selects API-compatible floating-point semantics in all CLI modes,
  while keeping the existing exact-root display behavior as the default.
- A 100,000-character expression limit with localized diagnostics protects the
  expression parser against unbounded input.
- CI now measures branch coverage as well as statement coverage.

### Improved

- CLI raw and exact-root evaluations share one validated RPN parse, including
  error-recovery paths, instead of tokenizing and parsing twice.

### Fixed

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
