"""Tests for strict syntax validation in calculator module."""

import re

import pytest

from calculator import evaluate_expression


class TestStrictSyntax:
    """Test cases for strict syntax validation."""

    def test_functions_without_parentheses(self) -> None:
        """Test that functions without parentheses raise appropriate errors."""
        # Functions without parentheses should raise specific error
        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("sqrt 25 + 1")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("sin pi / 2")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("cos 0")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("tan pi")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("log 100")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("ln e")

    def test_operands_and_operators_not_alternating(self) -> None:
        """Test that operands and operators that don't alternate raise appropriate errors."""
        # Two operands in a row name the real problem
        with pytest.raises(ValueError, match="İki operand arasında işleç gerekir"):
            evaluate_expression("5 3 -")

        # Two operators in a row (except for valid cases like negative numbers)
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            evaluate_expression("5 + * 3")

        # Operator at start (except unary minus)
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            evaluate_expression("+ 5 3")

        # Missing operator between two operands
        with pytest.raises(ValueError, match="İki operand arasında işleç gerekir"):
            evaluate_expression("5 3 +")

        # Multiple consecutive numbers
        with pytest.raises(ValueError, match="İki operand arasında işleç gerekir"):
            evaluate_expression("1 2 3 +")

        # Invalid sequence with scientific notation
        with pytest.raises(ValueError, match="İki operand arasında işleç gerekir"):
            evaluate_expression("1e 5")

    def test_valid_expressions_still_work(self) -> None:
        """Test that valid expressions continue to work correctly."""
        # Basic operations
        assert evaluate_expression("5 + 3") == 8.0
        assert evaluate_expression("10 - 4") == 6.0
        assert evaluate_expression("6 * 7") == 42.0
        assert evaluate_expression("20 / 4") == 5.0

        # Functions with parentheses (should work)
        assert evaluate_expression("sqrt(25)") == 5.0
        assert evaluate_expression("sin(pi/2)") == pytest.approx(1.0)
        assert evaluate_expression("cos(0)") == 1.0
        assert evaluate_expression("log(100)") == 2.0
        assert evaluate_expression("ln(e)") == pytest.approx(1.0)

        # Complex expressions
        assert evaluate_expression("(5 + 3) * 2") == 16.0
        assert evaluate_expression("sqrt(25) + 3 * 2") == 11.0
        assert evaluate_expression("sin(pi/2) + cos(0)") == 2.0

        # Negative numbers (should work)
        assert evaluate_expression("-5 + 3") == -2.0
        assert evaluate_expression("5 + -3") == 2.0
        assert evaluate_expression("-5 * -2") == 10.0

    def test_function_name_without_argument(self) -> None:
        """A function name that ends the input or is followed by an operator is rejected."""
        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("sqrt")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("2 * sin")

        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("cos + 1")

    def test_mixed_invalid_cases(self) -> None:
        """Test mixed invalid cases that should raise errors."""
        # Function without parentheses followed by invalid operator sequence
        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("sqrt 25 3")

        # Valid function call followed by a missing operator
        with pytest.raises(ValueError, match="İki operand arasında işleç gerekir"):
            evaluate_expression("sqrt(25) 3 +")

        # Multiple function calls without parentheses
        with pytest.raises(
            ValueError, match=re.escape("fonksiyonundan sonra '(' gerekir")
        ):
            evaluate_expression("sqrt 25 sin pi")

    def test_edge_cases(self) -> None:
        """Test edge cases for strict syntax validation."""
        # Single number (should work)
        assert evaluate_expression("5") == 5.0

        # Single function call with parentheses (should work)
        assert evaluate_expression("sqrt(25)") == 5.0

        # Single constant (should work)
        assert evaluate_expression("pi") == pytest.approx(3.14159)

        # Empty expression (should raise empty expression error, not syntax error)
        with pytest.raises(ValueError, match="Boş ifade"):
            evaluate_expression("")

    def test_existing_error_messages_unchanged(self) -> None:
        """Test that existing error messages remain unchanged."""
        # Unmatched parentheses
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression("(5 + 3")

        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression("5 + 3)")

        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            evaluate_expression(")5 + 3(")

        # Invalid characters
        with pytest.raises(ValueError, match="Geçersiz karakter"):
            evaluate_expression("5 % 3")

        # Invalid numbers
        with pytest.raises(ValueError, match="Geçersiz sayı formatı"):
            evaluate_expression("5.2.3 + 1")

        # Division by zero
        with pytest.raises(ValueError, match="Sıfıra bölme"):
            evaluate_expression("5 / 0")

        # Square root of negative
        with pytest.raises(ValueError, match="Karekök negatif"):
            evaluate_expression("sqrt(-1)")

        # Log of zero or negative
        with pytest.raises(ValueError, match="Logaritma"):
            evaluate_expression("log(0)")

        with pytest.raises(ValueError, match="Doğal logaritma"):
            evaluate_expression("ln(0)")


class TestValidationBranches:
    """Cover each predecessor rule in the token validator directly.

    These guard the `allowed_predecessors` table: a regression there would
    otherwise let malformed input reach the RPN evaluator.
    """

    @pytest.mark.parametrize(
        ("expr", "message"),
        [
            # An operand directly followed by anything that can only start
            # another operand means the operator between them is missing.
            ("5(3)", "İki operand arasında işleç gerekir"),
            ("5 sqrt(4)", "İki operand arasında işleç gerekir"),
            ("5 pi", "İki operand arasında işleç gerekir"),
            ("pi(2)", "İki operand arasında işleç gerekir"),
            ("2pi", "İki operand arasında işleç gerekir"),
            ("5e", "İki operand arasında işleç gerekir"),
            ("sqrt(25) 3", "İki operand arasında işleç gerekir"),
            # RPAREN directly after LPAREN (no operand at all)
            ("()", "Geçersiz ifade"),
        ],
    )
    def test_token_after_operand_rejected(self, expr: str, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            evaluate_expression(expr)

    @pytest.mark.parametrize(
        "expr",
        [
            "* 5",  # expression starts with a binary operator
            "/ 5",
            "** 2",
            ") 5",  # expression starts with a closing parenthesis
        ],
    )
    def test_invalid_first_token_rejected(self, expr: str) -> None:
        with pytest.raises(ValueError):
            evaluate_expression(expr)

    @pytest.mark.parametrize("expr", ["5 +", "5 *", "5 **", "-"])
    def test_trailing_operator_reports_missing_operand(self, expr: str) -> None:
        with pytest.raises(ValueError, match="Eksik operand"):
            evaluate_expression(expr)

    def test_unary_minus_still_accepted_where_legal(self) -> None:
        """UNARY_MINUS stays valid after start, operator, '(' and itself."""
        assert evaluate_expression("-5") == -5.0
        assert evaluate_expression("5 * -2") == -10.0
        assert evaluate_expression("(-3)") == -3.0
        assert evaluate_expression("--5") == 5.0
        assert evaluate_expression("5 - -3") == 8.0
