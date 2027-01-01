"""JS/Python differential parity check for the web engine.

Runs every expression in ``parity-corpus.json`` through both the Python
engine (``faridasadov_calculator.CalculatorSession`` with engineering
prefixes enabled, matching the web port's always-on prefixes) and the
JavaScript engine (``web/js/engine.js`` via ``parity-runner.mjs``), then
compares the outcomes:

* strings must match exactly,
* numbers must agree within a relative tolerance (Python Decimal keeps 50
  significant digits while the JS port keeps exact BigInts / binary64
  floats, so bit-for-bit equality is not expected for huge values),
* errors must carry the same error code, and a JS ``CalcError`` must never
  leak a raw ``TypeError``/``RangeError``.

Documented divergences live in ``KNOWN_DIVERGENCES`` below; anything else
that differs is a failure. Two classes are recorded: JS-only error codes
(mostly the number model: no Decimal fallback beyond binary64/BigInt) and
JS-only *values*, where the port's exact BigInt integer arithmetic
deliberately supersedes Python's rounded 50-digit Decimal results (for
example ``171! % 7``). Run from the repository root:

    python3 web/tests/parity_check.py

Requires `node` on PATH and the Python dependencies of
``faridasadov_calculator`` (``pip install -e ".[test]"``).
"""

from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal, localcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CORPUS_PATH = Path(__file__).with_name("parity-corpus.json")
RUNNER_PATH = Path(__file__).with_name("parity-runner.mjs")
REL_TOL = Decimal("1e-12")

# Expressions whose JS behaviour intentionally differs from Python. Each entry
# documents the expected JS outcome and why the difference is accepted. Two
# shapes are supported:
#
#   * ``js_error``  — JS must raise this CalcError code (Python may return a
#     value or a different error). Most stem from the JS number model, which
#     has no Decimal fallback beyond binary64/BigInt.
#   * ``js_value`` / ``js_kind`` — JS must return this exact value text (and
#     optionally kind). Used where JS's exact BigInt integer arithmetic
#     intentionally supersedes Python's 50-digit Decimal rounding.
KNOWN_DIVERGENCES: dict[str, dict[str, str]] = {
    "0x": {
        "js_error": "invalid_number",
        "reason": "JS reports the malformed prefixed literal itself instead "
        "of Python's unknown_name for the trailing letter",
    },
    "0b2": {
        "js_error": "invalid_number",
        "reason": "JS reports the malformed prefixed literal itself instead "
        "of Python's unknown_name for the trailing letter",
    },
    "0o8": {
        "js_error": "invalid_number",
        "reason": "JS reports the malformed prefixed literal itself instead "
        "of Python's unknown_name for the trailing letter",
    },
    "0b102": {
        "js_error": "invalid_number",
        "reason": "JS includes the invalid binary digit in the literal "
        "instead of Python's missing_operator after 0b10",
    },
    "2**1000!": {
        "js_error": "overflow",
        "reason": "Python charges a resource_limit work budget for the "
        "huge exponent; the JS result-size cap reports overflow before "
        "allocating",
    },
    "sin(171!)": {
        "js_error": "trig_precision",
        "reason": "Python reduces the angle in Decimal precision; the JS "
        "binary64 angle has lost all precision at this magnitude",
    },
    "cos(171!)": {
        "js_error": "trig_precision",
        "reason": "Python reduces the angle in Decimal precision; the JS "
        "binary64 angle has lost all precision at this magnitude",
    },
    "1e308 * 10": {
        "js_error": "overflow",
        "reason": "Python falls back to Decimal beyond binary64; the JS "
        "float path reports overflow (see web/README.md)",
    },
    "1e-400": {
        "js_error": "underflow",
        "reason": "Python keeps the subnormal Decimal value; the JS float "
        "path reports underflow for a value below binary64's range",
    },
    "10**400": {
        "js_error": "overflow",
        "reason": "Python falls back to Decimal beyond binary64; the JS "
        "float path reports overflow (see web/README.md)",
    },
    "sqrt(10000!)": {
        "js_error": "overflow",
        "reason": "Python falls back to Decimal beyond binary64; the JS "
        "result cannot be represented as a finite number",
    },
    "1e999999999": {
        "js_error": "overflow",
        "reason": "Python falls back to an unbounded Decimal; the JS literal "
        "path reconstructs exact BigInts only up to the 1,000,000-bit result "
        "cap and reports overflow beyond it",
    },
    "171! % 7": {
        "js_value": "0",
        "js_kind": "bigint",
        "reason": "JS keeps exact BigInt integer arithmetic; Python's 50-digit "
        "Decimal rounding makes 171! inexact, so its modulo is wrong",
    },
    "171! % 11": {
        "js_value": "0",
        "js_kind": "bigint",
        "reason": "JS keeps exact BigInt integer arithmetic; Python's 50-digit "
        "Decimal rounding makes 171! inexact, so its modulo is wrong",
    },
}


def run_js(cases: list[dict]) -> list[dict]:
    """Run every case through the JS engine in one node process."""
    payload = "\n".join(json.dumps(case, ensure_ascii=False) for case in cases)
    try:
        proc = subprocess.run(
            ["node", str(RUNNER_PATH)],
            input=payload + "\n",
            capture_output=True,
            text=True,
            timeout=120,
            cwd=ROOT,
            check=False,
        )
    except FileNotFoundError:
        raise RuntimeError("node bulunamadı; PATH üzerinde node gerekli") from None
    if proc.returncode != 0:
        raise RuntimeError(f"node koşucusu başarısız:\n{proc.stderr}")
    results = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    if len(results) != len(cases):
        raise RuntimeError(
            f"JS koşucusu {len(results)} sonuç döndürdü, {len(cases)} bekleniyordu"
        )
    return results


def run_python(case: dict) -> tuple[str, object]:
    """Run one case through a fresh Python session with prefixes on."""
    from faridasadov_calculator import CalculatorError, CalculatorSession

    session = CalculatorSession(
        angle_unit=case.get("angleUnit", "radians"),
        unit_prefixes=True,
    )
    for setup_expr in case.get("setup", []):
        session.evaluate(setup_expr)
    try:
        return "value", session.evaluate(case["expr"])
    except CalculatorError as error:
        return "error", error.code
    except Exception as error:  # noqa: BLE001 - reported as a harness failure
        return "crash", f"{type(error).__name__}: {error}"


def python_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    return Decimal(value)  # int


def js_decimal(result: dict) -> Decimal:
    if result["kind"] == "bigint":
        return Decimal(result["digits"])
    return Decimal(result["text"])


def numbers_close(expected: Decimal, actual: Decimal) -> bool:
    if expected == actual:
        return True
    with localcontext() as context:
        context.prec = 80
        diff = abs(expected - actual)
        scale = max(Decimal(1), abs(expected), abs(actual))
        return diff <= scale * REL_TOL


def compare(case: dict, py_result: tuple[str, object], js_result: dict) -> str | None:
    """Return a failure description, or None when the engines agree."""
    expr = case["expr"]
    py_status, py_value = py_result

    if expr in KNOWN_DIVERGENCES and not case.get("setup"):
        divergence = KNOWN_DIVERGENCES[expr]
        if "js_error" in divergence:
            if (
                js_result["status"] == "error"
                and js_result.get("code") == divergence["js_error"]
            ):
                return None
            return (
                f"bilinen sapma ({divergence['reason']}): beklenen JS "
                f"hatası {divergence['js_error']}, gelen {js_result}"
            )
        # Değer sapması: beklenen JS değeri (text + isteğe bağlı kind).
        if (
            js_result["status"] == "value"
            and js_result.get("text") == divergence["js_value"]
            and js_result.get("kind") == divergence.get("js_kind")
        ):
            return None
        return (
            f"bilinen sapma ({divergence['reason']}): beklenen JS "
            f"değeri {divergence['js_value']!r}/{divergence.get('js_kind')}, "
            f"gelen {js_result}"
        )

    if py_status == "crash":
        return f"Python motoru çöktü: {py_value}"
    if py_status == "error":
        if js_result["status"] == "error" and js_result.get("code") == py_value:
            return None
        return f"Python hatası {py_value!r}, JS sonucu {js_result}"
    if js_result["status"] != "value":
        return f"Python değeri {py_value!r}, JS sonucu {js_result}"
    if isinstance(py_value, str):
        if js_result["kind"] == "string" and js_result["text"] == py_value:
            return None
        return f"Python dizgisi {py_value!r}, JS sonucu {js_result}"
    if js_result["kind"] not in ("number", "bigint"):
        return f"Python değeri {py_value!r}, JS türü {js_result['kind']}"
    if numbers_close(python_decimal(py_value), js_decimal(js_result)):
        return None
    return f"Python değeri {py_value!r}, JS sonucu {js_result['text']!r}"


def main() -> int:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    js_results = run_js(corpus)

    failures: list[str] = []
    known = 0
    for case, js_result in zip(corpus, js_results, strict=True):
        try:
            py_result = run_python(case)
        except Exception as error:  # noqa: BLE001 - setup failures count too
            failures.append(f"{case['expr']!r}: Python kurulumu çöktü: {error}")
            continue
        divergence = compare(case, py_result, js_result)
        if divergence is None:
            if case["expr"] in KNOWN_DIVERGENCES and not case.get("setup"):
                known += 1
            continue
        failures.append(f"{case['expr']!r}: {divergence}")

    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    print(
        f"parite: {len(corpus)} ifade, {len(corpus) - len(failures)} uyumlu "
        f"({known} bilinen sapma), {len(failures)} uyumsuz"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
