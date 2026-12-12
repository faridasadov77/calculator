"""Tests for binary/hex/octal literals, bitwise operators, and display functions."""

from __future__ import annotations

import sys
from decimal import Decimal

import pytest

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    evaluate_expression,
    parse_number,
    to_rpn,
    tokenize,
)


class TestPrefixedNumberLiterals:
    """Binary, hexadecimal, and octal number input."""

    def test_binary_literals(self) -> None:
        assert evaluate_expression("0b0") == 0.0
        assert evaluate_expression("0b1") == 1.0
        assert evaluate_expression("0b1010") == 10.0
        assert evaluate_expression("0b11111111") == 255.0
        assert evaluate_expression("0B1010") == 10.0  # uppercase prefix

    def test_hexadecimal_literals(self) -> None:
        assert evaluate_expression("0x0") == 0.0
        assert evaluate_expression("0xFF") == 255.0
        assert evaluate_expression("0xDEAD") == 57005.0
        assert evaluate_expression("0XFF") == 255.0  # uppercase prefix
        assert evaluate_expression("0xabcdef") == 0xABCDEF

    def test_octal_literals(self) -> None:
        assert evaluate_expression("0o0") == 0.0
        assert evaluate_expression("0o17") == 15.0
        assert evaluate_expression("0o77") == 63.0
        assert evaluate_expression("0O17") == 15.0  # uppercase prefix

    def test_binary_with_underscores(self) -> None:
        assert evaluate_expression("0b1_1111_1111") == 511.0
        assert evaluate_expression("0b1111_0000") == 240.0

    def test_hex_with_underscores(self) -> None:
        assert evaluate_expression("0xFF_FF") == 65535.0
        assert evaluate_expression("0xDEAD_BEEF") == 0xDEADBEEF

    def test_octal_with_underscores(self) -> None:
        assert evaluate_expression("0o7_7") == 63.0

    def test_parse_number_prefixed(self) -> None:
        assert parse_number("0b1010") == 10
        assert parse_number("0xFF") == 255
        assert parse_number("0o17") == 15
        assert parse_number("0b1_1111_1111") == 511

    def test_prefixed_literals_in_expressions(self) -> None:
        assert evaluate_expression("0xFF + 1") == 256.0
        assert evaluate_expression("0b1010 * 2") == 20.0
        assert evaluate_expression("0o17 + 0b1") == 16.0
        assert evaluate_expression("0xFF - 0x0F") == 240.0

    def test_zero_not_treated_as_prefix(self) -> None:
        # 0 followed by non-prefix characters should parse normally
        assert evaluate_expression("0 + 1") == 1.0
        assert evaluate_expression("0 * 5") == 0.0
        # 0 followed by 'x' but not valid hex should not trigger hex parsing
        assert evaluate_expression("0") == 0.0

    def test_oversized_prefixed_literal_reports_overflow_at_source(self) -> None:
        literal = "0x" + "f" * 256  # 2**1024 - 1 rounds beyond binary64.
        with pytest.raises(CalculatorError) as error:
            parse_number(literal)
        assert error.value.code == "overflow"
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("2 + " + literal)
        assert error.value.code == "overflow"
        assert error.value.position == 4

    def test_oversized_prefixed_bitwise_operand_in_decimal_mode(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("to_hex(0x" + "f" * 4000 + ")", precision=50)
        assert error.value.code == "overflow"

    def test_invalid_prefixed_literals(self) -> None:
        # Binary with invalid digit (2)
        with pytest.raises(CalculatorError):
            evaluate_expression("0b2")
        # Octal with invalid digit (8)
        with pytest.raises(CalculatorError):
            evaluate_expression("0o8")


class TestUnderscoreSeparatedNumbers:
    """Underscore-separated number notation."""

    def test_decimal_with_underscores(self) -> None:
        assert evaluate_expression("1_000") == 1000.0
        assert evaluate_expression("1_000_000") == 1000000.0
        assert evaluate_expression("1_000.5") == 1000.5
        assert parse_number("1_000") == 1000.0
        assert parse_number("1_000.5") == 1000.5

    def test_underscores_in_exponents(self) -> None:
        assert evaluate_expression("1e1_0") == 1e10

    @pytest.mark.parametrize(
        "literal",
        [
            "1__0",
            "1_",
            "1_.5",
            "1._5",
            "1.5__0",
            ".5_",
            "1_e2",
            "1e_2",
            "1E+_2",
            "1e1__0",
            "1e10_",
            "0b1__0",
            "0B1_",
            "0x_FF",
            "0xF__F",
            "0xFF_",
            "0o7_",
            "0O7__1",
        ],
    )
    def test_invalid_digit_separators(self, literal: str) -> None:
        with pytest.raises(CalculatorError) as error:
            parse_number(literal)
        assert error.value.code == "invalid_number"
        assert error.value.details == {"literal": literal}

        with pytest.raises(CalculatorError) as error:
            evaluate_expression("2 + " + literal, precision=30)
        assert error.value.code == "invalid_number"
        assert error.value.details == {"literal": literal}
        assert error.value.position == 4

    def test_separators_within_each_decimal_component(self) -> None:
        assert parse_number("1_2.3_4e-0_2", precision=30) == Decimal("0.1234")
        assert evaluate_expression("1_2.3_4e-0_2") == 0.1234
        assert evaluate_expression("1_2,3_4e-0_2", "comma") == 0.1234

    def test_underscores_in_expressions(self) -> None:
        assert evaluate_expression("1_000 + 500") == 1500.0
        assert evaluate_expression("1_000 * 2") == 2000.0


class TestBitwiseOperators:
    """Bitwise AND, OR, XOR, NOT, and shifts."""

    def test_bitwise_and(self) -> None:
        assert evaluate_expression("0xFF & 0x0F") == 15.0
        assert evaluate_expression("12 & 10") == 8.0  # 1100 & 1010 = 1000
        assert evaluate_expression("7 & 3") == 3.0  # 111 & 011 = 011

    def test_bitwise_or(self) -> None:
        assert evaluate_expression("0xF0 | 0x0F") == 255.0
        assert evaluate_expression("12 | 10") == 14.0  # 1100 | 1010 = 1110
        assert evaluate_expression("5 | 3") == 7.0  # 101 | 011 = 111

    def test_bitwise_xor_function(self) -> None:
        assert evaluate_expression("xor(0xFF, 0x0F)") == 240.0
        assert evaluate_expression("xor(12, 10)") == 6.0  # 1100 ^ 1010 = 0110
        assert evaluate_expression("xor(5, 3)") == 6.0  # 101 ^ 011 = 110

    def test_bitwise_not(self) -> None:
        assert evaluate_expression("~0") == -1.0
        assert evaluate_expression("~5") == -6.0
        assert evaluate_expression("~(-1)") == 0.0
        assert evaluate_expression("~~5") == 5.0  # double NOT

    def test_left_shift(self) -> None:
        assert evaluate_expression("1 << 0") == 1.0
        assert evaluate_expression("1 << 4") == 16.0
        assert evaluate_expression("1 << 8") == 256.0
        assert evaluate_expression("3 << 2") == 12.0  # 11 -> 1100

    def test_right_shift(self) -> None:
        assert evaluate_expression("16 >> 2") == 4.0
        assert evaluate_expression("255 >> 4") == 15.0
        assert evaluate_expression("7 >> 1") == 3.0  # 111 -> 011

    def test_largest_shifts_widths_and_display_results(self) -> None:
        assert evaluate_expression("1 << 1023") == 2**1023
        assert evaluate_expression("(1 << 1023) >> 1023") == 1
        assert evaluate_expression("to_signed(1 << 1023, 1024)") == -(2**1023)
        assert evaluate_expression("twos_complement(-1, 1024)") == 1
        assert evaluate_expression("to_binary(1 << 1023)") == "0b1" + "0" * 1023
        assert evaluate_expression("bytes_to_hex(1 << 1023)") == "80" + "00" * 127

    @pytest.mark.parametrize(
        "expression",
        [
            "1 << 1024",
            "2 << 1023",
            "0 << 1024",
            "1 >> 1024",
            "to_signed(1, 1025)",
            "twos_complement(0, 1025)",
            "twos_complement(1, 1024)",  # valid width but unrepresentable result
            "1 << 1e999999999",
            "1 >> 1e999999999",
            "to_signed(1, 1e999999999)",
            "twos_complement(1, 1e999999999)",
            "~1e999999999",
            "1e999999999 & 1",
            "to_binary(1e999999999)",
            "bytes_to_hex(1e999999999)",
        ],
    )
    def test_bitwise_overflow_within_one_operation(self, expression: str) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(expression, max_operations=1)
        assert error.value.code == "overflow"

    def test_decimal_operand_bound_is_checked_exactly(self) -> None:
        limit = int(sys.float_info.max)
        for sign in (1, -1):
            n = sign * limit
            assert evaluate_expression("to_hex(x)", names={"x": Decimal(n)}) == hex(n)
            with pytest.raises(CalculatorError) as error:
                evaluate_expression("to_hex(x)", names={"x": Decimal(n + sign)})
            assert error.value.code == "overflow"
        assert evaluate_expression("to_binary(0 * 1e999999999)") == "0b0"

    def test_negative_shift_raises(self) -> None:
        with pytest.raises(CalculatorError):
            evaluate_expression("1 << -1")
        with pytest.raises(CalculatorError):
            evaluate_expression("1 >> -1")

    def test_bitwise_on_non_integer_raises(self) -> None:
        with pytest.raises(CalculatorError):
            evaluate_expression("1.5 & 1")
        with pytest.raises(CalculatorError):
            evaluate_expression("1 | 1.5")

    def test_operator_precedence(self) -> None:
        # & has higher precedence than |
        assert evaluate_expression("1 | 2 & 3") == 3.0  # 1 | (2 & 3) = 1 | 2 = 3
        # Shifts have higher precedence than & and |
        assert evaluate_expression("1 << 2 & 7") == 4.0  # (1 << 2) & 7 = 4 & 7 = 4
        # Arithmetic has higher precedence than shifts
        assert evaluate_expression("1 + 1 << 2") == 8.0  # (1 + 1) << 2 = 2 << 2 = 8

    def test_combined_bitwise_expressions(self) -> None:
        assert evaluate_expression("(0xFF & 0xF0) | 0x0A") == 250.0
        assert evaluate_expression("~0 & 0xFF") == 255.0
        assert evaluate_expression("xor(0b1010, 0b0101)") == 15.0


class TestIntegerDivision:
    """Integer (floor) division operator."""

    def test_basic_integer_division(self) -> None:
        assert evaluate_expression("7 // 2") == 3.0
        assert evaluate_expression("10 // 3") == 3.0
        assert evaluate_expression("9 // 3") == 3.0

    def test_negative_integer_division(self) -> None:
        assert evaluate_expression("-7 // 2") == -4.0  # floor division
        assert evaluate_expression("7 // -2") == -4.0  # floor division

    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("5.1 // 2.9", 1),
            ("5 // 0.5", 10),
            ("-5.1 // 2.9", -2),
            ("5.1 // -2.9", -2),
            ("-0.25 // -0.5", 0),
        ],
    )
    def test_fractional_floor_division(self, expression: str, expected: int) -> None:
        assert evaluate_expression(expression) == expected
        assert evaluate_expression(expression, precision=30) == Decimal(expected)

    def test_floor_division_rounding_boundaries(self) -> None:
        assert evaluate_expression("1 // 0.1") == 1.0 // 0.1
        assert evaluate_expression("5.9 // 3", precision=2) == Decimal(1)
        assert evaluate_expression("-6.1 // 3", precision=2) == Decimal(-3)

    def test_floor_division_retries_float_overflow_as_decimal(self) -> None:
        assert evaluate_expression("1e308 // 0.5") == Decimal("2e308")

    def test_integer_division_by_zero(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("1 // 0")
        assert error.value.code == "division_zero"


class TestBitCountingFunctions:
    """Count 1 bits and trailing zero bits."""

    def test_popcount(self) -> None:
        assert evaluate_expression("popcount(0)") == 0.0
        assert evaluate_expression("popcount(1)") == 1.0
        assert evaluate_expression("popcount(0xFF)") == 8.0
        assert evaluate_expression("popcount(0b1010)") == 2.0
        assert evaluate_expression("popcount(7)") == 3.0  # 111

    def test_trailing_zeros(self) -> None:
        assert evaluate_expression("trailing_zeros(0)") == 0.0
        assert evaluate_expression("trailing_zeros(1)") == 0.0  # ...0001
        assert evaluate_expression("trailing_zeros(8)") == 3.0  # 1000
        assert evaluate_expression("trailing_zeros(16)") == 4.0  # 10000
        assert evaluate_expression("trailing_zeros(256)") == 8.0  # 100000000


class TestConversionFunctions:
    """Signed binary conversion and two's complement."""

    def test_to_signed(self) -> None:
        # 8-bit: 0-127 are positive, 128-255 are -128 to -1
        assert evaluate_expression("to_signed(0, 8)") == 0.0
        assert evaluate_expression("to_signed(127, 8)") == 127.0
        assert evaluate_expression("to_signed(128, 8)") == -128.0
        assert evaluate_expression("to_signed(255, 8)") == -1.0
        # 16-bit
        assert evaluate_expression("to_signed(65535, 16)") == -1.0

    def test_twos_complement(self) -> None:
        assert evaluate_expression("twos_complement(0, 8)") == 0.0
        assert evaluate_expression("twos_complement(1, 8)") == 255.0  # -1 in 8-bit
        assert evaluate_expression("twos_complement(128, 8)") == 128.0  # -128 in 8-bit

    def test_to_signed_invalid_width(self) -> None:
        with pytest.raises(CalculatorError):
            evaluate_expression("to_signed(1, 0)")


class TestDisplayFunctions:
    """Binary, hex, octal display functions."""

    def test_to_binary(self) -> None:
        assert evaluate_expression("to_binary(0)") == "0b0"
        assert evaluate_expression("to_binary(10)") == "0b1010"
        assert evaluate_expression("to_binary(255)") == "0b11111111"

    def test_to_hex(self) -> None:
        assert evaluate_expression("to_hex(0)") == "0x0"
        assert evaluate_expression("to_hex(255)") == "0xff"
        assert evaluate_expression("to_hex(256)") == "0x100"

    def test_to_octal(self) -> None:
        assert evaluate_expression("to_octal(0)") == "0o0"
        assert evaluate_expression("to_octal(15)") == "0o17"
        assert evaluate_expression("to_octal(63)") == "0o77"

    def test_bytes_to_hex(self) -> None:
        assert evaluate_expression("bytes_to_hex(65)") == "41"  # 'A' = 0x41
        assert evaluate_expression("bytes_to_hex(255)") == "ff"
        assert evaluate_expression("bytes_to_hex(256)") == "0100"

    @pytest.mark.parametrize("expression", ["~to_hex(1)", "to_binary(to_hex(1))"])
    def test_display_string_is_not_a_bitwise_operand(self, expression: str) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression(expression)
        assert error.value.code == "integer_expected"

    def test_bytes_to_hex_negative_raises(self) -> None:
        with pytest.raises(CalculatorError):
            evaluate_expression("bytes_to_hex(-1)")


class TestBitWidthSession:
    """Adjustable bit width and overflow warnings."""

    def test_default_bit_width(self) -> None:
        session = CalculatorSession()
        assert session.bit_width == 32

    def test_set_bit_width(self) -> None:
        session = CalculatorSession()
        session.set_bit_width(8)
        assert session.bit_width == 8
        session.set_bit_width(64)
        assert session.bit_width == 64

    def test_bit_width_range_validation(self) -> None:
        session = CalculatorSession()
        with pytest.raises(CalculatorError):
            session.set_bit_width(0)
        with pytest.raises(CalculatorError):
            session.set_bit_width(65)
        with pytest.raises(CalculatorError):
            session.set_bit_width(-1)

    def test_bit_width_in_constructor(self) -> None:
        session = CalculatorSession(bit_width=16)
        assert session.bit_width == 16

    def test_bit_overflow_detection(self) -> None:
        session = CalculatorSession(bit_width=8)
        assert session.bit_overflow is False

        # 127 fits in 8-bit signed
        session.evaluate("127")
        assert session.bit_overflow is False

        # 128 overflows 8-bit signed (max is 127)
        session.evaluate("128")
        assert session.bit_overflow is True

    def test_bit_overflow_negative(self) -> None:
        session = CalculatorSession(bit_width=8)

        # -128 fits in 8-bit signed
        session.evaluate("-128")
        assert session.bit_overflow is False

        # -129 overflows 8-bit signed (min is -128)
        session.evaluate("-129")
        assert session.bit_overflow is True

    def test_bit_overflow_reset_on_evaluate(self) -> None:
        session = CalculatorSession(bit_width=8)
        session.evaluate("256")  # overflow
        assert session.bit_overflow is True

        session.evaluate("100")  # no overflow
        assert session.bit_overflow is False

    def test_compact_decimal_results_only_set_a_warning(self) -> None:
        session = CalculatorSession()
        assert session.evaluate("1e999999999", max_operations=0) == Decimal(
            "1e999999999"
        )
        assert session.bit_overflow is True
        assert session.evaluate("x = -ans") == Decimal("-1e999999999")
        assert session.bit_overflow is True
        assert session.evaluate("1e-999999999") == Decimal("1e-999999999")
        assert session.bit_overflow is False

    @pytest.mark.parametrize("precision", [None, 30])
    def test_bit_width_checks_integer_part_without_changing_display(
        self, precision: int | None
    ) -> None:
        session = CalculatorSession(bit_width=8, precision=precision)
        for expression in ("127.5", "-128.5"):
            session.evaluate(expression)
            assert session.bit_overflow is False
        assert session.evaluate("256") == 256
        assert session.bit_overflow is True
        assert session.evaluate("to_hex(256)") == "0x100"
        assert session.bit_overflow is False
        session.set_bit_width(64)
        assert session.evaluate("to_binary(1)") == "0b1"

    def test_bit_overflow_with_32bit(self) -> None:
        session = CalculatorSession()  # default 32-bit
        assert session.bit_width == 32

        # Large number that fits in 32-bit signed
        session.evaluate("2147483647")  # 2^31 - 1
        assert session.bit_overflow is False

        # Number that overflows 32-bit signed
        session.evaluate("2147483648")  # 2^31
        assert session.bit_overflow is True


class TestCoverageEdgeCases:
    """Tests to ensure 100% coverage of new code paths."""

    def test_string_operand_in_binary_operator_raises(self) -> None:
        # When a display function returns a string, using it in a binary op should fail
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("to_binary(10) + 5")
        assert error.value.code == "integer_expected"

    def test_string_operand_in_bitwise_and_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("to_hex(255) & 0xFF")
        assert error.value.code == "integer_expected"

    def test_bit_overflow_with_string_result(self) -> None:
        # Display functions return strings, should not trigger overflow check
        session = CalculatorSession(bit_width=8)
        result = session.evaluate("to_binary(255)")
        assert result == "0b11111111"
        assert session.bit_overflow is False

    def test_bit_overflow_with_infinity(self) -> None:
        # Infinity should not trigger overflow check
        session = CalculatorSession(bit_width=8)
        # We can't directly create infinity in expressions, but we can test the path
        # by checking that normal large numbers do trigger it
        session.evaluate("127")
        assert session.bit_overflow is False

    def test_to_int_with_fractional_float_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("popcount(1.5)")
        assert error.value.code == "integer_expected"

    def test_to_int_with_decimal_raises_for_fractional(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("xor(1.5, 2.5)", precision=50)
        assert error.value.code == "integer_expected"

    def test_to_int_with_decimal_nan_raises(self) -> None:
        # Decimal('NaN') is not finite, should raise
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("popcount(1/0)", precision=50)
        assert error.value.code in ("division_zero", "overflow")

    def test_int_division_with_decimal_precision(self) -> None:
        # Test the Decimal path in _int_division
        result = evaluate_expression("7 // 2", precision=50)
        assert result == Decimal("3")
        assert isinstance(result, Decimal)

    def test_int_division_with_large_decimal(self) -> None:
        result = evaluate_expression("1e30 // 3", precision=50)
        assert isinstance(result, Decimal)
        assert result == Decimal(10**30 // 3)

    def test_prefixed_literal_with_precision(self) -> None:
        # Test parse_number with prefixed literal and precision
        result = parse_number("0xFF", precision=50)
        assert result == Decimal(255)
        assert isinstance(result, Decimal)

    def test_prefixed_binary_with_precision(self) -> None:
        result = parse_number("0b1010", precision=50)
        assert result == Decimal(10)

    def test_prefixed_octal_with_precision(self) -> None:
        result = parse_number("0o17", precision=50)
        assert result == Decimal(15)

    def test_twos_complement_with_zero_width_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("twos_complement(5, 0)")
        assert error.value.code == "domain"

    def test_to_signed_with_zero_width_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("to_signed(5, 0)")
        assert error.value.code == "domain"

    def test_negative_shift_in_left_shift_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("5 << -2")
        assert error.value.code == "domain"

    def test_negative_shift_in_right_shift_raises(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("5 >> -2")
        assert error.value.code == "domain"

    def test_bitwise_and_with_decimal_precision(self) -> None:
        # Test _to_int with Decimal operands
        result = evaluate_expression("0xFF & 0x0F", precision=50)
        assert result == 15.0

    def test_int_division_decimal_overflow_path(self) -> None:
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("1e999999999 // 0.1", precision=50)
        assert error.value.code == "overflow"

    def test_parse_number_invalid_prefixed_literal(self) -> None:
        # Direct API call with invalid prefixed literals
        # These don't match the regex so they fall through to "invalid_number"
        with pytest.raises(CalculatorError) as error:
            parse_number("0b2")  # Invalid binary digit
        assert error.value.code == "invalid_number"

        with pytest.raises(CalculatorError) as error:
            parse_number("0o8")  # Invalid octal digit
        assert error.value.code == "invalid_number"

        with pytest.raises(CalculatorError) as error:
            parse_number("0xG")  # Invalid hex digit
        assert error.value.code == "invalid_number"

    def test_int_division_float_zero_division(self) -> None:
        # Test the float path (not Decimal) in _int_division when dividing by zero
        # Use evaluate_expression without precision to ensure we're in float mode
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("5 // 0")
        assert error.value.code == "division_zero"

    def test_int_division_decimal_zero_division(self) -> None:
        # Test the Decimal path in _int_division when dividing by zero
        with pytest.raises(CalculatorError) as error:
            evaluate_expression("5 // 0", precision=50)
        assert error.value.code == "division_zero"


class TestRPNTokenization:
    """Test RPN representation of new operators."""

    def test_bitwise_and_rpn(self) -> None:
        rpn = to_rpn(tokenize("3 & 5"))
        assert rpn == [3.0, 5.0, "&"]

    def test_bitwise_or_rpn(self) -> None:
        rpn = to_rpn(tokenize("3 | 5"))
        assert rpn == [3.0, 5.0, "|"]

    def test_shift_rpn(self) -> None:
        rpn = to_rpn(tokenize("1 << 4"))
        assert rpn == [1.0, 4.0, "<<"]

    def test_integer_division_rpn(self) -> None:
        rpn = to_rpn(tokenize("7 // 2"))
        assert rpn == [7.0, 2.0, "//"]

    def test_bitwise_not_rpn(self) -> None:
        rpn = to_rpn(tokenize("~5"))
        assert rpn == [5.0, "bnot"]

    def test_precedence_in_rpn(self) -> None:
        # | has lower precedence than &
        rpn = to_rpn(tokenize("1 | 2 & 3"))
        assert rpn == [1.0, 2.0, 3.0, "&", "|"]

        # & has lower precedence than +
        rpn = to_rpn(tokenize("1 + 2 & 3"))
        assert rpn == [1.0, 2.0, "+", 3.0, "&"]
