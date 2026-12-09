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
$ calculator -e "1 / 0"
Hata: Sıfıra bölme tanımsızdır
$ echo $?
1
```

A failed expression prints a `Hata:` message and exits with a non-zero code,
while a successful one exits with zero. The `--number-style` option works the
same way in this mode. Negative expressions work with either spelling:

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

Blank lines are skipped and a bad line is reported as `Hata:` without aborting
the rest of the batch; if any line fails, the process exits with code 1 after
processing the remaining lines. Expression (`-e`, accepted at most once) and
file input modes cannot be combined.
File opening and reading failures (including invalid UTF-8) print a `Hata:`
message to standard error and exit with code 1, without a traceback.
The interactive loop (the default when no arguments are
given) is unchanged.

Numbers use `.` or `,` as the decimal separator; see
[Number formats and locale](#number-formats-and-locale) for `--number-style`
and for why ambiguous literals are rejected. `calculator --help` lists the
options. The UI defaults to Turkish; use `--language en` for English in
interactive, single-expression, or batch mode (including help with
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
| Constants: `pi`, `e` | `sin(pi / 2)` | `1` |
| Scientific notation | `2.5e-3` | `0.0025` |
| Decimal comma between digits | `2,5 + 1` | `3.5` |
| Flexible spacing | `(5+3)*2` | `16` |

Functions take one argument in parentheses: `sqrt(25)`, not `sqrt 25`.
Trigonometric functions use radians, including the inverse functions. `asin` and
`acos` require arguments in [-1, 1]. `%` follows Python's remainder semantics,
including the sign of the divisor, and rejects zero divisors.

Implicit multiplication has the same precedence and associativity as `*`:
`2pi`, `2(3 + 4)`, `(1 + 2)(3 + 4)` and `2sin(pi/2)` are accepted.
Two adjacent number tokens such as `5 3` are still rejected; consecutive
letters are one identifier, so write `pi e` or `pi * e`, not `pie`.
Scientific notation takes priority: `2e3` means 2000, while `2e` means `2 * e`.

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
- a missing operator between two numeric literals (for example `2 3`)
- ambiguous numeric literals such as `1,000`, `1.000` or `1.000e2`
  (`AmbiguousNumberError`, unless a number style fixes the locale)
- thousands separators (`1,000,000`), which are never supported
- unknown functions or constants and malformed expressions

## Code organization and public API

The installed Python API lives under the project-specific
`faridasadov_calculator` package, with `core`, `number`, `errors`, and `cli`
modules. Import supported symbols from `faridasadov_calculator` (see its
`__all__`). This replaces the old installed top-level `calculator` module: change
`from calculator import ...` to `from faridasadov_calculator import ...` when
upgrading. `calculator.py` remains a compatibility shim for running from a
checkout, but is not installed. The `calculator` command is unchanged.

Evaluation errors are `CalculatorError` subclasses of `ValueError`; their
stable `code` and `details` fields are independent of the Turkish API message.
`error.localized("en")` provides the English message, and
`AmbiguousNumberError` remains available for specifically catching ambiguity.
The exported `FUNCTIONS` and `OPERATORS` dispatch tables are read-only mappings.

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
| `test_calculator.py` | `parse_number`, expression evaluation and CLI behavior |
| `test_strict_syntax.py` | syntax validation and error messages |
| `test_internals.py` | validator, `to_rpn` and `eval_rpn` defensive guards |
| `test_oracle.py` | differential tests against CPython's `eval` as an oracle |
| `test_integration.py` | parsing pipeline and the real command-line process |
| `test_readme.py` | the README's tables and documented claims, executed |
| `test_improvements.py` | raw CLI modes, shared parsing and expression limits |
| `test_features.py` | extended syntax, functions, localization and display |
| `test_english.py` | English CLI surface and every error translation |
| `test_fuzz.py` | deterministic fuzzing across all number styles |

## Known limitations

- The decimal comma must sit directly between digits: `2,5` works, but
  `2 , 5` is rejected. There are no thousand separators, and literals whose
  value depends on the decimal separator (`1,000`, `1.000`, `1.000e2`,
  `12.345`) are rejected in `auto` instead of being interpreted silently. Select a
  locale with `--number-style point|comma` (or the `style` argument of
  `evaluate_expression`) when your input uses a fixed decimal separator; see
  [Number formats and locale](#number-formats-and-locale).
- Nonzero numeric literals too small to represent as a float are rejected rather
  than silently converted to zero. Floating-point operations can still underflow.
- Only ASCII digits (`0`–`9`) are accepted in numeric literals. For example,
  Arabic-Indic digits such as `١٢` and superscript digits such as `²` are
  rejected. The same ASCII grammar applies to the standalone `parse_number()`
  helper (which additionally tolerates surrounding whitespace and an optional
  leading sign): `float()` conveniences it would otherwise accept, such as
  `1_000` and non-ASCII digits like `١٢`, are rejected too.
- Expressions are limited to 100,000 characters (including whitespace), in both
  the CLI and expression API. Oversized input raises a localized
  `expression_too_long` error before tokenization — and before the blank-input
  check, so more than 100,000 characters of whitespace alone report
  `expression_too_long` rather than `empty_expression`; whitespace-only input at
  or below the limit is still `empty_expression`. This bounds parser input, not
  an entire batch file; network services should also enforce request limits.
- Use `--raw` in single-expression, batch, or interactive mode to disable the
  exact-root adjustment and use the same numerical semantics as the Python API.
  Output still uses 15 significant digits. For example,
  `calculator --language en --raw -e '0 ** sin(pi)'` prints `Result: 0`,
  while the backward-compatible default prints `Result: 1`.
- CLI results are formatted to 15 significant digits, which removes common
  floating-point artifacts such as `0.30000000000000004`. Negative zero is
  displayed as `0`. For CLI display, `sin` and `tan` at an exact float
  multiple of pi, and `cos` at an odd multiple of pi/2, are treated as zero
  during a separate evaluation (for multiples up to one million), even inside
  larger expressions. If this would make a previously valid expression invalid,
  the raw result is displayed instead. The CLI also tries this exact-root
  evaluation before reporting a raw domain or complex-power error, so expressions
  such as `(-1) ** sin(pi)` display as `1`. Genuine invalid expressions still fail.
  Small nonzero values are not generally rounded to zero. The Python API returns
  the raw floating-point result, so `evaluate_expression("sin(pi)")` still has a
  tiny residue and `evaluate_expression("(-1) ** sin(pi)")` still raises. Under
  the CLI convention, `0 ** sin(pi)` displays as `1` because the exact root is
  zero and the evaluator follows Python's `0 ** 0 == 1` behavior; the raw API
  result is `0`. This is a display convention, not arbitrary-precision arithmetic;
  other floating-point errors and underflow remain possible.

## License

This project is dedicated to the public domain under the [CC0 1.0 Universal
license](LICENSE). To the extent permitted by law, you may copy, modify,
distribute, and use this work, including for commercial purposes, without
asking permission. Where a public-domain dedication is not legally effective,
CC0 provides a broad license as a fallback.
