"""Differential tests against mpmath, an independent reference implementation.

The calculator never imports mpmath, so every expected value here comes from
a separately written arbitrary-precision library:

* Decimal mode (the project's own Taylor/Chudnovsky code) is compared with
  mpmath at a working precision derived from the literal's magnitude, so the
  reference parses the input exactly and reduces large angles without loss.
  The tokenizer parses literals as exact Decimals (no float round-trip), so
  both sides see the same input as long as it fits the precision. The
  tolerance is ``10^-(precision - 5)`` scaled by the result magnitude.
* Complex mode (a binary64 stack over cmath) is compared with mpmath
  principal values rounded to binary64. Arithmetic steps run through
  Python's own complex operators on both sides, so only the transcendental
  functions and the expression wiring differ between the two sides.
* Boundary values — the 2..1000 precision range, the Decimal exponent
  range, the binary64 angle cutoff at 2**54, poles, and subnormal
  literals — are pinned against references that confirm the value really
  lies on that side of the line.

One convention split is asserted explicitly: for real arguments greater
than 1 the C99 Annex G rule implemented by Python's cmath returns the
complex conjugate of the value mpmath (and Wolfram) report for asin/acos.
Both conventions agree everywhere else, and each side is asserted where it
applies.

The randomised cases use fixed seeds so failures are reproducible, in the
same spirit as ``test_oracle.py`` (which differentially tests plain float
arithmetic against CPython's own operators).
"""

import math
import random
import sys
from decimal import Decimal
from typing import Any, Callable, TypeAlias

import mpmath as mp
import pytest

from faridasadov_calculator import (
    CalculatorError,
    evaluate_complex,
    evaluate_expression,
    evaluate_for_display,
)
from faridasadov_calculator.number import (
    DECIMAL_CONTEXT,
    MAX_DECIMAL_PRECISION,
    MIN_DECIMAL_PRECISION,
)

_SEED_TRIG = 20261211
_SEED_INVERSE = 20261212
_SEED_FLOAT = 20261213
_SEED_COMPLEX = 20261214
_PRECISION = 50
# mpmath working digits for binary64 comparisons; comfortably above the
# 53-bit significand so rounding to binary64 is the only truncation.
_BINARY64_DIGITS = 60


def _mp_reference(fn: Callable[..., object], literal: str, digits: int = 60) -> Decimal:
    """Evaluate ``fn`` on a decimal literal with mpmath at high precision.

    The working precision must cover both an exact parse of the literal
    (its adjusted exponent plus mantissa) and reduction of large angles, so
    it is derived from the literal's magnitude plus the requested digits.
    """
    adjusted = Decimal(literal).adjusted()
    work = max(digits, adjusted) + digits + 40
    with mp.workdps(work):
        return Decimal(mp.nstr(fn(mp.mpf(literal)), digits + 10))


def _assert_decimal_close(
    actual: float | Decimal, expected: Decimal, *, precision: int = _PRECISION
) -> None:
    """Assert ``actual`` agrees with ``expected`` to precision-5 digits."""
    assert isinstance(actual, Decimal), f"expected Decimal, got {type(actual)}"
    tolerance = Decimal(1).scaleb(-(precision - 5)) * (1 + abs(expected))
    difference = abs(actual - expected)
    assert difference <= tolerance, (
        f"{actual} != {expected} (difference {difference}, tolerance {tolerance})"
    )


# ---------------------------------------------------------------------------
# High-precision trigonometry in Decimal mode.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["sin", "cos", "tan"])
@pytest.mark.parametrize(
    "literal",
    [
        "0",
        "0.5",
        "-3.25",
        "123.456789",
        "1000.125",
        "-98765.4321",
        "1e10",
        "1e30",
        "1e100",
        "1e400",
        "1e2000",
        # Regression: a huge short-digit angle must not be mistaken for an
        # exact multiple of the rounded pi (it used to snap to sin=0).
        "2e54",
        "-70.5753e53",
    ],
)
def test_decimal_direct_trig_matches_mpmath(name: str, literal: str) -> None:
    """Decimal sin/cos/tan match mpmath, including huge-range-reduced angles."""
    if name == "tan":
        with mp.workdps(max(60, Decimal(literal).adjusted()) + 100):
            cosine = abs(float(mp.cos(mp.mpf(literal))))
        if cosine < 1e-6:
            pytest.skip(f"reference is within 1e-6 of a tangent pole for {literal}")
    actual = evaluate_expression(f"{name}({literal})", precision=_PRECISION)
    _assert_decimal_close(actual, _mp_reference(getattr(mp, name), literal))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "literal"),
    [
        ("asin", "0.5"),
        ("asin", "-0.75"),
        ("asin", "0.1234567890123"),
        ("asin", "1"),
        ("asin", "-1"),
        ("asin", "0.9999999999"),
        # Values one ulp from the domain edge: ``1 - a*a`` and ``pi/2 - asin``
        # used to cancel away most of the requested precision here.
        ("asin", "0.99999999999999999999999999"),
        ("asin", "-0.99999999999999999999999999"),
        ("asin", "0.999999999999999999999999999999999999999999999999"),
        ("asin", "-0.999999999999999999999999999999999999999999999999"),
        ("acos", "0.5"),
        ("acos", "-0.75"),
        ("acos", "0.1234567890123"),
        ("acos", "1"),
        ("acos", "-1"),
        ("acos", "0.9999999999"),
        ("acos", "0.99999999999999999999999999"),
        ("acos", "-0.99999999999999999999999999"),
        ("acos", "0.999999999999999999999999999999999999999999999999"),
        ("acos", "-0.999999999999999999999999999999999999999999999999"),
        ("atan", "0.5"),
        ("atan", "-0.75"),
        ("atan", "1"),
        ("atan", "-1"),
        ("atan", "1e300"),
        ("atan", "-1e300"),
    ],
)
def test_decimal_inverse_trig_matches_mpmath(name: str, literal: str) -> None:
    """Decimal asin/acos/atan match mpmath across the domain and to ±1."""
    actual = evaluate_expression(f"{name}({literal})", precision=_PRECISION)
    _assert_decimal_close(actual, _mp_reference(getattr(mp, name), literal))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("y", "x"),
    [
        ("1", "2"),
        ("-3.5", "0.5"),
        ("5", "-5"),
        ("-1", "-1"),
        ("2.5", "0"),
        ("-2.5", "0"),
        ("0", "-7"),
        ("0", "7"),
        ("0", "0"),
        ("-0", "-3"),
        ("1e10", "-1e10"),
    ],
)
def test_decimal_atan2_matches_mpmath(y: str, x: str) -> None:
    """Decimal atan2 matches mpmath in every quadrant and on both axes."""
    actual = evaluate_expression(f"atan2({y}, {x})", precision=_PRECISION)
    with mp.workdps(120):
        expected = Decimal(mp.nstr(mp.atan2(mp.mpf(y), mp.mpf(x)), 60))
    _assert_decimal_close(actual, expected)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["sin", "cos", "tan"])
@pytest.mark.parametrize(
    "degrees",
    [
        "30",
        "45",
        "60",
        "90",
        "180",
        "270",
        "360",
        "12.5",
        "-270",
        "400",
        "89.99999999999999999999",
        "90.00000000000000000001",
    ],
)
def test_decimal_degree_trig_matches_mpmath(name: str, degrees: str) -> None:
    """Degree-mode conversion and trig match mpmath (radians via true pi)."""
    if name == "tan" and abs(Decimal(degrees) % 180) == 90:
        # A pole is a property of the original degree value, not of a
        # rounded intermediate in radians. Nearby angles must stay finite.
        with pytest.raises(CalculatorError) as exc:
            evaluate_expression(
                f"tan({degrees})", angle_unit="degrees", precision=_PRECISION
            )
        assert exc.value.code == "tan_pole"
        return
    actual = evaluate_expression(
        f"{name}({degrees})", angle_unit="degrees", precision=_PRECISION
    )
    with mp.workdps(120):
        radians = mp.pi * mp.mpf(degrees) / 180
        expected = Decimal(mp.nstr(getattr(mp, name)(radians), 60))
    _assert_decimal_close(actual, expected)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "literal"),
    [
        ("asin", "0.5"),
        ("acos", "0.5"),
        ("atan", "1"),
        ("atan", "2"),
        ("atan", "-0.5"),
    ],
)
def test_decimal_inverse_trig_in_degrees_matches_mpmath(
    name: str, literal: str
) -> None:
    """Inverse trig in degrees converts with the high-precision pi."""
    actual = evaluate_expression(
        f"{name}({literal})", angle_unit="degrees", precision=_PRECISION
    )
    with mp.workdps(120):
        radians = getattr(mp, name)(mp.mpf(literal))
        expected = Decimal(mp.nstr(radians * 180 / mp.pi, 60))
    _assert_decimal_close(actual, expected)  # type: ignore[arg-type]


def test_random_decimal_trig_matches_mpmath() -> None:
    """Seeded random angles across twelve decades match mpmath.

    Tangents whose reference cosine is below 1e-6 are skipped: near a pole
    the reduced-argument conditioning amplifies last-bit differences far
    beyond the tolerance, and the poles themselves are pinned by dedicated
    landmark tests.
    """
    rng = random.Random(_SEED_TRIG)
    tested = skipped = 0
    for _ in range(70):
        mantissa = round(rng.uniform(-100, 100), 6) or 1.0
        exponent = rng.randint(-8, 100)
        literal = f"{mantissa}e{exponent}"
        work = max(60, Decimal(literal).adjusted()) + 100
        with mp.workdps(work):
            value = mp.mpf(literal)
            sine = Decimal(mp.nstr(mp.sin(value), 60))
            cosine = Decimal(mp.nstr(mp.cos(value), 60))
            tangent = Decimal(mp.nstr(mp.tan(value), 60))
            cosine_magnitude = abs(float(mp.cos(value)))
        for name, reference in (("sin", sine), ("cos", cosine), ("tan", tangent)):
            if name == "tan" and cosine_magnitude < 1e-6:
                skipped += 1
                continue
            actual = evaluate_expression(f"{name}({literal})", precision=_PRECISION)
            _assert_decimal_close(actual, reference)  # type: ignore[arg-type]
            tested += 1
    assert tested >= 150, f"only {tested} random comparisons ran"
    assert skipped < 60, f"too many near-pole skips ({skipped})"


def test_random_decimal_inverse_trig_matches_mpmath() -> None:
    """Seeded random inverse-trig inputs match mpmath."""
    rng = random.Random(_SEED_INVERSE)
    tested = 0
    for _ in range(60):
        unit = round(rng.uniform(-1, 1), 12)
        big = round(rng.uniform(-1e30, 1e30), 6)
        y_literal = repr(unit)
        x_literal = repr(round(rng.uniform(-5, 5), 6))
        for name, literal in (
            ("asin", y_literal),
            ("acos", y_literal),
            ("atan", repr(big)),
        ):
            actual = evaluate_expression(f"{name}({literal})", precision=_PRECISION)
            _assert_decimal_close(actual, _mp_reference(getattr(mp, name), literal))  # type: ignore[arg-type]
            tested += 1
        actual = evaluate_expression(
            f"atan2({y_literal}, {x_literal})", precision=_PRECISION
        )
        with mp.workdps(120):
            expected = Decimal(
                mp.nstr(mp.atan2(mp.mpf(y_literal), mp.mpf(x_literal)), 60)
            )
        _assert_decimal_close(actual, expected)  # type: ignore[arg-type]
        tested += 1
    assert tested >= 200


# ---------------------------------------------------------------------------
# Logs, exponentials and roots at high precision.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "reference"),
    [
        ("ln(2)", mp.log),
        ("ln(1e-100)", mp.log),
        ("ln(1e60)", mp.log),
        ("log(2)", mp.log10),
        ("log(1e60)", mp.log10),
        ("log2(1e60)", lambda value: mp.log(value) / mp.log(2)),
        ("exp(1)", mp.exp),
        ("exp(-40)", mp.exp),
        ("exp(1e6)", mp.exp),
        ("sqrt(2)", mp.sqrt),
        ("sqrt(1e60)", mp.sqrt),
        ("cbrt(2)", mp.cbrt),
        # Real cube root: mpmath's root() would return the principal
        # complex value for negative input, so take it via sign·|x|^(1/3).
        ("cbrt(-27)", lambda value: mp.sign(value) * (abs(value) ** (mp.mpf(1) / 3))),
    ],
)
def test_decimal_exp_log_root_matches_mpmath(
    expression: str, reference: Callable[..., object]
) -> None:
    """Decimal exp/log/root results match mpmath at 50 significant digits."""
    literal = expression[expression.index("(") + 1 : expression.index(")")]
    actual = evaluate_expression(expression, precision=_PRECISION)
    _assert_decimal_close(actual, _mp_reference(reference, literal))  # type: ignore[arg-type]


def test_decimal_exponent_range_boundaries_match_references() -> None:
    """Literals and results hug the documented Decimal exponent range."""
    # A literal one step inside Emin is accepted and its log matches mpmath.
    actual = evaluate_expression("ln(1e-999999999)", precision=_PRECISION)
    with mp.workdps(80):
        expected = Decimal(mp.nstr(mp.log(mp.mpf("1e-999999999")), 60))
    _assert_decimal_close(actual, expected)  # type: ignore[arg-type]
    # One step past Emin is rejected before any arithmetic runs.
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("ln(1e-1000000000)", precision=_PRECISION)
    assert exc.value.code == "underflow"
    # Largest accepted literal (adjusted == Emax) and one step past it.
    assert evaluate_expression("9.9e999999999") == Decimal("9.9E+999999999")
    assert evaluate_expression("1e-999999999") == Decimal("1E-999999999")
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("1e1000000000")
    assert exc.value.code == "overflow"
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("1e-1000000000")
    assert exc.value.code == "underflow"
    # exp(1e6) fits the exponent range and matches mpmath.
    _assert_decimal_close(
        evaluate_expression("exp(1e6)", precision=_PRECISION),  # type: ignore[arg-type]
        _mp_reference(mp.exp, "1e6"),
    )
    # exp(1e10) overflows, and the reference confirms the true exponent is
    # genuinely beyond Decimal's Emax rather than a premature refusal.
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("exp(1e10)", precision=_PRECISION)
    assert exc.value.code == "overflow"
    with mp.workdps(50):
        true_exponent = int(mp.floor(mp.log10(mp.exp(mp.mpf("1e10")))))
    assert true_exponent > DECIMAL_CONTEXT.Emax


# ---------------------------------------------------------------------------
# Precision bounds.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        # Correctly rounded to the minimum precision; mpmath agrees at the
        # same significant-digit count (inputs are exact at2 binary digits).
        ("sin(0.5)", "0.48"),
        ("cos(1.5)", "0.071"),
        ("tan(0.5)", "0.55"),
        ("sqrt(2)", "1.4"),
        ("pi", "3.1"),
        ("atan(0.5)", "0.46"),
    ],
)
def test_minimum_precision_matches_reference(expression: str, expected: str) -> None:
    """At precision=2 the calculator matches correctly rounded references."""
    actual = evaluate_expression(expression, precision=MIN_DECIMAL_PRECISION)
    assert actual == Decimal(expected)
    # Cross-check the hardcoded value against mpmath at the same digit count.
    with mp.workdps(2):
        if expression == "pi":
            reference = mp.pi
        elif expression == "sqrt(2)":
            reference = mp.sqrt(2)
        else:
            name, argument = expression.split("(")
            reference = getattr(mp, name)(mp.mpf(argument.rstrip(")")))
    assert Decimal(mp.nstr(reference, 2)) == Decimal(expected)


def test_maximum_precision_matches_mpmath() -> None:
    """At precision=1000 sin and pi agree with mpmath to 995+ digits."""
    actual_sin = evaluate_expression("sin(0.5)", precision=MAX_DECIMAL_PRECISION)
    actual_pi = evaluate_expression("pi", precision=MAX_DECIMAL_PRECISION)
    with mp.workdps(1060):
        expected_sin = Decimal(mp.nstr(mp.sin(mp.mpf("0.5")), 1000))
        expected_pi = Decimal(mp.nstr(mp.pi, 1000))
    _assert_decimal_close(actual_sin, expected_sin, precision=MAX_DECIMAL_PRECISION)  # type: ignore[arg-type]
    _assert_decimal_close(actual_pi, expected_pi, precision=MAX_DECIMAL_PRECISION)  # type: ignore[arg-type]


def test_decimal_trig_work_precision_boundary_matches_mpmath() -> None:
    """The guarded Taylor workspace's exact upper bound, and one past it."""
    # work = precision + adjusted + 12 = 2064 = MAX_DECIMAL_PRECISION*2+64
    # for adjusted=2002: accepted, and still matches mpmath.
    actual = evaluate_expression("sin(1e2002)", precision=_PRECISION)
    _assert_decimal_close(actual, _mp_reference(mp.sin, "1e2002"))  # type: ignore[arg-type]
    # One exponent past the cap refuses to fabricate a result.
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("sin(1e2003)", precision=_PRECISION)
    assert exc.value.code == "trig_precision"


# ---------------------------------------------------------------------------
# Exact landmarks: closed forms and pi multiples.
# ---------------------------------------------------------------------------


def test_decimal_pi_multiple_landmarks_match_closed_forms() -> None:
    """Exact multiples of the rounded pi snap to their closed forms."""
    assert evaluate_expression("sin(pi)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("cos(pi)", precision=_PRECISION) == Decimal(-1)
    assert evaluate_expression("sin(pi/2)", precision=_PRECISION) == Decimal(1)
    assert evaluate_expression("cos(pi/2)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("tan(pi)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("sin(2*pi)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("sin(4*pi)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("sin(-2*pi)", precision=_PRECISION) == Decimal(0)
    assert evaluate_expression("sin(1e10*pi)", precision=_PRECISION) == Decimal(0)
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("tan(pi/2)", precision=_PRECISION)
    assert exc.value.code == "tan_pole"
    # Known exact values via identities the snap does not cover. The
    # rounded-pi input contributes below 1e-51, so the closed forms hold
    # well inside the tolerance.
    _assert_decimal_close(
        evaluate_expression("sin(pi/6)", precision=_PRECISION),  # type: ignore[arg-type]
        Decimal("0.5"),
    )
    with mp.workdps(120):
        quarter_turn = Decimal(mp.nstr(mp.pi / 4, 60))
    _assert_decimal_close(
        evaluate_expression("atan(1)", precision=_PRECISION),  # type: ignore[arg-type]
        quarter_turn,
    )


def test_display_landmarks_match_truth() -> None:
    """Display mode snaps exact roots and poles to the true values."""
    assert evaluate_for_display("sin(180)", angle_unit="degrees") == 0.0
    assert evaluate_for_display("cos(pi/2)") == 0.0
    with pytest.raises(CalculatorError) as exc:
        evaluate_for_display("tan(90)", angle_unit="degrees")
    assert exc.value.code == "tan_pole"
    # Regression: at low precision a huge non-multiple must not snap onto
    # a coarse pi product (sin(1234567) used to display as exact 0).
    value = evaluate_for_display("sin(1234567)", precision=MIN_DECIMAL_PRECISION)
    with mp.workdps(30):
        expected = Decimal(mp.nstr(mp.sin(mp.mpf(1200000)), MIN_DECIMAL_PRECISION))
    assert value == expected == Decimal("-0.42")


# ---------------------------------------------------------------------------
# Binary64 mode: float trigonometry and the angle cutoff.
# ---------------------------------------------------------------------------


def _binary64_tolerance(angle: float) -> float:
    """Tolerance for float trig: tight for small angles, proportional beyond.

    Argument reduction quality for huge binary64 angles is libm-specific,
    so the allowance grows with the angle (the naive-reduction signature).
    The Decimal tests above prove the algorithmic accuracy tightly at these
    magnitudes; this side proves the float path passes angles through
    intact and calls the right function.
    """
    return 1e-12 + 1e-16 * abs(angle)


@pytest.mark.parametrize("name", ["sin", "cos"])
@pytest.mark.parametrize(
    "literal", ["1e4", "1e6", "1e8", "1e10", "1e12", "1e14", "1e16"]
)
def test_float_large_angle_trig_matches_mpmath(name: str, literal: str) -> None:
    """Float sin/cos of huge angles match mpmath within libm bounds."""
    angle = float(literal)
    actual = float(evaluate_expression(f"{name}({literal})"))
    with mp.workdps(_BINARY64_DIGITS):
        expected = float(getattr(mp, name)(mp.mpf(angle)))
    assert math.isfinite(actual)
    assert abs(actual - expected) <= _binary64_tolerance(angle)


def test_float_trig_matches_mpmath() -> None:
    """Seeded random float angles match mpmath within libm bounds."""
    rng = random.Random(_SEED_FLOAT)
    tested = 0
    for _ in range(60):
        angle = rng.uniform(-1000, 1000)
        source = repr(angle)
        with mp.workdps(_BINARY64_DIGITS):
            references = {
                "sin": float(mp.sin(mp.mpf(angle))),
                "cos": float(mp.cos(mp.mpf(angle))),
                "tan": float(mp.tan(mp.mpf(angle))),
                "cosine_magnitude": abs(float(mp.cos(mp.mpf(angle)))),
            }
        for name in ("sin", "cos", "tan"):
            # Near a pole, libm-specific reduction error is amplified by
            # sec^2; the pole itself is covered by the landmark tests.
            if name == "tan" and references["cosine_magnitude"] < 0.5:
                continue
            actual = float(evaluate_expression(f"{name}({source})"))
            assert abs(actual - references[name]) <= _binary64_tolerance(angle)
            tested += 1
    assert tested >= 150


def test_float_tangent_pole_landmark_matches_mpmath() -> None:
    """tan(pi/2) in float mode is the correctly computed huge residue."""
    angle = math.pi / 2
    actual = float(evaluate_expression("tan(pi/2)"))
    with mp.workdps(_BINARY64_DIGITS):
        expected = float(mp.tan(mp.mpf(angle)))
    assert abs(actual - expected) <= 1e-9 * abs(expected)


def test_binary64_angle_cutoff_matches_documented_rule() -> None:
    """Angles whose quadrant binary64 cannot recover are refused."""
    cutoff = 2.0**54  # ulp(cutoff) == 4.0 >= pi, so reduction is impossible
    below = math.nextafter(cutoff, 0.0)
    # Pin the rule itself against an independent statement of it.
    assert math.ulp(cutoff) >= math.pi > math.ulp(below)
    for name in ("sin", "cos", "tan"):
        for angle in (cutoff, -cutoff):
            with pytest.raises(CalculatorError) as exc:
                evaluate_expression(f"{name}({angle!r})")
            assert exc.value.code == "trig_precision"
        # Just below the cutoff the angle is still accepted and correct.
        actual = float(evaluate_expression(f"{name}({below!r})"))
        assert math.isfinite(actual)
        with mp.workdps(_BINARY64_DIGITS):
            expected = float(getattr(mp, name)(mp.mpf(below)))
        assert abs(actual - expected) <= _binary64_tolerance(below)
    # A decade past the cutoff is refused as well.
    with pytest.raises(CalculatorError) as exc:
        evaluate_expression("sin(1e17)")
    assert exc.value.code == "trig_precision"
    # A comfortably small angle on the other side is accepted.
    assert math.isfinite(evaluate_expression("sin(1e16)"))  # type: ignore[arg-type]


def test_float_atan2_huge_ratio_matches_mpmath() -> None:
    """atan2 collapses to pi/2 for extreme ratios, as the reference does."""
    actual = evaluate_expression("atan2(1e300, 1)")
    with mp.workdps(_BINARY64_DIGITS):
        expected = float(mp.atan2(mp.mpf("1e300"), 1))
    assert actual == pytest.approx(expected, rel=1e-15, abs=1e-15)


# ---------------------------------------------------------------------------
# Complex mode.
# ---------------------------------------------------------------------------


def test_complex_landmarks_match_mpmath() -> None:
    """Principal-branch complex values match mpmath rounded to binary64."""
    cases: list[tuple[str, Callable[[], object]]] = [
        ("(1+2i)*(3-4i)", lambda: mp.mpc(1, 2) * mp.mpc(3, -4)),
        ("(1+i)^2", lambda: mp.mpc(1, 1) ** 2),
        ("(1+i)^0.5", lambda: mp.mpc(1, 1) ** mp.mpf("0.5")),
        ("sqrt(-4)", lambda: mp.sqrt(-4)),
        ("sqrt(2i)", lambda: mp.sqrt(mp.mpc(0, 2))),
        ("ln(-1)", lambda: mp.log(-1)),
        ("ln(i)", lambda: mp.log(mp.mpc(0, 1))),
        ("log(-1000)", lambda: mp.log10(-1000)),
        ("exp(pi*i)", lambda: mp.exp(mp.pi * mp.mpc(0, 1))),
        ("exp(1+2i)", lambda: mp.exp(mp.mpc(1, 2))),
        ("sin(1+2i)", lambda: mp.sin(mp.mpc(1, 2))),
        ("cos(3-4i)", lambda: mp.cos(mp.mpc(3, -4))),
        ("tan(0.5i)", lambda: mp.tan(mp.mpc(0, "0.5"))),
        ("asin(2i)", lambda: mp.asin(mp.mpc(0, 2))),
        ("acos(0.5+0.5i)", lambda: mp.acos(mp.mpc("0.5", "0.5"))),
        ("atan(1+3i)", lambda: mp.atan(mp.mpc(1, 3))),
        ("atan(2i)", lambda: mp.atan(mp.mpc(0, 2))),
        ("abs(3-4i)", lambda: mp.mpf(5)),
        ("(2i)^3", lambda: mp.mpc(0, 2) ** 3),
        ("1/(1+i)", lambda: 1 / mp.mpc(1, 1)),
        ("(3+4i)/(1-2i)", lambda: mp.mpc(3, 4) / mp.mpc(1, -2)),
        ("exp(ln(5+12i))", lambda: mp.mpc(5, 12)),
        ("i^i", lambda: mp.mpc(0, 1) ** mp.mpc(0, 1)),
        ("(1+i)/(1-i)", lambda: mp.mpc(1, 1) / mp.mpc(1, -1)),
        # Just off the (1, infinity) cut both conventions agree.
        ("asin(2+0.000000001i)", lambda: mp.asin(mp.mpc(2, "1e-9"))),
        ("asin(2-0.000000001i)", lambda: mp.asin(mp.mpc(2, "-1e-9"))),
        ("acos(2+0.000000001i)", lambda: mp.acos(mp.mpc(2, "1e-9"))),
        ("acos(2-0.000000001i)", lambda: mp.acos(mp.mpc(2, "-1e-9"))),
        # Below the cut the C99 and mpmath conventions agree exactly.
        ("asin(-2)", lambda: mp.asin(mp.mpf(-2))),
        ("acos(-2)", lambda: mp.acos(mp.mpf(-2))),
    ]
    for expression, reference in cases:
        actual = evaluate_complex(expression)
        with mp.workdps(_BINARY64_DIGITS):
            value = reference()
            expected = complex(float(mp.re(value)), float(mp.im(value)))
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), expression


def test_complex_asin_acos_above_cut_follows_c99() -> None:
    """C99 Annex G picks the conjugate of mpmath's value on the (1, inf) cut.

    Python's cmath implements C99: asin(x+0i) for x>1 has a positive
    imaginary part, acos(x+0i) a negative one. mpmath (and Wolfram) report
    the conjugate pair. Both conventions share the magnitude
    ln(x + sqrt(x^2 - 1)), which is what is asserted here, plus the sign
    rule the calculator actually implements.
    """
    argument = 2.0
    with mp.workdps(50):
        magnitude = float(mp.log(mp.mpf(argument) + mp.sqrt(mp.mpf(argument) ** 2 - 1)))
    expected_asin = complex(math.pi / 2, magnitude)
    expected_acos = complex(0.0, -magnitude)
    actual_asin = evaluate_complex("asin(2)")
    actual_acos = evaluate_complex("acos(2)")
    assert actual_asin == pytest.approx(expected_asin, abs=1e-12)
    assert actual_acos == pytest.approx(expected_acos, abs=1e-12)
    # The magnitude is convention-independent; only the sign differs from
    # mpmath, whose real-input rule returns the conjugate.
    with mp.workdps(50):
        mpmath_asin = complex(
            float(mp.re(mp.asin(mp.mpf(argument)))),
            float(mp.im(mp.asin(mp.mpf(argument)))),
        )
    assert abs(actual_asin.imag) == pytest.approx(abs(mpmath_asin.imag), abs=1e-12)
    assert actual_asin.imag == pytest.approx(-mpmath_asin.imag, abs=1e-12)


ComplexTree: TypeAlias = tuple[Any, ...]

_COMPLEX_FUNCTIONS = (
    "sqrt",
    "exp",
    "ln",
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "abs",
    "log",
)

_MP_COMPLEX_FUNCTIONS: dict[str, Callable[..., object]] = {
    "sqrt": mp.sqrt,
    "exp": mp.exp,
    "ln": mp.log,
    "log": mp.log10,
    "sin": mp.sin,
    "cos": mp.cos,
    "tan": mp.tan,
    "asin": mp.asin,
    "acos": mp.acos,
    "atan": mp.atan,
    "abs": lambda value: mp.sqrt(mp.re(value) ** 2 + mp.im(value) ** 2),
}


def _random_complex_tree(rng: random.Random, depth: int = 0) -> ComplexTree:
    """Build a random complex expression tree from fixed seeds."""
    if depth >= 3 or rng.random() < 0.35:
        if rng.random() < 0.4:
            return ("i",)
        leaf = rng.choice(
            [rng.uniform(-50, 50), rng.uniform(-1, 1), rng.uniform(1, 1e6)]
        )
        return ("lit", leaf)
    if rng.random() < 0.3:
        return (
            "fn",
            rng.choice(_COMPLEX_FUNCTIONS),
            _random_complex_tree(rng, depth + 1),
        )
    if rng.random() < 0.25:
        return (
            "pow",
            _random_complex_tree(rng, depth + 1),
            rng.choice([0.5, 2.0, 3.0, -1.0]),
        )
    operator = rng.choice("+-*/")
    return (
        "op",
        operator,
        _random_complex_tree(rng, depth + 1),
        _random_complex_tree(rng, depth + 1),
    )


def _render_complex_tree(tree: ComplexTree) -> str:
    """Render a tree as a fully parenthesized expression string."""
    kind = tree[0]
    if kind == "i":
        return "i"
    if kind == "lit":
        return repr(tree[1])
    if kind == "fn":
        return f"{tree[1]}({_render_complex_tree(tree[2])})"
    if kind == "pow":
        return f"({_render_complex_tree(tree[1])})**{tree[2]!r}"
    return (
        f"({_render_complex_tree(tree[2])} {tree[1]} {_render_complex_tree(tree[3])})"
    )


def _complex_reference(tree: ComplexTree) -> complex | None:
    """Evaluate a tree the way binary64 complex arithmetic would.

    Arithmetic steps use Python's own complex operators, exactly as the
    calculator's stack does, so the two sides differ only in the
    transcendental functions (mpmath versus cmath) and in expression
    wiring. Returns None when the reference is out of scope: a pole, an
    asin/acos branch cut where the conventions differ, or a value that
    cannot be materialised as a finite binary64 below 1e300.
    """
    kind = tree[0]
    if kind == "i":
        return 1j
    if kind == "lit":
        return complex(tree[1])
    if kind == "fn":
        argument = _complex_reference(tree[2])
        if argument is None:
            return None
        name = tree[1]
        if (
            name in ("asin", "acos")
            and argument.imag == 0.0
            and abs(argument.real) >= 1.0
        ):
            return None  # C99/mpmath convention split on the cut
        with mp.workdps(_BINARY64_DIGITS):
            value = _MP_COMPLEX_FUNCTIONS[name](mp.mpc(argument.real, argument.imag))
            return complex(float(mp.re(value)), float(mp.im(value)))
    if kind == "pow":
        base = _complex_reference(tree[1])
        if base is None:
            return None
        with mp.workdps(_BINARY64_DIGITS):
            value = mp.mpc(base.real, base.imag) ** mp.mpf(tree[2])
            return complex(float(mp.re(value)), float(mp.im(value)))
    left = _complex_reference(tree[2])
    right = _complex_reference(tree[3])
    if left is None or right is None:
        return None
    operator = tree[1]
    if operator == "+":
        return left + right
    if operator == "-":
        return left - right
    if operator == "*":
        return left * right
    if right == 0:
        return None
    return left / right


def test_random_complex_matches_mpmath() -> None:
    """Seeded random complex expressions match mpmath's principal values."""
    rng = random.Random(_SEED_COMPLEX)
    tested = skipped = 0
    for _ in range(300):
        tree = _random_complex_tree(rng)
        source = _render_complex_tree(tree)
        try:
            reference = _complex_reference(tree)
        except (ArithmeticError, ValueError):
            reference = None
        if (
            reference is None
            or not math.isfinite(reference.real)
            or not math.isfinite(reference.imag)
            or abs(reference) >= 1e300
        ):
            skipped += 1
            continue
        actual = evaluate_complex(source)
        tolerance = 1e-12 + 1e-12 * abs(reference)
        assert abs(actual - reference) <= tolerance, (
            f"{source}: actual={actual} reference={reference}"
        )
        tested += 1
    assert tested >= 150, f"only {tested} random comparisons ran"
    assert skipped <= 100, f"too many skips ({skipped})"


# ---------------------------------------------------------------------------
# Literal range boundaries in both modes.
# ---------------------------------------------------------------------------


def test_literal_range_boundaries_match_exact_references() -> None:
    """Complex mode is strictly binary64; real mode keeps exact Decimals."""
    largest = sys.float_info.max
    # Complex: the largest finite value is kept, anything past it overflows.
    assert evaluate_complex(f"{largest!r}i") == complex(0.0, largest)
    with pytest.raises(CalculatorError) as exc:
        evaluate_complex("2e308*i")
    assert exc.value.code == "overflow"
    # Subnormals are representable; anything smaller underflows.
    smallest_subnormal = 2.0**-1074
    assert evaluate_complex("5e-324") == complex(smallest_subnormal, 0.0)
    with pytest.raises(CalculatorError) as exc:
        evaluate_complex("1e-324")
    assert exc.value.code == "underflow"
    # Real mode keeps out-of-binary64 values as exact Decimals instead.
    assert evaluate_expression(f"{largest!r}") == float(largest)
    assert evaluate_expression("1.8e308") == Decimal("1.8E+308")
    assert evaluate_expression("5e-324") == Decimal("5E-324")
    assert evaluate_expression("1e-324") == Decimal("1E-324")
    # A denormal input survives the decimal trig path and matches mpmath.
    actual = evaluate_expression("sin(5e-324)")
    _assert_decimal_close(actual, _mp_reference(mp.sin, "5e-324"))  # type: ignore[arg-type]
    _assert_decimal_close(
        evaluate_expression("sin(1e400)", precision=_PRECISION),  # type: ignore[arg-type]
        _mp_reference(mp.sin, "1e400"),
    )
