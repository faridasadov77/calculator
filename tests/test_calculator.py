"""Tests for calculator module."""

import io
import math
import re
import runpy
from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest

from faridasadov_calculator import (
    AmbiguousNumberError,
    CalculatorError,
    NumberStyle,
    evaluate_expression,
    main,
    parse_number,
    parse_style,
    tokenize,
)


class TestParseNumber:
    """Test cases for parse_number function."""

    def test_valid_integers(self) -> None:
        assert parse_number("5") == 5.0
        assert parse_number("-10") == -10.0
        assert parse_number("0") == 0.0

    def test_valid_floats(self) -> None:
        assert parse_number("3.14") == 3.14
        assert parse_number("-2.5") == -2.5
        assert parse_number("0.0") == 0.0

    def test_negative_zero_normalized_to_zero(self) -> None:
        # The standalone API mirrors expression evaluation and display, all of
        # which normalize -0.0 to +0.0.
        assert parse_number("-0.0") == 0.0
        assert parse_number("-0") == 0.0
        assert math.copysign(1.0, parse_number("-0.0")) == 1.0
        assert math.copysign(1.0, parse_number("-0")) == 1.0
        # A genuinely nonzero value is unaffected.
        assert parse_number("-0.5") == -0.5

    def test_scientific_notation(self) -> None:
        assert parse_number("1e5") == 100000.0
        assert parse_number("2.5e-3") == 0.0025

    def test_whitespace_handling(self) -> None:
        assert parse_number("  42  ") == 42.0
        assert parse_number("\t3.14\n") == 3.14

    def test_empty_string(self) -> None:
        with pytest.raises(ValueError, match="Boş sayı girişi"):
            parse_number("")
        with pytest.raises(ValueError, match="Boş sayı girişi"):
            parse_number("   ")

    def test_invalid_format(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("abc")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("5.2.3")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("5+")

    def test_nan_rejected(self) -> None:
        with pytest.raises(ValueError, match="NaN"):
            parse_number("nan")
        with pytest.raises(ValueError, match="NaN"):
            parse_number("NaN")

    def test_infinity_rejected(self) -> None:
        with pytest.raises(ValueError, match="Sonsuz"):
            parse_number("inf")
        with pytest.raises(ValueError, match="Sonsuz"):
            parse_number("-inf")
        with pytest.raises(ValueError, match="Sonsuz"):
            parse_number("infinity")

    def test_ascii_grammar_accepted_forms(self) -> None:
        assert parse_number("+5") == 5.0
        assert parse_number(".5") == 0.5
        assert parse_number("5.") == 5.0
        assert parse_number("1E5") == 100000.0
        assert parse_number("5e+3") == 5000.0
        assert parse_number("2.5E-3") == 0.0025

    def test_non_ascii_digits_rejected(self) -> None:
        # float() would parse these; the calculator's grammar does not.
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("١٢")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("１２３")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("²")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("1e²")

    def test_underscore_separators_rejected(self) -> None:
        # float() treats underscores as digit separators; the grammar does not.
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("1_000")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("1_000.5")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            parse_number("1e_5")

    def test_overflow_and_underflow_messages_preserved(self) -> None:
        with pytest.raises(ValueError, match="taşma"):
            parse_number("1e1000000000")
        with pytest.raises(ValueError, match="alt taşma"):
            parse_number("1e-1000000000")
        # Decimal also imposes a hard exponent-field limit; convert those
        # errors into the calculator's stable error family too.
        for literal, code in (
            ("1e999999999999999999999999", "overflow"),
            ("1e-999999999999999999999999", "underflow"),
        ):
            with pytest.raises(CalculatorError) as error:
                parse_number(literal)
            assert error.value.code == code
        # ...but an all-zero mantissa is an exact zero, not underflow.
        assert parse_number("0e-400") == 0.0

    def test_expressions_reject_the_same_inputs(self) -> None:
        # The tokenizer already rejected these; parse_number now agrees.
        with pytest.raises(ValueError):
            evaluate_expression("١٢")
        with pytest.raises(ValueError):
            evaluate_expression("1_000")

    @pytest.mark.parametrize("value", [b"1", ["1"], 1])
    def test_non_string_input_has_a_consistent_type_error(self, value: object) -> None:
        with pytest.raises(TypeError, match="string"):
            parse_number(cast(str, value))
        with pytest.raises(TypeError, match="expression"):
            tokenize(cast(str, value))
        with pytest.raises(TypeError, match="expression"):
            evaluate_expression(cast(str, value))


def _raised(style: NumberStyle, src: str) -> BaseException | None:
    """Return the exception evaluating ``src`` raises, or None."""
    try:
        evaluate_expression(src, style)
    except ValueError as error:
        return error
    return None


class TestEvaluateExpression:
    """Test cases for evaluate_expression function (full expression evaluation)."""

    def test_cli_formats_results_to_round_trip_precision(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        expressions = iter(("2 + 3 * 4", "0.1 + 0.2", "q"))
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive",
            lambda _prompt: next(expressions),
        )

        main([])

        output = capsys.readouterr().out
        assert "Sonuç: 14\n" in output
        assert "Sonuç: 0.30000000000000004\n" in output

    def test_cli_skips_blank_input(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        expressions = iter(("   ", "2 + 3", "q"))
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive",
            lambda _prompt: next(expressions),
        )

        main([])

        output = capsys.readouterr().out
        assert "Hata:" not in output
        assert "Sonuç: 5\n" in output

    def test_cli_displays_negative_zero_as_zero(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        expressions = iter(("-0", "0 / -1", "q"))
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive",
            lambda _prompt: next(expressions),
        )

        main([])

        output = capsys.readouterr().out
        assert output.count("Sonuç: 0\n") == 2
        assert "Sonuç: -0\n" not in output

    @pytest.mark.parametrize("expression", ["-0", "-0.0", "0 * -1"])
    def test_expression_results_normalize_negative_zero(self, expression: str) -> None:
        result = evaluate_expression(expression)
        assert result == 0.0
        assert math.copysign(1.0, result) == 1.0

    def test_cli_reports_invalid_input_and_continues(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        expressions = iter(("?", "q"))
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive",
            lambda _prompt: next(expressions),
        )

        main([])

        output = capsys.readouterr().out
        assert "Hata: Geçersiz karakter: '?'" in output
        assert "Güle güle!" in output

    def test_cli_handles_keyboard_interrupt(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def interrupt(_prompt: str) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr("faridasadov_calculator.cli._read_interactive", interrupt)

        main([])

        output = capsys.readouterr().out
        assert "Çıkılıyor..." in output
        assert "Güle güle!" in output

    def test_cli_handles_eof(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def eof(_prompt: str) -> None:
            raise EOFError

        monkeypatch.setattr("faridasadov_calculator.cli._read_interactive", eof)

        main([])

        output = capsys.readouterr().out
        assert "Çıkılıyor..." not in output
        assert "Güle güle!" in output

    def test_basic_operations(self) -> None:
        assert evaluate_expression("5 + 3") == 8.0
        assert evaluate_expression("10 - 4") == 6.0
        assert evaluate_expression("6 * 7") == 42.0
        assert evaluate_expression("20 / 4") == 5.0

    def test_operator_precedence(self) -> None:
        # Multiplication/division before addition/subtraction
        assert evaluate_expression("5 + 3 * 2") == 11.0  # 5 + (3*2) = 11
        assert evaluate_expression("10 - 4 / 2") == 8.0  # 10 - (4/2) = 8
        assert evaluate_expression("3 * 4 + 5") == 17.0  # (3*4) + 5 = 17
        assert evaluate_expression("20 / 4 - 2") == 3.0  # (20/4) - 2 = 3

    def test_left_to_right_associativity(self) -> None:
        # Same precedence: left to right
        assert evaluate_expression("10 - 5 - 2") == 3.0  # (10-5)-2 = 3
        assert evaluate_expression("20 / 4 / 2") == 2.5  # (20/4)/2 = 2.5
        assert evaluate_expression("5 + 3 + 2") == 10.0  # (5+3)+2 = 10
        assert evaluate_expression("6 * 7 / 2") == 21.0  # (6*7)/2 = 21

    def test_parentheses(self) -> None:
        assert evaluate_expression("(5 + 3) * 2") == 16.0
        assert evaluate_expression("10 - (4 / 2)") == 8.0
        assert evaluate_expression("(3 + 2) * (4 - 1)") == 15.0
        assert evaluate_expression("((2 + 3) * 4)") == 20.0
        assert evaluate_expression("5 * (3 + 2)") == 25.0

    def test_negative_numbers(self) -> None:
        assert evaluate_expression("-5 + 3") == -2.0
        assert evaluate_expression("5 + -3") == 2.0
        assert evaluate_expression("-5 * -2") == 10.0
        assert evaluate_expression("5 * -2") == -10.0
        assert evaluate_expression("-10 / -2") == 5.0
        assert evaluate_expression("(-5) + 3") == -2.0
        assert evaluate_expression("5 * (-2 + 1)") == -5.0

    def test_decimals(self) -> None:
        assert evaluate_expression("2.5 + 1.5") == 4.0
        assert evaluate_expression("3.14 * 2") == 6.28
        assert evaluate_expression("10 / 4") == 2.5
        assert evaluate_expression("0.1 + 0.2") == pytest.approx(0.3)

    def test_flexible_spacing(self) -> None:
        assert evaluate_expression("5+3") == 8.0
        assert evaluate_expression("5 +3") == 8.0
        assert evaluate_expression("5+ 3") == 8.0
        assert evaluate_expression("  5  +  3  ") == 8.0
        assert evaluate_expression("(5+3)*2") == 16.0

    def test_complex_expressions(self) -> None:
        assert evaluate_expression("2 + 3 * 4 - 5 / 2") == 11.5  # 2 + 12 - 2.5 = 11.5
        assert evaluate_expression("(2 + 3) * (4 - 1) / 2") == 7.5
        assert evaluate_expression("10 - 2 * 3 + 4 / 2") == 6.0  # 10 - 6 + 2 = 6

    def test_empty_expression(self) -> None:
        with pytest.raises(ValueError, match="Boş ifade"):
            evaluate_expression("")
        with pytest.raises(ValueError, match="Boş ifade"):
            evaluate_expression("   ")

    def test_ascii_digits_only(self) -> None:
        for expression in ("١٢ + 1", "2²"):
            with pytest.raises(ValueError):
                evaluate_expression(expression)

    def test_invalid_format(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz karakter"):
            evaluate_expression("5 @ 3")
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression("(5 + 3")
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression("5 + 3)")
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression(")5 + 3(")

    def test_invalid_number(self) -> None:
        with pytest.raises(ValueError, match="Bilinmeyen fonksiyon veya sabit"):
            evaluate_expression("abc + 3")
        with pytest.raises(ValueError, match="Bilinmeyen fonksiyon veya sabit"):
            evaluate_expression("5 + xyz")
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            evaluate_expression("5.2.3 + 1")

    def test_nan_rejected(self) -> None:
        # nan/inf are now recognized as invalid numbers (not unknown names),
        # so the dedicated NaN/infinity message is used in expressions too.
        with pytest.raises(ValueError, match="NaN"):
            evaluate_expression("nan + 3")

    def test_infinity_rejected(self) -> None:
        # inf/infinity are now recognized as invalid numbers (not unknown
        # names), so the dedicated infinity message is used in expressions too.
        with pytest.raises(ValueError, match="Sonsuz"):
            evaluate_expression("inf + 3")
        with pytest.raises(ValueError, match="Sonsuz"):
            evaluate_expression("INFINITY - 1")
        # A literal beyond the Decimal range is rejected as overflow.
        with pytest.raises(ValueError, match="taşma"):
            evaluate_expression("1e1000000000")

    def test_divide_or_modulo_by_zero_is_localized_correctly(self) -> None:
        for expression in ("5 / 0", "5 % 0"):
            with pytest.raises(CalculatorError) as error:
                evaluate_expression(expression)
            assert "Sıfıra bölme" in str(error.value)
            assert "mod alma" in str(error.value)
            assert "modulo" in error.value.localized("en")

    def test_caret_exponent_alias(self) -> None:
        # '^' is an alias for '**': same precedence, same associativity.
        assert evaluate_expression("2 ^ 3") == 8.0
        assert evaluate_expression("2 ^ 3 ^ 2") == 512.0  # right-associative
        assert evaluate_expression("2 + 3 ^ 2") == 11.0  # binds tighter than +
        assert evaluate_expression("2 * 3 ^ 2") == 18.0
        assert evaluate_expression("-2 ^ 2") == -4.0  # like -2 ** 2
        assert evaluate_expression("(2 + 1) ^ 2") == 9.0

    def test_decimal_comma(self) -> None:
        # A comma directly between digits is a decimal separator.
        assert evaluate_expression("2,5", "auto") == 2.5
        assert evaluate_expression("2,5 + 1", "auto") == 3.5
        assert evaluate_expression("(2,5 + 1,5) * 2", "auto") == 8.0
        assert evaluate_expression("2,5e-1", "auto") == 0.25

    def test_decimal_comma_allows_surrounding_whitespace_in_comma_style(self) -> None:
        assert evaluate_expression("2 , 5", "comma") == 2.5
        assert evaluate_expression("2, 5", "comma") == 2.5
        assert evaluate_expression("2 ,5", "comma") == 2.5
        assert evaluate_expression("2 , 5e-1 + 1", "comma") == 1.25

    def test_decimal_comma_must_touch_digits_in_auto_style(self) -> None:
        # Auto mode retains its strict separator parsing.
        with pytest.raises(ValueError, match="Geçersiz karakter"):
            evaluate_expression("2 ,5", "auto")
        with pytest.raises(ValueError, match="Geçersiz karakter"):
            evaluate_expression("5,", "auto")
        # ...and repeated commas do not form a number.
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            evaluate_expression("2,5,6", "auto")

    @pytest.mark.parametrize(
        "src",
        [
            "1,000",
            "1.000",
            "1,000 + 1",
            "1.000 * 2",
            "12.345",
            "999,999",
            # The exponent is irrelevant to the ambiguity: the mantissa still
            # has two readings, so "1.000e2" must not slip through as 100.
            "1.000e2",
            "1,000e-2",
            "2 + 1.000E1",
            "sqrt(1,000)",
        ],
    )
    def test_ambiguous_literals_are_rejected(self, src: str) -> None:
        with pytest.raises(AmbiguousNumberError, match="Belirsiz sayı"):
            evaluate_expression(src, "auto")

    def test_ambiguity_error_names_both_values_and_the_way_out(self) -> None:
        with pytest.raises(AmbiguousNumberError) as excinfo:
            evaluate_expression("1.000 * 10 ** 2", "auto")
        message = str(excinfo.value)
        assert "1000" in message
        assert "1.000" in message
        assert "binlik ayırıcı desteklenmez" in message
        # A dedicated error class, but still part of the ValueError family.
        assert isinstance(excinfo.value, ValueError)

    @pytest.mark.parametrize(
        "src",
        ["0.125", "0,125", "0.000", "0,000", "2,5", "12.5", "1234.5", "10,0001"],
    )
    def test_unambiguous_decimals_still_evaluate(self, src: str) -> None:
        evaluate_expression(src, "auto")  # must not raise

    @pytest.mark.parametrize("src", ["-1.000", "-(1,000)", "2 * -1.000e2"])
    def test_ambiguous_literals_are_rejected_after_a_sign(self, src: str) -> None:
        # The sign is a separate token; the literal behind it is still checked.
        with pytest.raises(AmbiguousNumberError, match="Belirsiz sayı"):
            evaluate_expression(src, "auto")

    def test_ambiguity_quotes_the_literal_without_the_sign(self) -> None:
        with pytest.raises(AmbiguousNumberError, match=re.escape("'1.000'")):
            evaluate_expression("-1.000", "auto")

    @pytest.mark.parametrize("src", ["1,000,000", "1.000.000", "12,345,678"])
    def test_thousands_separators_are_rejected_as_unsupported(self, src: str) -> None:
        with pytest.raises(ValueError, match="binlik ayırıcı desteklenmez"):
            evaluate_expression(src)

    @pytest.mark.parametrize(
        ("src", "expected"),
        [
            ("1.000", 1.0),
            ("1.000e2", 100.0),
            ("1.000 + 1", 2.0),
            ("12.345", 12.345),
            ("2.5", 2.5),
        ],
    )
    def test_decimal_point_style_reads_only_dots(
        self, src: str, expected: float
    ) -> None:
        assert evaluate_expression(src, NumberStyle.DECIMAL_POINT) == pytest.approx(
            expected
        )

    @pytest.mark.parametrize(
        ("src", "expected"),
        [
            ("1,000", 1.0),
            ("1,000e2", 100.0),
            ("1,000 + 1", 2.0),
            ("12,345", 12.345),
            ("2,5", 2.5),
        ],
    )
    def test_decimal_comma_style_reads_only_commas(
        self, src: str, expected: float
    ) -> None:
        assert evaluate_expression(src, NumberStyle.DECIMAL_COMMA) == pytest.approx(
            expected
        )

    @pytest.mark.parametrize(
        ("style", "src"),
        [
            (NumberStyle.DECIMAL_POINT, "1,000"),
            (NumberStyle.DECIMAL_POINT, "1,000e2"),
            (NumberStyle.DECIMAL_POINT, "12,345"),
            (NumberStyle.DECIMAL_COMMA, "1.000"),
            (NumberStyle.DECIMAL_COMMA, "1.000e2"),
            (NumberStyle.DECIMAL_COMMA, "12.345"),
        ],
    )
    def test_fixed_style_rejects_the_thousands_separator(
        self, style: NumberStyle, src: str
    ) -> None:
        # Fixing the locale does not make thousands separators work: the other
        # separator is now unambiguously a group separator, which is rejected.
        with pytest.raises(ValueError, match="binlik ayırıcı desteklenmez"):
            evaluate_expression(src, style)
        assert not isinstance(_raised(style, src), AmbiguousNumberError)

    @pytest.mark.parametrize(
        ("style", "src"),
        [
            (NumberStyle.DECIMAL_POINT, "2,5"),
            (NumberStyle.DECIMAL_POINT, "2,5 + 1,5"),
            (NumberStyle.DECIMAL_POINT, "0,0001e-2"),
            (NumberStyle.DECIMAL_COMMA, "2.5"),
            (NumberStyle.DECIMAL_COMMA, "2.5 + 1.5"),
            (NumberStyle.DECIMAL_COMMA, ".5e2"),
            (NumberStyle.DECIMAL_COMMA, "2."),
        ],
    )
    def test_fixed_style_rejects_other_decimal_separator(
        self, style: NumberStyle, src: str
    ) -> None:
        with pytest.raises(ValueError, match="ayırıcı") as excinfo:
            evaluate_expression(src, style)
        assert not isinstance(excinfo.value, AmbiguousNumberError)

    def test_style_accepts_its_string_value(self) -> None:
        assert evaluate_expression("1.000", "point") == 1.0
        assert evaluate_expression("1,000", "comma") == 1.0
        assert evaluate_expression("1.5", "auto") == 1.5

    def test_unknown_style_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="Bilinmeyen sayı biçimi"):
            evaluate_expression("1.5", "nokta")

    def test_overflow_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="çok büyük"):
            evaluate_expression("10 ** 1000000000")
        with pytest.raises(ValueError, match="çok büyük"):
            evaluate_expression("1e1000000000")

    def test_zero_to_negative_power(self) -> None:
        with pytest.raises(ValueError, match="Sıfır negatif"):
            evaluate_expression("0 ** -1")

    def test_negative_base_fractional_exponent(self) -> None:
        with pytest.raises(ValueError, match="kesirli üssü"):
            evaluate_expression("(-8) ** 0.5")

    def test_scientific_notation(self) -> None:
        assert evaluate_expression("1e5") == 100000.0
        assert evaluate_expression("2.5e-3 + 1") == pytest.approx(1.0025)
        assert evaluate_expression("2E+2") == 200.0
        # 'e' without digits after it is still Euler's constant
        assert evaluate_expression("2 * e") == pytest.approx(2 * math.e)

    def test_exponentiation(self) -> None:
        assert evaluate_expression("2 ** 3") == 8.0
        assert evaluate_expression("5 ** 2") == 25.0
        assert evaluate_expression("2 ** 0.5") == pytest.approx(1.41421356)
        assert evaluate_expression("10 ** -1") == 0.1
        assert evaluate_expression("(-2) ** 3") == -8.0

    def test_exponentiation_precedence_and_associativity(self) -> None:
        # ** has higher precedence than * and /
        assert evaluate_expression("2 * 3 ** 2") == 18.0  # 2 * (3**2) = 18
        assert evaluate_expression("2 ** 3 * 4") == 32.0  # (2**3) * 4 = 32
        assert evaluate_expression("2 + 3 ** 2") == 11.0  # 2 + (3**2) = 11
        assert (
            evaluate_expression("2 ** 3 ** 2") == 512.0
        )  # Right-associative: 2 ** (3**2) = 2**9 = 512

    def test_sqrt(self) -> None:
        assert evaluate_expression("sqrt(25)") == 5.0
        assert evaluate_expression("sqrt(2)") == pytest.approx(1.41421356)
        assert evaluate_expression("sqrt(0)") == 0.0
        assert evaluate_expression("sqrt(1)") == 1.0

    def test_sqrt_negative(self) -> None:
        with pytest.raises(ValueError, match="Karekök negatif"):
            evaluate_expression("sqrt(-1)")
        with pytest.raises(ValueError, match="Karekök negatif"):
            evaluate_expression("sqrt(-25)")

    def test_trig_functions(self) -> None:
        assert evaluate_expression("sin(0)") == 0.0
        assert evaluate_expression("cos(0)") == 1.0
        assert evaluate_expression("tan(0)") == 0.0
        assert evaluate_expression("sin(pi/2)") == pytest.approx(1.0)
        assert evaluate_expression("cos(pi)") == pytest.approx(-1.0)

    @pytest.mark.parametrize("expression", ["SİN(1)", "Sİn(1)", "SIN(1)", "sin(1)"])
    def test_sin_case_variants(self, expression: str) -> None:
        assert evaluate_expression(expression) == pytest.approx(math.sin(1))

    @pytest.mark.parametrize("expression", ["Pİ", "pİ", "PI", "pi"])
    def test_pi_case_variants(self, expression: str) -> None:
        assert evaluate_expression(expression) == pytest.approx(math.pi)

    def test_turkish_uppercase_in_expression(self) -> None:
        assert evaluate_expression("SİN(Pİ/2)") == pytest.approx(1.0)
        # Decomposed Turkish 'I\u0307' / 'i\u0307' normalizes identically.
        assert evaluate_expression("SI\u0307N(PI\u0307/2)") == pytest.approx(1.0)
        assert evaluate_expression("si\u0307n(pi\u0307/2)") == pytest.approx(1.0)
        with pytest.raises(ValueError, match="Sonsuz"):
            evaluate_expression("I\u0307NF")
        with pytest.raises(ValueError):
            evaluate_expression("SİNEX(1)")

    def test_log_functions(self) -> None:
        assert evaluate_expression("log(100)") == 2.0
        assert evaluate_expression("log(10)") == 1.0
        assert evaluate_expression("log(1)") == 0.0
        assert evaluate_expression("ln(e)") == pytest.approx(1.0)
        assert evaluate_expression("ln(1)") == 0.0
        assert evaluate_expression("ln(e**2)") == pytest.approx(2.0)

    def test_log_invalid(self) -> None:
        with pytest.raises(ValueError, match="Logaritma"):
            evaluate_expression("log(0)")
        with pytest.raises(ValueError, match="Logaritma"):
            evaluate_expression("log(-1)")
        with pytest.raises(ValueError, match="Doğal logaritma"):
            evaluate_expression("ln(0)")
        with pytest.raises(ValueError, match="Doğal logaritma"):
            evaluate_expression("ln(-1)")

    def test_constants(self) -> None:
        assert evaluate_expression("pi") == pytest.approx(math.pi)
        assert evaluate_expression("e") == pytest.approx(math.e)
        assert evaluate_expression("2 * pi") == pytest.approx(2 * math.pi)
        assert evaluate_expression("e ** 2") == pytest.approx(math.e**2)

    def test_complex_expressions_with_new_features(self) -> None:
        assert evaluate_expression("sqrt(25) + 3 * 2") == 11.0
        assert evaluate_expression("(5 + 3) * 2 ** 2") == 32.0
        assert evaluate_expression("sin(pi/2) + cos(0)") == 2.0
        assert evaluate_expression("log(100) + ln(e)") == 3.0
        assert evaluate_expression("sqrt(2 ** 4)") == 4.0


class TestEntryPoint:
    """The `if __name__ == "__main__"` guard at the bottom of the module."""

    def test_main_guard_runs_cli(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # runpy executes the module with run_name="__main__", so the guard
        # fires exactly as it does for `python calculator.py`. sys.argv is
        # pinned because the CLI parses its own options from it.
        monkeypatch.setattr("sys.argv", ["calculator"])
        expressions = iter(("2 + 3", "q"))
        monkeypatch.setattr(
            "faridasadov_calculator.cli._read_interactive",
            lambda _prompt: next(expressions),
        )

        runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "calculator.py"),
            run_name="__main__",
        )

        output = capsys.readouterr().out
        assert "Sonuç: 5" in output
        assert "Güle güle!" in output


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("1e-400", Decimal("1e-400")),
        ("-1e-400", Decimal("-1e-400")),
        ("1 / 1e-400", Decimal("1e400")),
        ("0.0001e-400", Decimal("1e-404")),
    ],
)
def test_nonzero_tiny_values_are_preserved(src: str, expected: Decimal) -> None:
    assert evaluate_expression(src) == expected


def test_zero_and_subnormal_literals_are_allowed() -> None:
    assert evaluate_expression("0e-400") == 0
    assert evaluate_expression("5e-324") == Decimal("5e-324")


def test_malformed_decimal_reports_original_input() -> None:
    with pytest.raises(ValueError, match="Geçersiz sayı formatı: '2,5,6'"):
        evaluate_expression("2,5,6")
    # A thousands group followed by a decimal fraction is rejected as a
    # thousands separator, not silently rewritten into the equivalent float.
    with pytest.raises(ValueError, match="binlik ayırıcı desteklenmez"):
        evaluate_expression("1,000,000.5")


@pytest.mark.parametrize("src", ["(5 +)", "sqrt(5 *)", "(5 + -)"])
def test_missing_operand_before_closing_parenthesis(src: str) -> None:
    with pytest.raises(ValueError, match="Eksik operand"):
        evaluate_expression(src)


@pytest.mark.parametrize("command", ["q", "QUIT", " quit "])
def test_exit_commands(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: command
    )
    main([])
    assert "Güle güle!" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("src", "expected_result"),
    [("0.125", "0.125"), ("0,125", "0.125"), ("0.000", "0"), ("2,5 + 1", "3.5")],
)
def test_cli_evaluates_unambiguous_decimals(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    src: str,
    expected_result: str,
) -> None:
    expressions = iter((src, "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main(["--number-style", "auto"])
    out = capsys.readouterr().out
    assert "Hata:" not in out
    assert f"Sonuç: {expected_result}\n" in out


@pytest.mark.parametrize("src", ["1.000", "1,000 + 1", "1.000 * 2", "1.000e2"])
def test_cli_rejects_ambiguous_grouping(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    src: str,
) -> None:
    # No result is printed at all: the calculator no longer guesses which
    # reading of "1,000" or "1.000e2" the user meant.
    expressions = iter((src, "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main(["--number-style", "auto"])
    out = capsys.readouterr().out
    assert "Hata: Belirsiz sayı:" in out
    assert "Sonuç:" not in out


def test_cli_explains_both_readings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    expressions = iter(("1.000", "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main(["--number-style", "auto"])
    out = capsys.readouterr().out
    # Both candidate values are named, along with how to pick the locale.
    assert "binlik ayırıcı olarak 1000" in out
    assert "ondalık ayırıcı olarak 1.000" in out
    assert "style='point'/'comma'" in out
    assert "--number-style point/comma" in out


@pytest.mark.parametrize(
    ("argv", "src", "expected_result"),
    [
        (["--number-style", "comma"], "2,5 + 1", "3.5"),
        (["--number-style", "point"], "2.5 + 1", "3.5"),
        (["--number-style", "comma"], "12,345", "12.345"),
        (["--number-style", "point"], "12.345", "12.345"),
    ],
)
def test_cli_number_style_flag(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    src: str,
    expected_result: str,
) -> None:
    expressions = iter((src, "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main(argv)
    out = capsys.readouterr().out
    assert f"Sonuç: {expected_result}\n" in out


@pytest.mark.parametrize("src", ["1,000", "1.000"])
def test_cli_fixed_style_rejects_the_other_separator(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    src: str,
) -> None:
    # In a fixed style the non-decimal separator is a thousands group, which
    # is still not supported — it is rejected rather than reinterpreted.
    expressions = iter((src, "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main(["--number-style", "comma" if "." in src else "point"])
    out = capsys.readouterr().out
    assert "Hata: Geçersiz sayı formatı:" in out
    assert "binlik ayırıcı desteklenmez" in out
    assert "Sonuç:" not in out


def test_cli_style_keyword_overrides_argv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    expressions = iter(("2,5 + 1", "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main([], style=NumberStyle.DECIMAL_COMMA)
    out = capsys.readouterr().out
    assert "Sonuç: 3.5\n" in out
    assert "Sayı biçimi: comma" in out
    assert "Sayı biçimi: auto" not in out


def test_cli_rejects_unknown_style_value(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--number-style", "si"])
    assert "geçersiz sayı biçimi" in capsys.readouterr().err


def test_main_rejects_unknown_embedding_style_cleanly(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--language", "en", "-e", "1+1"], style="bogus")
    assert error.value.code == 2
    assert "style: Unknown number style: 'bogus'" in capsys.readouterr().err


def test_parse_style() -> None:
    assert parse_style("auto") is NumberStyle.AUTO
    assert parse_style("point") is NumberStyle.DECIMAL_POINT
    assert parse_style("comma") is NumberStyle.DECIMAL_COMMA
    with pytest.raises(CalculatorError, match="Bilinmeyen sayı biçimi") as error:
        parse_style("nokta")
    assert error.value.code == "unknown_style"


@pytest.mark.parametrize(
    ("src", "expected"),
    [(".5 + 1", 1.5), ("5. / 2", 2.5), ("5.e2", 500.0)],
)
def test_leading_and_trailing_dot_literals_evaluate(src: str, expected: float) -> None:
    # The mantissa grammar accepts '.5', '5.' and even '5.e2' in full
    # expressions, not just in the standalone parse_number().
    assert evaluate_expression(src) == pytest.approx(expected)


def test_unary_minus_directly_before_a_function() -> None:
    # A function is a legal successor of UNARY_MINUS in the validator table.
    assert evaluate_expression("-sqrt(4)") == -2.0
    assert evaluate_expression("3 + -sqrt(9)") == 0.0


def test_deeply_nested_parentheses_evaluate() -> None:
    # tokenize / _validate_tokens / to_rpn / eval_rpn are all iterative, so
    # nesting depth is bounded by the input length, not the recursion limit.
    depth = 200
    assert evaluate_expression("(" * depth + "1" + ")" * depth) == 1.0


def test_cli_style_keyword_accepts_plain_string(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # NumberStyle's docstring: a plain string compares equal to the matching
    # member, so callers can pass either to the style keyword.
    expressions = iter(("2,5 + 1", "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main([], style="comma")
    assert "Sonuç: 3.5\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("expression", "expected_line"),
    [
        ("2 + 3 * 4", "Sonuç: 14"),
        ("sqrt(25)", "Sonuç: 5"),
        ("2 ^ 3", "Sonuç: 8"),
        ("sin(pi / 2)", "Sonuç: 1"),
    ],
)
def test_expression_flag_evaluates_and_prints_result(
    expression: str,
    expected_line: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["-e", expression])
    out = capsys.readouterr().out
    assert expected_line + "\n" in out
    assert "Hata:" not in out
    # No banner in single-expression mode.
    assert "Hesap Makinesi" not in out


def test_expression_flag_reports_error_and_exits_nonzero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["-e", "1/0"])
    assert raised.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Hata: Sıfıra bölme veya mod alma tanımsızdır\n"


def test_expression_flag_respects_number_style(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["-e", "1,000", "--number-style", "comma"])
    assert "Sonuç: 1" in capsys.readouterr().out


def test_expression_flag_rejects_forbidden_separator(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        main(["-e", "2,5 + 1", "--number-style", "point"])
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Hata: Geçersiz sayı formatı: '2,5'" in captured.err
    assert "  2,5 + 1\n  ^\n" in captured.err


def test_file_mode_reads_expressions_from_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    expressions_file = tmp_path / "expressions.txt"
    expressions_file.write_text("2 + 3\n\n4 * 5\n", encoding="utf-8")
    main([str(expressions_file)])
    out = capsys.readouterr().out
    assert "Sonuç: 5" in out
    assert "Sonuç: 20" in out
    assert out.index("Sonuç: 5") < out.index("Sonuç: 20")
    # No banner in batch mode.
    assert "Hesap Makinesi" not in out


def test_file_mode_reports_errors_continues_and_exits_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    expressions_file = tmp_path / "expressions.txt"
    expressions_file.write_text("2 + 3\n\n1 / 0\n4 * 5\n", encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        main([str(expressions_file)])
    assert raised.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == "Sonuç: 5\nSonuç: 20\n"
    assert captured.err == "Satır 3: Hata: Sıfıra bölme veya mod alma tanımsızdır\n"
    assert "Hesap Makinesi" not in captured.out


def test_file_mode_dash_reads_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("6 * 7\n2 + 2\n"))
    main(["-"])
    out = capsys.readouterr().out
    assert "Sonuç: 42" in out
    assert "Sonuç: 4" in out


def test_conflicting_modes_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["-e", "2+2", "-"])
    assert raised.value.code == 2
    assert "birlikte kullanılamaz" in capsys.readouterr().err


@pytest.mark.parametrize(
    "error", [PermissionError("denied"), OSError("is a directory")]
)
def test_batch_read_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    def fail_open(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr("builtins.open", fail_open)
    with pytest.raises(SystemExit) as raised:
        main(["expressions.txt"])
    assert raised.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "Hata: Girdi okunamadı:" in output.err


def test_end_of_options(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "expressions.txt"
    source.write_text("2+3\n", encoding="utf-8")
    main(["--", str(source)])
    assert capsys.readouterr().out == "Sonuç: 5\n"


def test_expression_flag_accepts_negated_euler_constant(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["-e", "-e"])
    assert capsys.readouterr().out == f"Sonuç: {-math.e}\n"


@pytest.mark.parametrize(
    "argv",
    [
        ["-e", "1+1", "-e", "2+2"],
        ["-e", "1+1", "--expression", "2+2"],
        ["--expression=1+1", "-e", "2+2"],
    ],
)
def test_duplicate_expression_flag_rejected(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)
    assert raised.value.code == 2
    assert "yalnızca bir kez belirtilebilir" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["--expr", "2+2"], ["--expr", "-2**2"]])
def test_abbreviated_long_options_rejected(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)
    assert raised.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_missing_number_style_before_expression_flag_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--number-style", "-e", "2+2"])
    assert raised.value.code == 2
    assert "--number-style" in capsys.readouterr().err
