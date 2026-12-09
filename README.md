# calculator

A small expression calculator with a Python API and a Turkish or English CLI.

Input is tokenized, validated, converted to Reverse Polish Notation with the
shunting-yard algorithm, and evaluated on a stack. There is no use of `eval()`,
so expressions cannot execute arbitrary code.

## Installation and usage

Python 3.10 or later is required. Install the project to get the `calculator` command:

```console
$ python -m pip install .
$ calculator
```

You can also run `python -m faridasadov_calculator`, or run the legacy script
directly from the checkout:

```console
$ python calculator.py
Hesap Makinesi
...
İşlem girin (örn: 5 + 3): 2 + 3 * 4
Sonuç: 14
```

`q` or `quit` quits (case-insensitive). Pressing Enter on an empty line simply returns to the prompt.

### Non-interactive usage

For scripting and automation, the CLI can evaluate a single expression without
entering the interactive loop:

```console
$ calculator -e "2 + 3 * 4"
Sonuç: 14
$ calculator -e "1 / 0" >result.txt
Hata: Sıfıra bölme veya mod alma tanımsızdır
$ echo $?
1
$ cat result.txt
```

A failed expression prints a `Hata:` (or `Error:`) diagnostic to **standard
error** and exits with code 1, leaving standard output clean for scripts; a
successful expression prints `Sonuç:` / `Result:` to standard output and exits
with zero. When the error has a known token or character offset, the
diagnostic includes a caret excerpt (windowed to 78 characters for long
input):

```console
$ calculator --language en -e "2 + ?"
Error: Invalid character: '?'
  2 + ?
      ^
```

The `--number-style` option works the same way in this mode. Negative
expressions work with either spelling:

```console
$ calculator -e "-2**2"
Sonuç: -4
$ calculator --expression="-sin(pi/2)"
Sonuç: -1
```

Valid double-unary expressions such as `--2` and `--pi` also work. Bare unknown
options are not consumed as expression values; use `-e=--name` to force an
option-like string to be evaluated as an expression.

Expressions can also be read in batch, one per line, from a file or from
standard input:

```console
$ calculator expressions.txt
$ calculator - < expressions.txt
$ cat expressions.txt | calculator -
```

Blank lines within the expression length limit are skipped. Results go to
standard output while a bad line is reported to standard error with its 1-based line number (`Satır N: Hata: ...`
or `Line N: Error: ...`, plus a caret when available) without aborting the
rest of the batch; if any line fails, the process exits with code 1 after
processing the remaining lines. Lines keep their leading and trailing whitespace,
so the 100,000-character limit counts the same text as `-e` and the Python API.
Oversized lines, including blank ones, are rejected and discarded in bounded chunks.

In both batch mode and the interactive loop, `ans` refers to the previous
successful result (case-insensitive); failed lines leave it unchanged, and
using `ans` before any successful result is an unknown-name error:

```console
$ printf '6 * 7\nans / 2\n' | calculator --language en -
Result: 42
Result: 21
```

Expression (`-e`, accepted at most once) and file input modes cannot be
combined. File opening and reading failures print a `Hata:` message to
standard error and exit with code 1, without a traceback. An invalid UTF-8
byte does not abort the file: its line is reported as an encoding error
(`Geçersiz UTF-8 baytı (0xff)`) with a line number, and the remaining lines
are still evaluated (a leading UTF-8 BOM is ignored). The interactive loop
(the default when no arguments are given) prints its diagnostics to standard
output so prompts, results and errors stay in order in a terminal transcript.
Control characters in diagnostics are escaped to prevent terminal escape
sequences from being executed, and carets are positioned by terminal cell
width, so they stay under the offending character in text mixing ASCII with
double-width (CJK) or combining characters.

Output streams use a backslash-escaping error handler, so a narrow locale
(`PYTHONIOENCODING=ascii`) prints `Sonu\xe7: 2` instead of crashing with a
`UnicodeEncodeError` traceback. A closed downstream pipe such as
`calculator -e '1+1' | head -0`, and Ctrl-C while waiting for batch input,
exit quietly with a non-zero status and no traceback.

Numbers use `.` or `,` as the decimal separator; see
[Number formats and locale](#number-formats-and-locale) for `--number-style`
and for why ambiguous literals are rejected. `calculator --help` lists the
options. The CLI selects its default language from `LANGUAGE`, `LC_ALL`,
`LC_MESSAGES`, then `LANG`: English locales select English, Turkish locales
select Turkish, and unsupported or unset locales fall back to Turkish. Use
`--language tr` or `--language en` to override this in interactive,
single-expression, or batch mode (including help with
`calculator --language en --help`). Python API errors remain in Turkish.

## Supported syntax

| Feature | Example | Result |
| --- | --- | --- |
| `+`, `-`, `*`, `/` with precedence | `2 + 3 * 4` | `14` |
| Parentheses | `(5 + 3) * 2 ** 2` | `32` |
| Exponentiation `**` (right-associative) | `2 ** 3 ** 2` | `512` |
| `^` as an alias for `**` | `2 ^ 3` | `8` |
| Unary plus and minus (bind looser than `**`) | `-2 ** 2` | `-4` |
| Modulo (same precedence as multiplication) | `-5 % 3` | `1` |
| Implicit multiplication | `2(3 + 4)` | `14` |
| Functions: `sqrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `log` (base 10), `ln`, `exp`, `abs`, `floor`, `ceil` | `sqrt(25) + log(100)` | `7` |
| Real cube root and base-2 log: `cbrt`, `log2` | `cbrt(-8) + log2(8)` | `1` |
| Integer rounding: `round` (half-to-even), `trunc` (toward zero) | `round(2.5) + trunc(2.9)` | `4` |
| Constants: `pi`, `e`, `tau` | `sin(pi / 2)` | `1` |
| Scientific notation | `2.5e-3` | `0.0025` |
| Decimal comma between digits | `2,5 + 1` | `3.5` |
| Flexible spacing | `(5+3)*2` | `16` |

Functions take one argument in parentheses: `sqrt(25)`, not `sqrt 25`.
Trigonometric functions use radians, including the inverse functions. `asin` and
`acos` require arguments in [-1, 1]. Direct `sin`, `cos` and `tan` reject
arguments whose floating-point spacing is at least pi radians (`|x| >= 2**54`,
about `1.8e16`), where even the quadrant is unknowable (`trig_precision`).
`cbrt` takes the real cube root, so `cbrt(-8)` is `-2`. `%` follows Python's
remainder semantics, including the sign of the divisor, and rejects zero
divisors.

Implicit multiplication has the same precedence and associativity as `*`:
`2pi`, `2(3 + 4)`, `(1 + 2)(3 + 4)` and `2sin(pi/2)` are accepted.
Two adjacent number tokens such as `5 3` are still rejected; consecutive
letters are one identifier, so write `pi e` or `pi * e`, not `pie`.
Trailing digits join an identifier only when they complete a registered
function name: `log2(8)` is `3`, while `pi2` still means `pi * 2` and `log10(1)`
still reports that `log` requires `(`.
Scientific notation takes priority: `2e3` means 2000 and `2e-3` means
`0.002`, while `2e` means `2 * e`; inserting whitespace changes the parse, so
`2e - 3` means `2 * e - 3`. A bare constant followed by digits, such as `e5`,
means implicit multiplication (`e * 5`).

### Common pitfalls

- `%` is remainder, not percent: write `100 * 0.10`, not `100 + 10%`.
- Implicit multiplication has the same precedence as `*`, so `1 / 2pi` is
  `(1 / 2) * pi`; write `1 / (2pi)` for the reciprocal of `2pi`.
- `**` follows Python's real-float power rules, so `(-8) ** (1 / 3)` is
  rejected as a fractional power of a negative base; use `cbrt(-8)` for the
  real cube root.
- `calculator -e` and batch mode write diagnostics to standard error; redirect
  `2>` (not `>`) when capturing errors.

## Number formats and locale

There are no thousands separators. Both `.` and `,` are decimal separators,
so a literal such as `1,000` or `1.000` has two plausible readings: `1.000`
(decimal) or `1000` (one thousands group). The calculator refuses to guess.
By default (`--number-style auto`) such a literal is **rejected** with an
error naming both readings, instead of silently returning one of them:

```console
İşlem girin (örn: 5 + 3): 1,000 + 1
Hata: Belirsiz sayı: '1,000' — binlik ayırıcı olarak 1000, ondalık ayırıcı olarak 1.000 demek. ...
```

The check is applied to the parsed numeric literal, so it also covers
scientific notation: `1.000e2` is rejected too, rather than quietly
evaluating to `100`. A literal is ambiguous when its mantissa is one to three
nonzero-leading digits, a separator, and exactly three digits. That includes
the perfectly ordinary decimal `12.345`, which is why an explicit style is
the way to state the locale:

| `--number-style` | `.` | `,` | `1,000` | `1.000` | `1.000e2` | `12.345` |
| --- | --- | --- | --- | --- | --- | --- |
| `auto` (default) | decimal | decimal | error: ambiguous | error: ambiguous | error: ambiguous | error: ambiguous |
| `point` | decimal | rejected | error | `1` | `100` | `12.345` |
| `comma` | rejected | decimal | `1` | error | error | error |

In a fixed style, the other separator is always rejected, even when the
literal is not ambiguous: `2,5` is an error in `point`, and `2.5` is an
error in `comma`. Thousands separators are never supported; write `1000000`,
not `1,000,000`. For example, start the CLI in comma mode with:

```console
$ calculator --number-style comma
```

To set a persistent CLI default without changing every command, set the
`CALCULATOR_NUMBER_STYLE` environment variable to `auto`, `point`, or `comma`:

```console
$ export CALCULATOR_NUMBER_STYLE=point
$ calculator -e "3.142"
Sonuç: 3.142
```

The precedence is the embedding `main(style=...)` argument, then the explicit
`--number-style` option, then the environment variable, then `auto`. An invalid
variable is an error unless overridden. The environment variable affects only
the CLI; the Python API still defaults to `auto` and accepts an explicit style.

Literals outside the group-of-three pattern, such as `0.125`, `0,125`,
`0.000`, `2,5`, `1234.5`, and `0,5000`, are accepted in `auto`. In a fixed
style they are accepted only if they use that style's decimal separator.

The Python API takes the same choice:

```python
from faridasadov_calculator import NumberStyle, evaluate_expression

evaluate_expression("2,5 + 1")  # 3.5
evaluate_expression("1.000")  # raises AmbiguousNumberError (a ValueError)
evaluate_expression("12.345", NumberStyle.DECIMAL_POINT)  # 12.345
evaluate_expression("1,000", NumberStyle.DECIMAL_COMMA)  # 1.0
```

`AmbiguousNumberError` subclasses `ValueError`, so existing `except ValueError`
handlers keep working, while callers that want to react to ambiguity
specifically can catch it directly.

## Errors

Expression-evaluation failures raise `ValueError` with a message intended for
the user, so the CLI loop catches a single exception family:

- unmatched parentheses
- division by zero
- `sqrt` of a negative number, `log`/`ln` of a value `<= 0`
- negative base with a fractional exponent (`(-8) ** 0.5`)
- overflow (`10 ** 400`), NaN and infinity
- underflow: nonzero literals (`1e-400`) and nonzero arithmetic results that
  would round all the way to zero (`1e-300 * 1e-300`, `10 ** -400`, `exp(-1000)`)
- `sin`/`cos`/`tan` arguments too large for meaningful angle precision (`sin(1e20)`)
- in CLI display mode, `tan` at odd multiples of `pi/2` (`tan_pole`) and
  operations undefined at an exact snapped root, such as `1 / sin(pi)`
- a missing operator between two numeric literals (for example `2 3`)
- ambiguous numeric literals such as `1,000`, `1.000` or `1.000e2`
  (`AmbiguousNumberError`, unless a number style fixes the locale)
- thousands separators (`1,000,000`), which are never supported
- unknown functions or constants and malformed expressions

## Code organization and public API

The installed Python API lives under the project-specific
`faridasadov_calculator` package, with `core`, `number`, `errors`, and `cli`
modules. The package ships inline type information for type checkers via
PEP 561. Import supported symbols from `faridasadov_calculator` (see its
`__all__`), including `evaluate_display`, `evaluate_for_display`, and
`MAX_EXPRESSION_LENGTH`. This replaces the old installed top-level `calculator`
module: update imports from `calculator` to `faridasadov_calculator` when
upgrading. `calculator.py` remains a compatibility shim for running from a
checkout, but is not installed. The `calculator` command is unchanged.

Evaluation errors are `CalculatorError` subclasses of `ValueError`; their
stable `code` and `details` fields are independent of the Turkish API message.
`error.localized("en")` provides the English message, `error.position` gives a
zero-based character offset into the unstripped input when one is known (else
`None`), and `AmbiguousNumberError` remains available for specifically
catching ambiguity. Long user-controlled names and literals are shortened in
the rendered message; the full input remains available in `error.details`.
Expression and number parsing functions require `str` input and raise
`TypeError` for other types. The exported `FUNCTIONS`, `OPERATORS` and
`CONSTANTS` tables are read-only mappings.

`evaluate_expression`, `tokenize`, `to_rpn`, `evaluate_display` and
`evaluate_for_display` accept a keyword-only `names` mapping for per-call
constants (for example `evaluate_expression("ans * 2", names={"ans": 21})`).
Without `names` the API is stateless and `ans` is not defined. Named values
must be finite `int`/`float` numbers (`bool` is rejected). Keys of `names` are
lowercase canonical names (`"ans"`), matched case-insensitively by identifiers
in the expression (`ANS`); built-in functions and `pi`/`e`/`tau` cannot be
shadowed.

## Development

```console
$ python -m venv .venv
$ .venv/bin/pip install -e ".[dev]"

$ .venv/bin/python -m pytest --cov=faridasadov_calculator --cov-report=term-missing --cov-fail-under=95
$ .venv/bin/python -m mypy
$ .venv/bin/python -m ruff check .
$ .venv/bin/python -m ruff format --check .
```

Tool configuration lives in `pyproject.toml`. CI runs the tests, type check, lint,
and formatting check on Python 3.10 through 3.15.

### Test layout

| File | Covers |
| --- | --- |
| `tests/test_calculator.py` | `parse_number`, expression evaluation and CLI behavior |
| `tests/test_cli_safety.py` | safe diagnostics, bounded input and round-trip display |
| `tests/test_strict_syntax.py` | syntax validation and error messages |
| `tests/test_internals.py` | validator, `to_rpn` and `eval_rpn` defensive guards |
| `tests/test_oracle.py` | differential tests against CPython's `eval` as an oracle |
| `tests/test_integration.py` | parsing pipeline and the real command-line process |
| `tests/test_readme.py` | the README's tables and documented claims, executed |
| `tests/test_improvements.py` | raw CLI modes, shared parsing and expression limits |
| `tests/test_features.py` | extended syntax, functions, localization and display |
| `tests/test_english.py` | English CLI surface and every error translation |
| `tests/test_fuzz.py` | deterministic fuzzing across all number styles |
| `tests/test_review_fixes.py` | embeddable CLI, entry point, and display-result validation |
| `tests/test_hardening.py` | underflow/trig guards, `to_rpn` hardening, carets, stderr, `ans` |
| `tests/test_cli_robustness.py` | option-shaped expressions, narrow encodings, broken pipes, wide-character carets |

### Embedding the CLI

`run(argv, *, style=None, stdin=None, stdout=None, stderr=None)` returns an exit
status instead of exiting the interpreter. Pass text streams to capture output or
provide input; it does not reconfigure or replace the process standard streams.
Argument errors return 2, evaluation errors return 1, and interruption while
reading batch input returns 130 (interactive Ctrl-C ends the session normally).
The executable entry point `main()` retains its process-level pipe handling.
Use `calculator --version` to print the installed version.

`evaluate_display` accepts a legacy `result` argument, but now validates it
against the raw evaluation and raises `ValueError` if it is stale.

## Known limitations

- The decimal comma must sit directly between digits: `2,5` works, but
  `2 , 5` is rejected. There are no thousand separators, and literals whose
  value depends on the decimal separator (`1,000`, `1.000`, `1.000e2`,
  `12.345`) are rejected in `auto` instead of being interpreted silently. Select a
  locale with `--number-style point|comma` (or the `style` argument of
  `evaluate_expression`) when your input uses a fixed decimal separator; see
  [Number formats and locale](#number-formats-and-locale).
- Nonzero numeric literals too small to represent as a float are rejected rather
  than silently converted to zero. Multiplication, division, exponentiation and
  `exp` likewise raise `underflow` when a nonzero result would round all the
  way to zero (so `1 / (1e-300 * 1e-300)` reports `underflow`, not division by
  zero). Exact zeros such as `0 * 1e-300` remain `0`. Nonzero subnormal results
  are still returned, with the reduced precision inherent to subnormals, and
  under the CLI display convention an exact trig root can resolve a raw
  underflow (`1e-320 * sin(pi)` displays as `0`).
- This is a binary64 expression evaluator, not a financial calculator: there is
  no Decimal/money mode or configurable precision. Factorial, multi-argument
  functions, assignment/memory, degree modes, Unicode operator aliases and JSON
  output are not currently supported. Use a suitable dedicated tool if these
  capabilities are required.
- Arithmetic uses IEEE-754 binary64 floats, not `Decimal` or exact rationals:
  cancellation and rounding remain (`0.1 + 0.2 - 0.3` is about `5.55e-17`,
  `5.5 % 0.1` is `0.0999999999999997`, and `1e16 + 1 - 1e16` is `0`).
- Only ASCII digits (`0`–`9`) are accepted in numeric literals. For example,
  Arabic-Indic digits such as `١٢` and superscript digits such as `²` are
  rejected. The same ASCII grammar applies to the standalone `parse_number()`
  helper (which additionally tolerates surrounding whitespace and an optional
  leading sign): `float()` conveniences it would otherwise accept, such as
  `1_000` and non-ASCII digits like `١٢`, are rejected too.
- Expressions are limited to 100,000 characters (including whitespace), in the
  expression API, `-e`, interactive input, and batch lines (batch strips only
  the line ending; blank lines within the limit are skipped). Oversized input
  raises a localized `expression_too_long` error before tokenization — and before the
  blank-input check, so more than 100,000 characters of whitespace alone is
  rejected in every mode; whitespace-only input at or below the limit is
  `empty_expression` in the API and `-e`, and skipped in batch and interactive
  modes. CLI input is read and oversized lines discarded in bounded chunks.
  This does not bound the total size of a batch file; network services should
  also enforce request limits.
- Direct `sin`, `cos` and `tan` reject arguments at or above `2**54` in
  magnitude (`trig_precision`), where one float ULP is at least pi radians.
  Below that cutoff, large arguments still lose angle precision through
  binary64 argument reduction.
- Use `--raw` in single-expression, batch, or interactive mode to disable the
  exact-root adjustment and use the same numerical semantics as the Python API.
  Output still uses round-trip precision. For example,
  `calculator --language en --raw -e '0 ** sin(pi)'` prints `Result: 0`,
  while the default prints `Result: 1`.
- CLI results use the shortest decimal representation that round-trips to the
  computed float, so the displayed value agrees with `ans`. This may show
  floating-point artifacts such as `0.30000000000000004`. The expression API,
  `parse_number` and CLI normalize signed zero to positive zero; it is displayed
  as `0`. For CLI display, `sin` and `tan` at an exact float multiple
  of pi, and `cos` at an odd multiple of pi/2, evaluate as zero (for multiples up to
  one million), even inside larger expressions, and `tan` at an odd multiple
  of pi/2 within that bound reports `tan_pole`. When raw evaluation succeeds,
  this exact-root convention is authoritative: `sin(pi)` displays as `0`, so
  `1 / sin(pi)` reports division by zero just like `1 / sin(pi - pi)` instead
  of printing the large raw floating-point result. When raw evaluation fails,
  the CLI tries exact-root evaluation before reporting the raw error, so `(-1) ** sin(pi)`
  displays as `1`; genuine invalid expressions keep their raw error. Small
  nonzero values are not generally rounded to zero, and snapping beyond one
  million multiples is not attempted (for example `sin(1000001 * pi)` keeps its
  float residue). The Python API returns the raw floating-point result, so
  `evaluate_expression("sin(pi)")` still has a tiny residue and
  `evaluate_expression("(-1) ** sin(pi)")` still raises. Under the CLI
  convention, `0 ** sin(pi)` displays as `1` because the exact root is zero
  and the evaluator follows Python's `0 ** 0 == 1` behavior; the raw API
  result is `0`. This is a display convention, not arbitrary-precision
  arithmetic.
- Non-interactive diagnostics (`-e` and batch) go to standard error; interactive
  diagnostics stay on standard output to preserve prompt order. Python API
  exception strings (`str(error)`) remain Turkish for compatibility; call
  `error.localized("en")` for English and inspect `error.code` / `error.position`
  programmatically.

## License

This project is dedicated to the public domain under the [CC0 1.0 Universal
license](LICENSE). To the extent permitted by law, you may copy, modify,
distribute, and use this work, including for commercial purposes, without
asking permission. Where a public-domain dedication is not legally effective,
CC0 provides a broad license as a fallback.
