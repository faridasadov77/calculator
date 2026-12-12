"""Expression tokenization and syntax validation."""

import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Mapping

from .errors import AmbiguousNumberError, CalculatorError
from .functions import CONSTANTS, FUNCTIONS
from .number import (
    NAN_INF_RE,
    NumberStyle,
    _normalize_number_text,
    check_literal_style,
    coerce_style,
    parse_number,
    validate_precision,
)

MAX_EXPRESSION_LENGTH = 100_000


class TokenType(str, Enum):
    """Kinds of tokens emitted by the tokenizer."""

    NUMBER = "NUMBER"
    OPERATOR = "OPERATOR"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    UNARY_MINUS = "UNARY_MINUS"
    UNARY_PLUS = "UNARY_PLUS"
    FUNCTION = "FUNCTION"
    CONSTANT = "CONSTANT"
    ARGSEP = "ARGSEP"
    PERCENT = "PERCENT"


@dataclass
class Token:
    """Represents a token in the expression.

    ``position`` is the zero-based start offset in the source string. It is
    excluded from equality so hand-built tokens still compare equal to
    tokenized ones while diagnostics can point at the exact character.
    """

    type: TokenType
    value: str | float | Decimal
    position: int | None = field(default=None, compare=False)


_OPERATOR_ALIASES = {"×": "*", "·": "*", "÷": "/"}


def _check_length(expr: str) -> None:
    """Validate an expression string and reject inputs over the length limit.

    The limit counts whitespace, so it has to be applied before any caller
    inspects the input for blankness: otherwise a whitespace-only expression
    over the limit would be reported as ``empty_expression`` instead of
    ``expression_too_long``. Keeping the check in one place means the public
    ``tokenize`` and the expression API cannot drift apart.
    """
    if not isinstance(expr, str):
        raise TypeError("expression must be a string")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)


def _identifier_end(source: str, start: int) -> int:
    """Scan the characters allowed after a variable's initial letter."""
    end = start
    while end < len(source):
        ch = source[end]
        if not (ch.isalpha() or ch == "\u0307" or "0" <= ch <= "9"):
            break
        end += 1
    return end


def _normalize_word(raw: str) -> str:
    """Case-fold identifiers, keeping precomposed and decomposed Turkish İ equal."""
    return (
        unicodedata.normalize("NFC", raw)
        .replace("İ", "i")
        .replace("i\u0307", "i")
        .casefold()
    )


def _relocate(
    error: CalculatorError, position: int, *, literal: str | None = None
) -> CalculatorError:
    """Re-raise a literal error with its source offset, preserving its subclass."""
    details = dict(error.details)
    if literal is not None and error.code == "invalid_number":
        details["literal"] = literal
    if isinstance(error, AmbiguousNumberError):
        return AmbiguousNumberError(error.code, position=position, **details)
    return CalculatorError(error.code, position=position, **details)


def _is_postfix_percent(source: str, index: int) -> bool:
    # A possible remainder RHS (including a unary sign) keeps its old meaning.
    index += 1
    while index < len(source) and source[index].isspace():
        index += 1
    return index == len(source) or source[index] in "),;*/^×·÷&|<>"


def tokenize(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    allow_unknown_names: bool = False,
    function_names: frozenset[str] = frozenset(),
) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default uses a decimal point; choose ``comma`` for a decimal comma or
    ``auto`` to reject potentially ambiguous literals.
    ``names`` optionally supplies extra constants keyed by lowercase canonical
    name (such as ``{"ans": ...}``); identifiers in ``expr`` match those keys
    case-insensitively. Built-in functions and ``pi``/``e``/``tau`` cannot be
    shadowed. Set ``precision`` to 2..1000 for Decimal literals.
    ``allow_unknown_names`` and ``function_names`` are reserved for the safe
    symbolic parser: they extend the recognized identifiers and functions
    without changing the default numeric grammar. The input is never stripped,
    so ``Token.position`` indexes ``expr`` directly. Unicode decimal digits
    and minus signs are normalized without changing that position.
    """
    _check_length(expr)
    style = coerce_style(style)
    precision = validate_precision(precision)
    source = _normalize_number_text(expr)
    tokens: list[Token] = []
    function_call_parens: list[bool] = []
    checked_name_end = 0
    i = 0

    while i < len(source):
        ch = source[i]

        if ch.isspace():
            i += 1
            continue

        if ch == "*" and i + 1 < len(source) and source[i + 1] == "*":
            # Exponentiation operator ** (must be checked before single-char operators)
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
            i += 2
        elif ch == "^":
            # '^' is the exponent key on most calculator keypads: alias for '**'.
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
            i += 1
        elif ch == "/" and i + 1 < len(source) and source[i + 1] == "/":
            # Integer division //
            tokens.append(Token(TokenType.OPERATOR, "//", position=i))
            i += 2
        elif ch == "<" and i + 1 < len(source) and source[i + 1] == "<":
            # Left bit shift <<
            tokens.append(Token(TokenType.OPERATOR, "<<", position=i))
            i += 2
        elif ch == ">" and i + 1 < len(source) and source[i + 1] == ">":
            # Right bit shift >>
            tokens.append(Token(TokenType.OPERATOR, ">>", position=i))
            i += 2
        elif ch == "~":
            # Bitwise NOT unary prefix.
            tokens.append(Token(TokenType.UNARY_MINUS, "bnot", position=i))
            i += 1
        elif ch in "+-*/%&|()" or ch in _OPERATOR_ALIASES:
            operator_char = _OPERATOR_ALIASES.get(ch, ch)
            # Unary signs are accepted at the start, after another operator,
            # after an opening parenthesis, or after a function argument comma.
            if operator_char in "+-" and (
                not tokens
                or tokens[-1].type
                in (
                    TokenType.OPERATOR,
                    TokenType.LPAREN,
                    TokenType.ARGSEP,
                    TokenType.UNARY_MINUS,
                    TokenType.UNARY_PLUS,
                )
            ):
                tokens.append(
                    Token(
                        TokenType.UNARY_MINUS
                        if operator_char == "-"
                        else TokenType.UNARY_PLUS,
                        operator_char,
                        position=i,
                    )
                )
                i += 1
            else:
                if ch == "(":
                    function_call_parens.append(
                        bool(tokens and tokens[-1].type == TokenType.FUNCTION)
                    )
                    tokens.append(Token(TokenType.LPAREN, ch, position=i))
                elif ch == "%" and _is_postfix_percent(source, i):
                    tokens.append(Token(TokenType.PERCENT, ch, position=i))
                elif ch == ")":
                    if function_call_parens:
                        function_call_parens.pop()
                    tokens.append(Token(TokenType.RPAREN, ch, position=i))
                else:
                    tokens.append(Token(TokenType.OPERATOR, operator_char, position=i))
                i += 1
        elif (
            ch == ","
            and style != NumberStyle.DECIMAL_COMMA
            and not (
                style == NumberStyle.AUTO
                and i > 0
                and i + 1 < len(source)
                and "0" <= source[i - 1] <= "9"
                and "0" <= source[i + 1] <= "9"
            )
            and function_call_parens
            and function_call_parens[-1]
        ) or (
            ch == ";"
            and style == NumberStyle.DECIMAL_COMMA
            and function_call_parens
            and function_call_parens[-1]
        ):
            tokens.append(Token(TokenType.ARGSEP, ch, position=i))
            i += 1
        elif "0" <= ch <= "9" or ch == ".":
            # Check for prefixed integer literal: 0b (binary), 0x (hex), 0o (octal).
            if ch == "0" and i + 2 < len(source) and source[i + 1] in "bBxXoO":
                prefix_char = source[i + 1].lower()
                if prefix_char == "b":
                    allowed = "01"
                elif prefix_char == "x":
                    allowed = "0123456789abcdefABCDEF"
                else:
                    allowed = "01234567"
                if source[i + 2] in allowed:
                    j = i + 2
                    while j < len(source) and (
                        source[j] in allowed or source[j] == "_"
                    ):
                        j += 1
                    literal = source[i:j]
                    # The literal format has been validated by the regex and
                    # character checks above, so parse_number should not fail.
                    number = parse_number(literal, precision=precision)
                    tokens.append(Token(TokenType.NUMBER, number, position=i))
                    i = j
                    continue
            j = i
            mantissa_chars: list[str] = []
            while j < len(source):
                if "0" <= source[j] <= "9" or source[j] == ".":
                    mantissa_chars.append(source[j])
                    j += 1
                elif (
                    source[j] == "_"
                    and mantissa_chars
                    and ("0" <= mantissa_chars[-1] <= "9" or mantissa_chars[-1] == ".")
                ):
                    # Underscore digit separator: only between digits.
                    if j + 1 < len(source) and "0" <= source[j + 1] <= "9":
                        mantissa_chars.append("_")
                        j += 1
                    else:
                        break
                elif (
                    style == NumberStyle.DECIMAL_COMMA
                    and mantissa_chars
                    and "0" <= mantissa_chars[-1] <= "9"
                ):
                    # In comma mode, whitespace around the decimal comma is
                    # cosmetic; consume it only when digits bracket the comma.
                    comma = j
                    while comma < len(source) and source[comma].isspace():
                        comma += 1
                    if comma < len(source) and source[comma] == ",":
                        after_comma = comma + 1
                        while (
                            after_comma < len(source) and source[after_comma].isspace()
                        ):
                            after_comma += 1
                        if (
                            after_comma < len(source)
                            and "0" <= source[after_comma] <= "9"
                        ):
                            mantissa_chars.append(",")
                            j = after_comma
                            continue
                    break
                elif (
                    source[j] == ","
                    and not (
                        function_call_parens
                        and function_call_parens[-1]
                        and style == NumberStyle.DECIMAL_POINT
                    )
                    and j > i
                    and "0" <= source[j - 1] <= "9"
                    and j + 1 < len(source)
                    and "0" <= source[j + 1] <= "9"
                ):
                    # In auto/point mode, commas are consumed only when
                    # directly between digits, preserving their existing errors.
                    mantissa_chars.append(",")
                    j += 1
                else:
                    break
            mantissa = "".join(mantissa_chars)
            # Optional exponent (1e5, 2.5E-3). Only consumed when digits follow,
            # so "2 * e" and "2e" keep treating 'e' as Euler's constant.
            exponent_start = j
            if j < len(source) and source[j] in "eE":
                k = j + 1
                if k < len(source) and source[k] in "+-":
                    k += 1
                if k < len(source) and "0" <= source[k] <= "9":
                    while k < len(source) and (
                        "0" <= source[k] <= "9" or source[k] == "_"
                    ):
                        k += 1
                    j = k
            num_str = mantissa + source[exponent_start:j]
            try:
                check_literal_style(mantissa, num_str, style)
                number = parse_number(num_str.replace(",", "."), precision=precision)
            except CalculatorError as error:
                # Quote the literal as typed (with its comma) and keep
                # AmbiguousNumberError catchable by callers.
                raise _relocate(error, i, literal=num_str) from None
            tokens.append(Token(TokenType.NUMBER, number, position=i))
            i = j
        elif ch.isalpha():
            # Functions and constants. Include U+0307 (combining dot above) so
            # decomposed Turkish 'I\u0307' / 'i\u0307' stays attached to the
            # word and normalizes the same way as precomposed 'İ'.
            j = i
            while j < len(source) and (source[j].isalpha() or source[j] == "\u0307"):
                j += 1
            # Check for known function names with underscores (e.g. trailing_zeros,
            # to_binary). Extend the identifier if the longer form is a known function.
            if j < len(source) and source[j] == "_":
                k = j
                while k < len(source) and (
                    source[k].isalnum() or source[k] in "_\u0307"
                ):
                    k += 1
                extended = _normalize_word(source[i:k])
                if extended in FUNCTIONS or extended in function_names:
                    j = k
            # The symbolic grammar also accepts indexed names such as x_1 and
            # Greek names. Keep this opt-in so ordinary calculator parsing does
            # not change its established identifier/implicit-product rules.
            if (
                allow_unknown_names
                and j < len(source)
                and source[j] == "_"
                and j + 1 < len(source)
                and (source[j + 1].isalnum() or source[j + 1] == "\u0307")
            ):
                k = j + 1
                while k < len(source) and (
                    source[k].isalnum() or source[k] in "_\u0307"
                ):
                    k += 1
                j = k
            # An explicitly bound mixed name (x2y) wins over x * 2 * y.
            # Probe each alphanumeric run only once: repeatedly searching
            # the suffixes of an unbound x2x2... would take quadratic time.
            if j < len(source) and "0" <= source[j] <= "9":
                k = j
                while k < len(source) and "0" <= source[k] <= "9":
                    k += 1
                if names and i >= checked_name_end:
                    checked_name_end = _identifier_end(source, k)
                    if _normalize_word(source[i:checked_name_end]) in names:
                        k = checked_name_end
                # Otherwise keep suffixes like log2 and count2, and the
                # implicit multiplication in pi2 and ans2.
                candidate = _normalize_word(source[i:k])
                if (
                    candidate in FUNCTIONS
                    or candidate in function_names
                    or (names is not None and candidate in names)
                ):
                    j = k
            word = _normalize_word(source[i:j])
            if word in FUNCTIONS or word in function_names:
                tokens.append(Token(TokenType.FUNCTION, word, position=i))
            elif (
                word in CONSTANTS
                or (names is not None and word in names)
                or allow_unknown_names
            ):
                tokens.append(Token(TokenType.CONSTANT, word, position=i))
            elif NAN_INF_RE.fullmatch(word):
                # nan/inf/infinity are not valid numbers in this calculator.
                # Route them through parse_number so they get the dedicated
                # NaN/infinity messages instead of a generic "unknown function
                # or constant" error, and so the NAN_INF_RE check in
                # parse_number stays the single source of truth for that.
                try:
                    parse_number(word)
                except CalculatorError as error:
                    raise _relocate(error, i) from None
            else:
                raise CalculatorError("unknown_name", name=word, position=i)
            i = j
        else:
            raise CalculatorError("invalid_character", character=ch, position=i)

    return tokens


def _validate_tokens(tokens: list[Token]) -> None:
    """Validate operand order, balanced parentheses, and function arguments."""
    if not tokens:
        raise CalculatorError("invalid_expression")

    for i, token in enumerate(tokens):
        if token.type == TokenType.FUNCTION and (
            i + 1 >= len(tokens) or tokens[i + 1].type != TokenType.LPAREN
        ):
            raise CalculatorError(
                "function_parenthesis", name=token.value, position=token.position
            )

    operand_end = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.RPAREN,
        TokenType.PERCENT,
    }
    operand_start = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
    }
    argument_start = operand_start | {TokenType.UNARY_MINUS, TokenType.UNARY_PLUS}
    open_parens: list[tuple[int | None, bool]] = []
    for i, token in enumerate(tokens):
        if token.type == TokenType.LPAREN:
            is_function_call = i > 0 and tokens[i - 1].type == TokenType.FUNCTION
            open_parens.append((token.position, is_function_call))
        elif token.type == TokenType.ARGSEP:
            if not open_parens or not open_parens[-1][1]:
                raise CalculatorError("invalid_expression", position=token.position)
            previous = tokens[i - 1].type if i else None
            following = tokens[i + 1].type if i + 1 < len(tokens) else None
            if previous not in operand_end or following not in argument_start:
                raise CalculatorError("missing_operand", position=token.position)
        elif token.type == TokenType.RPAREN:
            if not open_parens:
                raise CalculatorError("parenthesis", position=token.position)
            open_parens.pop()
    if open_parens:
        raise CalculatorError("parenthesis", position=open_parens[-1][0])

    # Every token type lists the token kinds that may precede it. Argument
    # separators are handled separately because they are legal only between
    # complete arguments in a direct function-call parenthesis.
    allowed_predecessors = {
        TokenType.NUMBER: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.CONSTANT: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.FUNCTION: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.UNARY_PLUS: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.ARGSEP,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.UNARY_MINUS: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.ARGSEP,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.LPAREN: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
            TokenType.FUNCTION,
        },
        TokenType.OPERATOR: operand_end,
        TokenType.RPAREN: operand_end,
        TokenType.PERCENT: operand_end - {TokenType.PERCENT},
    }
    valid_first = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.UNARY_MINUS,
        TokenType.UNARY_PLUS,
        TokenType.LPAREN,
        TokenType.FUNCTION,
    }

    for i, token in enumerate(tokens):
        if token.type == TokenType.ARGSEP:
            continue
        if i == 0:
            if token.type not in valid_first:
                raise CalculatorError("invalid_expression", position=token.position)
            continue
        if token.type not in allowed_predecessors:
            raise CalculatorError("invalid_expression", position=token.position)
        previous_type = tokens[i - 1].type
        if previous_type == TokenType.ARGSEP:
            # The separator pass above already validated the following token.
            continue
        if previous_type in operand_end and token.type in operand_start:
            raise CalculatorError("missing_operator", position=token.position)
        if previous_type not in allowed_predecessors[token.type]:
            if token.type == TokenType.RPAREN and previous_type in {
                TokenType.LPAREN,
                TokenType.OPERATOR,
                TokenType.UNARY_MINUS,
                TokenType.UNARY_PLUS,
                TokenType.ARGSEP,
            }:
                position = (
                    token.position
                    if previous_type == TokenType.LPAREN
                    else tokens[i - 1].position
                )
                raise CalculatorError("missing_operand", position=position)
            raise CalculatorError("invalid_expression", position=token.position)

    if tokens[-1].type not in operand_end:
        raise CalculatorError("missing_operand", position=tokens[-1].position)


def insert_implicit_multiplication(tokens: list[Token]) -> list[Token]:
    """Insert multiplication between adjacent operands, except two numbers."""
    result: list[Token] = []
    ends = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN, TokenType.PERCENT}
    starts = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
    }
    for token in tokens:
        if (
            result
            and result[-1].type in ends
            and token.type in starts
            and not (result[-1].type == token.type == TokenType.NUMBER)
        ):
            result.append(Token(TokenType.OPERATOR, "*", position=token.position))
        result.append(token)
    return result
