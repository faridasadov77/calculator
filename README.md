# calculator

A small expression calculator in a single module, with a Turkish-language CLI.

Input is tokenized, validated, converted to Reverse Polish Notation with the
shunting-yard algorithm, and evaluated on a stack. There is no use of `eval()`,
so expressions cannot execute arbitrary code.

## Installation and usage

Install the project to get the `calculator` command:

```console
$ python -m pip install .
$ calculator
```

You can also run it directly from the checkout:

```console
$ python calculator.py
Hesap Makinesi
...
İşlem girin (örn: 5 + 3): 2 + 3 * 4
Sonuç: 14
```

`q` or `quit` quits (case-insensitive). Pressing Enter on an empty line simply returns to the prompt.

## Supported syntax

| Feature | Example | Result |
| --- | --- | --- |
| `+`, `-`, `*`, `/` with precedence | `2 + 3 * 4` | `14` |
| Parentheses | `(5 + 3) * 2 ** 2` | `32` |
| Exponentiation `**` (right-associative) | `2 ** 3 ** 2` | `512` |
| `^` as an alias for `**` | `2 ^ 3` | `8` |
| Unary minus (binds looser than `**`) | `-2 ** 2` | `-4` |
| Functions: `sqrt`, `sin`, `cos`, `tan`, `log` (base 10), `ln` | `sqrt(25) + log(100)` | `7` |
| Constants: `pi`, `e` | `sin(pi / 2)` | `1` |
| Scientific notation | `2.5e-3` | `0.0025` |
| Decimal comma between digits | `2,5 + 1` | `3.5` |
| Flexible spacing | `(5+3)*2` | `16` |

Functions must be called with parentheses: `sqrt(25)`, not `sqrt 25`.

## Errors

Expression-evaluation failures raise `ValueError` with a message intended for
the user, so the CLI loop catches a single exception family:

- unmatched parentheses
- division by zero
- `sqrt` of a negative number, `log`/`ln` of a value `<= 0`
- negative base with a fractional exponent (`(-8) ** 0.5`)
- overflow (`10 ** 400`), NaN and infinity
- a missing operator between two operands (for example `2pi` — write `2 * pi`)
- unknown functions or constants and malformed expressions

## Development

```console
$ python -m venv .venv
$ .venv/bin/pip install -e ".[dev]"

$ .venv/bin/python -m pytest --cov=calculator --cov-report=term-missing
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

## Known limitations

- The decimal comma must sit directly between digits: `2,5` works, but
  `2 , 5` is rejected. There are no thousand separators — `1,000` and `1.000`
  both parse as `1`. The CLI warns about nonzero one-to-three-digit prefixes
  followed by three digits because those literals may be mistaken for thousands
  groups; this heuristic can still warn on valid decimals such as `12.345`, but
  it avoids warning on clear leading-zero fractions such as `0.125`. The Python
  API does not emit this warning.
- Nonzero numeric literals too small to represent as a float are rejected rather
  than silently converted to zero. Floating-point operations can still underflow.
- Only ASCII digits (`0`–`9`) are accepted in numeric literals. For example,
  Arabic-Indic digits such as `١٢` and superscript digits such as `²` are
  rejected. The same ASCII grammar applies to the standalone `parse_number()`
  helper (which additionally tolerates surrounding whitespace and an optional
  leading sign): `float()` conveniences it would otherwise accept, such as
  `1_000` and non-ASCII digits like `١٢`, are rejected too.
- Unary plus (for example, `+5`), implicit multiplication (for example,
  `2pi`), and modulo (`%`) are not supported; use explicit operators such as
  `2 * pi` instead.
- CLI results are formatted to 15 significant digits, which removes common
  floating-point artifacts such as `0.30000000000000004`. Negative zero is
  displayed as `0`. Trig results are not rounded or snapped to exact values:
  `sin(pi)` still displays a tiny nonzero value.

## License

This project is dedicated to the public domain under the [CC0 1.0 Universal
license](LICENSE). To the extent permitted by law, you may copy, modify,
distribute, and use this work, including for commercial purposes, without
asking permission. Where a public-domain dedication is not legally effective,
CC0 provides a broad license as a fallback.
