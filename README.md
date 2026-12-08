# calculator

A small expression calculator in a single module, with a Turkish-language CLI.

Input is tokenized, validated, converted to Reverse Polish Notation with the
shunting-yard algorithm, and evaluated on a stack. There is no use of `eval()`,
so expressions cannot execute arbitrary code.

## Usage

```console
$ python calculator.py
Hesap Makinesi
...
İşlem girin (örn: 5 + 3): 2 + 3 * 4
Sonuç: 14
```

`q` quits.

## Supported syntax

| Feature | Example | Result |
| --- | --- | --- |
| `+`, `-`, `*`, `/` with precedence | `2 + 3 * 4` | `14` |
| Parentheses | `(5 + 3) * 2 ** 2` | `32` |
| Exponentiation `**` (right-associative) | `2 ** 3 ** 2` | `512` |
| Unary minus (binds looser than `**`) | `-2 ** 2` | `-4` |
| Functions: `sqrt`, `sin`, `cos`, `tan`, `log` (base 10), `ln` | `sqrt(25) + log(100)` | `7` |
| Constants: `pi`, `e` | `sin(pi / 2)` | `1` |
| Scientific notation | `2.5e-3` | `0.0025` |
| Flexible spacing | `(5+3)*2` | `16` |

Functions must be called with parentheses: `sqrt(25)`, not `sqrt 25`.

## Errors

All failures raise `ValueError` with a message intended for the user, so the
CLI loop catches a single exception family:

- unmatched parentheses
- division by zero
- `sqrt` of a negative number, `log`/`ln` of a value `<= 0`
- negative base with a fractional exponent (`(-8) ** 0.5`)
- overflow (`10 ** 400`), NaN and infinity
- unknown functions or constants

## Development

```console
$ python -m venv .venv
$ .venv/bin/pip install pytest pytest-cov mypy ruff

$ .venv/bin/python -m pytest                 # 65 tests
$ .venv/bin/python -m mypy                   # clean
$ .venv/bin/python -m ruff check .           # clean
$ .venv/bin/python -m pytest --cov=calculator --cov-report=term-missing
```

Tool configuration lives in `pyproject.toml` (pytest, mypy, ruff). The ruff
rule set is pinned there so results are identical on every machine.

### Test layout

| File | Covers |
| --- | --- |
| `test_calculator.py` | `Calculator`, `parse_number`, expression evaluation |
| `test_strict_syntax.py` | syntax validation and error messages |
| `test_internals.py` | `to_rpn` / `eval_rpn` defensive guards |

## Known limitations

- Error messages are Turkish except `Cannot divide by zero`; two tests assert
  on that exact English string, so changing it is a coordinated edit.
- Only ASCII digits (`0`–`9`) are accepted in numeric literals. For example,
  Arabic-Indic digits such as `١٢` and superscript digits such as `²` are
  rejected.
- Unary plus (for example, `+5`), implicit multiplication (for example,
  `2pi`), and modulo (`%`) are not supported; use explicit operators such as
  `2 * pi` instead.
- CLI results are formatted to 15 significant digits, which removes common
  floating-point artifacts such as `0.30000000000000004`. Trig results are not
  rounded or snapped to exact values: `sin(pi)` still displays a tiny nonzero
  value.
