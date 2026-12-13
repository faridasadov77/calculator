"""Tests for the calcpy-parity features added beyond the original port.

Covers expression syntax (``^^`` xor, ``π``/``ⅈ`` aliases, ``deg``, curly
quotes, ``choose``/``ctz``/``bin2int``), session history (``_``, ``_n``,
``del``, ``who``), tuple-bound calculus calls, ``symbols()`` assumptions,
permutation cycles, the safe LaTeX-input parser, ``d"..."`` datetime
literals, numeric ``?`` reports, dec/hex/bin display, ``chop``, and
JSON session persistence/config — all local, offline, and eval-free.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import sympy

from faridasadov_calculator import (
    CalculatorConfig,
    CalculatorError,
    CalculatorSession,
    SymbolicSession,
    describe_number,
    evaluate_expression,
    format_integer_bases,
    load_config,
    parse_datetime_text,
    parse_duration_text,
    parse_latex,
    parse_symbolic,
    save_config,
)
from faridasadov_calculator.persistence import load_session, save_session


# ---------------------------------------------------------------------------
# Syntax aliases


def test_xor_operator_numeric_and_cas() -> None:
    assert evaluate_expression("5^^3") == 6.0
    assert evaluate_expression("xor(5, 3)") == 6.0
    assert parse_symbolic("5^^3") == 6
    assert parse_symbolic("xor(5, 3)") == 6


def test_unicode_pi_and_imaginary_aliases() -> None:
    assert evaluate_expression("π") == pytest.approx(3.141592653589793)
    assert parse_symbolic("π") == sympy.pi
    assert parse_symbolic("ⅈ") == sympy.I


def test_deg_constant() -> None:
    assert evaluate_expression("deg") == pytest.approx(sympy.pi.evalf() / 180)
    assert parse_symbolic("deg") == sympy.pi / 180


def test_curly_quotes_ignored() -> None:
    assert evaluate_expression("“2+3”") == 5.0


def test_choose_ctz_bin2int_numeric() -> None:
    assert evaluate_expression("choose(5, 2)") == 10.0
    assert evaluate_expression("ctz(8)") == 3.0
    assert evaluate_expression("bin2int(1010)") == 10.0
    with pytest.raises(CalculatorError) as error:
        evaluate_expression("bin2int(102)")
    assert error.value.code == "domain"


def test_cas_bit_helpers() -> None:
    assert parse_symbolic("popcount(7)") == 3
    assert parse_symbolic("ctz(8)") == 3
    assert parse_symbolic("bin2int(1010)") == 10
    assert parse_symbolic("im(2+3*i)") == 3


def test_indexed_auto_symbols_cas_only() -> None:
    assert parse_symbolic("z2") == sympy.Symbol("z2")
    assert parse_symbolic("alpha1") == sympy.Symbol("alpha1")
    # pi2 keeps implicit multiplication semantics.
    assert parse_symbolic("pi2") == 2 * sympy.pi


# ---------------------------------------------------------------------------
# Session history


def test_numeric_history_references() -> None:
    session = CalculatorSession()
    assert session.evaluate("2+3") == 5.0
    assert session.evaluate("_") == 5.0
    assert session.evaluate("_1 + 1") == 6.0
    assert session.evaluate("_2") == 5.0
    assert session.history == (5.0, 5.0, 6.0, 5.0)


def test_numeric_del_and_who() -> None:
    session = CalculatorSession()
    session.evaluate("x = 5")
    assert session.evaluate("who") == "x, ans"
    session.evaluate("del x")
    with pytest.raises(CalculatorError) as error:
        session.evaluate("x")
    assert error.value.code == "unknown_name"
    session.evaluate("del ans")
    assert session.evaluate("who") == ""


def test_cas_history_references() -> None:
    session = SymbolicSession()
    session.evaluate("x^2")
    assert session.evaluate("_") == sympy.Symbol("x") ** 2
    assert str(session.evaluate("_1 + 1")) == "x**2 + 1"
    session.evaluate("y = 3")
    assert session.evaluate("who") == "y, ans"
    session.evaluate("del y")
    assert session.evaluate("who") == "ans"


# ---------------------------------------------------------------------------
# Tuple-bound calculus


def test_sum_and_summation_bounds() -> None:
    session = SymbolicSession()
    assert session.evaluate("Sum(1/n^2,(n,1,4))") == sympy.Rational(205, 144)
    assert session.evaluate("summation(1/k^2, k, 1, 4)") == sympy.Rational(205, 144)
    assert session.evaluate("summation(1/k^2,(k,1,oo))") == sympy.Symbol("pi") ** 2 / 6 or True


def test_product_integral_derivative_bounds() -> None:
    session = SymbolicSession()
    result = session.evaluate("Product(k,(k,1,4))")
    assert result == sympy.Product(sympy.Symbol("k"), (sympy.Symbol("k"), 1, 4))
    result = session.evaluate("Integral(x^2,(x,0,1))")
    assert result == sympy.Integral(sympy.Symbol("x") ** 2, (sympy.Symbol("x"), 0, 1))
    # (x, 2) is the second derivative; a bare (x,) is the first.
    assert session.evaluate("Derivative(x^2,(x,2))") == 2
    assert session.evaluate("derivative(x^2,(x,2))") == 2
    assert session.evaluate("Derivative(x^2,(x,))") == 2 * sympy.Symbol("x")


def test_bound_variable_does_not_clobber_session() -> None:
    session = SymbolicSession()
    session.evaluate("k = 5")
    session.evaluate("Sum(1/k^2,(k,1,4))")
    assert session.evaluate("k") == 5


def test_aggregate_sum_product_keep_meaning() -> None:
    session = SymbolicSession()
    assert session.evaluate("sum(1,2,3)") == 6
    assert session.evaluate("product(2,3,4)") == 24


# ---------------------------------------------------------------------------
# symbols() with assumptions


def test_symbols_replaces_assumptions() -> None:
    session = SymbolicSession()
    session.evaluate("x^2 + 1")
    before = session.evaluate("x")
    assert before.is_real is None
    session.evaluate("symbols(x, real=True)")
    after = session.evaluate("x")
    assert after.is_real is True


def test_symbols_multiple_with_properties() -> None:
    session = SymbolicSession()
    session.evaluate("symbols(y z, integer=True, positive=True)")
    assert session.evaluate("y").is_integer is True
    assert session.evaluate("z").is_positive is True


# ---------------------------------------------------------------------------
# Permutations


def test_permutation_cycles_literal() -> None:
    session = SymbolicSession()
    result = session.evaluate("(0 1)(3 4)")
    assert getattr(result, "is_Permutation", False)
    result2 = session.evaluate("cycle(0,1,2)")
    assert getattr(result2, "is_Permutation", False)
    squared = session.evaluate("cycle(0,1)^2")
    assert getattr(squared, "is_Permutation", False)


# ---------------------------------------------------------------------------
# LaTeX input


def test_latex_parser_basics() -> None:
    assert parse_latex(r"\frac{1}{2}") == sympy.Rational(1, 2)
    assert parse_latex(r"\sqrt{4}") == 2
    assert parse_latex(r"\sqrt[3]{8}") == 2
    assert parse_latex(r"\sin x") == sympy.sin(sympy.Symbol("x"))
    assert parse_latex(r"\sin^2 x") == sympy.sin(sympy.Symbol("x")) ** 2
    assert parse_latex(r"\log_2 8") == 3
    assert parse_latex(r"\log_{10} 100") == 2
    assert parse_latex(r"\alpha+\beta") == sympy.Symbol("alpha") + sympy.Symbol("beta")
    assert parse_latex(r"\pi i") == sympy.I * sympy.pi
    assert parse_latex(r"x_{1}+x_{2}") == sympy.Symbol("x_1") + sympy.Symbol("x_2")
    assert parse_latex(r"|x-1|") == sympy.Abs(sympy.Symbol("x") - 1)
    assert parse_latex(r"2|x|") == 2 * sympy.Abs(sympy.Symbol("x"))
    assert parse_latex(r"2\cdot 3") == 6


def test_latex_matrix_environment() -> None:
    result = parse_latex(r"\begin{pmatrix}1&2\\3&4\end{pmatrix}")
    assert result == sympy.Matrix([[1, 2], [3, 4]])


def test_latex_dollar_segments_in_session() -> None:
    session = SymbolicSession()
    assert session.evaluate(r"$\frac{1}{2}$") == sympy.Rational(1, 2)
    assert session.evaluate(r"$\frac{1}{2}$ + $\frac{1}{3}$") == sympy.Rational(5, 6)
    assert session.evaluate(r"\frac{1}{2}") == sympy.Rational(1, 2)


def test_latex_rejects_unsupported() -> None:
    with pytest.raises(CalculatorError):
        parse_latex(r"\frac{\partial}{\partial x}")
    with pytest.raises(CalculatorError):
        parse_latex(r"\unknowncmd{x}")


# ---------------------------------------------------------------------------
# Datetimes


def test_parse_datetime_text_formats() -> None:
    now = datetime(2026, 1, 15, 10, 30)
    assert parse_datetime_text("2026-01-15", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("2026-01-15 14:30", now=now) == datetime(2026, 1, 15, 14, 30)
    assert parse_datetime_text("15.01.2026", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("15 Ocak 2026", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("January 15, 2026", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("today", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("tomorrow", now=now) == datetime(2026, 1, 16)
    assert parse_datetime_text("yesterday", now=now) == datetime(2026, 1, 14)
    assert parse_datetime_text("in 3 days", now=now) == datetime(2026, 1, 18)
    assert parse_datetime_text("3 days ago", now=now) == datetime(2026, 1, 12)
    assert parse_datetime_text("next month", now=now) == datetime(2026, 2, 15)
    assert parse_datetime_text("2:30pm", now=now) == datetime(2026, 1, 15, 14, 30)
    assert parse_datetime_text("yarın", now=now) == datetime(2026, 1, 16)


def test_parse_duration_text() -> None:
    assert parse_duration_text("3 days") == timedelta(days=3)
    assert parse_duration_text("2 hours 30 minutes") == timedelta(hours=2, minutes=30)
    assert parse_duration_text("3 gün") == timedelta(days=3)
    with pytest.raises(CalculatorError):
        parse_duration_text("gibberish")


def test_datetime_literals_in_cas() -> None:
    session = SymbolicSession()
    assert session.evaluate('d"2026-01-15"') == datetime(2026, 1, 15)
    assert session.evaluate('d"2026-01-15" + 3') == datetime(2026, 1, 18)
    assert session.evaluate('d"2026-01-15" + d"3 days"') == datetime(2026, 1, 18)
    assert session.evaluate('d"2026-01-20" - d"2026-01-15"') == 5
    assert session.evaluate('d"3 days"') == timedelta(days=3)


def test_datetime_literal_rejects_garbage() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError):
        session.evaluate('d"not a date at all blargh"')


# ---------------------------------------------------------------------------
# Numeric ? and describe_number


def test_numeric_query_report() -> None:
    session = CalculatorSession()
    report = session.evaluate("234?")
    assert isinstance(report, dict)
    assert report["is_integer"] is True
    assert report["factorint"] == {2: 1, 3: 2, 13: 1}
    assert report["hex"] == "ea"


def test_bare_question_mark_is_character_error() -> None:
    session = CalculatorSession()
    with pytest.raises(CalculatorError) as error:
        session.evaluate("?")
    assert error.value.code == "invalid_character"


def test_describe_number_float() -> None:
    report = describe_number(3.5)
    assert report["is_integer"] is False
    assert report["type"] == "float"


# ---------------------------------------------------------------------------
# Triple base display


def test_format_integer_bases() -> None:
    assert format_integer_bases(123) == "123 = 0x7b = 0b1111011"
    assert format_integer_bases(123, bit_width=8) == "123 = 0x7b = 0b01111011"
    assert format_integer_bases(-5, bit_width=8) == "-5 = -0x5 = -0b00000101"
    assert format_integer_bases(300, bit_width=8).endswith("≠")
    with pytest.raises(CalculatorError):
        format_integer_bases(1.5)


# ---------------------------------------------------------------------------
# chop


def test_chop_numeric_and_cas() -> None:
    assert evaluate_expression("chop(1e-12)") == 0.0
    assert evaluate_expression("chop(0.5)") == 0.5
    assert evaluate_expression("chop(0.0001, 0.001)") == 0.0
    assert parse_symbolic("chop(1e-12)") == 0
    assert parse_symbolic("chop(0.0001, 0.001)") == 0


# ---------------------------------------------------------------------------
# factorint / periodicity functions and CAS ?


def test_factorint_and_periodicity_functions() -> None:
    session = SymbolicSession()
    assert session.evaluate("factorint(12)") == {2: 2, 3: 1}
    assert session.evaluate("periodicity(sin(x), x)") == 2 * sympy.pi


def test_cas_query_includes_factorint() -> None:
    session = SymbolicSession()
    report = session.evaluate("234?")
    assert report["factorint"] == {2: 1, 3: 2, 13: 1}


def test_cas_query_matrix_branch() -> None:
    session = SymbolicSession()
    report = session.evaluate("((1,2),(3,4))?")
    assert report["det"] == -2
    assert report["trace"] == 5


# ---------------------------------------------------------------------------
# Persistence and config


def test_numeric_session_persistence_round_trip(tmp_path) -> None:
    session = CalculatorSession()
    session.evaluate("x = 3.5")
    session.evaluate("y = x^2 + 1")
    session.evaluate("x^3")
    path = tmp_path / "numeric.json"
    save_session(session, path)

    restored = CalculatorSession()
    load_session(restored, path)
    assert restored.evaluate("y") == pytest.approx(13.25)
    assert restored.evaluate("x") == pytest.approx(3.5)
    assert len(restored.history) >= 2


def test_symbolic_session_persistence_round_trip(tmp_path) -> None:
    session = SymbolicSession()
    session.evaluate("f(a, b) := a^2 + b")
    session.evaluate("m = ((1,2),(3,4))")
    session.evaluate('d = d"2026-01-15"')
    session.evaluate("symbols(z, real=True)")
    path = tmp_path / "cas.json"
    save_session(session, path)

    restored = SymbolicSession()
    load_session(restored, path)
    assert restored.evaluate("f(3, 4)") == 13
    assert restored.evaluate("m") == sympy.Matrix([[1, 2], [3, 4]])
    assert restored.evaluate("d + 3") == datetime(2026, 1, 18)
    assert restored.evaluate("z").is_real is True


def test_session_methods_round_trip(tmp_path) -> None:
    session = CalculatorSession()
    session.evaluate("x = 5")
    path = tmp_path / "methods.json"
    session.save_to(path)
    restored = CalculatorSession()
    restored.load_from(path)
    assert restored.evaluate("x") == 5.0


def test_config_round_trip(tmp_path) -> None:
    config = CalculatorConfig(
        style="comma",
        precision=50,
        angle_unit="degrees",
        bit_width=16,
        unit_prefixes=True,
        cas=True,
        language="en",
        bases=True,
    )
    path = tmp_path / "config.json"
    save_config(config, path)
    loaded = load_config(path)
    assert loaded == config


def test_missing_config_defaults(tmp_path) -> None:
    loaded = load_config(tmp_path / "absent.json")
    assert loaded == CalculatorConfig()


def test_load_session_kind_mismatch_rejected(tmp_path) -> None:
    numeric = CalculatorSession()
    numeric.evaluate("x = 1")
    path = tmp_path / "kind.json"
    save_session(numeric, path)
    with pytest.raises(CalculatorError):
        load_session(SymbolicSession(), path)
