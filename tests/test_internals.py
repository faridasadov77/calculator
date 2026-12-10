"""Unit tests for the internal pipeline helpers (to_rpn / eval_rpn).

The public entry point, evaluate_expression(), validates its input before the
shunting-yard and RPN stages run, so these stages' defensive guards cannot be
reached from the outside. They are still worth pinning: if the validator is
ever loosened, they are the last line of defence before a malformed stack
produces a wrong answer instead of an error.
"""

import math
from decimal import Decimal
from typing import Callable, cast

import pytest

from faridasadov_calculator import (
    FUNCTIONS,
    OPERATORS,
    Token,
    TokenType,
    eval_rpn,
    to_rpn,
)
from faridasadov_calculator.core import _validate_tokens


def test_public_dispatch_tables_are_read_only() -> None:
    functions = cast(dict[str, Callable[[float], float]], FUNCTIONS)
    operators = cast(dict[str, Callable[[float, float], float]], OPERATORS)

    with pytest.raises(TypeError):
        functions["sin"] = math.sin
    with pytest.raises(TypeError):
        operators["+"] = lambda a, b: a + b


class TestToRpnGuards:
    """Defensive branches in the shunting-yard conversion."""

    def test_closing_paren_without_opening(self) -> None:
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            to_rpn([Token(TokenType.NUMBER, 1.0), Token(TokenType.RPAREN, ")")])

    def test_unclosed_paren_left_on_stack(self) -> None:
        with pytest.raises(ValueError, match="Eşleşmeyen parantez"):
            to_rpn([Token(TokenType.LPAREN, "("), Token(TokenType.NUMBER, 1.0)])

    def test_empty_token_sequence_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            _validate_tokens([])

    def test_unknown_token_type_is_rejected(self) -> None:
        unknown_type = cast(TokenType, "UNKNOWN")
        tokens = [
            Token(TokenType.NUMBER, 1.0),
            Token(unknown_type, "?"),
        ]
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            _validate_tokens(tokens)

    def test_unknown_constant_is_rejected(self) -> None:
        # The tokenizer only emits pi/e/tau, so an unknown constant can only
        # come from a hand-built token list. Dropping it would silently change
        # the result: this used to convert to [1.0] and evaluate as 1.0.
        tokens = [Token(TokenType.CONSTANT, "phi"), Token(TokenType.NUMBER, 1.0)]
        with pytest.raises(ValueError, match="Bilinmeyen sabit: 'phi'"):
            to_rpn(tokens)

    def test_unknown_token_type_is_rejected_by_to_rpn(self) -> None:
        unknown_type = cast(TokenType, "UNKNOWN")
        tokens = [
            Token(TokenType.NUMBER, 1.0),
            Token(unknown_type, "?"),
            Token(TokenType.OPERATOR, "+"),
            Token(TokenType.NUMBER, 2.0),
        ]
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            to_rpn(tokens)

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("pi", math.pi), ("e", math.e), ("tau", math.tau)],
    )
    def test_known_constants_convert(self, value: str, expected: float) -> None:
        tokens = [Token(TokenType.CONSTANT, value)]
        assert to_rpn(tokens) == [expected]

    def test_well_formed_tokens_convert(self) -> None:
        tokens = [
            Token(TokenType.NUMBER, 2.0),
            Token(TokenType.OPERATOR, "+"),
            Token(TokenType.NUMBER, 3.0),
            Token(TokenType.OPERATOR, "*"),
            Token(TokenType.NUMBER, 4.0),
        ]
        assert to_rpn(tokens) == [2.0, 3.0, 4.0, "*", "+"]


class TestEvalRpnGuards:
    """Defensive branches in the RPN stack machine."""

    def test_unary_minus_with_empty_stack(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn(["u-"])

    def test_function_with_empty_stack(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn(["sqrt"])

    def test_binary_operator_with_one_operand(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn([5.0, "+"])

    def test_unknown_operator_is_rejected(self) -> None:
        # '^' never reaches RPN (the tokenizer maps it to '**').
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn([5.0, 3.0, "^"])

    def test_non_string_rpn_token_is_rejected(self) -> None:
        invalid_rpn = cast(list[str | float | Decimal], [object()])
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn(invalid_rpn)

    @pytest.mark.parametrize("flag", [True, False])
    def test_bool_rpn_token_is_rejected(self, flag: bool) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn([flag])

    def test_int_rpn_tokens_evaluate_and_overflow_cleanly(self) -> None:
        assert eval_rpn([2, 3, 4, "*", "+"]) == 14.0
        assert eval_rpn(to_rpn([Token(TokenType.NUMBER, 7)])) == 7.0
        with pytest.raises(ValueError, match="çok büyük"):
            eval_rpn([10**400])

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    @pytest.mark.parametrize("suffix", [[], ["u-"]])
    def test_non_finite_rpn_numbers_are_rejected(
        self, value: float, suffix: list[str]
    ) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn([value, *suffix])

    def test_leftover_operands_on_stack(self) -> None:
        with pytest.raises(ValueError, match="Geçersiz ifade"):
            eval_rpn([5.0, 3.0])

    def test_well_formed_rpn_evaluates(self) -> None:
        assert eval_rpn([2.0, 3.0, 4.0, "*", "+"]) == 14.0
        assert eval_rpn([5.0, "u-"]) == -5.0
        assert eval_rpn([9.0, "sqrt"]) == 3.0
