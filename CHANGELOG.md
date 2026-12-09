# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `calculator.__version__` (currently `0.1.0`, matching `pyproject.toml`).
- `test_english.py`: exhaustive tests for the English CLI surface —
  every `_english_error` translation branch, English single/batch/interactive
  modes, and the trig display fix-up. This closes the previous coverage gap
  in `calculator_cli.py` (91% → 100%).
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
  `calculator_core._validate_tokens`; `test_internals.py` now imports it
  from there. Public imports (`evaluate_expression`, `NumberStyle`,
  `Token`, `main`, …) are unaffected.
- Documented that `eval_rpn` deliberately accepts `int` operands (for
  hand-built RPN lists) in addition to the `float` values the tokenizer
  emits.

## [0.1.0] - 2026-12-09

- Initial release: expression calculator with Python API and Turkish/English
  CLI, shunting-yard parser, locale-aware number handling, and full test
  coverage (342 tests, 97% total coverage).
