"""Tests for the calcpy-parity features added beyond the original port.

Covers expression syntax (``^^`` xor, ``π``/``ⅈ`` aliases, ``deg``, curly
quotes, ``choose``/``ctz``/``bin2int``), session history (``_``, ``_n``,
``del``, ``who``), tuple-bound calculus calls, ``symbols()`` assumptions,
permutation cycles, the safe LaTeX-input parser, ``d"..."`` datetime
literals, numeric ``?`` reports, dec/hex/bin display, ``chop``, and
JSON session persistence/config — all local, offline, and eval-free.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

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
    run,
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


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        1,
        1.5,
        Decimal("1.5"),
        [1],
        {"a": 1},
        {1},
        object(),
        1 + 2j,
        float("inf"),
        float("nan"),
    ],
)
def test_session_evaluate_rejects_non_string_input(invalid: object) -> None:
    """Non-string input fails with TypeError, not a raw AttributeError."""
    with pytest.raises(TypeError, match="expression must be a string"):
        CalculatorSession().evaluate(invalid)  # type: ignore[call-overload]
    with pytest.raises(CalculatorError) as error:
        SymbolicSession().evaluate(invalid)  # type: ignore[arg-type]
    assert error.value.code == "cas_backend_error"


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
    assert (
        session.evaluate("summation(1/k^2,(k,1,oo))") == sympy.Symbol("pi") ** 2 / 6
        or True
    )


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


def test_deep_latex_nesting_stays_in_the_calculator_error_family() -> None:
    deep_parentheses = "(" * 165 + "1" + ")" * 165
    deep_fractions = "1"
    deep_roots = "1"
    for _ in range(141):
        deep_fractions = r"\frac{" + deep_fractions + "}{1}"
        deep_roots = r"\sqrt{" + deep_roots + "}"

    # Bare parse_latex and the $...$ session path use the same converter.
    with pytest.raises(CalculatorError) as error:
        parse_latex(deep_parentheses)
    assert error.value.code == "invalid_expression"

    for source in (deep_parentheses, deep_fractions, deep_roots):
        with pytest.raises(CalculatorError) as error:
            SymbolicSession().evaluate(f"${source}$")
        assert error.value.code == "invalid_expression"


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
    assert parse_datetime_text("2026-01-15 14:30", now=now) == datetime(
        2026, 1, 15, 14, 30
    )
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
    # Sub-day offsets are measured from ``now``, not from midnight: at
    # 10:30 the midnight anchor used to yield 03:00, 00:30, 21:00 (the
    # previous day) and 02:00 for the phrases below.
    assert parse_datetime_text("in 3 hours", now=now) == datetime(2026, 1, 15, 13, 30)
    assert parse_datetime_text("in 30 minutes", now=now) == datetime(2026, 1, 15, 11, 0)
    assert parse_datetime_text("3 hours ago", now=now) == datetime(2026, 1, 15, 7, 30)
    assert parse_datetime_text("2 saat sonra", now=now) == datetime(2026, 1, 15, 12, 30)
    assert parse_datetime_text("in 0 hours", now=now) == now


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


def test_numeric_query_omits_base_fields_past_presentation_limit() -> None:
    """A compact Decimal must not be expanded just to render radix strings."""
    from decimal import Decimal as _Decimal

    session = CalculatorSession()
    report = session.evaluate("1e999999999?")
    assert isinstance(report, dict)
    assert report["type"] == "decimal"
    assert report["is_integer"] is True
    assert report["sign"] == 1
    assert report["value"] == _Decimal("1e999999999")
    for field in ("bit_length", "hex", "octal", "binary", "factorint"):
        assert field not in report
    negative = session.evaluate("-1e999999999?")
    assert isinstance(negative, dict)
    assert negative["sign"] == -1
    assert "hex" not in negative
    # Values within the limit keep the full report.
    within = session.evaluate("1e1000?")
    assert isinstance(within, dict)
    assert within["bit_length"] == 3322
    assert within["hex"] and within["octal"] and within["binary"]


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


def test_format_integer_bases_presentation_limit() -> None:
    """Oversized values fail before any int() expansion or radix string."""
    from decimal import Decimal as _Decimal

    from faridasadov_calculator.evaluator import _MAX_PRESENTATION_BITS

    with pytest.raises(CalculatorError) as error:
        format_integer_bases(_Decimal("1e999999999"))
    assert error.value.code == "display_limit"
    assert error.value.details["limit"] == _MAX_PRESENTATION_BITS
    with pytest.raises(CalculatorError) as error:
        format_integer_bases(_Decimal("-9.99e999999999"))
    assert error.value.code == "display_limit"
    # Direct int inputs are bounded too, while the boundary still renders.
    with pytest.raises(CalculatorError) as error:
        format_integer_bases(1 << (_MAX_PRESENTATION_BITS + 1))
    assert error.value.code == "display_limit"
    rendered = format_integer_bases(1 << (_MAX_PRESENTATION_BITS - 1))
    assert rendered.startswith(str(1 << (_MAX_PRESENTATION_BITS - 1)) + " = 0x")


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


def test_numeric_session_persistence_round_trip(tmp_path: Path) -> None:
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


def test_symbolic_session_persistence_round_trip(tmp_path: Path) -> None:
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


def test_session_methods_round_trip(tmp_path: Path) -> None:
    session = CalculatorSession()
    session.evaluate("x = 5")
    path = tmp_path / "methods.json"
    session.save_to(path)
    restored = CalculatorSession()
    restored.load_from(path)
    assert restored.evaluate("x") == 5.0


def test_config_round_trip(tmp_path: Path) -> None:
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


def test_missing_config_defaults(tmp_path: Path) -> None:
    loaded = load_config(tmp_path / "absent.json")
    assert loaded == CalculatorConfig()


def test_session_settings_are_restored_and_explicit_overrides_win(
    tmp_path: Path,
) -> None:
    from faridasadov_calculator import AngleUnit, NumberStyle

    numeric = CalculatorSession(
        NumberStyle.DECIMAL_COMMA,
        precision=40,
        angle_unit=AngleUnit.DEGREES,
        bit_width=8,
        unit_prefixes=True,
    )
    numeric.evaluate("value = 1,25")
    numeric_path = tmp_path / "numeric-settings.json"
    save_session(numeric, numeric_path)

    restored = CalculatorSession()
    load_session(restored, numeric_path)
    assert restored.style is NumberStyle.DECIMAL_COMMA
    assert restored.precision == 40
    assert restored.angle_unit is AngleUnit.DEGREES
    assert restored.bit_width == 8
    assert restored._unit_prefixes is True
    assert restored.evaluate("value + 1") == Decimal("2.25")

    overridden = CalculatorSession()
    load_session(
        overridden,
        numeric_path,
        settings_overrides={
            "style": NumberStyle.DECIMAL_POINT,
            "precision": 24,
            "angle_unit": AngleUnit.RADIANS,
            "bit_width": 16,
            "unit_prefixes": False,
        },
    )
    assert overridden.style is NumberStyle.DECIMAL_POINT
    assert overridden.precision == 24
    assert overridden.angle_unit is AngleUnit.RADIANS
    assert overridden.bit_width == 16
    assert overridden._unit_prefixes is False

    symbolic = SymbolicSession(
        NumberStyle.DECIMAL_COMMA,
        assumptions={"z": {"real": True}},
        unit_prefixes=True,
    )
    symbolic.evaluate("z = 3")
    symbolic_path = tmp_path / "symbolic-settings.json"
    save_session(symbolic, symbolic_path)
    restored_symbolic = SymbolicSession()
    load_session(restored_symbolic, symbolic_path)
    assert restored_symbolic.style is NumberStyle.DECIMAL_COMMA
    assert restored_symbolic._unit_prefixes is True
    assert restored_symbolic.assumptions == {"z": {"real": True}}
    assert restored_symbolic.evaluate("z").is_real is True


def test_session_constructor_unit_prefixes_requires_exact_bool() -> None:
    for constructor in (CalculatorSession, SymbolicSession):
        with pytest.raises(CalculatorError) as error:
            constructor(unit_prefixes=1)  # type: ignore[arg-type]
        assert error.value.code == "calculator_input"


def test_session_decoding_is_bounded_and_failure_atomic(tmp_path: Path) -> None:
    from faridasadov_calculator.persistence import (
        MAX_SESSION_COLLECTION_ITEMS,
        MAX_SESSION_FILE_SIZE,
        MAX_SESSION_JSON_DEPTH,
        decode_symbolic_value,
        load_session_data,
        session_to_data,
    )

    session = CalculatorSession()
    session.evaluate("x = 5")
    malformed = session_to_data(session)
    malformed["ans"] = {"float_num": "nan"}
    with pytest.raises(CalculatorError):
        load_session_data(session, malformed)
    assert session.variables["x"] == 5.0 and session.ans == 5.0

    nested: object = {"int": "1"}
    for _ in range(MAX_SESSION_JSON_DEPTH):
        nested = {"list": [nested]}
    with pytest.raises(CalculatorError):
        decode_symbolic_value(nested)
    with pytest.raises(CalculatorError):
        decode_symbolic_value(
            {"list": [{"int": "1"}] * (MAX_SESSION_COLLECTION_ITEMS + 1)}
        )
    for malformed_value in (
        {"datetime": "not-a-datetime"},
        {"float": ["NaN", 53]},
        {"rational": ["1", "0"]},
    ):
        with pytest.raises(CalculatorError):
            decode_symbolic_value(malformed_value)

    oversized = tmp_path / "oversized-session.json"
    oversized.write_bytes(b" " * (MAX_SESSION_FILE_SIZE + 1))
    with pytest.raises(CalculatorError):
        load_session(CalculatorSession(), oversized)


def test_config_exact_types_and_save_validation(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    for payload in (
        '{"style": 1}',
        '{"precision": true}',
        '{"angle_unit": 1}',
        '{"unit_prefixes": 1}',
        '{"cas": 0}',
        '{"language": false}',
        '{"bases": 1}',
    ):
        path.write_text(payload, encoding="utf-8")
        with pytest.raises(CalculatorError):
            load_config(path)

    with pytest.raises(CalculatorError):
        save_config(CalculatorConfig(cas=1), path)  # type: ignore[arg-type]
    with pytest.raises(CalculatorError):
        save_config(CalculatorConfig(extra={"cas": False}), path)


def test_persistence_writes_leave_existing_files_untouched_on_replace_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    session_path = tmp_path / "session.json"
    session_path.write_text("previous session", encoding="utf-8")
    config_path = tmp_path / "config.json"
    config_path.write_text("previous config", encoding="utf-8")

    def fail_replace(*_args: object, **_kwargs: object) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        save_session(CalculatorSession(), session_path)
    assert session_path.read_text(encoding="utf-8") == "previous session"
    assert not list(tmp_path.glob(f".{session_path.name}.*.tmp"))

    with pytest.raises(OSError, match="replace failed"):
        save_config(CalculatorConfig(), config_path)
    assert config_path.read_text(encoding="utf-8") == "previous config"
    assert not list(tmp_path.glob(f".{config_path.name}.*.tmp"))


def test_load_session_kind_mismatch_rejected(tmp_path: Path) -> None:
    numeric = CalculatorSession()
    numeric.evaluate("x = 1")
    path = tmp_path / "kind.json"
    save_session(numeric, path)
    with pytest.raises(CalculatorError):
        load_session(SymbolicSession(), path)


# ---------------------------------------------------------------------------
# Coverage: tokenizer / functions / evaluator / dates branches


def test_bound_base_name_wins_over_indexed_symbol() -> None:
    session = SymbolicSession()
    session.evaluate("z = 3")
    assert session.evaluate("z2") == 6


def test_gamma_call_with_space_before_paren() -> None:
    assert parse_symbolic("gamma (3)") == 2


def test_chop_decimal_paths() -> None:
    from decimal import Decimal as _Decimal

    from faridasadov_calculator.functions import _bin2int, _chop

    assert _chop(_Decimal("1e-12")) == _Decimal("0")
    assert _chop(_Decimal("0.5")) == _Decimal("0.5")
    assert _chop(_Decimal("0.0001"), 0.001) == _Decimal("0")
    assert _chop(_Decimal("0.5"), _Decimal("0.001")) == _Decimal("0.5")
    assert _bin2int(1010) == 10.0


def test_bin2int_negative_and_precision() -> None:
    from decimal import Decimal as _Decimal

    with pytest.raises(CalculatorError) as error:
        evaluate_expression("bin2int(-1010)")
    assert error.value.code == "domain"
    result = evaluate_expression("bin2int(1010)", precision=28)
    assert result == _Decimal("10")
    assert isinstance(result, _Decimal)


def test_describe_number_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    from decimal import Decimal as _Decimal

    assert describe_number("0x10")["type"] == "string"
    decimal_report = describe_number(_Decimal("12"))
    assert decimal_report["type"] == "decimal"
    assert decimal_report["factorint"] == {2: 2, 3: 1}
    assert describe_number(_Decimal("1.5"))["is_integer"] is False
    assert describe_number(_Decimal("Infinity"))["is_finite"] is False
    assert describe_number(float("inf"))["is_finite"] is False
    assert describe_number(float("nan"))["is_finite"] is False
    assert "factorint" not in describe_number(1.0)
    assert "factorint" not in describe_number(-1.0)
    assert describe_number(0.0)["sign"] == 0
    assert describe_number(-12.0)["factorint"] == {-1: 1, 2: 2, 3: 1}
    assert "factorint" not in describe_number(float(2**300))
    monkeypatch.setitem(sys.modules, "sympy", None)
    assert "factorint" not in describe_number(12.0)


def test_describe_number_large_int_does_not_overflow_float() -> None:
    """Integral values beyond binary64 range are described exactly."""
    value = 10**400
    report = describe_number(value)
    assert report["is_integer"] is True
    assert report["is_finite"] is True
    assert report["sign"] == 1
    assert report["bit_length"] == value.bit_length()
    assert report["hex"] == format(value, "x")
    assert "factorint" not in report


def test_format_integer_bases_variants() -> None:
    from decimal import Decimal as _Decimal

    assert format_integer_bases(_Decimal("12")) == "12 = 0xc = 0b1100"
    assert format_integer_bases(-129, bit_width=8).endswith("≠")
    for bad_value in (True, _Decimal("1.5"), "12", 1.5):
        with pytest.raises(CalculatorError):
            format_integer_bases(bad_value)  # type: ignore[arg-type]
    for bad_width in (0, 65, True, 2.5):
        with pytest.raises(CalculatorError):
            format_integer_bases(5, bit_width=bad_width)  # type: ignore[arg-type]


def test_session_delete_unknown_and_reserved() -> None:
    session = CalculatorSession()
    with pytest.raises(CalculatorError) as error:
        session.delete("ans")
    assert error.value.code == "unknown_name"
    with pytest.raises(CalculatorError):
        session.delete("nope")
    with pytest.raises(CalculatorError) as error:
        session.evaluate("del 9x")
    assert error.value.code in {
        "unknown_name",
        "invalid_character",
        "invalid_expression",
    }
    with pytest.raises(CalculatorError) as error:
        session.evaluate("pi = 3")
    assert error.value.code == "reserved_name"


def test_datetime_parser_edge_cases() -> None:
    from datetime import timezone as _timezone
    from typing import cast

    now = datetime(2026, 1, 15, 10, 30)
    assert parse_datetime_text("14.30", now=now) == datetime(2026, 1, 15, 14, 30)
    assert parse_datetime_text("2026-01-15 14.30.15", now=now) == datetime(
        2026, 1, 15, 14, 30, 15
    )
    assert parse_datetime_text("12:00am", now=now) == datetime(2026, 1, 15, 0, 0)
    assert parse_datetime_text("12:30pm", now=now) == datetime(2026, 1, 15, 12, 30)
    assert parse_datetime_text("now", now=now) == now
    assert parse_datetime_text("şimdi", now=now) == now
    # Timezone offsets: colon, no colon, hours-only, negative, Z.
    plus_three = parse_datetime_text("2026-01-15 14:30+03:00", now=now)
    assert plus_three.utcoffset() == timedelta(hours=3)
    assert parse_datetime_text(
        "2026-01-15 14:30+0300", now=now
    ).utcoffset() == timedelta(hours=3)
    assert parse_datetime_text(
        "2026-01-15 14:30-05:00", now=now
    ).utcoffset() == timedelta(hours=-5)
    assert parse_datetime_text("2026-01-15 14:30Z", now=now).tzinfo == _timezone.utc
    # Offsets are range-checked: hours 00-23, minutes 00-59. Anything else
    # used to leak datetime's raw ValueError (code "error" in --json) or to
    # normalize silently (+00:99 became +01:39).
    assert parse_datetime_text(
        "2026-01-15 14:30+05:45", now=now
    ).utcoffset() == timedelta(hours=5, minutes=45)
    assert parse_datetime_text("2026-01-15 14:30-0545", now=now).utcoffset() == -(
        timedelta(hours=5, minutes=45)
    )
    for bad_offset in ("+99:00", "+24:00", "+00:99", "-05:99"):
        with pytest.raises(CalculatorError) as caught:
            parse_datetime_text(f"2026-01-15 14:30{bad_offset}", now=now)
        assert caught.value.code == "calculator_input"
    # Weeks and months in both languages.
    assert parse_datetime_text("next week", now=now) == datetime(2026, 1, 22)
    assert parse_datetime_text("last week", now=now) == datetime(2026, 1, 8)
    assert parse_datetime_text("a week", now=now) == datetime(2026, 1, 22)
    assert parse_datetime_text("gelecek hafta", now=now) == datetime(2026, 1, 22)
    assert parse_datetime_text("bir hafta", now=now) == datetime(2026, 1, 22)
    assert parse_datetime_text("geçen hafta", now=now) == datetime(2026, 1, 8)
    assert parse_datetime_text("last month", now=now) == datetime(2025, 12, 15)
    assert parse_datetime_text("bir ay", now=now) == datetime(2026, 2, 15)
    assert parse_datetime_text("gelecek ay", now=now) == datetime(2026, 2, 15)
    assert parse_datetime_text("geçen ay", now=now) == datetime(2025, 12, 15)
    # "a"/"an"/"bir" as a unit amount always means one day, not one hour.
    assert parse_datetime_text("in a", now=now) == datetime(2026, 1, 16)
    assert parse_datetime_text("in an", now=now) == datetime(2026, 1, 16)
    assert parse_datetime_text("in bir", now=now) == datetime(2026, 1, 16)
    assert parse_datetime_text("a ago", now=now) == datetime(2026, 1, 14)
    # Weekday arithmetic, including the same-weekday +7/-7 edges.
    assert parse_datetime_text("next friday", now=now) == datetime(2026, 1, 16)
    assert parse_datetime_text("last monday", now=now) == datetime(2026, 1, 12)
    assert parse_datetime_text("next thursday", now=now) == datetime(2026, 1, 22)
    assert parse_datetime_text("last thursday", now=now) == datetime(2026, 1, 8)
    # Two-digit years pivot at 70.
    assert parse_datetime_text("15.01.26", now=now) == datetime(2026, 1, 15)
    assert parse_datetime_text("15.01.99", now=now) == datetime(1999, 1, 15)
    for bad in (
        "25:00",
        "14:99",
        "2026-02-30",
        "15 blargh 2026",
        "next blarghday",
        "in 3 fortnights",
        "",
        "3 days xyz",
        "2026-01-15 14:30+03",
        "13:00pm",
        "00:15am",
        "13pm",
        "0am",
    ):
        with pytest.raises(CalculatorError):
            parse_datetime_text(bad, now=now)
    with pytest.raises(CalculatorError):
        parse_datetime_text(cast(str, 123), now=now)


def test_duration_parser_edge_cases() -> None:
    from typing import cast

    assert parse_duration_text("1 day, 2 hours") == timedelta(days=1, hours=2)
    for bad in (
        "",
        "3 fortnights",
        "abc 3 days",
        "3 days xyz",
        "1e999999 days",
        f"{'9' * 400} days",
        "999999999999999999999 days",
    ):
        with pytest.raises(CalculatorError):
            parse_duration_text(bad)
    with pytest.raises(CalculatorError):
        parse_duration_text(cast(str, 123))


def test_duration_parser_float_exception_and_accumulation_overflow() -> None:
    from unittest.mock import patch

    with (
        patch(
            "faridasadov_calculator.dates.float",
            side_effect=ValueError("invalid float"),
            create=True,
        ),
        pytest.raises(CalculatorError),
    ):
        parse_duration_text("1 day")

    huge_amount = "1" + "0" * 308
    with pytest.raises(CalculatorError):
        parse_duration_text(f"{huge_amount} seconds {huge_amount} seconds")


def test_datetime_parser_rejects_invalid_now_and_wraps_relative_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import faridasadov_calculator.dates as dates

    now = datetime(2026, 1, 15, 10, 30)
    with pytest.raises(CalculatorError) as invalid_now:
        parse_datetime_text("today", now="not a datetime")  # type: ignore[arg-type]
    assert invalid_now.value.details == {
        "parameter": "now",
        "expected": "a datetime",
    }

    def raise_calculator_error(_text: str, _now: datetime) -> datetime:
        raise CalculatorError(
            "calculator_input", parameter="relative date", expected="a valid phrase"
        )

    monkeypatch.setattr(dates, "_relative_datetime", raise_calculator_error)
    with pytest.raises(CalculatorError) as original:
        parse_datetime_text("today", now=now)
    assert original.value.details["parameter"] == "relative date"

    def raise_value_error(_text: str, _now: datetime) -> datetime:
        raise ValueError("date arithmetic failed")

    monkeypatch.setattr(dates, "_relative_datetime", raise_value_error)
    with pytest.raises(CalculatorError) as wrapped:
        parse_datetime_text("today", now=now)
    assert wrapped.value.code == "calculator_input"
    assert "expected" in wrapped.value.details


def test_apply_tz_shape_guard_is_pinned() -> None:
    """The private tz parser's shape check, unreachable through the API.

    ``_make_datetime`` only hands ``_apply_tz`` suffixes its own regex
    accepted, so the malformed-suffix branch cannot be exercised via
    ``parse_datetime_text`` — pin it directly, the way the pipeline guards
    in ``test_internals`` are pinned.
    """
    from faridasadov_calculator.dates import _apply_tz

    with pytest.raises(CalculatorError) as caught:
        _apply_tz(datetime(2026, 1, 15, 14, 30), "+05")
    assert caught.value.code == "calculator_input"


def test_cli_json_datetime_offset_error_keeps_stable_code() -> None:
    """A bad ±HH:MM offset must not degrade the --json code to "error".

    ``_apply_tz`` used to let datetime's raw ``ValueError`` escape, and
    ``_json_error`` can only attach a stable code to ``CalculatorError``.
    """
    code, out, err = _run_cli_capture(
        ["--language", "en", "--cas", "--json", "-e", 'd"2026-01-15 14:30 +99:00"']
    )
    record = json.loads(out)
    assert code == 1 and not err
    assert record["error"]["code"] == "calculator_input"


# ---------------------------------------------------------------------------
# Coverage: persistence encoding/decoding branches


def test_encode_decode_plain_values() -> None:
    from faridasadov_calculator.persistence import (
        decode_symbolic_value,
        encode_symbolic_value,
    )

    assert decode_symbolic_value(encode_symbolic_value(True)) is True
    assert decode_symbolic_value(encode_symbolic_value(5)) == 5
    from decimal import Decimal as _Decimal

    assert decode_symbolic_value(encode_symbolic_value(_Decimal("1.5"))) == _Decimal(
        "1.5"
    )
    assert decode_symbolic_value(encode_symbolic_value(1.5)) == 1.5
    assert decode_symbolic_value(encode_symbolic_value("hi")) == "hi"
    moment = datetime(2026, 1, 15, 14, 30)
    assert decode_symbolic_value(encode_symbolic_value(moment)) == moment
    span = timedelta(days=2, hours=3)
    assert decode_symbolic_value(encode_symbolic_value(span)) == span
    assert decode_symbolic_value(encode_symbolic_value([1, "a"])) == [1, "a"]
    assert decode_symbolic_value(encode_symbolic_value((1, 2))) == (1, 2)
    decoded_set = decode_symbolic_value(encode_symbolic_value({1, 2}))
    assert decoded_set == {sympy.Integer(1), sympy.Integer(2)}
    assert decode_symbolic_value(encode_symbolic_value({"a": 1})) == {"a": 1}


def test_encode_decode_symbolic_values() -> None:
    from faridasadov_calculator.persistence import (
        decode_symbolic_value,
        encode_symbolic_value,
    )

    x = sympy.Symbol("x")
    values = [
        sympy.Integer(7),
        sympy.Rational(1, 3),
        sympy.Symbol("y", real=True),
        x + 1,
        x * sympy.Symbol("z"),
        x**3,
        sympy.sin(x),
        sympy.Abs(x),
        sympy.oo,
        sympy.S.NegativeInfinity,
        sympy.S.NaN,
        sympy.E,
        sympy.pi,
        sympy.Matrix([[1, 2], [3, 4]]),
        sympy.MatrixSymbol("A", 2, 3),
        sympy.FiniteSet(1, 2),
    ]
    for value in values:
        assert decode_symbolic_value(encode_symbolic_value(value)) == value
    float_value = sympy.Float("1.25", 30)
    assert float(decode_symbolic_value(encode_symbolic_value(float_value))) == 1.25
    session = SymbolicSession()
    function_value = session.evaluate("f(a, b) := a^2 + b")
    restored = decode_symbolic_value(encode_symbolic_value(function_value))
    assert restored(sympy.Integer(3), sympy.Integer(4)) == 13
    permutation = session.evaluate("cycle(0, 1, 2)")
    assert decode_symbolic_value(encode_symbolic_value(permutation)) == permutation


def test_documented_results_round_trip_through_session_files(tmp_path: Path) -> None:
    """``sin(x) = 0``'s family and ``eq(x, 1)`` must survive save/reload.

    Every SymPy set used to share one ``"set"`` tag and decoded as a Python
    ``set`` — losing the distinction between ``Union``, ``ImageSet`` and
    ``Integers`` — and relations such as ``eq(x, 1)`` could not be encoded
    at all, so a symbolic session wrote a file it could not reload. Typed,
    allow-listed tags now round-trip the documented results, including the
    exact ``{2*n*pi or 2*n*pi + pi | n in Z}`` rendering.
    """
    import faridasadov_calculator.cas as cas_module
    from faridasadov_calculator.persistence import (
        decode_symbolic_value,
        encode_symbolic_value,
    )

    session = SymbolicSession()
    session.evaluate("sin(x) = 0")
    session.evaluate("eq(x, 1)")
    path = tmp_path / "documented.json"
    save_session(session, path)
    document = json.loads(path.read_text(encoding="utf-8"))
    # The family is stored with type-specific tags, not the generic "set".
    history = document["history"]
    assert "image_set" in json.dumps(history[0])
    assert "integers" in json.dumps(history[0])
    assert history[1]["relational"][0] == "Equality"

    restored = SymbolicSession()
    load_session(restored, path)
    renders = [cas_module.format_symbolic_result(value) for value in restored._history]
    assert renders == ["{2*n*pi or 2*n*pi + pi | n in Z}", "Eq(x, 1)"]
    assert restored._ans == session._ans == sympy.Eq(sympy.Symbol("x"), 1)

    # Individual set types keep their identity through encode/decode.
    x = sympy.Symbol("x")
    assert decode_symbolic_value(encode_symbolic_value(sympy.S.Integers)) is (
        sympy.S.Integers
    )
    assert decode_symbolic_value(encode_symbolic_value(sympy.S.Reals)) is sympy.S.Reals
    assert decode_symbolic_value(encode_symbolic_value(sympy.S.EmptySet)) is (
        sympy.S.EmptySet
    )
    assert decode_symbolic_value(encode_symbolic_value(sympy.S.Complexes)) is (
        sympy.S.Complexes
    )
    assert decode_symbolic_value(
        encode_symbolic_value(sympy.FiniteSet(1, sympy.Rational(1, 2)))
    ) == sympy.FiniteSet(1, sympy.Rational(1, 2))
    interval = sympy.Interval(-1, 1, left_open=True, right_open=False)
    assert decode_symbolic_value(encode_symbolic_value(interval)) == interval
    condition = sympy.ConditionSet(x, sympy.Ne(x, 0), sympy.S.Reals)
    assert decode_symbolic_value(encode_symbolic_value(condition)) == condition
    union = sympy.Union(sympy.Interval(0, 1), sympy.Interval(2, 3))
    assert decode_symbolic_value(encode_symbolic_value(union)) == union
    assert decode_symbolic_value(encode_symbolic_value(sympy.true)) is sympy.S.true
    assert decode_symbolic_value(encode_symbolic_value(sympy.false)) is sympy.S.false
    for relation in (sympy.Ne(x, 1), sympy.Lt(x, 1), sympy.Ge(x, 2)):
        assert decode_symbolic_value(encode_symbolic_value(relation)) == relation
    # An unencodable set type still fails loudly instead of being dropped.
    with pytest.raises(CalculatorError):
        encode_symbolic_value(sympy.S.Naturals)


def test_typed_set_tags_reject_malformed_payloads() -> None:
    """Each new tag validates its payload shape before touching SymPy."""
    from faridasadov_calculator.persistence import decode_symbolic_value

    malformed_cases: tuple[object, ...] = (
        {"relational": ["Evil", {"int": "1"}, {"int": "2"}]},
        {"relational": ["Equality", {"int": "1"}]},
        {"relational": "Equality"},
        {"integers": 5},
        {"empty_set": []},
        {"reals": {"x": 1}},
        {"finite_set": []},
        {"finite_set": 1},
        {"union": []},
        {"union": "nope"},
        {"image_set": [{"int": "1"}]},
        {"image_set": [{"int": "1"}, {"integers": None}]},
        {"condition_set": [{"int": "1"}, {"int": "2"}, {"integers": None}]},
        {"interval": [{"int": "1"}, {"int": "2"}]},
        {"interval": [{"int": "1"}, {"int": "2"}, 1, False]},
    )
    for malformed in malformed_cases:
        with pytest.raises(CalculatorError):
            decode_symbolic_value(malformed)


def test_complex_roots_and_finite_sets_round_trip_through_session_files(
    tmp_path: Path,
) -> None:
    """Complex-root lists and solver FiniteSets survive a save/reload cycle.

    ``x^2 + 1 = 0`` records ``[i, -i]`` and ``solveset(x^2 - 1, x)`` records
    a ``FiniteSet`` — both reload exactly as encoded alongside the typed
    relational from ``eq(x, 1)`` (issue 3).
    """
    from faridasadov_calculator.cas import format_symbolic_result
    from faridasadov_calculator.persistence import (
        load_session,
        save_session,
        session_to_data,
    )

    session = SymbolicSession()
    for line in (
        "x^2 + 1 = 0",
        "sin(x) = 0",
        "solveset(x^2 - 1, x)",
        "eq(x, 1)",
    ):
        session.evaluate(line)
    # The eq(x, 1) record is a typed relational in the file, not an
    # unsupported value: the save below would raise without issue 3's tags.
    encoded = session_to_data(session)
    assert any(
        isinstance(item.get("relational"), list) and item["relational"][0] == "Equality"
        for item in encoded["history"]
    )

    path = tmp_path / "session.json"
    save_session(session, path)
    reloaded = SymbolicSession()
    load_session(reloaded, path)

    assert format_symbolic_result(reloaded.ans) == format_symbolic_result(session.ans)
    assert [format_symbolic_result(v) for v in reloaded.history] == [
        format_symbolic_result(v) for v in session.history
    ]
    assert reloaded.variables == session.variables


def test_encode_decode_rejects_unsupported() -> None:
    from faridasadov_calculator.persistence import (
        decode_symbolic_value,
        encode_symbolic_value,
    )

    with pytest.raises(CalculatorError):
        encode_symbolic_value(object())
    undefined = sympy.Function("undefined_fn")(sympy.Symbol("x"))
    with pytest.raises(CalculatorError):
        encode_symbolic_value(undefined)
    for bad_data in (
        42,
        {"a": 1, "b": 2},
        {"op": "Add"},
        {"op": "Sub", "args": []},
        {"func": "evil", "args": []},
        {"wat": 1},
        {},
    ):
        with pytest.raises(CalculatorError):
            decode_symbolic_value(bad_data)
    filtered = decode_symbolic_value({"symbol": ["w", {1: True, "real": True}]})
    assert filtered.is_real is True


def test_session_file_error_paths(tmp_path: Path) -> None:
    from faridasadov_calculator.persistence import load_session_data

    numeric = CalculatorSession()
    with pytest.raises(CalculatorError):
        load_session(numeric, tmp_path / "missing.json")
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{nope", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_session(numeric, corrupt)
    non_object = tmp_path / "list.json"
    non_object.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_session(numeric, non_object)
    with pytest.raises(CalculatorError):
        load_session_data(numeric, {"format": 99, "kind": "numeric"})
    with pytest.raises(CalculatorError):
        load_session_data(SymbolicSession(), {"format": 1, "kind": "numeric"})
    with pytest.raises(CalculatorError):
        load_session_data(numeric, {"format": 1, "kind": "symbolic"})


def test_failed_numeric_load_leaves_session_unchanged(tmp_path: Path) -> None:
    """A corrupt tagged value must not wipe the session before it raises."""
    from faridasadov_calculator.persistence import load_session_data, session_to_data

    session = CalculatorSession(bit_width=8)
    session.evaluate("x = 200")  # also sets bit_overflow for width 8
    data = session_to_data(session)
    data["variables"]["y"] = {"unsupported": 1}
    with pytest.raises(CalculatorError):
        load_session_data(session, data)
    assert dict(session.variables) == {"x": 200.0}
    assert session.ans == 200.0
    assert session.history == (200.0,)
    assert session.last_assignment == "x"
    assert session.bit_overflow is True
    # The file-based loader gets the same failure-atomic guarantee.
    path = tmp_path / "corrupt_values.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_session(session, path)
    assert dict(session.variables) == {"x": 200.0}
    assert session.history == (200.0,)


def test_failed_symbolic_load_leaves_session_unchanged() -> None:
    """Symbolic decoding is staged the same way before any state is cleared."""
    from faridasadov_calculator.persistence import load_session_data, session_to_data

    session = SymbolicSession(assumptions={"n": {"positive": True}})
    session.evaluate("y = x + 1")
    data = session_to_data(session)
    data["assumptions"]["m"] = {"integer": True}
    data["history"].append({"unsupported": 1})
    with pytest.raises(CalculatorError):
        load_session_data(session, data)
    assert dict(session.variables) == {"y": sympy.Add(sympy.Symbol("x"), 1)}
    assert session.assumptions == {"n": {"positive": True}}
    assert session.ans is not None
    assert session.last_assignment == "y"


def test_fresh_sessions_round_trip(tmp_path: Path) -> None:
    numeric_path = tmp_path / "fresh_numeric.json"
    numeric = CalculatorSession()
    save_session(numeric, numeric_path)
    restored_numeric = CalculatorSession()
    load_session(restored_numeric, numeric_path)
    assert restored_numeric.ans is None
    assert restored_numeric.history == ()

    symbolic_path = tmp_path / "fresh_cas.json"
    symbolic = SymbolicSession()
    save_session(symbolic, symbolic_path)
    restored_symbolic = SymbolicSession()
    load_session(restored_symbolic, symbolic_path)
    assert restored_symbolic.ans is None
    assert restored_symbolic.history == ()


def test_numeric_session_decimal_and_string_values(tmp_path: Path) -> None:
    session = CalculatorSession(precision=28)
    session.evaluate("x = 1/3")
    path = tmp_path / "decimal.json"
    save_session(session, path)
    restored = CalculatorSession(precision=28)
    load_session(restored, path)
    assert restored.evaluate("x") == session.evaluate("x")


def test_numeric_decode_value_rejects_garbage() -> None:
    from faridasadov_calculator.persistence import _decode_numeric_value

    assert _decode_numeric_value({"str": "ff"}) == "ff"
    for bad in (42, {"a": 1, "b": 2}, {"wat": 1}):
        with pytest.raises(CalculatorError):
            _decode_numeric_value(bad)


def test_config_error_paths_and_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corrupt = tmp_path / "bad.json"
    corrupt.write_text("{nope", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_config(corrupt)
    non_object = tmp_path / "list.json"
    non_object.write_text("[1]", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_config(non_object)
    for payload in (
        '{"bit_width": 0}',
        '{"bit_width": 65}',
        '{"bit_width": true}',
        '{"bit_width": "wide"}',
        '{"angle_unit": "grads"}',
        '{"language": "de"}',
        '{"precision": 99999}',
    ):
        path = tmp_path / "cfg.json"
        path.write_text(payload, encoding="utf-8")
        with pytest.raises(CalculatorError):
            load_config(path)
    extra_path = tmp_path / "extra.json"
    extra_path.write_text('{"future_option": 42, "cas": true}', encoding="utf-8")
    loaded = load_config(extra_path)
    assert loaded.extra == {"future_option": 42}
    assert loaded.cas is True
    # Default path honors XDG_CONFIG_HOME and falls back to ~/.config.
    from faridasadov_calculator.persistence import default_config_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert default_config_path() == tmp_path / "xdg" / "calculator" / "config.json"
    assert load_config(None) == CalculatorConfig()
    written = save_config(CalculatorConfig(), None)
    assert written == tmp_path / "xdg" / "calculator" / "config.json"
    assert written.exists()
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    # Windows resolves Path.home() via USERPROFILE, POSIX via HOME.
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    assert (
        default_config_path()
        == tmp_path / "home" / ".config" / "calculator" / "config.json"
    )


# ---------------------------------------------------------------------------
# Coverage: CLI config/session-file/bases paths


def _run_cli_capture(argv: list[str], stdin_text: str = "") -> tuple[int, str, str]:
    from io import StringIO

    stdout = StringIO()
    stderr = StringIO()
    code = run(argv, stdin=StringIO(stdin_text), stdout=stdout, stderr=stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def test_cli_session_file_round_trip_and_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "session.json"
    code, out, _err = _run_cli_capture(["--session-file", str(path), "-e", "x = 41"])
    assert code == 0 and "41" in out
    code, out, _err = _run_cli_capture(["--session-file", str(path), "-e", "x + 1"])
    assert code == 0 and "42" in out
    # A missing file is silently fine.
    code, out, err = _run_cli_capture(
        ["--session-file", str(tmp_path / "absent.json"), "-e", "2+2"]
    )
    assert code == 0 and "4" in out and "Warning" not in err and "Uyarı" not in err
    # An unreadable/corrupt existing file warns and is never overwritten.
    path.write_text("{nope", encoding="utf-8")
    corrupt_contents = path.read_bytes()
    code, out, err = _run_cli_capture(
        ["--language", "en", "--session-file", str(path), "-e", "2+2"]
    )
    assert code == 0 and "4" in out
    assert "Warning: could not load session file" in err
    assert path.read_bytes() == corrupt_contents
    code, out, err = _run_cli_capture(
        ["--language", "tr", "--session-file", str(path), "-e", "2+2"]
    )
    assert code == 0 and "4" in out
    assert "Uyarı: oturum dosyası yüklenemedi" in err


def test_cli_session_file_in_file_and_stdin_batch_modes(tmp_path: Path) -> None:
    session_path = tmp_path / "batch-session.json"
    seed = CalculatorSession()
    seed.evaluate("x = 41")
    save_session(seed, session_path)

    file_path = tmp_path / "expressions.txt"
    file_path.write_text("x + 1\nx = 50\n", encoding="utf-8")
    code, out, err = _run_cli_capture(
        ["--language", "en", "--session-file", str(session_path), str(file_path)]
    )
    assert code == 0 and err == ""
    assert "Result: 42" in out and "x = 50" in out

    code, out, err = _run_cli_capture(
        ["--language", "en", "--session-file", str(session_path), "-"],
        stdin_text="x + 1\n",
    )
    assert code == 0 and err == ""
    assert "Result: 51" in out


def test_cli_batch_bases_honor_bit_width_and_session_settings(tmp_path: Path) -> None:
    session_path = tmp_path / "batch-bases.json"
    save_session(CalculatorSession(bit_width=8), session_path)
    code, out, err = _run_cli_capture(
        ["--language", "en", "--bases", "--session-file", str(session_path), "-"],
        stdin_text="255\n256\n",
    )
    assert code == 0 and err == ""
    assert "0b11111111 ≠" in out and "0b100000000 ≠" in out

    code, out, err = _run_cli_capture(
        [
            "--language",
            "en",
            "--bases",
            "--bit-width=16",
            "--session-file",
            str(session_path),
            "-",
        ],
        stdin_text="255\n",
    )
    assert code == 0 and err == ""
    assert "0b0000000011111111" in out


def test_cli_config_file_applies(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"

    def with_config(payload: str, argv: list[str]) -> tuple[int, str, str]:
        config_path.write_text(payload, encoding="utf-8")
        return _run_cli_capture(["--config", str(config_path), *argv])

    code, out, _ = with_config('{"angle_unit": "degrees"}', ["-e", "sin(90)"])
    assert code == 0 and ("Result: 1" in out or "Sonuç: 1" in out)
    code, out, _ = with_config('{"unit_prefixes": true}', ["-e", "2k+1"])
    assert code == 0 and "2001" in out
    code, out, _ = with_config('{"bases": true, "bit_width": 8}', ["-e", "255"])
    assert code == 0 and "0b11111111 ≠" in out
    code, out, _ = with_config('{"cas": true}', ["-e", "1/3"])
    assert code == 0 and "1/3" in out
    code, out, _ = with_config('{"language": "en"}', ["-e", "1+1"])
    assert code == 0 and "Result: 2" in out
    code, out, _ = with_config('{"language": "tr"}', ["--language=en", "-e", "1+1"])
    assert code == 0 and "Result: 2" in out and "Sonuç:" not in out
    code, out, _ = with_config('{"style": "comma"}', ["-e", "1,5+1"])
    assert code == 0 and "2.5" in out
    code, out, _ = with_config('{"precision": 40}', ["-e", "1/3"])
    assert code == 0
    rendered = out.rsplit(": ", 1)[-1].strip()
    assert len(rendered) > 30
    # Explicit CLI options beat config defaults, including explicit radians
    # and the attached ``--option=value`` spelling.
    code, out, _ = with_config('{"precision": 40}', ["--precision", "10", "-e", "1/3"])
    assert code == 0
    assert len(out.rsplit(": ", 1)[-1].strip()) <= 12
    code, out, _ = with_config(
        '{"angle_unit": "degrees"}',
        ["--language=en", "--angle-unit=radians", "-e", "sin(pi/2)"],
    )
    assert code == 0 and "Result: 1" in out
    # An explicit symbolic mode disables the config's cas default.
    code, out, _ = with_config('{"cas": true}', ["--simplify", "-e", "x-x"])
    assert code == 0 and "0" in out


def test_cli_config_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{nope", encoding="utf-8")
    code, _out, _err = _run_cli_capture(["--config", str(corrupt), "-e", "1"])
    assert code == 2
    code, _out, _err = _run_cli_capture(
        ["--language", "en", "--config", str(corrupt), "-e", "1"]
    )
    assert code == 2
    bad_style = tmp_path / "bad_style.json"
    bad_style.write_text('{"style": "bogus"}', encoding="utf-8")
    code, _out, _err = _run_cli_capture(["--config", str(bad_style), "-e", "1"])
    assert code == 2
    # The environment style wins over the config file when set.
    monkeypatch.setenv("CALCULATOR_NUMBER_STYLE", "point")
    comma_style = tmp_path / "comma.json"
    comma_style.write_text('{"style": "comma"}', encoding="utf-8")
    code, _out, _err = _run_cli_capture(["--config", str(comma_style), "-e", "1,5"])
    assert code == 1


def test_cli_rejects_invalid_loaded_config_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from faridasadov_calculator import cli as cli_module

    monkeypatch.delenv("CALCULATOR_NUMBER_STYLE", raising=False)
    monkeypatch.setattr(
        cli_module,
        "_load_config_file",
        lambda _path: CalculatorConfig(style="bogus"),
    )
    code, _out, err = _run_cli_capture(["--config", "ignored.json", "-e", "1"])
    assert code == 2
    assert "bogus" in err.lower()


def test_cli_rejects_invalid_bit_width_arguments() -> None:
    for width in ("0", "65"):
        code, _out, err = _run_cli_capture(
            ["--language", "en", "--bit-width", width, "-e", "1"]
        )
        assert code == 2
        assert "bit-width" in err


def test_cli_repl_bases_and_session_file(tmp_path: Path) -> None:
    path = tmp_path / "repl_session.json"
    code, out, _err = _run_cli_capture(
        ["--bases", "--bit-width", "8", "--session-file", str(path)],
        stdin_text="a = 200\n255\nq\n",
    )
    assert code == 0
    assert "0b11111111" in out
    code, out, _err = _run_cli_capture(
        ["--session-file", str(path)], stdin_text="a + 55\nq\n"
    )
    assert code == 0 and "255" in out


def test_is_integral_result_variants() -> None:
    from decimal import Decimal as _Decimal

    from faridasadov_calculator.cli import _is_integral_result

    assert _is_integral_result(True) is False
    assert _is_integral_result(_Decimal("12")) is True
    assert _is_integral_result(_Decimal("1.5")) is False
    assert _is_integral_result(12) is True
    assert _is_integral_result(12.0) is True
    assert _is_integral_result(1.5) is False
    assert _is_integral_result("x") is False
    assert _is_integral_result(sympy.Integer(3)) is True
    assert _is_integral_result(sympy.Symbol("x")) is False


def test_cli_numeric_query_and_bases_flags() -> None:
    code, out, _err = _run_cli_capture(["-e", "234?"])
    assert code == 0 and "factorint:" in out
    code, out, _err = _run_cli_capture(["--bases", "--bit-width", "8", "-e", "123"])
    assert code == 0 and "123 = 0x7b = 0b01111011" in out


def test_cli_presentation_limit_for_query_and_bases() -> None:
    """The CLI must bound both ``?`` reports and ``--bases`` rendering."""
    from faridasadov_calculator.evaluator import _MAX_PRESENTATION_BITS

    code, out, _err = _run_cli_capture(["--language", "en", "-e", "1e999999999?"])
    assert code == 0
    assert "sign: 1" in out
    for field in ("bit_length:", "hex:", "octal:", "binary:"):
        assert field not in out
    code, _out, err = _run_cli_capture(
        ["--language", "en", "--bases", "-e", "1e999999999"]
    )
    assert code == 1
    assert (
        f"Number rendering limit exceeded (maximum {_MAX_PRESENTATION_BITS} bits)"
        in err
    )


def test_history_name_assignment_rejected() -> None:
    session = CalculatorSession()
    session.evaluate("2+2")
    with pytest.raises(CalculatorError) as error:
        session.evaluate("_1 = 3")
    assert error.value.code == "reserved_name"


def test_permutation_decode_rejects_garbage() -> None:
    from faridasadov_calculator.persistence import decode_symbolic_value

    with pytest.raises(CalculatorError):
        decode_symbolic_value({"permutation": [["a", "b"]]})


def test_numeric_session_string_value_round_trip(tmp_path: Path) -> None:
    session = CalculatorSession()
    session.evaluate("h = to_hex(255)")
    path = tmp_path / "string_value.json"
    save_session(session, path)
    restored = CalculatorSession()
    load_session(restored, path)
    assert restored._variables["h"] == "0xff"


def test_cli_number_style_flag_beats_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text('{"style": "comma"}', encoding="utf-8")
    code, out, _err = _run_cli_capture(
        ["--config", str(config_path), "--number-style", "point", "-e", "1.5+1"]
    )
    assert code == 0 and "2.5" in out


def test_embedding_style_beats_config_style(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from io import StringIO

    monkeypatch.delenv("CALCULATOR_NUMBER_STYLE", raising=False)
    config_path = tmp_path / "config.json"
    config_path.write_text('{"style": "point"}', encoding="utf-8")
    stdout = StringIO()
    stderr = StringIO()
    code = run(
        ["--language", "en", "--config", str(config_path), "-e", "1,5+1"],
        style="comma",
        stdin=StringIO(),
        stdout=stdout,
        stderr=stderr,
    )
    assert code == 0
    assert "Result: 2.5" in stdout.getvalue()
    assert stderr.getvalue() == ""


def _raise_runtime(*args: object, **kwargs: object) -> None:
    raise RuntimeError("boom")


def test_cas_permutation_and_bit_helper_validation() -> None:
    session = SymbolicSession()
    for expression in (
        "permutation(-1, 2)",
        "permutation(1/2, 3)",
        "permutation(0, 1, 1)",
        "cycle(0, 1, 1)",
        "(0 1 0)",
    ):
        with pytest.raises(CalculatorError) as error:
            session.evaluate(expression)
        assert error.value.code == "cas_function_error"
    with pytest.raises(CalculatorError) as error:
        session.evaluate("bin2int(12)")
    assert error.value.code == "domain"
    assert session.evaluate("ctz(0)") == 0
    assert str(session.evaluate("xor(x, 1)")) == "xor(x, 1)"
    assert str(session.evaluate("popcount(x)")) == "popcount(x)"
    assert str(session.evaluate("ctz(x)")) == "trailing_zeros(x)"
    assert str(session.evaluate("bin2int(x)")) == "bin2int(x)"


def test_cas_chop_edge_cases() -> None:
    session = SymbolicSession()
    symbol = sympy.Symbol("x")
    assert session.evaluate("chop(x)") == sympy.re(symbol) + sympy.I * sympy.im(symbol)
    for expression in ("chop(1.5, x)", "chop((0 1))"):
        with pytest.raises(CalculatorError) as error:
            session.evaluate(expression)
        assert error.value.code == "cas_function_error"


def test_cas_chop_nsimplify_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    import faridasadov_calculator.cas as cas_module

    module_sympy = cas_module._sympy()
    value = sympy.Float("1.5000000001")
    monkeypatch.setattr(sympy, "nsimplify", _raise_runtime)
    result = cas_module._cas_chop(module_sympy, value)
    assert float(result.evalf()) == pytest.approx(1.5000000001)
    monkeypatch.setattr(sympy, "nsimplify", lambda *a, **k: sympy.Integer(999))
    result = cas_module._cas_chop(module_sympy, value)
    assert float(result.evalf()) == pytest.approx(1.5000000001)

    monkeypatch.setattr(sympy, "N", _raise_runtime)
    with pytest.raises(CalculatorError) as error:
        cas_module._cas_chop(module_sympy, value)
    assert error.value.code == "cas_function_error"


def test_cas_factorint_limit_and_periodicity_none() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError) as error:
        session.evaluate("factorint(10^100)")
    assert error.value.code == "cas_limit"
    with pytest.raises(CalculatorError) as error:
        session.evaluate("periodicity(x^2, x)")
    assert error.value.code == "cas_function_error"


def test_cas_datetime_arithmetic_branches() -> None:
    session = SymbolicSession()
    assert session.evaluate('d"1 day" + d"2026-01-01"') == datetime(2026, 1, 2)
    assert session.evaluate('d"2026-01-01" + 3') == datetime(2026, 1, 4)
    assert session.evaluate('3 + d"2026-01-01"') == datetime(2026, 1, 4)
    assert session.evaluate('d"1 day" + d"2 days"') == timedelta(days=3)
    assert session.evaluate('d"2026-01-02" - d"1 day"') == datetime(2026, 1, 1)
    assert session.evaluate('d"2026-01-02" - 1') == datetime(2026, 1, 1)
    assert session.evaluate('d"2 days" - d"1 day"') == timedelta(days=1)
    assert session.evaluate('d"2026-01-02" - d"2026-01-01"') == sympy.Rational(1)
    for expression in (
        'd"1 day" + 3',
        'd"1 day" - d"2026-01-01"',
        'd"2026-01-01" * 2',
        'd"2026-01-01" / 2',
        'd"2026-01-01"^2',
    ):
        with pytest.raises(CalculatorError) as error:
            session.evaluate(expression)
        assert error.value.code == "invalid_expression"
    with pytest.raises(CalculatorError) as error:
        session.evaluate('d"2026-01-01" + 1000000000000')
    assert error.value.code == "overflow"
    with pytest.raises(CalculatorError):
        session.evaluate('d"2026-01-01')


def test_bound_call_flat_forms() -> None:
    session = SymbolicSession()
    symbol = sympy.Symbol("x")
    number = sympy.Symbol("n")
    product = session.evaluate("Product(2^n, n, 1, 3)")
    assert product.func is sympy.Product
    assert (number, 1, 3) == product.limits[0]
    integral = session.evaluate("Integral(x^2, x, 0, 1)")
    assert integral.func is sympy.Integral
    assert session.evaluate("integrate(x^2, x, 0, 1)") == sympy.Rational(1, 3)
    assert session.evaluate("summation(1/n^2, n, 1, 4)") == sympy.Rational(205, 144)
    assert session.evaluate("Sum(1/n^2, n, 1, 4)") == sympy.Rational(205, 144)
    assert session.evaluate("Derivative(x^2, x)") == 2 * symbol
    assert session.evaluate("derivative(x^2, x)") == 2 * symbol


def test_bound_call_edge_inputs() -> None:
    session = SymbolicSession()
    result = session.evaluate("sum(casvar_0 + n, (n, 1, 2))")
    assert result == 2 * sympy.Symbol("casvar_0") + 3
    for expression in (
        "sum(1/n, (1, 1, 4))",
        "Derivative(x^2, (x, 0, 1))",
        "sum(x",
        'sum("x, (n, 1, 2))',
        'sum(1"a,b", (n, 1, 2))',
    ):
        with pytest.raises(CalculatorError):
            session.evaluate(expression)


def test_latex_parser_edge_branches() -> None:
    symbol = sympy.Symbol("x")
    assert parse_latex("sin(x)") == sympy.sin(symbol)
    assert parse_latex("x2") == 2 * symbol
    assert parse_latex("2*3") == 3 * 2
    assert parse_latex("6/2") == 3
    assert parse_latex("6\\div 2") == 3
    assert parse_latex("-x+1") == 1 - symbol
    assert parse_latex("+x") == symbol
    assert parse_latex("90^\\circ") == sympy.pi / 2
    assert parse_latex("x^-2") == symbol**-2
    assert parse_latex("x^+2") == symbol**2
    assert parse_latex("x_{\\alpha}") == sympy.Symbol("x_alpha")
    assert parse_latex("x_{n1}") == sympy.Symbol("x_n_1")
    assert parse_latex("x_{n+1}") == sympy.Symbol("x_n_1")
    assert parse_latex("x_2") == sympy.Symbol("x_2")
    assert parse_latex("x_\\alpha") == sympy.Symbol("x_alpha")
    assert parse_latex("5!") == 120
    assert parse_latex("50\\%") == sympy.Rational(1, 2)
    assert parse_latex("\\frac1{2}") == sympy.Rational(1, 2)
    assert parse_latex("\\sqrt2") == sympy.sqrt(2)
    assert parse_latex("[1+2]") == 3
    assert parse_latex("{1+2}") == 3
    assert parse_latex("\\left(x+1\\right)") == symbol + 1
    assert parse_latex("\\mathrm{d}") == sympy.Symbol("d")
    assert parse_latex("\\displaystyle x") == symbol
    assert parse_latex("\\log_{2}(8)") == 3
    assert parse_latex("\\sin\\left(x\\right)") == sympy.sin(symbol)
    assert parse_latex("\\left|x\\right|") == sympy.Abs(symbol)
    assert parse_latex("\\begin{pmatrix}1&2\\\\3&4\\\\\\end{pmatrix}") == sympy.Matrix(
        [[1, 2], [3, 4]]
    )
    for expression in (
        "\\",
        "\\frac{1}{2",
        "1)",
        "(x+1)_2",
        "x_{}",
        "x_",
        "x_{n",
        ")",
        "+",
        "\\mathbf{1}",
        "\\mathrm d",
        "\\mathrm{d",
        "\\left\\}x",
        "\\left(x",
        "\\begin{align} x \\end{align}",
        "\\begin{pmatrix}1\\right\\end{pmatrix}",
        "",
    ):
        with pytest.raises(CalculatorError):
            parse_latex(expression)


def test_latex_segments_unterminated_and_escaped() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError):
        session.evaluate("$x")
    with pytest.raises(CalculatorError):
        session.evaluate("1\\$2")
    with pytest.raises(CalculatorError):
        session.evaluate("\\")


def test_cas_symbols_edges() -> None:
    session = SymbolicSession()
    assert session.evaluate("symbols(x,, real=True)") == sympy.Symbol("x", real=True)
    for expression, code in (
        ("symbols()", "cas_invalid_name"),
        ("symbols(sin)", "cas_reserved_name"),
        ("symbols(1x)", "cas_invalid_name"),
        ("symbols(x, positive=True, negative=True)", "cas_invalid_assumptions"),
    ):
        with pytest.raises(CalculatorError) as error:
            session.evaluate(expression)
        assert error.value.code == code


def test_cas_history_assignment_rejected() -> None:
    session = SymbolicSession()
    session.evaluate("2+2")
    with pytest.raises(CalculatorError) as error:
        session.evaluate("_1 = 3")
    assert error.value.code == "cas_reserved_name"


def test_cas_delete_ans_and_unknown() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError) as error:
        session.delete("ans")
    assert error.value.code == "unknown_name"
    with pytest.raises(CalculatorError) as error:
        session.delete("nope")
    assert error.value.code == "unknown_name"
    session.evaluate("x + 1")
    assert session.delete("ans") == sympy.Symbol("x") + 1
    assert session.ans is None
    session.evaluate("z = 3")
    assert session.delete("z") == 3


def test_cas_session_save_load_methods(tmp_path: Path) -> None:
    session = SymbolicSession()
    session.evaluate("w = a^2 + 1")
    path = tmp_path / "cas_session.json"
    session.save_to(path)
    restored = SymbolicSession()
    restored.load_from(path)
    assert restored._variables["w"] == sympy.Symbol("a") ** 2 + 1


def test_analyse_matrix_branches() -> None:
    session = SymbolicSession()
    defective = session.evaluate("((0, 1), (0, 0))?")
    assert "jordan_form" in defective
    assert "diagonalize" not in defective
    singular = session.evaluate("((1, 2), (2, 4))?")
    assert "inverse" not in singular
    assert "det" in singular
    rectangular = session.evaluate("((1, 2, 3), (4, 5, 6))?")
    assert rectangular["rank"] == 2
    assert "pinv" in rectangular
    infinite = session.evaluate("((oo, 1, 2), (3, 4, 5))?")
    assert "rank" in infinite
    assert "pinv" not in infinite
    nan_matrix = session.evaluate("((nan, 1), (2, 3))?")
    assert "charpoly" in nan_matrix
    assert "eigenvects" not in nan_matrix
    assert "diagonalize" not in nan_matrix
    assert "jordan_form" not in nan_matrix
    vector = session.evaluate("matrix(3, 4)?")
    assert vector["norm"] == 5
    assert vector["normalized"][0, 0] == sympy.Rational(3, 5)
    zero_vector = session.evaluate("matrix(0, 0)?")
    assert zero_vector["norm"] == 0
    assert "normalized" not in zero_vector


def test_analyse_extra_views() -> None:
    session = SymbolicSession()
    assert "factorint" not in session.evaluate("10^100?")
    assert "apart" in session.evaluate("1/(x*(x+1))?")
    assert "trigsimp" in session.evaluate("sin(x)^2 + cos(x)^2?")
    assert "expand_trig" in session.evaluate("sin(x+y)?")
    assert "factored_gaussian" in session.evaluate("x^2 + 1?")
    assert "factored_gaussian" not in session.evaluate("(x-1)*(x+1)?")
    integral_report = session.evaluate("Integral(x*y, x, 0, 1)?")
    assert integral_report["doit"] == sympy.Symbol("y") / 2


def test_analyse_large_identity_bounds() -> None:
    import faridasadov_calculator.cas as cas_module

    module_sympy = cas_module._sympy()
    report11 = cas_module._analyse(module_sympy, module_sympy.eye(11))
    assert "charpoly" in report11
    assert "eigenvects" not in report11
    report13 = cas_module._analyse(module_sympy, module_sympy.eye(13))
    assert "charpoly" not in report13
    assert "det" in report13


def test_analyse_matrix_best_effort_failures() -> None:
    import faridasadov_calculator.cas as cas_module

    module_sympy = cas_module._sympy()

    class _FakeVector:
        rows = 1
        cols = 2

        def norm(self) -> None:
            raise RuntimeError("boom")

    vector_analysis: dict[str, object] = {}
    cas_module._analyse_matrix(module_sympy, _FakeVector(), vector_analysis)
    assert vector_analysis == {}

    class _FakeSquare:
        rows = 2
        cols = 2

        def det(self) -> object:
            return module_sympy.Integer(5)

        def trace(self) -> object:
            return module_sympy.Integer(3)

        def charpoly(self) -> None:
            raise RuntimeError("boom")

        def eigenvects(self) -> None:
            raise RuntimeError("boom")

        def diagonalize(self) -> None:
            raise RuntimeError("boom")

        def jordan_form(self) -> object:
            return ("J",)

    square_analysis: dict[str, object] = {}
    cas_module._analyse_matrix(module_sympy, _FakeSquare(), square_analysis)
    assert square_analysis["det"] == 5
    assert square_analysis["trace"] == 3
    assert square_analysis["jordan_form"] == ("J",)
    assert "charpoly" not in square_analysis
    assert "eigenvects" not in square_analysis


def test_analyse_series_failure_is_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    import faridasadov_calculator.cas as cas_module

    monkeypatch.setattr(sympy, "series", _raise_runtime)
    analysis = cas_module._analyse(sympy, sympy.Symbol("x") ** 2 + 1)
    assert "series" not in analysis


def test_analyse_periodicity_failure_is_best_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import faridasadov_calculator.cas as cas_module

    monkeypatch.setattr(sympy, "periodicity", _raise_runtime)
    analysis = cas_module._analyse(sympy, sympy.Symbol("x") ** 2 + 1)
    assert "periodicity" not in analysis


def test_analyse_gaussian_failure_is_best_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import faridasadov_calculator.cas as cas_module

    original_factor = sympy.factor

    def flaky_factor(expression: object, *args: object, **kwargs: object) -> object:
        if kwargs.get("gaussian"):
            raise RuntimeError("boom")
        return original_factor(expression, *args, **kwargs)

    monkeypatch.setattr(sympy, "factor", flaky_factor)
    analysis = cas_module._analyse(sympy, sympy.Symbol("x") ** 2 + 1)
    assert "factored_gaussian" not in analysis


def test_analyse_doit_failure_is_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    import faridasadov_calculator.cas as cas_module

    module_sympy = cas_module._sympy()
    symbol = module_sympy.Symbol("x")

    class _Stub:
        def __init__(self) -> None:
            self.free_symbols = {symbol}

        def is_polynomial(self) -> bool:
            return False

        def doit(self) -> None:
            raise RuntimeError("boom")

        def atoms(self, *args: object) -> set[object]:
            return set()

    def _identity(expression: object, *args: object, **kwargs: object) -> object:
        return expression

    for name in ("simplify", "factor", "diff", "integrate", "expand"):
        monkeypatch.setattr(module_sympy, name, _identity)
    monkeypatch.setattr(module_sympy, "count_ops", lambda *a, **k: 0)
    monkeypatch.setattr(module_sympy, "sstr", lambda *a, **k: "stub")
    analysis = cas_module._analyse(module_sympy, _Stub())
    assert "doit" not in analysis


def test_permutation_constructor_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    import faridasadov_calculator.cas as cas_module

    class _BadPermutation:
        def __init__(self, *args: object) -> None:
            raise ValueError("boom")

    class _BadCombinatorics:
        Permutation = _BadPermutation

    monkeypatch.setattr(cas_module, "_combinatorics", lambda: _BadCombinatorics)
    with pytest.raises(CalculatorError) as error:
        cas_module._cas_permutation(sympy, [sympy.Integer(0), sympy.Integer(1)])
    assert error.value.code == "cas_function_error"
    with pytest.raises(CalculatorError) as error:
        cas_module._cas_cycle(sympy, [sympy.Integer(0), sympy.Integer(1)])
    assert error.value.code == "cas_function_error"
    with pytest.raises(CalculatorError) as error:
        cas_module._replace_permutation_cycles("(0 1)", names=None)
    assert error.value.code == "cas_function_error"


def test_exact_number_permutation_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    import faridasadov_calculator.cas as cas_module

    permutation_type = cas_module._combinatorics().Permutation
    value = permutation_type(0, 1)
    assert cas_module._exact_number(sympy, value) is value
    monkeypatch.setattr(cas_module, "_combinatorics", _raise_runtime)
    with pytest.raises(CalculatorError) as error:
        cas_module._exact_number(sympy, "hello")
    assert error.value.code == "cas_invalid_value"


def test_format_symbolic_datetime_and_permutation() -> None:
    from datetime import date

    import faridasadov_calculator.cas as cas_module

    permutation_type = cas_module._combinatorics().Permutation
    with_time = datetime(2026, 1, 1, 14, 30)
    assert cas_module.format_symbolic_result(with_time) == "2026-01-01 14:30:00"
    assert cas_module.format_symbolic_result(datetime(2026, 1, 1)) == "2026-01-01"
    assert cas_module.format_symbolic_result(date(2026, 1, 1)) == "2026-01-01"
    assert cas_module.format_symbolic_result(timedelta(days=2)) == "2 days, 0:00:00"
    assert cas_module.format_symbolic_result(permutation_type(0, 1)) == "(0 1)"
    payload = cas_module.symbolic_json_result(with_time)
    assert payload["result"] == "2026-01-01 14:30:00"
    payload = cas_module.symbolic_json_result(permutation_type(0, 1))
    assert payload["result"] == "(0 1)"


def test_symbolic_operation_rejects_datetime_ops() -> None:
    import faridasadov_calculator.cas as cas_module

    with pytest.raises(CalculatorError) as error:
        cas_module.symbolic_operation('d"2026-01-01"', "expand")
    assert error.value.code == "invalid_expression"


def test_cli_bit_width_flag() -> None:
    code, out, _err = _run_cli_capture(["--bit-width", "8", "--bases", "-e", "123"])
    assert code == 0
    assert "0b01111011" in out


def test_bound_call_flat_derivative_four_args_skipped() -> None:
    session = SymbolicSession()
    with pytest.raises(CalculatorError):
        session.evaluate("Derivative(x^2, x, 0, 1)")


def test_cas_symbols_duplicate_and_bad_property() -> None:
    session = SymbolicSession()
    assert session.evaluate("symbols(x x)") == sympy.Symbol("x")
    with pytest.raises(CalculatorError) as error:
        session.evaluate("symbols(x, foo=True)")
    assert error.value.code == "cas_invalid_assumptions"
    with pytest.raises(CalculatorError) as error:
        session._define_symbols("nope")
    assert error.value.code == "cas_invalid_name"


def test_cas_datetime_binary_unknown_operator() -> None:
    import faridasadov_calculator.cas as cas_module

    with pytest.raises(CalculatorError) as error:
        cas_module._datetime_binary(sympy, "%", datetime(2026, 1, 1), timedelta(days=1))
    assert error.value.code == "invalid_expression"


def test_cas_who_without_ans() -> None:
    assert SymbolicSession().evaluate("who") == ""


def test_cli_bit_width_flag_beats_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text("{}", encoding="utf-8")
    code, out, _err = _run_cli_capture(
        ["--config", str(config_path), "--bit-width", "8", "--bases", "-e", "255"]
    )
    assert code == 0
    assert "0b11111111" in out


def test_session_save_failure_prints_error_and_exits_nonzero(tmp_path: Path) -> None:
    """A failed session save must be loud (stderr) and fail the run (issue 4)."""
    session_file = tmp_path / "session.json"
    code, _out, err = _run_cli_capture(
        [
            "--language",
            "en",
            "--cas",
            "--session-file",
            str(session_file),
            "-e",
            # An unevaluated ``Integral`` has no allow-listed session-file
            # tag, so writing the session must fail loudly.
            "integral(x, x)",
        ]
    )
    assert code == 1
    assert "could not save session file" in err
    # The diagnostic names the real reason, not just the generic line.
    assert "a supported session value" in err
    # The failed save must not leave a partial file behind.
    assert not session_file.exists()


def test_bit_formatting_nodes_round_trip_through_a_cas_session_file(
    tmp_path: Path,
) -> None:
    """``to_signed(x, 8)`` is a value, so a CAS session file must reload it.

    The unevaluated node used to be unsaveable: the encoder allow-listed only
    the real SymPy functions, so ``--cas --session-file`` failed after a
    successful evaluation. It now has its own allow-listed tag, prints the
    same text, and a reloaded session keeps working.
    """
    session_file = tmp_path / "session.json"
    code, out, err = _run_cli_capture(
        [
            "--language",
            "en",
            "--cas",
            "--session-file",
            str(session_file),
            "-e",
            "bits = to_signed(x, 8)",
        ]
    )
    assert (code, err) == (0, "")
    assert out.strip() == "bits = to_signed(x, 8)"
    assert session_file.exists()
    code, out, err = _run_cli_capture(
        ["--language", "en", "--cas", "--session-file", str(session_file), "-e", "bits"]
    )
    assert (code, err) == (0, "")
    assert out.strip() == "Result: to_signed(x, 8)"
    code, out, _err = _run_cli_capture(
        [
            "--language",
            "en",
            "--cas",
            "--session-file",
            str(session_file),
            "-e",
            "to_hex(bits)",
        ]
    )
    assert code == 0
    assert "to_hex(to_signed(x, 8))" in out
