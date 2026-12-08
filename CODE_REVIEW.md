# Code review — `faridasadov77/calculator`

> **Historical snapshot.** This report describes revision `1df5616`; follow-up changes have
> addressed some findings. Do not treat the findings below as a current status report.

Reviewed at `main` = `1df5616` (repo is a single squashed commit; PRs #1–#3 merged, no open
issues/PRs, **no license**, 159 KB, 7 tracked files, 949 lines of Python).

**Scope:** `calculator.py` (395 lines), 3 test files (554 lines), `README.md`, `pyproject.toml`,
`.gitignore`.

## Verdict

A genuinely well-built small program. The evaluation core is correct — I verified it against
CPython's own arithmetic as an oracle on 28,000 random expressions and found **zero mismatches**,
and 30,000 random garbage inputs produced **zero** exceptions outside the documented
`ValueError` family. The remaining problems are not algorithmic: they are (a) two small
contract/UX defects, (b) type modelling that is looser than the rest of the code, and (c) repo
hygiene — the package still cannot be installed, there is no CI, and the README has drifted from
reality.

| Dimension | Rating | Note |
| --- | --- | --- |
| Correctness (parsing/precedence) | ★★★★★ | oracle-matched, incl. `-2 ** 2 == -4`, right-assoc `**` |
| Error handling / API contract | ★★★★☆ | holds for the public API; one internal `KeyError` leak |
| Security | ★★★★★ | no `eval`/`exec`/`import`; linear-time, no recursion → no DoS surface |
| Type safety | ★★★☆☆ | `Token.value: str \| float`, stringly-typed RPN, `eval_rpn(rpn: list)` |
| Tests | ★★★★☆ | 76 tests, 96 % coverage; CLI branches untested, no oracle/property tests |
| Docs | ★★★☆☆ | good prose, but stale test count and stale "two tests" claim |
| Packaging / CI | ★☆☆☆☆ | `pip install .` fails; no workflow, no license, no `requires-python` |

## What I ran

```
python -m pytest --cov=calculator     -> 76 passed, 96% (missing 206, 382-388, 394)
python -m mypy                        -> Success: no issues found in 4 source files
python -m ruff check .                -> All checks passed!
python -m mypy --strict                -> 69 errors (mostly missing annotations in tests)
python -m ruff format --check .       -> 4 files would be reformatted
pip install .                         -> FAILS (no [build-system]/[project])
```

Plus: 28k-expression differential fuzz vs `eval` (0 mismatches), 30k-input exception-contract
fuzz (0 non-`ValueError` leaks), all 8 README example rows re-executed (all correct), CLI driven
through piped stdin for the normal/error/`q`/EOF paths, and a size-scaling check
(50k-term expression ≈ 211 ms, 1000-deep parens ≈ 2.4 ms — linear, no `RecursionError`).

## Architecture

Clean three-stage pipeline, each stage independently testable:

```
tokenize()  ->  _validate_tokens()  ->  to_rpn() (shunting-yard)  ->  eval_rpn() (stack)
```

`Math` semantics deliberately mirror Python's: `**` right-associative and tighter than unary
minus (`-2 ** 2 == -4`, `2 ** 3 ** 2 == 512`), which is why the differential fuzz against `eval`
is a valid oracle. Parsing is iterative rather than recursive-descent, so adversarial nesting
cannot blow the stack — a nice property that most hand-written calculators get wrong.

---

## Findings

### P1 — Defects worth fixing

**1. `eval_rpn` can raise `KeyError`, breaking the "one catchable family" contract.**
`calculator.py:323` dispatches with `OPERATORS[token]` and `calculator.py:311` with
`FUNCTIONS[token]`. Any unknown operator string escapes as `KeyError`:

```python
>>> eval_rpn([1.0, 2.0, '^'])     # KeyError: '^'
```

Unreachable from `evaluate_expression()` today, but `test_internals.py` exists specifically to pin
these defensive guards and misses this one — and the module docstring/README promise that *all*
failures are `ValueError` (deliberate, per the `# noqa: TRY004` comment at line 86). Two-line fix:

```python
elif token in OPERATORS:
    ...
else:
    raise ValueError("Geçersiz işleç")
```

**2. A missing operand is reported as "Geçersiz ifade".** `_validate_tokens` checks
predecessors (`calculator.py:196-208`) but never checks the **last** token, so `"5 +"`, `"-"`,
`"5 *"` pass validation and fail later in `eval_rpn` with the generic message. A trailing check
(`last.type in {NUMBER, CONSTANT, RPAREN}`) would let the validator say `"Eksik operand"` —
which is exactly the kind of message the rest of the file is careful to produce.

**3. Negative zero is printed as `-0`.** `main()` uses `f"{result:.15g}"` (`calculator.py:380`),
so `-0.0` and `-1e-320` print as `Sonuç: -0`. `if result == 0: result = 0.0` (or `+ 0.0`) fixes
the display without changing the value.

**4. Blank input is treated as an error.** Piping an empty line through the CLI prints
`Hata: Boş ifade girilemez.` (`calculator.py:349`) instead of simply re-prompting. Pressing Enter
in an interactive REPL is not an error, and the trailing period is also the only error message in
the file with one.

**5. Two user-expectation gaps for a Turkish-language calculator.** `5 ^ 3` → `Geçersiz karakter:
'^'`, although `^` is the power operator on most calculator keypads; and `2,5` → `Geçersiz
karakter: ','`, although the decimal comma is standard in Turkish. Neither is wrong per the
documented grammar, but the UI promises `Hesap Makinesi` and then rejects local number formatting.
Cheap fixes: accept `^` as an alias for `**` in `tokenize`, and normalise `,`→`.` between digits.

### P2 — Design and type-modelling nits

**6. The token/RPN protocol is under-typed.** `Token.value: str | float` forces `str(token.value)`
casts at `calculator.py:264, 275, 280`; `to_rpn` returns `list[str | float]` and `eval_rpn(rpn:
list)` re-discovers the meaning of each entry with `isinstance(token, float)` (line 302). One
`Token(TokenType.NUMBER, 1)` (int) anywhere would silently reclassify a number as an operator.
A `float | _Operator` alias, or a `dict[TokenType, ...]`, would make that impossible.

**7. Three sources of truth for grammar.** The tokenizer decides what may follow what
(`calculator.py:110`), `_validate_tokens` re-encodes it in `allowed_predecessors`, and
`to_rpn`/`eval_rpn` re-check it again. That is defensible defence-in-depth for a parser, but it is
also the reason for the unreachable branch at line 206 (the only uncovered line in the module) and
for the duplicated paren-balance logic (lines 171-179 vs 266-291). One table driving both
validation and the shunting-yard loop would remove ~30 lines and the whole class of drift.

**8. Dead/redundant code.** `i == 0 or not tokens` (line 110) — after `expr.strip()`, `i == 0`
implies `tokens` is empty, so the clause can never fire on its own. `except ArithmeticError` in
`main()` (line 382) is unreachable: `_checked`/`_check_power` convert every `OverflowError` and
`ZeroDivisionError` to `ValueError` before it can reach the loop.

**9. `_check_power` doesn't finish the job.** `_checked` (`calculator.py:65`) exists to reject
non-finite results, but `_check_power` returns `a ** b` directly (line 87) and relies on CPython
raising `OverflowError` for float overflow. That holds today; `return _checked(result)` costs
nothing and keeps the invariant local instead of depending on `float.__pow__`'s behaviour.

**10. A new `Calculator()` per arithmetic operation.** `OPERATORS` lambdas each construct an
object (`calculator.py:213-216`). Harmless but pointless; a module-level instance, or dropping
the wrapper class altogether (it adds nothing over `operator.add` etc. and has only 4 trivial
methods), would be simpler.

**11. `TokenType(str, Enum)`** should be `StrEnum` at the declared `target-version = "py311"`
(ruff flags `UP042`).

### P3 — Repo hygiene (biggest gap relative to the code quality)

**12. The project cannot be installed.** `pyproject.toml` has only `[tool.*]` tables — no
`[build-system]`, no `[project]`, no `requires-python`. `pip install .` fails with "Getting
requirements to build wheel did not run successfully", and nothing declares that the code needs
Python ≥ 3.10 (`str | float`). PR #1 was titled "…add project config", so this looks like an
unfinished intention rather than a decision.

**13. No CI, so the pinned ruff rule set (`pyproject.toml:16`) is unenforced.** `select = [...]`
does make *rules* reproducible, but nothing runs it; with unpinned dev dependencies
(`README.md:52`) results still drift with ruff/mypy/pytest releases. The 76-test suite is fast
enough (0.3 s) to run on every push.

**14. No LICENSE. No `description` on the repo.** Fine for a personal project, but it means the
code is "all rights reserved" by default.

**15. README drift.** `README.md:54` claims **65 tests** (actual: 76 — 51 + 8 + 17);
`README.md:73` says "two tests assert on that exact English string" (actual: 3 —
`test_calculator.py:40`, `:205`, `test_strict_syntax.py:145`). The examples table, the error list
and the "known limitations" section are accurate — I executed all 8 example rows and they match.

**16. Formatting/whitespace.** `ruff format --check` would reformat all 4 Python files, and 48
lines carry trailing whitespace (`calculator.py:51,56,61,74,95,98,102,154,160,249,251,288,293,300,
324,327,333,351,353,356,359,395`; 27 in `test_strict_syntax.py`). Also `calculator.py:55` raises
inside `except` without `from None` (ruff `B904`), unlike the other handlers — so a traceback there
would show the `float()` failure as context.

**17. History and branch housekeeping.** `main` is one squashed commit, so the reasoning in the
three merged PRs is the only record of intent; the author's `arena/*` branches from PRs #1–#3 are
still on the remote.

### Testing gaps

Coverage is 96 % and the missing lines are precisely the CLI's failure surface:
`main()`'s `except (ValueError, ArithmeticError)` (382-383), `KeyboardInterrupt` (384-386),
`EOFError` (387-388), and the `__main__` guard call (394). I exercised the `KeyboardInterrupt`
path manually and it works (prints `Çıkılıyor...` then `Güle güle!`), but nothing pins it.

Other observations:

- Error-message assertions are spread over three files and match Turkish substrings with
  `pytest.raises(match=...)`. A single `ERRORS` catalogue (or an `ErrorKind` enum with one
  message table) would make message changes a one-file edit instead of the "coordinated edit" the
  README warns about.
- No oracle-based tests. A differential test against `eval()` on float-only generated expressions
  is ~20 lines, runs in milliseconds on a few thousand cases, and is what caught nothing here —
  i.e. it is cheap insurance that would catch a future precedence regression immediately. I ran
  28,000 such cases with zero mismatches, which is the strongest evidence in this review that the
  core is right.
- `test_calculator.py:12` uses `setup_method` + `self.calc` rather than a fixture; `Calculator`
  methods are so trivial that those 5 test classes mostly restate the implementation.
- `mypy --strict` reports 69 errors, nearly all missing annotations in test files — so the
  project's "clean mypy" claim is true only for the default profile.

## Recommended order of work

1. **Harden `eval_rpn` dispatch** (finding 1) and add the last-token check (finding 2) — ~10 lines,
   removes the only contract break and the vaguest error message.
2. **Make the project installable** (12): `[build-system]`, `[project]` with
   `requires-python = ">=3.11"`, and a `[project.scripts]` entry point instead of relying on
   `python calculator.py`.
3. **Add a CI workflow** (13): ruff check + format, mypy, pytest with coverage gate.
4. **Fix README counts + the `-0` display + blank-line handling** (3, 4, 15) — this is the whole
   user-visible delta.
5. **Add 4 CLI tests** for the uncovered `except`/`KeyboardInterrupt`/`EOFError` branches (they
   already work; they just aren't pinned).
6. Optional polish: `^` alias and comma decimal (5), `StrEnum` (11), drop `Calculator` (10),
   `ruff format` + trailing whitespace (16), delete the stale `arena/*` branches (17).

---

*Review artifacts: `.venv/` was created for tooling and is git-ignored; the `CODE_REVIEW.md` file
itself is not part of the project and can be deleted. No source files were modified.*
