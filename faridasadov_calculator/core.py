"""Expression tokenization, parsing and evaluation."""

import math
import operator
import unicodedata
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Callable, Mapping, NoReturn

from .errors import CalculatorError
from .number import (
    NAN_INF_RE,
    NumberStyle,
    check_literal_style,
    coerce_style,
    parse_number,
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


@dataclass
class Token:
    """Represents a token in the expression."""

    type: TokenType
    value: str | float


def _checked(value: float) -> float:
    """Reject results that overflowed to inf (e.g. 10 ** 308 * 10) or became NaN."""
    if not math.isfinite(value):
        raise CalculatorError("overflow")
    return value


def _check_power(a: float, b: float) -> float:
    """Raise ValueError if a ** b would overflow, be complex, or divide by zero.

    Returns the validated result if successful.
    """
    try:
        result = a**b
    except OverflowError:
        raise CalculatorError("overflow") from None
    except ZeroDivisionError:
        raise CalculatorError("zero_power") from None
    if isinstance(result, complex):
        # ValueError (not TypeError) is deliberate: it keeps the calculator's
        # whole error surface as one catchable family for the CLI loop.
        raise CalculatorError("complex_power")  # noqa: TRY004
    return _checked(result)


def _check_length(expr: str) -> None:
    """Reject input longer than ``MAX_EXPRESSION_LENGTH`` characters.

    The limit counts whitespace, so it has to be applied before any caller
    inspects the input for blankness: otherwise a whitespace-only expression
    over the limit would be reported as ``empty_expression`` instead of
    ``expression_too_long``. Keeping the check in one place means the public
    ``tokenize`` and the expression API cannot drift apart.
    """
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError("expression_too_long", limit=MAX_EXPRESSION_LENGTH)


def tokenize(expr: str, style: NumberStyle | str = NumberStyle.AUTO) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default rejects literals such as ``1,000`` whose value depends on the
    assumed decimal separator, instead of silently returning one reading.
    """
    _check_length(expr)
    style = coerce_style(style)
    tokens = []
    i = 0
    expr = expr.strip()

    while i < len(expr):
        ch = expr[i]

        if ch.isspace():
            i += 1
            continue

        if ch == "*" and i + 1 < len(expr) and expr[i + 1] == "*":
            # Exponentiation operator ** (must be checked before single-char operators)
            tokens.append(Token(TokenType.OPERATOR, "**"))
            i += 2
        elif ch == "^":
            # '^' is the exponent key on most calculator keypads: alias for '**'.
            tokens.append(Token(TokenType.OPERATOR, "**"))
            i += 1
        elif ch in "+-*/%()":
            # Handle unary minus (negative numbers)
            # Unary minus occurs after: start of expression, an operator, opening parenthesis, or another unary minus
            if ch in "+-" and (
                not tokens
                or tokens[-1].type
                in (
                    TokenType.OPERATOR,
                    TokenType.LPAREN,
                    TokenType.UNARY_MINUS,
                    TokenType.UNARY_PLUS,
                )
            ):
                # This is a unary minus
                tokens.append(
                    Token(
                        TokenType.UNARY_MINUS if ch == "-" else TokenType.UNARY_PLUS, ch
                    )
                )
                i += 1
            else:
                if ch == "(":
                    tokens.append(Token(TokenType.LPAREN, ch))
                elif ch == ")":
                    tokens.append(Token(TokenType.RPAREN, ch))
                else:
                    tokens.append(Token(TokenType.OPERATOR, ch))
                i += 1
        elif "0" <= ch <= "9" or ch == ".":
            j = i
            while j < len(expr):
                if (
                    "0" <= expr[j] <= "9"
                    or expr[j] == "."
                    or (
                        expr[j] == ","
                        and j > i
                        and "0" <= expr[j - 1] <= "9"
                        and j + 1 < len(expr)
                        and "0" <= expr[j + 1] <= "9"
                    )
                ):
                    j += 1
                else:
                    break
            mantissa_end = j
            # Optional exponent (1e5, 2.5E-3). Only consumed when digits follow,
            # so "2 * e" and "2e" keep treating 'e' as Euler's constant.
            if j < len(expr) and expr[j] in "eE":
                k = j + 1
                if k < len(expr) and expr[k] in "+-":
                    k += 1
                if k < len(expr) and "0" <= expr[k] <= "9":
                    while k < len(expr) and "0" <= expr[k] <= "9":
                        k += 1
                    j = k
            num_str = expr[i:j]
            # The separator checks must see the mantissa the user typed, not
            # the raw text: "1.000e2" is as ambiguous as "1.000".
            mantissa = expr[i:mantissa_end]
            check_literal_style(mantissa, num_str, style)
            try:
                number = parse_number(num_str.replace(",", "."))
            except ValueError as error:
                if (
                    isinstance(error, CalculatorError)
                    and error.code == "invalid_number"
                ):
                    raise CalculatorError("invalid_number", literal=num_str) from None
                raise
            tokens.append(Token(TokenType.NUMBER, number))
            i = j
        elif ch.isalpha():
            # Functions and constants. Include U+0307 (combining dot above) so
            # decomposed Turkish 'I\u0307' / 'i\u0307' stays attached to the
            # word and normalizes the same way as precomposed 'İ'.
            j = i
            while j < len(expr) and (expr[j].isalpha() or expr[j] == "\u0307"):
                j += 1
            word = (
                unicodedata.normalize("NFC", expr[i:j])
                .replace("İ", "i")
                .replace("i\u0307", "i")
                .lower()
            )
            if word in FUNCTIONS:
                tokens.append(Token(TokenType.FUNCTION, word))
            elif word in ("pi", "e"):
                tokens.append(Token(TokenType.CONSTANT, word))
            elif NAN_INF_RE.fullmatch(word):
                # nan/inf/infinity are not valid numbers in this calculator.
                # Route them through parse_number so they get the dedicated
                # NaN/infinity messages instead of a generic "unknown function
                # or constant" error, and so the NAN_INF_RE check in
                # parse_number stays the single source of truth for that.
                parse_number(word)  # raises ValueError
            else:
                raise CalculatorError("unknown_name", name=word)
            i = j
        else:
            raise CalculatorError("invalid_character", character=ch)

    return tokens


def _validate_tokens(tokens: list[Token]) -> None:
    """Validate token sequence to ensure proper alternation between operands and operators.

    Functions must be called with parentheses (e.g., sqrt(25) not sqrt 25).
    Operands and operators must alternate properly; an operand directly
    followed by another operand reports a missing operator specifically.
    """
    if not tokens:
        raise CalculatorError("invalid_expression")

    # A function name must be immediately followed by '('.
    for i, token in enumerate(tokens):
        if token.type == TokenType.FUNCTION and (
            i + 1 >= len(tokens) or tokens[i + 1].type != TokenType.LPAREN
        ):
            raise CalculatorError("function_parenthesis", name=token.value)

    # Check parenthesis balance up front, so a stray ')' (e.g. ")5 + 3(")
    # reports the parenthesis error instead of a generic invalid-expression one.
    depth = 0
    for token in tokens:
        if token.type == TokenType.LPAREN:
            depth += 1
        elif token.type == TokenType.RPAREN:
            depth -= 1
            if depth < 0:
                raise CalculatorError("parenthesis")
    if depth != 0:
        raise CalculatorError("parenthesis")

    # Remaining adjacent operands are invalid (notably two numeric tokens).
    operand_end = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
    operand_start = {
        TokenType.NUMBER,
        TokenType.CONSTANT,
        TokenType.FUNCTION,
        TokenType.LPAREN,
    }

    # Check that operands and operators alternate properly.
    # Each token type lists the token types allowed immediately before it.
    # UNARY_MINUS is listed for completeness: the tokenizer only emits it after
    # the start of the expression, an operator, or '(', but keeping the entry
    # means a future tokenizer change fails loudly instead of silently passing.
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
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
        },
        TokenType.UNARY_MINUS: {
            TokenType.OPERATOR,
            TokenType.LPAREN,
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
        TokenType.OPERATOR: {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN},
        TokenType.RPAREN: {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN},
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
        if i == 0:
            if token.type not in valid_first:
                raise CalculatorError("invalid_expression")
            continue
        if token.type not in allowed_predecessors:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than raising KeyError.
            raise CalculatorError("invalid_expression")
        prev = tokens[i - 1].type
        if prev in operand_end and token.type in operand_start:
            # Name the real problem instead of the generic "Geçersiz ifade"
            # the alternation check below would report.
            raise CalculatorError("missing_operator")
        if prev not in allowed_predecessors[token.type]:
            if token.type == TokenType.RPAREN and prev in {
                TokenType.OPERATOR,
                TokenType.UNARY_MINUS,
                TokenType.UNARY_PLUS,
            }:
                raise CalculatorError("missing_operand")
            raise CalculatorError("invalid_expression")

    valid_last = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
    if tokens[-1].type not in valid_last:
        raise CalculatorError("missing_operand")


def _divide(a: float, b: float) -> float:
    """Divide a by b, rejecting a zero divisor and non-finite results."""
    if b == 0:
        raise CalculatorError("division_zero")
    return _checked(a / b)


def _modulo(a: float, b: float) -> float:
    if b == 0:
        raise CalculatorError("division_zero")
    return _checked(a % b)


# Operator dispatch table. Every result passes through _checked (or
# _check_power) so overflow to inf and NaN surface as ValueError, the
# single exception family the CLI loop catches. The public mappings are
# read-only views so callers cannot accidentally alter process-wide behavior.
_OPERATORS: dict[str, Callable[[float, float], float]] = {
    "+": lambda a, b: _checked(operator.add(a, b)),
    "-": lambda a, b: _checked(operator.sub(a, b)),
    "*": lambda a, b: _checked(operator.mul(a, b)),
    "/": _divide,
    "%": lambda a, b: _modulo(a, b),
    "**": _check_power,
}
OPERATORS: Mapping[str, Callable[[float, float], float]] = MappingProxyType(_OPERATORS)

_FUNCTIONS: dict[str, Callable[[float], float]] = {
    "sqrt": lambda a: math.sqrt(a) if a >= 0 else _raise_sqrt_negative(),
    "sin": lambda a: math.sin(a),
    "cos": lambda a: math.cos(a),
    "tan": lambda a: math.tan(a),
    "log": lambda a: math.log10(a) if a > 0 else _raise_log_negative(),
    "ln": lambda a: math.log(a) if a > 0 else _raise_ln_negative(),
    "abs": abs,
    # asin/acos are guarded explicitly instead of relying on the message of
    # the ValueError raised by ``math``: that message changed in CPython 3.14
    # ("math domain error" -> "expected a number in range from -1 up to 1,
    # got ..."), and a library-private English string must never reach users.
    "asin": lambda a: math.asin(a) if -1 <= a <= 1 else _raise_domain_error(),
    "acos": lambda a: math.acos(a) if -1 <= a <= 1 else _raise_domain_error(),
    "atan": math.atan,
    "exp": math.exp,
    "floor": lambda a: float(math.floor(a)),
    "ceil": lambda a: float(math.ceil(a)),
}
FUNCTIONS: Mapping[str, Callable[[float], float]] = MappingProxyType(_FUNCTIONS)


# The helpers below never return: they exist so a function can be used as an
# expression (``math.sqrt(a) if a >= 0 else _raise_sqrt_negative()``) without
# confusing the type checker about the result type.
def _raise_sqrt_negative() -> NoReturn:
    raise CalculatorError("sqrt_domain")


def _raise_log_negative() -> NoReturn:
    raise CalculatorError("log_domain")


def _raise_ln_negative() -> NoReturn:
    raise CalculatorError("ln_domain")


def _raise_domain_error() -> NoReturn:
    raise CalculatorError("domain")


def to_rpn(tokens: list[Token]) -> list[str | float]:
    """Convert tokens to Reverse Polish Notation using Shunting Yard algorithm."""
    output = []
    operators: list[str] = []

    precedence = {
        "+": 1,
        "-": 1,
        "*": 2,
        "/": 2,
        "%": 2,
        "u-": 3,
        "u+": 3,
        "**": 4,
    }  # ** has highest precedence

    for token in tokens:
        if token.type == TokenType.NUMBER:
            output.append(token.value)
        elif token.type == TokenType.CONSTANT:
            if token.value == "pi":
                output.append(math.pi)
            elif token.value == "e":
                output.append(math.e)
            else:
                # The tokenizer only emits pi/e; anything else is a hand-built
                # token. Dropping it would silently change the result.
                raise CalculatorError("unknown_constant", name=token.value)
        elif token.type in (TokenType.UNARY_MINUS, TokenType.UNARY_PLUS):
            operators.append("u-" if token.type == TokenType.UNARY_MINUS else "u+")
        elif token.type == TokenType.LPAREN:
            operators.append(str(token.value))
        elif token.type == TokenType.RPAREN:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators:
                raise CalculatorError("parenthesis")
            operators.pop()  # Remove '('
            # If there's a function on the stack, apply it
            if operators and operators[-1] in FUNCTIONS:
                output.append(operators.pop())
        elif token.type == TokenType.FUNCTION:
            operators.append(str(token.value))
        elif token.type == TokenType.OPERATOR:
            # '**' is right-associative: pop only strictly higher precedence.
            # Other operators are left-associative: also pop equal precedence.
            # `token.value` is str | float, so narrow it once to a str.
            op = str(token.value)
            op_precedence = precedence.get(op, 0)
            while (
                operators
                and operators[-1] != "("
                and (
                    precedence.get(operators[-1], 0) > op_precedence
                    or (
                        op != "**" and precedence.get(operators[-1], 0) == op_precedence
                    )
                )
            ):
                output.append(operators.pop())
            operators.append(op)
        else:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than silently discarding them.
            raise CalculatorError("invalid_expression")

    while operators:
        if operators[-1] in ("(", ")"):
            raise CalculatorError("parenthesis")
        output.append(operators.pop())

    return output


def eval_rpn(rpn: list[str | float], *, display_roots: bool = False) -> float:
    """Evaluate Reverse Polish Notation expression.

    ``int`` operands are accepted alongside ``float`` (``bool`` is not):
    the tokenizer only emits ``float``, but hand-built RPN lists in tests
    and embedders commonly use ``int`` literals such as ``[2, 3, "+"]``.
    """
    stack: list[float] = []

    for token in rpn:
        if isinstance(token, (int, float)) and not isinstance(token, bool):
            try:
                number = float(token)
            except OverflowError:
                raise CalculatorError("overflow") from None
            if not math.isfinite(number):
                raise CalculatorError("invalid_expression")
            stack.append(number)
        elif not isinstance(token, str):
            raise CalculatorError("invalid_expression")  # noqa: TRY004
        elif token in ("u-", "u+"):
            # Unary minus - only one operand needed
            if len(stack) < 1:
                raise CalculatorError("invalid_expression")
            a = stack.pop()
            stack.append(_checked(-a if token == "u-" else a))
        elif token in FUNCTIONS:
            # Functions - one operand
            if len(stack) < 1:
                raise CalculatorError("invalid_expression")
            a = stack.pop()
            try:
                value = _checked(FUNCTIONS[token](a))
                if display_roots and token in ("sin", "cos", "tan"):
                    unit = math.pi / 2 if token == "cos" else math.pi
                    multiple = round(a / unit)
                    if (
                        abs(multiple) <= 1_000_000
                        and a == multiple * unit
                        and (token != "cos" or multiple % 2)
                    ):
                        value = 0.0
                stack.append(value)
            except OverflowError:
                raise CalculatorError("overflow") from None
            except CalculatorError:
                raise
            except ValueError:
                raise CalculatorError("domain") from None
        elif token in OPERATORS:
            # Binary operators - need two operands
            if len(stack) < 2:
                raise CalculatorError("invalid_expression")
            b = stack.pop()
            a = stack.pop()
            stack.append(OPERATORS[token](a, b))
        else:
            raise CalculatorError("invalid_expression")

    if len(stack) != 1:
        raise CalculatorError("invalid_expression")

    return stack[0]


def insert_implicit_multiplication(tokens: list[Token]) -> list[Token]:
    """Insert multiplication between adjacent operands, except two numbers."""
    result: list[Token] = []
    ends = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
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
            result.append(Token(TokenType.OPERATOR, "*"))
        result.append(token)
    return result


def evaluate_expression(
    expr: str, style: NumberStyle | str = NumberStyle.AUTO
) -> float:
    """Evaluate a full mathematical expression with operator precedence.

    Supports:
    - Basic operations: +, -, *, /, %
    - Operator precedence: * and / before + and -
    - Left-to-right associativity
    - Parentheses for grouping
    - Unary plus and minus; implicit multiplication (e.g. 2pi)
    - Decimals
    - Flexible spacing
    - Exponentiation with ** (right-associative), also written ^
    - Functions: sqrt, sin, cos, tan, asin, acos, atan, log, ln, exp, abs, floor, ceil.
      They must be called with parentheses (e.g., sqrt(25)).
    - Constants: pi, e
    - Scientific notation: 1e5, 2.5E-3
    - Decimal comma between digits: 2,5 is the same number as 2.5
    - Exponentiation binds tighter than unary minus, so -2 ** 2 == -4 (like Python)

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default rejects literals such as ``1,000`` or ``1.000e2`` whose value
    depends on the assumed decimal separator, rather than returning one of
    the two possible answers without saying so. Pass ``NumberStyle.DECIMAL_POINT``
    or ``NumberStyle.DECIMAL_COMMA`` to fix the locale explicitly; the other
    separator is rejected, regardless of the number of fractional digits.
    """
    return eval_rpn(_parse_expression(expr, style))


def _parse_expression(expr: str, style: NumberStyle | str) -> list[str | float]:
    """Build validated RPN once, shared by raw and display evaluation."""
    # Check the length limit first: it includes whitespace, so an oversized
    # whitespace-only expression is "too long", not "empty".
    _check_length(expr)
    if not expr or not expr.strip():
        raise CalculatorError("empty_expression")
    tokens = insert_implicit_multiplication(tokenize(expr, style))
    _validate_tokens(tokens)
    return to_rpn(tokens)


def evaluate_display(
    expr: str, style: NumberStyle, result: float | None = None
) -> float:
    """Re-evaluate with exact trig roots for display only.

    When ``result`` is provided, unsafe display-only changes fall back to that
    raw computed result. Snapping a root may make a previously valid operation
    invalid, for example division by sin(pi). When ``result`` is omitted,
    evaluation errors propagate so the CLI can use exact roots to rescue a raw
    domain or complex-power error without hiding genuine invalid input.
    """
    rpn = _parse_expression(expr, style)
    try:
        return eval_rpn(rpn, display_roots=True)
    except (ValueError, OverflowError):
        if result is None:
            raise
        return result


def evaluate_for_display(expr: str, style: NumberStyle) -> float:
    """Apply the CLI convention while parsing only once and retaining raw errors."""
    rpn = _parse_expression(expr, style)
    try:
        result = eval_rpn(rpn)
    except ValueError as raw_error:
        try:
            return eval_rpn(rpn, display_roots=True)
        except (ValueError, OverflowError):
            raise raw_error from None
    try:
        return eval_rpn(rpn, display_roots=True)
    except (ValueError, OverflowError):
        return result
