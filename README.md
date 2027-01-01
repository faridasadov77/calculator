# calculator

[![CI](https://github.com/faridasadov77/calculator/actions/workflows/ci.yml/badge.svg)](https://github.com/faridasadov77/calculator/actions/workflows/ci.yml)

A safe expression calculator and offline toolkit with a Python API and
Turkish or English expression CLI. Alongside stateful sessions, Decimal
precision, trigonometry, symbolic algebra and unit conversion, it includes
standalone financial, health, date, geometry and everyday utility calculators.

The calculator engine and standalone formula tools run locally and make no
runtime network requests; the standalone tools use built-in formulas and the
values you supply. Rates, tax rules, exchange rates and other changing data are
never fetched or silently assumed. Expression input is tokenized, validated, converted to
Reverse Polish Notation with the shunting-yard algorithm, and evaluated on a
stack. There is no use of `eval()`, so expressions cannot execute arbitrary code.

## Web version

A browser-only port of the expression engine lives in
[`web/`](web/) and is published at
<https://faridasadov77.github.io/calculator/>. It runs entirely in the
browser with no server and no network requests; session state (variables,
history, angle unit) is kept in `localStorage`. See
[`web/README.md`](web/README.md) for how to run it locally and for the
engine's `node --test web/tests/*.test.mjs` tests plus the JS/Python parity check
(`python3 web/tests/parity_check.py`). `make check` stays Node-optional, so use
`make check-all` to run the Python suite together with the web tests, the
parity harness, and the publishable-asset check.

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

`q` or `quit` quits (case-insensitive). Pressing Enter on an empty line simply
returns to the prompt. In a terminal, a live result preview appears beneath the
prompt whenever the current text forms a valid expression. Incomplete or invalid
input has no preview; previews do not commit assignments or change `ans` until
you press Enter. Piped/batch input and JSON output are unchanged.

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

Batch and interactive sessions support case-insensitive variable assignment
(`name = expression`). Names start with a letter and may include ASCII digits
after it, even between letters (`x2y`). Variables and `ans` live only for that
process/session. `ans` refers to the previous successful result, including an
assignment, and failed expressions leave both variables and `ans` unchanged.
Built-ins and `ans` cannot be overwritten. Single-expression mode uses a
temporary session.

Input that contains `=` but whose left side is not a bare name is solved
automatically through the safe CAS instead of being rejected: `x + 1 = 0`
evaluates to `[-1]` and `2*x - 6 = 0` to `[3]`. A valid name on the left
still performs an assignment (`x = 5`), and an empty left side (`= 1`) stays
a character error.

The default solution domain is the **complex numbers**, shared by every
entry point — bare equations, in-session `solve(...)` calls, and `--solve`:
`x^2 + 1 = 0` reports `[i, -i]` instead of `[]`, and `x^3 = 1` keeps all
three of its roots. Equations SymPy cannot invert over the complex plane
(such as `Abs(x) = 1`) report a solve error instead of a partial answer.

Solving is independent of session values: a name is something to solve
**for**, not a constant to substitute. After `x = 5`, `x + 1 = 0` still
returns `[-1]`. Equations with infinitely many solutions report the whole
family instead of a finite sample: `sin(x) = 0` is
`{2*n*pi or 2*n*pi + pi | n in Z}` and `tan(x) = 0` is `{n*pi | n in Z}`.
A contradiction (`2 = 3`) or a tautology (`1 = 1`) reports `[]`.

```console
$ calculator --language en -e 'x + 1 = 0'
Result: [-1]
$ calculator --language en -e 'x = 5'
x = 5
```

```console
$ printf 'rate = 0.2\n100 * rate\nans + rate\n' | calculator --language en -
rate = 0.2
Result: 20
Result: 20.2
```

`ans` is also available without assigning a named variable:

```console
$ printf '6 * 7\nans / 2\n' | calculator --language en -
Result: 42
Result: 21
```

A trailing `?` asks for a report about the result instead of the plain
value: numeric sessions return a compact `describe_number` report (value,
type, bases, factorization) and `--cas` returns an analysis report
(expression with simplified/expanded/factored views). A query changes only
what is *returned* — the session records exactly what the same input
without `?` would record. `42?` prints the report while `ans` stays `42`
and `ans + 1` still evaluates to `43`; `x = 2?` still assigns `x`; a
queried equation still records its solutions. The report itself never
enters `ans` or history. With `--json` the report is a structured `result`
whose `number_type` is `"report"`, and an assignment's `assignment` field
is kept.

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

Numbers use `.` as the default decimal separator; choose `comma` for `,`. See
[Number formats and locale](#number-formats-and-locale) for `--number-style`
and the optional strict `auto` mode. `calculator --help` lists the
options. The CLI selects its default language from `LANGUAGE`, `LC_ALL`,
`LC_MESSAGES`, then `LANG`: English locales select English, Turkish locales
select Turkish, and unsupported or unset locales fall back to Turkish. Use
`--language tr` or `--language en` to override this in interactive,
single-expression, or batch mode (including help with
`calculator --language en --help`). Python API errors remain in Turkish.

Select degrees explicitly when needed; radians remain the default:

```console
$ calculator --angle-unit degrees -e "sin(30)"
Sonuç: 0.49999999999999994
```

For decimal arithmetic, `--precision DIGITS` selects 2–1000 significant digits
and evaluates the whole expression with `Decimal` (including high-precision
constants and trigonometry):

```console
$ calculator --precision 50 --language en -e "0.1 + 0.2"
Result: 0.3
$ calculator --precision 50 --language en -e "1 / 3"
Result: 0.33333333333333333333333333333333333333333333333333
```

The default keeps binary64 behavior for ordinary values and uses Decimal only
for values outside binary64's normal range. Decimal precision is significant
precision, not a fixed-point currency/rounding policy.

Use `--max-operations N` to set the operation/work budget for each expression.
It is available with `-e`, file or stdin batch input, JSON stdin, and
interactive input. Numeric evaluation defaults to **10,000 work units**
(`DEFAULT_MAX_OPERATIONS`); the CAS keeps its separate default of **512
operations**. Ordinary operators cost one unit, while expensive powers,
factorials, combinatorics, wide/variadic built-ins, and high-precision Decimal
functions consume additional units. A zero budget allows a literal but rejects
any operation or function call:

```console
$ calculator --language en --max-operations 2 -e "1 + 2 * 3"
Result: 7
```

Exhausting the budget reports a `resource_limit` error. The budget is a
deterministic abstract work count, **not a wall-clock timeout**, and it resets
for each expression rather than bounding a whole batch. Python callers can pass
`max_operations=N` to override the numeric default, or `max_operations=None`
to disable it for trusted input only. Use process-level timeouts and resource
limits for untrusted workloads. Embedded callers can pass the CLI option
through `run(argv)`, for example
`run(["--max-operations", "100", "-e", "1 + 2"])`.

Add `--json` for machine-readable output. Each evaluated input is one JSON
object; batch and stream errors are JSON records on stdout too, so stdout stays
valid JSON Lines and evaluation failures still return status 1. With no `-e` or
file argument, JSON mode reads expressions from stdin to EOF without prompts:

```console
$ calculator --language en --json -e "0.1 + 0.2"
{"ok":true,"result":0.30000000000000004,"number_type":"float"}
$ printf 'x = 2\nx * 3\n' | calculator --language en --json -
{"ok":true,"result":2,"number_type":"float","assignment":"x","line":1}
{"ok":true,"result":6,"number_type":"float","line":2}
```

Every record has a stable shape: `{"ok": true, "result": ..., "number_type":
...}`, optionally with `assignment` and `line`. `number_type` identifies how
`result` is encoded:

| `number_type` | `result` is | Example |
| --- | --- | --- |
| `"float"` | a JSON number from binary64 arithmetic | `0.1 + 0.2` |
| `"decimal"` | a JSON number carrying the full Decimal digits | `1/3 --precision 10` |
| `"string"` | a JSON string from a display function (`to_hex`, `to_binary`, …) or a rendered equation solution | `to_hex(255)` |
| `"symbolic"` | a JSON string from a CAS operation, or a JSON array of strings for a solution list | `--solve -e 'x^2=4'` |
| `"report"` | a structured analysis object from a trailing `?` (numeric or `--cas`) | `--json -e '42?'` |
| `"complex"` | an object with numeric `real` and `imag` fields | `--complex -e 'sqrt(-4)'` |

Decimal results are emitted as JSON numbers without converting them to
binary64; for exact Decimal parsing in Python use
`json.loads(..., parse_float=Decimal)`. A Decimal whose magnitude binary64
cannot hold (for example `1e999999999`, which most parsers would read as
`inf`) is emitted as a JSON **string** instead of a lossy number token, so a
record always round-trips through `json.dumps`/`json.loads`. `number_type`
stays `"decimal"` in that case: it describes the origin of the value, while
the JSON type of `result` tells you how it is encoded. In other words, check
`isinstance(record["result"], str)` when you need to know whether a Decimal
was stringified. The same shape is used by `-e`, file/stdin batch mode, and
the interactive stream.

## Offline calculator suite

The `calculator-tools` command and the public Python API cover common
calculations without an internet connection:

- **Finance:** monthly loan payments and a cents-rounded amortization schedule,
  simple/compound interest with periodic deposits, sales tax, discounts and tips.
- **Health and fitness:** adult BMI/category and healthy-weight range, plus
  Mifflin–St Jeor BMR/TDEE estimates with selectable activity factors.
- **Date and time:** calendar age (including leap-day birthdays), signed days
  between dates, month/year-aware offsets, and clock durations with explicit
  overnight handling.
- **Geometry and travel:** circle/triangle properties and fuel-use/cost estimates.
- **Utilities:** IPv4/IPv6 CIDR details, cryptographically strong local password
  generation, unbiased inclusive-range random integers and broader unit conversion.

For example, standalone commands emit JSON (Decimal values are strings so their
precision is preserved):

```console
$ calculator-tools loan 250000 6.25 360
{
  "principal": "250000.00",
  "annual_rate_percent": "6.25",
  "term_months": 360,
  "monthly_payment": "1539.29",
  "extra_monthly_payment": "0.00",
  "total_paid": "554147.71",
  "total_interest": "304147.71",
  "payments_made": 360
}
$ calculator-tools bmi 70 1.75
{
  "value": "22.86",
  "category": "normal",
  "healthy_weight_min_kg": "56.7",
  "healthy_weight_max_kg": "76.3"
}
$ calculator-tools subnet 192.168.1.42/24
```

Add `--schedule` to `loan` to include each payment row. Use
`calculator-tools --help` for all subcommands. The same calculations are
available as typed functions from `faridasadov_calculator`; examples and
formula conventions are documented in [the API guide](docs/api_examples.md).

**Scope note:** the toolkit intentionally does not guess jurisdiction-specific
tax brackets, live exchange rates, financial products, or medical advice. Give
rates and dates explicitly and treat health results as rough estimates.

## Supported syntax

| Feature | Example | Result |
| --- | --- | --- |
| `+`, `-`, `*`, `/` with precedence | `2 + 3 * 4` | `14` |
| Unicode operator aliases: `−`, `×`, `·`, `÷` | `−6 ÷ 2 + 4 × 2` | `5` |
| Parentheses | `(5 + 3) * 2 ** 2` | `32` |
| Exponentiation `**` (right-associative) | `2 ** 3 ** 2` | `512` |
| `^` as an alias for `**` | `2 ^ 3` | `8` |
| Postfix factorial | `5! - 1` | `119` |
| Prefix radical `√x` | `√81 + √4` | `11` |
| Unicode superscript exponents (`²`, `³`, `⁻`) | `2³ + 10⁻²` | `8.01` |
| Degree sign `°` (converts to radians) | `180°` | `3.141592653589793` |
| Unicode multiplication dots `⋅`, `∙`, `•` | `2⋅3 + 4∙5 + 1•6` | `32` |
| Size abbreviations `KB`…`TB` (binary powers of 2) | `4MB - 32KB` | `4161536` |
| Unary plus and minus (bind looser than `**`) | `-2 ** 2` | `-4` |
| Floor division `//` | `5.1 // 2.9` | `1` |
| Modulo (same precedence as multiplication) | `-5 % 3` | `1` |
| Bitwise shifts and integer literals | `0b1_010 << 2` | `40` |
| Percentage (increase by 10%) | `200 + 10%` | `220` |
| Implicit multiplication | `2(3 + 4)` | `14` |
| Functions: `sqrt`, `cbrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `log`, `log2`, `ln`, `exp`, `abs`, `floor`, `ceil`, `round`, `trunc`, `factorial`, `min`, `max`, `hypot`, `mean`, `median`, `stdev`, `variance`, `ncr`, `npr` | `sqrt(25) + log(100)` | `7` |
| Multi-argument functions | `min(5, 2, -1) + log(8, 2)` | `2` |
| Statistics: `mean`, `median`, `stdev`, `variance` | `mean(2, 4, 9) + median(1, 2, 3, 4)` | `7.5` |
| Combinatorics: `ncr`, `npr` | `ncr(5, 2) + npr(4, 2)` | `22` |
| Integer aggregates: `gcd`, `lcm` | `gcd(12, 18) + lcm(4, 6)` | `18` |
| Numeric aggregates: `sum`, `product` | `sum(1, 2, 3) + product(2, 3, 4)` | `30` |
| Real cube root and base-2 log: `cbrt`, `log2` | `cbrt(-8) + log2(8)` | `1` |
| Integer rounding: `round` (half-to-even), `trunc` (toward zero) | `round(2.5) + trunc(2.9)` | `4` |
| Constants: `pi`, `e`, `tau` | `sin(pi / 2)` | `1` |
| Scientific notation | `2.5e-3` | `0.0025` |
| Unicode decimal digits | `١٢ + ３` | `15` |
| Decimal point | `2.5 + 1` | `3.5` |
| Flexible spacing | `(5+3)*2` | `16` |

Unary functions take one argument in parentheses: `sqrt(25)`, not `sqrt 25`.
`√25` is a prefix spelling of `sqrt(25)` that binds tighter than `**`, so
`√2 ** 3` is `sqrt(2) ** 3` (while `-2 ** 2` stays `-4`). Postfix `!` is the
factorial (`5!` is `120`), `x²` is `x ** 2` with `10⁻²` meaning `10 ** -2`,
and the degree sign `°` converts degrees to radians (`90°` is `π/2`).
`min` and `max` take at least two arguments, `hypot` takes two or more,
`atan2(y, x)` takes two, and `log(value, base)` accepts either one argument
(base 10) or two. Function arguments are comma-separated in `point` and `auto`
styles; in `auto`, put whitespace after a numeric comma separator when both
sides are digits (for example, `max(1, 2)`) so it cannot be mistaken for a
decimal literal. Use semicolons as function argument separators with
`--number-style comma` and both grouped styles, where commas are part of numbers.

Statistics functions take two or more arguments. `mean` is the arithmetic
mean, and `median` is the middle value (or the mean of the two middle
values for an even count). `stdev` and `variance` are the sample standard
deviation and sample variance, dividing by n − 1 rather than n, so two
identical values give zero. Decimal statistics keep extra precision internally
and round the requested result, not the intermediate mean or variance.
`ncr(n, r)` and `npr(n, r)` take exactly two
non-negative integer arguments and count combinations and permutations;
`r > n` is zero, while fractional or negative arguments and `n` above
10,000 report `domain` or `overflow` errors like `factorial`. Identifiers
ignore case, so `nCr(5, 2)` and `ncr(5, 2)` are the same call.
`sum` and `product` take one or more numbers. `gcd` and `lcm` take two or
more integers, accept negative inputs, and return nonnegative results.
`gcd(0, 0)` and `lcm` with a zero argument return zero for supported inputs. Integer operands
and results are limited to 1,000 digits; use sufficient `--precision` (or
Python `precision`) when binary64 cannot represent your integers exactly.

Trigonometric functions use radians by default, including inverse functions;
`--angle-unit degrees` or `angle_unit="degrees"` switches both directions to
degrees. `asin` and `acos` require arguments in [-1, 1]. Normal binary64 mode
rejects direct `sin`, `cos` and `tan` arguments whose float spacing is at least
pi radians (`|x| >= 2**54`), where even the quadrant is unknowable
(`trig_precision`). Decimal precision mode performs guarded high-precision
range reduction instead, and also rejects inputs whose size would exceed its
configured guard-digit budget. `cbrt` takes the real cube root, so `cbrt(-8)` is
`-2`.

`//` floors the quotient, including for fractional operands: `5 // 0.5` is
`10`, and `-5.1 // 2.9` is `-2`. Float mode uses Python's `//` on the actual
binary64 values; Decimal mode rounds toward negative infinity, not zero.

Bitwise operators (`&`, `|`, `~`, `<<`, `>>`), `xor`, bit counts and base
conversions require integers. Operand and result magnitudes are limited to
the largest finite binary64 value, even in Decimal mode. Shift counts must be
0–1023 and widths for `to_signed` and `twos_complement` must be 1–1024.
Exceeding these upper bounds reports `overflow`, independently of the
operation budget.

### Percent and remainder

In real expressions, postfix `%` divides by 100: `10%` is `0.1` and
`200 * 10%` is `20`. When a postfix percentage is the right operand of `+`
or `-`, it adjusts the left operand by that percentage: `200 + 10%` is `220`
and `200 - 10%` is `180`. This also works when the right operand is parenthesized,
as in `200 + (-10%)`. Results stored in variables or `ans` are plain numbers,
not percentages.

With a right operand, `%` remains Python-style remainder, including the sign
of the divisor. A following `+` or `-` counts as the sign of a remainder operand
regardless of spacing: `5 % -3` is `-1`. To continue a percentage calculation
with `+` or `-`, close a parenthesis first: `(200 + 10%) + 5` is `225`, and
`(10%) + 5` is `5.1`. Postfix `%` binds more tightly than power and unary signs.
Postfix operators chain from left to right, so `50%°` is `0.5 * π / 180`.

Implicit multiplication has the same precedence and associativity as `*`:
`2pi`, `2(3 + 4)`, `(1 + 2)(3 + 4)` and `2sin(pi/2)` are accepted.
Two adjacent number tokens such as `5 3` are still rejected; consecutive
letters are one identifier, so write `pi e` or `pi * e`, not `pie`.
A registered function or explicitly bound name takes priority over implicit
multiplication: `log2(8)` is `3`, and after `x2y = 17`, `x2y` is `17` even if
`x` and `y` have values. Write `x * 2 * y` for the product. Otherwise `pi2`
still means `pi * 2` and `log10(1)` still reports that `log` requires `(`.
Scientific notation takes priority: `2e3` means 2000 and `2e-3` means
`0.002` (as do `2e−3` and `2e–3` with Unicode minus aliases), while `2e`
means `2 * e`. Inserting whitespace changes the parse, so
`2e - 3` means `2 * e - 3`. A bare constant followed by digits, such as `e5`,
means implicit multiplication (`e * 5`). Numeric literals also accept Unicode
decimal digits (Unicode category `Nd`, such as `١٢` or `１２`) and normalize
them one-for-one to ASCII. Superscript numerals are not decimal digits: `²`
is the exponent operator, so `2²` means `2 ** 2` and `10⁻²` means `10 ** -2`.

### Common pitfalls

- Implicit multiplication has the same precedence as `*`, so `1 / 2pi` is
  `(1 / 2) * pi`; write `1 / (2pi)` for the reciprocal of `2pi`. Products
  with a size abbreviation or engineering prefix are the exception: they
  bind tighter than the surrounding arithmetic, so `1 / 2MB` is
  `1 / (2 * MB)`.
- `**` follows Python's real-float power rules, so `(-8) ** (1 / 3)` is
  rejected as a fractional power of a negative base; use `cbrt(-8)` for the
  real cube root.
- `calculator -e` and batch mode write diagnostics to standard error; redirect
  `2>` (not `>`) when capturing errors.

## Complex numbers, symbolic algebra, and units

These standalone CLI modes take `-e` and do not change the default real or
Decimal evaluator. For an expression that looks like an option, use the
attached form, for example `calculator --complex -e=-i`.

```bash
calculator --complex -e '(1+2i)^2'            # -3+4i
calculator --simplify -e '(x-1)^2'           # x^2 - 2*x + 1
calculator --differentiate -e '(x+1)^3'      # 3*x^2 + 6*x + 3
calculator --convert km m -e '1.5 + 0.5'     # 2000
calculator --convert F C -e '32'             # 0
```

```python
from decimal import Decimal
from faridasadov_calculator import convert_units, evaluate_complex, simplify_polynomial

assert evaluate_complex("sqrt(-4) + 3i") == 5j
assert simplify_polynomial("x/3 + x/3") == "2/3*x"
assert simplify_polynomial("x^2", derivative=True) == "2*x"
assert convert_units(1, "in", "cm") == Decimal("2.54")
```

- **Complex:** `i`, real constants, arithmetic (`+ - * / ^`), and `sqrt`,
  `exp`, `ln`, unary `log`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, and
  `abs`. Uses binary64 components, principal branches, and radians; it
  does not support real-only functions, percentages, or modulo. With `--json`,
  `result` has numeric `real` and `imag` fields and `number_type` is `"complex"`.
- **Symbolic CAS:** `--cas` starts a separate symbolic REPL; `--cas -e EXPR`
  evaluates one expression. Unknown identifiers become symbols, decimal
  literals are exact rationals, assignments and `ans` persist within a session,
  and `?` requests a compact analysis while the session records the value the
  input would record without `?`. The safe grammar allows only arithmetic,
  implicit multiplication, and an explicit SymPy function allowlist; it never
  evaluates Python source. Examples:

  ```console
  $ calculator --language en --cas -e '1/3 + 0.1'
  Result: 13/30
  $ calculator --language en --solve -e 'x^2 + 2 = 11'
  Result: [-3, 3]
  $ calculator --language en --differentiate --wrt x --order 2 -e 'sin(x)*exp(x)'
  Result: 2*exp(x)*cos(x)
  $ calculator --language en --limit x 0 -e 'sin(x)/x'
  Result: 1
  $ calculator --language en --series x 0 5 -e 'exp(x)'
  Result: 1 + x + x^2/2 + x^3/6 + x^4/24 + O(x^5)
  ```

  Sessions also accept limited function definitions written as
  `name(parameters) := body` (calcpy-style, with `:=` instead of Python's
  `lambda`). The body is parsed with the same safe grammar as every other
  expression and stored as a substitution function — never as executable
  Python — and the parameters are exact symbols bound only inside the body:

  ```console
  $ printf 'f(a, b) := a^2 + b^2\nf(3, 4)\n' | calculator --language en --cas -
  f = Lambda((a, b), a^2 + b^2)
  Result: 25
  ```

  A definition must match `name(parameters) := body`: the name and every
  parameter must be ordinary identifiers (not built-ins, constants, or
  `ans`), parameters must be unique, and the body must be non-empty.
  Malformed or reserved definitions report `cas_invalid_function_definition`,
  `cas_invalid_name`, or `cas_reserved_name`; calling a defined function with
  the wrong number of arguments reports `cas_function_arguments`.

  Solver functions accept an equation as their argument, with or without the
  `= 0` form: `solve(x^2 - 4 = 0)`, `solve(x^2 - 4)`, and
  `nsolve(sin(x) = x/2, x, 1)` all work in a session. Functions that return
  several values — `solve`, `solveset`, `nonlinsolve`, `eigenvals`,
  `eigenvects`, `nullspace` — are printed as their own value, for example
  `Result: [-2, 2]`; `?` reports them too instead of failing. In-session
  `factor(...)`/`factor_terms(...)` keep their factored shape
  (`(x - 1)*(x + 1)`), while plain factored input such as `(x + 1)^2` is
  still expanded, so `factor(x^2 - 1)` and `--factor -e 'x^2 - 1'` agree.

  The standalone `--simplify`, `--differentiate`, `--solve`, `--integrate`,
  `--factor`, `--expand`, `--analyze`, `--limit`, and `--series` options use
  this CAS without changing the default numeric evaluator. `--wrt` selects a
  differentiation/integration variable, `--order` sets a derivative order,
  `--latex` prints a LaTeX representation, and `--json` returns the exact
  symbolic value — text, a solution array, or a `?` report object tagged
  `"report"` — plus an `approx` field when useful. `--precision` controls only displayed
  approximation (2–1000 digits); exact rational and `i` results stay exact.
  The Python API exposes `parse_symbolic`, `symbolic_operation`,
  `evaluate_symbolic`, and the stateful `SymbolicSession`.

  Matrix literals use nested rows, for example `((1,2),(3,4))`, and common
  matrix functions (`det`, `trace`, `inv`, `rank`, `eigenvals`, and others) are
  allowlisted. In decimal-comma mode, use semicolons between cells within each
  row, such as `((1,5;2,5),(3,5;4,5))`. Expressions are limited to 4096
  characters, 512 operations by default, 192 levels of parenthesis/brace/unary
  nesting, 64 symbols, a 32×32 matrix, and bounded symbolic result
  size/expansion. Excessive nesting reports `cas_limit` rather than leaking
  Python's `RecursionError`. Matrix cells and the surrounding
  expression share one operation budget.

- **Legacy polynomial helper:** `simplify_polynomial()` remains available for
  callers that need the original dependency-light `x`-polynomial API. It is
  separate from the SymPy-powered CAS and keeps its original degree and size
  limits. CAS support installs with the project because `sympy>=1.13` is a
  runtime dependency.
- **Units:** the result is a `Decimal` (50 significant digits by default;
  override with `--precision` or `precision=`). The CLI evaluates the input
  expression at no less than 50 digits before converting. Convert between units of the
  same dimension. Temperature units represent readings, not differences.
  Unit symbols are case-sensitive:

  | Dimension | Supported units |
  | --- | --- |
  | Length | `mm`, `cm`, `m`, `km`, `in`, `ft`, `yd`, `mi` |
  | Mass | `mg`, `g`, `kg`, `t`, `oz`, `lb`, `ton_us` |
  | Time | `ms`, `s`, `min`, `h`, `day` |
  | Volume | `mL` (`ml`), `L` (`l`), `m3` (`m³`), `in3`, `ft3`, `tsp_us`, `tbsp_us`, `fl_oz_us`, `cup_us`, `pt_us`, `qt_us`, `gal_us` |
  | Area | `mm2`, `cm2`, `m2`, `km2`, `ha`, `acre`, `in2`, `ft2`, `yd2`, `mi2` (also superscript aliases) |
  | Speed | `m/s`, `km/h`, `mph` |
  | Energy | `J`, `kJ`, `MJ`, `cal`, `kcal`, `Wh`, `kWh`, `MWh`, `BTU` |
  | Power | `W`, `kW`, `MW`, `hp`, `PS` |
  | Pressure | `Pa`, `kPa`, `MPa`, `bar`, `mbar`, `atm`, `psi`, `mmHg` |
  | Frequency | `Hz`, `kHz`, `MHz`, `GHz` |
  | Data | `bit`, `B`, `kB`, `KB`, `KiB`, `MB`, `MiB`, `GB`, `GiB`, `TB`, `TiB` |
  | Temperature | `K`, `C` (`°C`), `F` (`°F`) |

  Conversion names are case-sensitive. US customary volume aliases such as
  `cup` and `pt` refer to US measures. Data conversion treats `kB` as decimal
  SI (1,000 bytes), and `KB`/`MB`/`GB`/`TB` plus `KiB`/`MiB`/`GiB`/`TiB` as
  binary multiples; `bit` and `B` are bits and bytes. Area units accept both
  `m2` and superscript forms such as `m²`.

  The case of the prefix letter matters, so `kB` and `KB` differ by 2.4 %:

  ```console
  $ calculator --convert kB B -e 1     # Sonuç: 1000   (decimal kilobyte)
  $ calculator --convert KB B -e 1     # Sonuç: 1024   (binary kibibyte, same as KiB)
  $ calculator --convert KiB B -e 1    # Sonuç: 1024
  ```

  Expressions can also compute with binary size abbreviations directly — no
  `--convert` needed — and, behind `--unit-prefixes`, with engineering
  prefixes (calcpy-style):

  | Kind | Names | Value |
  | --- | --- | --- |
  | Size (always enabled) | `KB`, `MB`, `GB`, `TB` | 2¹⁰, 2²⁰, 2³⁰, 2⁴⁰ |
  | Prefix (`--unit-prefixes`) | `k`, `M`, `G` | 10³, 10⁶, 10⁹ |
  | Prefix (`--unit-prefixes`) | `m`, `u` (`µ`, `μ`), `n`, `p` | 10⁻³, 10⁻⁶, 10⁻⁹, 10⁻¹² |

  ```console
  $ calculator -e '(34MB - 1024KB) / 1MB'
  Sonuç: 33
  $ calculator --unit-prefixes -e '4G / 3.2n'
  Sonuç: 1.2499999999999997e+18
  $ calculator --unit-prefixes --complex -e '4G / 3.2n'
  Sonuç: 1.2499999999999997e+18+0i
  ```

  Sizes and prefixes are ordinary constants: they can be stored, divided, and
  used in `--complex` and `--cas` expressions. Without `--unit-prefixes` a
  prefix letter such as `k` in `2k` is an unknown name (or a symbol in CAS
  mode); an explicitly bound name always wins over a prefix. The same option
  exists in the Python API as `unit_prefixes=` on `evaluate_expression`,
  `evaluate_complex`, `CalculatorSession`, `SymbolicSession`, `parse_symbolic`,
  and `symbolic_operation`.

### Sessions, analysis and persistence

Both sessions keep IPython-style history: `_` is the last result, `_n` is
the n-th result, `who` lists defined names, and `del name` removes one
(`del ans` clears only `ans`). Appending `?` to an expression returns a
report instead of the bare value — in CAS mode the full analysis
(factorization, periodicity, matrix eigen-data when applicable), in numeric
mode a compact summary (type, sign, bit length, hex/octal/binary, and
`factorint` for integers when SymPy is available). Values too large to
render (beyond 4096 bits) keep only the cheap fields — the size-dependent
ones are omitted rather than expanded into multi-gigabyte strings.

More calcpy-compatible conveniences are built in, all offline and without
evaluating Python:

- `^^` is bitwise xor; `π` aliases `pi` and `ⅈ` aliases `i`; `deg` is
  `pi/180`; curly quotes are ignored. `choose`, `ctz` (trailing zero bits)
  and `bin2int` work in numeric and CAS modes.
- `to_binary`, `to_hex`, `to_octal`, `bytes_to_hex`, `to_signed` and
  `twos_complement` accept exact integers in CAS mode with the same bounds,
  text and errors as the numeric side (`to_binary(5)` is `0b101`,
  `to_signed(128, 8)` is `-128`). A symbolic argument stays unevaluated
  (`to_signed(x, 8)`), prints the same way, and round-trips through a session
  file; the result is text, so using it as an operand reports
  `integer_expected` instead of performing arithmetic on it.
- Tuple limits work in calculus calls: `Sum(1/k^2, (k, 1, 4))`,
  `Integral(x^2, (x, 0, 1))`, `Derivative(x^2, (x, 2))`, plus the flat
  `Sum(f, k, 1, 4)` form for the capitalized names. `factorint(n)` and
  `periodicity(f, x)` are available as functions.
- `symbols(x y, real=True)` creates session symbols with assumptions and
  rewrites same-named free symbols in stored values.
- Permutation cycles: `(0 1)(3 4)`, `cycle(0, 1, 2)`, `permutation(0, 1)`.
- LaTeX input (CAS): a small dedicated parser handles fractions, roots,
  Greek names, functions, matrix environments and `|x|` absolutes, either
  as a bare expression (`\frac{1}{2}`) or inside `$...$` segments
  (`$\frac{1}{2}$ + 1`), and via the `parse_latex` API. Nothing is passed
  to Python's evaluator.
- Date literals (CAS): `d"2026-01-15"`, `d"15 Jan 2026"`, `d"tomorrow"`,
  `d"in 3 days"` are parsed locally (English and Turkish month/weekday
  names included). Dates add/subtract day counts, durations such as
  `d"3 days"` work as offsets, and date differences give day counts.
  `parse_datetime_text` / `parse_duration_text` expose the same parser.
  Relative phrases anchor differently by span: sub-day offsets (`in 3
  hours`, `3 hours ago`, `now`) are measured from the current time and
  keep the time of day, while whole-day offsets and day names (`in 3
  days`, `3 days ago`, `tomorrow`, `next friday`, `today`) snap to
  midnight — `3 days ago` at 14:30 is the midnight three days back, not
  14:30.
- `chop(x)` (and `chop(x, eps)`) snaps below-epsilon residuals to zero,
  in both numeric and CAS modes.
- `--bases` prints integer results as `dec = 0xhex = 0bBinary`;
  `--bit-width N` pads the binary part and marks out-of-range values
  with `≠`. Results beyond the 4096-bit presentation limit raise a
  structured `display_limit` error instead of being expanded.

Sessions persist locally as bounded JSON (no pickle or executable input):
`session.save_to(path)` / `session.load_from(path)`, or the CLI
`--session-file PATH` flag. The CLI loads one numeric or symbolic session at
startup and saves it on normal exit (including at the end of a batch), so
variables, `ans`, and history can continue across invocations. Successful
batch lines are retained even if another line in that batch failed. Numeric
sessions retain number style, Decimal precision, angle unit, bit width, and
engineering-prefix mode; symbolic sessions retain style, prefix mode, and
symbol assumptions. Numeric and symbolic files are intentionally not
interchangeable. The reader validates the whole document before changing a
session and rejects unsupported value tags. The format bounds are: session
files to 5 MiB (config files to 1 MiB), each collection (history, a
variable's list or set) to 10,000 items, the decoded JSON tree to 100,000
values nested at most 64 deep. History follows the same 10,000-item limit
in memory: a session keeps only the most recent 10,000 results and drops
older ones as new expressions succeed, so a long-lived session or a batch
larger than the cap still saves instead of failing at exit. A save that
exceeds any of the other limits fails loudly instead of truncating — the
CLI reports which limit was hit (for example `at most 5242880 bytes`) and
exits 1. Atomic replacement means readers never see a partial JSON file; a
failure before replacement leaves the previous file intact. If an existing
CLI session file cannot be read or validated, the CLI warns and will not
overwrite it. A value the decoder cannot rebuild (for example a function
argument of the wrong shape) is rejected before any state changes, and one
that would require unbounded work (`factorial(1000000)` as a stored function
call) is rejected by the same factorial, argument-size, and arity limits the
CAS parser applies, so loading a crafted file cannot stall the process.

Settings resolve in a fixed order, per setting:

1. an explicit CLI flag (`--precision`, `--number-style`, `--angle-unit`,
   `--bit-width`, `--unit-prefixes`, ...), and for number style the
   `main(..., style=...)` embedding argument;
2. the value stored in `--session-file`, for the settings that session format
   records;
3. the value from `--config`;
4. `CALCULATOR_NUMBER_STYLE`, then the built-in default.

A session file is therefore a saved environment: it overrides a config file
unless the flag is given explicitly. Pass the flag when a script must win over
a previously saved session.

CLI defaults can be stored in a JSON config file selected with
`--config PATH`; it is not loaded implicitly. Supported keys are `style`,
`precision`, `angle_unit`, `bit_width`, `unit_prefixes`, `cas`, `language`, and
`bases`. For example, save this as `calculator.json`:

```json
{
  "style": "comma",
  "precision": 40,
  "angle_unit": "degrees",
  "unit_prefixes": true,
  "bases": true,
  "bit_width": 16,
  "language": "en"
}
```

Then run `calculator --config calculator.json -e 'sin(30)'`. Explicit command
options take precedence over config values; for number style, an explicit
`main(..., style=...)` embedding argument wins first, followed by
`--number-style`, `CALCULATOR_NUMBER_STYLE`, the config value, and finally the
built-in `point` default. Use `load_config` / `save_config` with
`CalculatorConfig` from Python; unknown config keys are retained in
`CalculatorConfig.extra` for forward compatibility.

## Number formats and locale

The default is `point`: `.` is the decimal separator and `1.000` means
one, not one thousand. Select `comma` to use `,` instead, so `1,000`
means one. In `comma` mode, whitespace immediately around a decimal comma is
ignored when digits bracket it: `2 , 5`, `2, 5`, and `2 ,5` all mean `2,5`.
Thousands separators are not supported in either style; write `1000` for one
thousand. The other separator is rejected rather than guessed.

A single underscore may separate digits, including within a fraction,
exponent or prefixed integer (`1_000.2_5`, `1e1_0`, `0b1111_0000`, `0xFF_FF`,
`0o7_7`). Leading, repeated and trailing underscores are invalid, as are
underscores next to a decimal separator, exponent marker, sign or base prefix.

The optional `auto` mode accepts either decimal separator, but rejects literals
that could also be read as a thousands group, such as `1.000`, `1,000`,
`12.345`, and `1.000e2`. This is the previous default; select `auto` explicitly
to retain that behavior. In `auto`, the ambiguity check applies to mantissas
with one to three nonzero-leading digits, a separator, and exactly three digits.

| `--number-style` | `.` | `,` | `1,000` | `1.000` | `1.000e2` | `12.345` |
| --- | --- | --- | --- | --- | --- | --- |
| `auto` | decimal | decimal | error: ambiguous | error: ambiguous | error: ambiguous | error: ambiguous |
| `point` (default) | decimal | rejected | error | `1` | `100` | `12.345` |
| `comma` | rejected | decimal | `1` | error | error | error |

In a fixed style, the other separator is always rejected, even when the
literal is not ambiguous: `2,5` is an error in `point`, and `2.5` is an
error in `comma`. These three existing styles do not support grouping; write
`1000000`, not `1,000,000`. For example, start the CLI in comma mode with:

```console
$ calculator --number-style comma
```

To set a persistent CLI default without changing every command, set the
`CALCULATOR_NUMBER_STYLE` environment variable to `auto`, `point`, `comma`,
`grouped-point`, or `grouped-comma`:

```console
$ export CALCULATOR_NUMBER_STYLE=point
$ calculator -e "3.142"
Sonuç: 3.142
```

The precedence is the embedding `main(style=...)` argument, then the explicit
`--number-style` option, then the environment variable, then `point`. An invalid
variable is an error unless overridden. The environment variable affects only
the CLI; the Python API also defaults to `point` and accepts an explicit style.

Literals outside the group-of-three pattern, such as `0.125`, `0,125`,
`0.000`, `2,5`, `1234.5`, and `0,5000`, are accepted in `auto`. In a fixed
style they are accepted only if they use that style's decimal separator.

### Explicit thousands grouping

Use `grouped-point` for `1,234,567.89` or `grouped-comma` for
`1.234.567,89`. These are opt-in input styles: the existing defaults and
`point`, `comma`, and `auto` interpretations do not change. Grouping is
optional, but when used the first group must have one to three digits and
start with a nonzero digit; every following group must contain exactly three
digits. For example, `12,34` is rejected in `grouped-point`, not guessed.
The same rule applies to dot grouping in `grouped-comma`. Spaces inside a
number are not grouping characters. Underscores may be used in ungrouped
numbers and fractions, but cannot be mixed with grouping in the integer part.
Scientific notation and Unicode decimal digits are supported.

In **both** grouped styles, use semicolons between function arguments and
between cells of a CAS matrix, e.g. `max(1,000; 2)` in `grouped-point` and
`det(((1.000; 2),(3; 4)))` in `grouped-comma`. This prevents commas from
silently changing a function's arguments. Matrix rows remain comma-separated;
parameter names in a function *definition* also remain comma-separated (for
example, `f(a,b) := a+b`, then `f(1;2)`).
Output formatting is unchanged: it uses a decimal point and does not add
grouping, so it is not necessarily valid input in `grouped-comma`. JSON output
remains machine-readable. The standalone `parse_number` API remains a dot-decimal
literal parser; use `evaluate_expression` to select a number style.

```console
$ calculator --number-style grouped-comma -e "1.234,50 + 2"
Sonuç: 1236.5
$ calculator --number-style grouped-point -e "max(1,000; 2)"
Sonuç: 1000
```

The Python API takes the same choice:

```python
from faridasadov_calculator import NumberStyle, evaluate_expression

evaluate_expression("2.5 + 1")  # 3.5
evaluate_expression("1.000")  # 1.0
evaluate_expression("1.000", "auto")  # raises AmbiguousNumberError (a ValueError)
evaluate_expression("12.345", NumberStyle.DECIMAL_POINT)  # 12.345
evaluate_expression("1,000", NumberStyle.DECIMAL_COMMA)  # 1.0
evaluate_expression("1.234,50", NumberStyle.GROUPED_COMMA)  # 1234.5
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
- NaN, infinity and values beyond the supported Decimal exponent range
  (`1e1000000000` or `1e-1000000000`), including overflow when rounding a
  literal to the requested precision
- in default binary64 mode, `sin`/`cos`/`tan` arguments too large for meaningful angle precision (for example, `sin(1e20)`); Decimal precision mode has a bounded guard-digit range
- in CLI display mode, `tan` at odd multiples of `pi/2` (`tan_pole`) and
  operations undefined at an exact snapped root, such as `1 / sin(pi)`
- a missing operator between two numeric literals (for example `2 3`)
- incorrect function argument counts and invalid variable assignments
- ambiguous numeric literals such as `1,000`, `1.000` or `1.000e2`
  (`AmbiguousNumberError` in `auto` mode)
- thousands separators (`1,000,000`) in the original `auto`, `point`, and `comma` styles, or incorrectly grouped digits in the grouped styles
- unknown functions or constants and malformed expressions

## Code organization and public API

The installed Python API lives under the project-specific
`faridasadov_calculator` package. In addition to the expression engine and
CLI, `finance`, `health`, `dates`, `times`, `geometry`, `utilities`, and `units` expose
standalone offline calculators; the separate `calculator-tools` command emits
JSON for these workflows. The package ships inline type information for type checkers via
PEP 561. Import supported symbols from `faridasadov_calculator` (see its
`__all__`), including `evaluate_display`, `evaluate_for_display`,
`CalculatorSession`, `AngleUnit`, `MAX_EXPRESSION_LENGTH`,
`DEFAULT_MAX_OPERATIONS`, `MAX_CAS_NESTING_DEPTH`, and `MAX_DECIMAL_PRECISION`.
This replaces the old installed top-level `calculator`
module: update imports from `calculator` to `faridasadov_calculator` when
upgrading. `calculator.py` remains a compatibility shim for running from a
checkout, but is not installed. The existing `calculator` command is unchanged;
`calculator-tools` is a separate entry point for the standalone calculators.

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
Without `names` the functions are stateless and `ans` is not defined. Named
values may be finite `int`, `float`, or `Decimal` numbers (`bool` is rejected).
Keys of `names` are lowercase canonical names (`"ans"`), matched
case-insensitively by identifiers in the expression (`ANS`); built-in
functions and `pi`/`e`/`tau` cannot be shadowed.

For persistent variables, create a `CalculatorSession`; each instance keeps its
own named values and `ans`, supports `name = expression`, and can be reset:

```python
from faridasadov_calculator import CalculatorSession

session = CalculatorSession()
session.evaluate("rate = 0.2")
session.evaluate("100 * rate")  # 20.0
session.ans  # 20.0
```

Omitting `max_operations` in `session.evaluate(...)` applies the same 10,000-unit
numeric default as `evaluate_expression`; pass `max_operations=N` per call to
change it or `max_operations=None` for trusted unlimited evaluation. Automatic
equation solving still uses the CAS default (512 operations) when the session
budget is omitted.

`CalculatorSession(bit_width=32)` and `session.set_bit_width(width)` select
only the signed range (1–64 bits) used for the `session.bit_overflow` warning.
The flag checks the integer part of a numeric result. It does not change the
result, and `to_binary`, `to_hex` and `to_octal` never pad or truncate their
output to the session width.

`evaluate_expression(..., precision=50)` switches the full evaluation to
Decimal arithmetic at the requested 2–1000 significant digits. The same
keyword is available on the tokenizer, RPN converter, display evaluators and
`CalculatorSession`; `angle_unit="degrees"` selects degrees in the expression
API. The default `precision=None` preserves binary64 semantics for normal values
and uses the existing bounded Decimal fallback only for extremes.

## Development

For contributor setup, conventions, and packaging checks, see
[`CONTRIBUTING.md`](CONTRIBUTING.md). API integration examples are in
[`docs/api_examples.md`](docs/api_examples.md), and upgrade notes are in
[`MIGRATION.md`](MIGRATION.md).

```console
$ python -m venv .venv
$ .venv/bin/pip install -e ".[dev]"

$ .venv/bin/python -m pytest --cov=faridasadov_calculator --cov-branch --cov-report=term-missing --cov-fail-under=100
$ .venv/bin/python -m mypy
$ .venv/bin/python -m ruff check .
$ .venv/bin/python -m ruff format --check .
```

Tool configuration lives in `pyproject.toml`. CI installs `.[test]` on the
compatibility matrix (Python 3.10 through 3.15 across Linux, macOS and
Windows) and requires 100% combined statement and branch coverage. A separate
Linux job runs mypy, lint and formatting checks once.

### Mutation testing

Coverage proves a line *ran*; it does not prove a test would *fail* if that
line changed. Mutation testing answers the second question: [mutmut](https://github.com/boxed/mutmut)
rewrites the source in many small ways (flipped comparisons, replaced
returns, dropped arguments) and checks that the suite turns red for each one.
A mutant that survives marks behaviour no test actually pins down.

```console
$ python -m pip install mutmut
$ make mutation PYTHON=.venv/bin/python
$ make mutation-results PYTHON=.venv/bin/python
$ make mutation-gate PYTHON=.venv/bin/python
```

The first run generates roughly 20,000 mutants and takes a while: each
mutant costs one pytest invocation (limited to the tests that cover the
function), so expect several hours on a single core. Results are cached in
`mutants/` (git-ignored) and later runs only re-check what changed. Because
the target is expensive it is not part of `make check` or pull-request CI;
the nightly `Mutation testing` workflow runs it instead — split into small
per-function legs (fifteen, sized from measured mutant counts) that each
finish in minutes, because longer jobs get reaped mid-run by the
hosted-runner watchdog (actions/runner#4632). The evaluator legs also cap
mutmut at three children: their test batteries transiently spike ~4 GB each,
and four concurrent children would exceed the runner's 16 GB.

That workflow does not stop at reporting. `make mutation-gate` re-reads the
run's verdicts and fails when a mutant in the gated critical paths —
`MUTATION_GATE_GLOBS`: `evaluator.py`, `persistence.py`, and `cli/_shared.py`
— was not killed and is not accepted in
`scripts/mutation_gate_baseline.txt` (721 accepted equivalent or defensive
survivors; at the last gated run 2,950 of the 3,675 gated mutants were
killed). A survivor outside the baseline therefore fails the nightly job,
while the rest of the inventory stays advisory; a manual run accepts a
`gate_globs` input to target the files a branch changed. After improving
the tests, refresh the list with `make mutation-baseline` — it refuses to
write from a partial run — and review the diff like code.

The hard gate does not yet cover every module: `cas.py` (the largest
module, holding the SymPy allowlist, the LaTeX parser, and the `:=`
definition parser behind the "no `eval()`" story), `tokenizer.py`, and
`functions/` have no reviewed survivor baseline yet. They get a separate,
non-blocking nightly job instead, scoped by `MUTATION_ADVISORY_GLOBS` and
run with `make mutation-advisory`: survivors there are reported in the
job summary (`scripts/mutation_gate.py --advisory`) but never fail the
workflow, so unreviewed equivalents stay visible without hiding behind a
stale baseline. To promote a module into the hard gate, add its glob to
`MUTATION_GATE_GLOBS`, run a full `make mutation` covering both glob sets,
and refresh the baseline with
`make mutation-baseline MUTATION_GATE_GLOBS='…both glob sets…'` — then
shrink the baseline file-by-file as the tests improve.

Verdicts are interpreted strictly. `killed`, `timeout`, `caught by type
check` and `skipped` count as passing; `survived`, `segfault`, `no tests`,
`suspicious` and `check was interrupted by user` are accepted only when the
mutant is listed in the baseline, so an interrupted run cannot quietly bless
a survivor. `not checked` is never accepted, even when it is in the baseline:
those mutants report as failures. An empty glob match exits 1 instead of
passing vacuously, and baseline entries whose mutants no longer exist are
reported as stale without failing the gate.

The gate is deliberately set at the level the suite reached: **77.2% killed
(4,563 of 5,914)** with 1,309 survivors, 35 timeouts and 7 segfaults at the
time of the last full run (the first run, before the added tests, killed
4,516). Most survivors are equivalent mutants or defensive paths: translated
help text, `argparse` `metavar`/`usage` strings, integer-safety fallbacks for
pathological exponents that arithmetic cannot reach, and sign-preserving
branches that the formula happens to compute the same way. Survivors are
concentrated in `cli/` (559) and `functions/` (448); the parser-heavy modules
(`evaluator/` 140, `tokenizer/` 81, `number/` 35) hold far fewer, and
`symbolic/` 20, `units/` 10, `complex_numbers/` 9 and `errors/` 7 are small
remainders. Behaviour that *did* matter and was unpinned is covered in
`tests/test_mutation_gaps.py`.

### Test layout

| File | Covers |
| --- | --- |
| `tests/test_calculator.py` | `parse_number`, expression evaluation and CLI behavior |
| `tests/test_cas.py` | safe symbolic parsing, SymPy operations, matrices, limits, rendering, and CLI CAS modes |
| `tests/test_calcpy_features.py` | postfix/Unicode math symbols, safe `:=` function definitions, automatic equation solving, and size/prefix arithmetic |
| `tests/test_calcpy_parity.py` | `^^` xor, Unicode aliases, session history, tuple-bound calculus, LaTeX input, date literals, persistence and config |
| `tests/test_persistence_hardening.py` | JSON/session bounds, allow-listed symbolic values, settings validation, and failure-atomic restoration |
| `tests/test_advanced_math.py` | Aggregates, percentages, complex arithmetic, polynomial algebra, and unit conversions |
| `tests/test_offline_calculators.py` | Finance, health, date, geometry, unit, and secure offline utility calculators |
| `tests/test_tools_cli.py` | JSON CLI subcommands and the installed-style module entry point |
| `tests/test_cli_safety.py` | safe diagnostics, bounded input and round-trip display |
| `tests/test_cli_preview.py` | live preview results and session-state isolation |
| `tests/test_cli_repl.py` | direct batch-driver defaults and radix-render error paths |
| `tests/test_strict_syntax.py` | syntax validation and error messages |
| `tests/test_internals.py` | validator, `to_rpn` and `eval_rpn` defensive guards |
| `tests/test_oracle.py` | differential tests against CPython's `eval` as an oracle |
| `tests/test_oracle_references.py` | differential tests against mpmath for high-precision trig, complex values and range boundaries |
| `tests/test_finance_health_references.py` | published finance/BMI examples, exact rational finance and health oracles, rounding and category boundaries ([sources and assumptions](docs/validation_references.md)) |
| `tests/test_integration.py` | parsing pipeline and the real command-line process |
| `tests/test_readme.py` | the README's tables and documented claims, executed |
| `tests/test_json_records.py` | `--json` record shape in single, batch and interactive modes, including string results and out-of-range Decimals |
| `tests/test_docs_examples.py` | the Python examples and schema tables in `docs/api_examples.md`, executed |
| `tests/test_improvements.py` | raw CLI modes, shared parsing and expression limits |
| `tests/test_features.py` | extended syntax, functions, localization and display |
| `tests/test_english.py` | English CLI surface and every error translation |
| `tests/test_number_style_defaults.py` | default decimal point and explicit number styles |
| `tests/test_grouped_numbers.py` | opt-in grouping, function and matrix separators, API and CLI compatibility |
| `tests/test_fuzz.py` | deterministic fuzzing across all number styles |
| `tests/test_review_fixes.py` | embeddable CLI, entry point, and display-result validation |
| `tests/test_hardening.py` | underflow/trig guards, `to_rpn` hardening, carets, stderr, `ans` |
| `tests/test_edge_paths.py` | Decimal exception mapping, numeric fallbacks, parser guards and CLI JSON/precision paths |
| `tests/test_coverage_edges.py` | wide-gap modulo references, defensive numerical fallback paths and Decimal underflow error mapping |
| `tests/test_requested_features.py` | multi-argument functions, sessions, Decimal precision, degrees, Unicode, JSON |
| `tests/test_statistics_combinatorics.py` | statistics and combinatorics functions, Decimal results and domain errors |
| `tests/test_cli_robustness.py` | option-shaped expressions, narrow encodings, broken pipes, wide-character carets, simulated Windows-only failure paths |
| `tests/test_resource_limits.py` | API and CLI operation-budget validation and controlled rejection |
| `tests/test_performance.py` | non-timing-sensitive large-expression and batch smoke cases |
| `tests/test_properties.py` | Hypothesis arithmetic identity checks |
| `tests/test_math_regressions.py` | Exact roots, degree landmarks, statistical stability, identifier and number parsing, and operand overflow |
| `tests/test_mutation_gaps.py` | behaviours that only mutation testing showed were unasserted (error detail values, boundary comparisons, `_parse_decimal` guards) |
| `tests/test_mutation_gate.py` | the targeted mutation gate that fails the nightly run when a critical-path mutant survives (`scripts/mutation_gate.py`) |
| `tests/test_bitwise_and_number_formats.py` | binary/hex/octal literals, underscore separators, bitwise operators, bit-counting functions, display functions, and bit-width overflow detection |

### Embedding the CLI

`run(argv, *, style=None, stdin=None, stdout=None, stderr=None)` returns an exit
status instead of exiting the interpreter. Pass text streams to capture output or
provide input; it does not reconfigure or replace the process standard streams.
Argument errors return 2, evaluation errors return 1, and interruption while
reading batch input returns 130 (interactive Ctrl-C ends the session normally).
The executable entry point `main()` retains its process-level pipe handling.
Pass `--max-operations N` in `argv` to apply the per-expression budget while
embedding the CLI; it works in single-expression, batch, stdin and interactive
modes. Use `calculator --version` to print the installed version.

If a downstream consumer closes stdout, the executable exits with status 1 and
no broken-pipe traceback on the next output write or flush. At that point it
may stop before reading later batch lines, so diagnostics for those later lines
are **not** guaranteed; diagnostics already written to stderr remain valid.
Embedded `run()` returns 1 for the same output failure but leaves stream cleanup
to its caller.

`evaluate_display` accepts a legacy `result` argument, but now validates it
against the raw evaluation and raises `ValueError` if it is stale.

## Numerical behavior and input safety

> **Safe parsing is not unlimited—or fully isolated—computation.** Expressions
> are parsed with an allow-listed grammar and never with Python `eval()`, so
> they cannot execute Python source. That security property does not by itself
> bound CPU time or memory. Ordinary numeric API and CLI evaluation therefore
> has a default **10,000-unit operation/work budget** per expression, while the
> symbolic CAS has separate limits including **512 operations**, 4,096 input
> characters, and 192 nesting levels. Both budgets count abstract work, not
> elapsed time; services still need process isolation and hard deadlines.

Normal-range expressions use IEEE-754 binary64 floats by default, so ordinary
rounding and cancellation remain visible: `0.1 + 0.2 - 0.3` is about
`5.55e-17`, `5.5 % 0.1` is about `0.0999999999999997`, and
`1e16 + 1 - 1e16` is `0`. Values that would overflow or underflow binary64 use
a 50-significant-digit Decimal fallback. For Decimal arithmetic throughout an
expression, select `precision=...` in Python or `--precision ...` in the CLI;
this supports up to 1000 significant digits, not unlimited precision or a
currency-specific rounding rule. Decimal `cbrt` uses guarded Newton iteration
so exact cubes remain usable in integer-sensitive expressions such as
`floor(cbrt(64))` and `factorial(cbrt(64))`.

`factorial(n)` accepts non-negative integer `n` through 10,000. Results above
170 are returned as Decimal rather than overflowing binary64, using the active
Decimal precision (50 digits in the default fallback, or the requested
`precision`). `ncr(n, r)` and `npr(n, r)` compute exact integer counts and
follow the same rule: results that fit binary64 are floats, while Decimal
operands or results beyond binary64's range are returned as Decimal at the
active precision.

In the default float mode, direct `sin`, `cos` and `tan` reject magnitudes at or
above `2**54`, where a float ULP is at least pi radians. Smaller but very large
angles can still lose precision during binary64 argument reduction. Decimal
precision mode uses guarded reduction with its high-precision pi constant and
rejects arguments only when the requested precision and argument magnitude
exceed the available guard-digit budget. In degree mode, Decimal reduces angles
in degrees before converting the residual to radians. Exact quarter turns
therefore have exact sine and cosine values, and `tan(90)` and `tan(270)`
report `tan_pole` at every supported Decimal precision.

The Python expression API returns raw numerical results. CLI display mode
snaps direct `sin`/`tan` roots at float multiples of pi and `cos` roots at odd
multiples of pi/2 to zero, and reports `tan_pole` at odd quarter turns (through
one million multiples). In degree mode the display check uses the original
angle, not its rounded radian conversion. The rule also applies inside larger
expressions: `1 / sin(pi)` is a division-by-zero error in display mode. Use `--raw` in any
CLI mode for the Python API's unadjusted default-float semantics. Decimal
precision mode evaluates its pi multiples directly and does not depend on this
float display adjustment. CLI floats use their shortest round-tripping decimal
representation; signed zero is normalized to `0` in all public result paths.

Expressions are limited to 100,000 characters, including whitespace, in the
Python API, `-e`, interactive input, and each batch line. The check happens
before tokenization and before the empty-input check; oversized lines are
consumed in bounded chunks. Batch input is streamed, so the per-expression cap
does not impose a total file-size or line-count limit. A whitespace-only
expression within the limit is empty in the API/`-e` and skipped in batch and
interactive modes.

The character cap is only an input-size bound. Numeric calls also draw from a
shared per-evaluation work budget (`DEFAULT_MAX_OPERATIONS == 10_000` unless
`max_operations` is overridden). Each operator or function token costs one
unit; work hidden behind that token is charged too. Examples include exponent
bit length in Decimal powers, factor counts in factorial/`ncr`/`npr`, extra
arguments and wide limbs in aggregate built-ins, and precision above 50 digits
in Decimal constants and iterative functions. Display-mode validation and
rendering share the same counter, and budget exhaustion raises
`CalculatorError(code="resource_limit", limit=N)` before the next charge.

These weights are deterministic work estimates, not timings or byte counts.
They make short expensive expressions and long ordinary expressions subject to
one configurable control, but they cannot guarantee a deadline on every Python
build, platform, or SymPy operation. Passing `max_operations=None` in Python
disables the numeric budget and should be reserved for trusted input. The CAS
has its own 512-operation default and `cas_limit`/`resource_limit` policies.

### Recommended limits for untrusted or service-provided input

The numeric default is a safety net for ordinary use, not a substitute for a
service security boundary. For hostile or multi-tenant input:

1. **Bound the request before parsing.** Enforce a smaller application-level
   expression cap (for example 4,096 characters or less), UTF-8 validity, and a
   maximum number of batch expressions. The built-in 100,000-character numeric
   cap and per-expression budget do not bound total batch work.
2. **Choose a tighter work budget.** Start with `max_operations=512`–`2_000`
   (CLI: `--max-operations 512`) and tune from measured legitimate workloads.
   Keep the budget enabled; do not forward a caller's request for unlimited
   work.
3. **Fix modest numeric precision.** Prefer the default float mode or an
   application-selected `precision=50` (CLI: `--precision 50`) rather than
   letting users request 1,000-digit transcendental calculations. Budget
   weights reduce high-precision work but do not make it free.
4. **Isolate execution.** Evaluate in a killable worker process or constrained
   container with a wall-clock timeout and OS CPU/address-space limits, and
   bound result/output sizes. Kill or recycle timed-out workers; an operation
   counter cannot interrupt native code already running inside Python,
   Decimal, or SymPy.

For example, a service can call
`evaluate_expression(source, max_operations=512, precision=50)` inside that
worker boundary and map `resource_limit` to a client error without exposing a
traceback.

Python API exceptions retain Turkish `str(error)` messages for compatibility;
use `error.localized("en")` for English, or inspect stable `error.code`,
`error.details` and optional `error.position` fields.

## License

This project is dedicated to the public domain under the [CC0 1.0 Universal
license](LICENSE). To the extent permitted by law, you may copy, modify,
distribute, and use this work, including for commercial purposes, without
asking permission. Where a public-domain dedication is not legally effective,
CC0 provides a broad license as a fallback.
