"""Expression tokenization, parsing and evaluation."""

import math
import operator
import sys
import unicodedata
from dataclasses import dataclass, field
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Decimal,
    InvalidOperation,
    localcontext,
)
from decimal import (
    DivisionByZero as DecimalDivisionByZero,
)
from decimal import (
    Overflow as DecimalOverflow,
)
from enum import Enum
from types import MappingProxyType
from typing import Callable, Mapping, NoReturn, cast

from .errors import AmbiguousNumberError, CalculatorError
from .number import (
    DECIMAL_CONTEXT,
    NAN_INF_RE,
    NumberStyle,
    check_literal_style,
    coerce_style,
    parse_number,
)

MAX_EXPRESSION_LENGTH = 100_000
MAX_EXACT_TRIG_MULTIPLE = 1_000_000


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
    """Represents a token in the expression.

    ``position`` is the zero-based start offset in the source string. It is
    excluded from equality so hand-built tokens still compare equal to
    tokenized ones while diagnostics can point at the exact character.
    """

    type: TokenType
    value: str | float | Decimal
    position: int | None = field(default=None, compare=False)


_CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e, "tau": math.tau}
CONSTANTS: Mapping[str, float] = MappingProxyType(_CONSTANTS)
_TRIG_NAMES = frozenset(("sin", "cos", "tan"))
_PRECEDENCE = {
    "+": 1,
    "-": 1,
    "*": 2,
    "/": 2,
    "%": 2,
    "u-": 3,
    "u+": 3,
    "**": 4,
}


_MIN_NORMAL = sys.float_info.min


def _is_normal_float(value: float) -> bool:
    """True for floats that need no Decimal fallback (zero or normal range)."""
    return value == 0.0 or abs(value) >= _MIN_NORMAL


def _to_decimal(value: float | Decimal) -> Decimal:
    """Convert a float operand to Decimal for mixed/extreme arithmetic."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _checked(value: float | Decimal) -> float | Decimal:
    """Reject results that overflowed to inf or became NaN."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("overflow")
        return value
    if not math.isfinite(value):
        raise CalculatorError("overflow")
    return value


def _check_decimal_result(value: Decimal, *, nonzero_inputs: bool) -> Decimal:
    """Reject Decimal results beyond the exponent range (absurd exponents only)."""
    if not value.is_finite():
        raise CalculatorError("overflow")
    if value == 0 and nonzero_inputs:
        raise CalculatorError("underflow")
    return value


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


def _named_value(
    name: str, value: object, position: int | None = None
) -> float | Decimal:
    """Validate an external named value supplied via ``names`` (e.g. ``ans``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise CalculatorError("invalid_name_value", name=name, position=position)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_name_value", name=name, position=position)
        return Decimal("0") if value == 0 else value
    try:
        number = float(value)
    except OverflowError:
        raise CalculatorError(
            "invalid_name_value", name=name, position=position
        ) from None
    if not math.isfinite(number):
        raise CalculatorError("invalid_name_value", name=name, position=position)
    if number == 0.0:
        return 0.0
    if abs(number) < _MIN_NORMAL:
        return Decimal(str(number))
    return number


def _multiply(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.mul(a, b))
        if value == 0.0 and a != 0.0 and b != 0.0:
            # Nonzero inputs rounding all the way to zero: retry as Decimal.
            with localcontext(DECIMAL_CONTEXT):
                result = _to_decimal(a) * _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        # Subnormal or overflow to inf: retry as Decimal.
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a) * _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0 and b != 0.0))
    with localcontext(DECIMAL_CONTEXT):
        result = _to_decimal(a) * _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=(a != 0 and b != 0))


def _add(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.add(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        if math.isfinite(value):
            with localcontext(DECIMAL_CONTEXT):
                result = _to_decimal(a) + _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=False)
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a) + _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(DECIMAL_CONTEXT):
        result = _to_decimal(a) + _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=False)


def _sub(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.sub(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a) - _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(DECIMAL_CONTEXT):
        result = _to_decimal(a) - _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=False)


def _check_power(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    """Raise ValueError if a ** b would overflow, be complex, or divide by zero.

    Returns the validated result if successful. Float results that are
    subnormal, underflow to zero, or overflow to inf are retried as Decimal,
    so only absurd exponents beyond the Decimal range still raise.
    """
    if isinstance(a, float) and isinstance(b, float):
        try:
            result = a**b
        except OverflowError:
            with localcontext(DECIMAL_CONTEXT):
                try:
                    dec_result = _to_decimal(a) ** _to_decimal(b)
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=(a != 0.0))
        except ZeroDivisionError:
            raise CalculatorError("zero_power") from None
        if isinstance(result, complex):
            # ValueError (not TypeError) is deliberate: it keeps the calculator's
            # whole error surface as one catchable family for the CLI loop.
            raise CalculatorError("complex_power")  # noqa: TRY004
        result = cast(float, result)
        if result == 0.0 and a != 0.0:
            with localcontext(DECIMAL_CONTEXT):
                try:
                    dec_result = _to_decimal(a) ** _to_decimal(b)
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=True)
        if math.isfinite(result) and _is_normal_float(result):
            return result
        with localcontext(DECIMAL_CONTEXT):
            try:
                dec_result = _to_decimal(a) ** _to_decimal(b)
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except InvalidOperation:
                raise CalculatorError("complex_power") from None
        return _check_decimal_result(dec_result, nonzero_inputs=(a != 0.0))
    # Decimal path (either operand is Decimal).
    dec_a = _to_decimal(a)
    dec_b = _to_decimal(b)
    if dec_a == 0 and dec_b < 0:
        raise CalculatorError("zero_power")
    with localcontext(DECIMAL_CONTEXT):
        try:
            dec_result = dec_a**dec_b
        except DecimalOverflow:
            raise CalculatorError("overflow") from None
        except InvalidOperation:
            raise CalculatorError("complex_power") from None
    return _check_decimal_result(dec_result, nonzero_inputs=(dec_a != 0))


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


def _normalize_word(raw: str) -> str:
    """Case-fold identifiers, keeping precomposed and decomposed Turkish İ equal."""
    return (
        unicodedata.normalize("NFC", raw)
        .replace("İ", "i")
        .replace("i\u0307", "i")
        .lower()
    )


def tokenize(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, float | Decimal] | None = None,
) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default uses a decimal point; choose ``comma`` for a decimal comma or
    ``auto`` to reject potentially ambiguous literals.
    ``names`` optionally supplies extra constants keyed by lowercase canonical
    name (such as ``{"ans": ...}``); identifiers in ``expr`` match those keys
    case-insensitively. Built-in functions and ``pi``/``e``/``tau`` cannot be
    shadowed. The input is never stripped, so ``Token.position`` indexes
    ``expr`` directly.
    """
    _check_length(expr)
    style = coerce_style(style)
    tokens: list[Token] = []
    i = 0

    while i < len(expr):
        ch = expr[i]

        if ch.isspace():
            i += 1
            continue

        if ch == "*" and i + 1 < len(expr) and expr[i + 1] == "*":
            # Exponentiation operator ** (must be checked before single-char operators)
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
            i += 2
        elif ch == "^":
            # '^' is the exponent key on most calculator keypads: alias for '**'.
            tokens.append(Token(TokenType.OPERATOR, "**", position=i))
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
                tokens.append(
                    Token(
                        TokenType.UNARY_MINUS if ch == "-" else TokenType.UNARY_PLUS,
                        ch,
                        position=i,
                    )
                )
                i += 1
            else:
                if ch == "(":
                    tokens.append(Token(TokenType.LPAREN, ch, position=i))
                elif ch == ")":
                    tokens.append(Token(TokenType.RPAREN, ch, position=i))
                else:
                    tokens.append(Token(TokenType.OPERATOR, ch, position=i))
                i += 1
        elif "0" <= ch <= "9" or ch == ".":
            j = i
            mantissa_chars: list[str] = []
            while j < len(expr):
                if "0" <= expr[j] <= "9" or expr[j] == ".":
                    mantissa_chars.append(expr[j])
                    j += 1
                elif (
                    style == NumberStyle.DECIMAL_COMMA
                    and mantissa_chars
                    and "0" <= mantissa_chars[-1] <= "9"
                ):
                    # In comma mode, whitespace around the decimal comma is
                    # cosmetic; consume it only when digits bracket the comma.
                    comma = j
                    while comma < len(expr) and expr[comma].isspace():
                        comma += 1
                    if comma < len(expr) and expr[comma] == ",":
                        after_comma = comma + 1
                        while after_comma < len(expr) and expr[after_comma].isspace():
                            after_comma += 1
                        if after_comma < len(expr) and "0" <= expr[after_comma] <= "9":
                            mantissa_chars.append(",")
                            j = after_comma
                            continue
                    break
                elif (
                    expr[j] == ","
                    and j > i
                    and "0" <= expr[j - 1] <= "9"
                    and j + 1 < len(expr)
                    and "0" <= expr[j + 1] <= "9"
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
            if j < len(expr) and expr[j] in "eE":
                k = j + 1
                if k < len(expr) and expr[k] in "+-":
                    k += 1
                if k < len(expr) and "0" <= expr[k] <= "9":
                    while k < len(expr) and "0" <= expr[k] <= "9":
                        k += 1
                    j = k
            num_str = mantissa + expr[exponent_start:j]
            try:
                check_literal_style(mantissa, num_str, style)
                number = parse_number(num_str.replace(",", "."))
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
            while j < len(expr) and (expr[j].isalpha() or expr[j] == "\u0307"):
                j += 1
            # Trailing ASCII digits belong to the word only when they complete
            # a registered function name such as log2; otherwise 'pi2' and
            # 'ans2' keep their implicit-multiplication meaning (pi * 2) and
            # 'log10' still diagnoses log without '('.
            if j < len(expr) and "0" <= expr[j] <= "9":
                k = j
                while k < len(expr) and "0" <= expr[k] <= "9":
                    k += 1
                if _normalize_word(expr[i:k]) in FUNCTIONS:
                    j = k
            word = _normalize_word(expr[i:j])
            if word in FUNCTIONS:
                tokens.append(Token(TokenType.FUNCTION, word, position=i))
            elif word in CONSTANTS or (names is not None and word in names):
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
            raise CalculatorError(
                "function_parenthesis", name=token.value, position=token.position
            )

    # Check parenthesis balance up front, so a stray ')' (e.g. ")5 + 3(")
    # reports the parenthesis error instead of a generic invalid-expression one.
    # Track opening offsets so an unclosed '(' points at the innermost one.
    open_parens: list[int | None] = []
    for token in tokens:
        if token.type == TokenType.LPAREN:
            open_parens.append(token.position)
        elif token.type == TokenType.RPAREN:
            if not open_parens:
                raise CalculatorError("parenthesis", position=token.position)
            open_parens.pop()
    if open_parens:
        raise CalculatorError("parenthesis", position=open_parens[-1])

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
                raise CalculatorError("invalid_expression", position=token.position)
            continue
        if token.type not in allowed_predecessors:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than raising KeyError.
            raise CalculatorError("invalid_expression", position=token.position)
        prev = tokens[i - 1].type
        if prev in operand_end and token.type in operand_start:
            # Name the real problem instead of the generic "Geçersiz ifade"
            # the alternation check below would report.
            raise CalculatorError("missing_operator", position=token.position)
        if prev not in allowed_predecessors[token.type]:
            if token.type == TokenType.RPAREN and prev in {
                TokenType.LPAREN,
                TokenType.OPERATOR,
                TokenType.UNARY_MINUS,
                TokenType.UNARY_PLUS,
            }:
                position = (
                    token.position
                    if prev == TokenType.LPAREN
                    else tokens[i - 1].position
                )
                raise CalculatorError("missing_operand", position=position)
            raise CalculatorError("invalid_expression", position=token.position)

    valid_last = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
    if tokens[-1].type not in valid_last:
        raise CalculatorError("missing_operand", position=tokens[-1].position)


def _divide(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    """Divide a by b, rejecting zero divisors; extremes fall back to Decimal."""
    if b == 0:
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        value = a / b
        if value == 0.0 and a != 0.0:
            with localcontext(DECIMAL_CONTEXT):
                result = _to_decimal(a) / _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a) / _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0))
    with localcontext(DECIMAL_CONTEXT):
        result = _to_decimal(a) / _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=(a != 0))


def _modulo(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if b == 0:
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        return _checked(a % b)
    # Python-style remainder (sign of divisor) for Decimal, whose % is
    # truncated remainder (sign of dividend).
    with localcontext(DECIMAL_CONTEXT):
        dec_a = _to_decimal(a)
        dec_b = _to_decimal(b)
        quotient = (dec_a / dec_b).to_integral_value(rounding=ROUND_FLOOR)
        result = dec_a - quotient * dec_b
    return _check_decimal_result(result, nonzero_inputs=False)


# Operator dispatch table. Every result passes through _checked (or
# _check_power) so overflow to inf and NaN surface as ValueError, the
# single exception family the CLI loop catches. The public mappings are
# read-only views so callers cannot accidentally alter process-wide behavior.
_OPERATORS: dict[str, Callable[[float | Decimal, float | Decimal], float | Decimal]] = {
    "+": _add,
    "-": _sub,
    "*": _multiply,
    "/": _divide,
    "%": _modulo,
    "**": _check_power,
}
OPERATORS: Mapping[
    str, Callable[[float | Decimal, float | Decimal], float | Decimal]
] = MappingProxyType(_OPERATORS)

# Python 3.11 added math.cbrt; keep Python 3.10 on the same real-valued cube
# root with one Newton refinement step (intermediate x*x stays in float range
# because cbrt(float) lies between ~1.7e-108 and ~4.6e102).
_MATH_CBRT: Callable[[float], float] | None = getattr(math, "cbrt", None)


def _check_angle(a: float | Decimal) -> float:
    """Return the float angle for sin/cos/tan, rejecting meaningless precision.

    Above 2**54 adjacent floats differ by pi or more, so even the quadrant
    of the input is unknowable and sin/cos/tan would return plausible-looking
    but meaningless digits (for example sin(1e20)). Decimal arguments are
    checked against the same magnitude cutoff before float conversion.
    """
    if isinstance(a, Decimal):
        if abs(a) >= Decimal(2**54):
            raise CalculatorError("trig_precision")
        return float(a)
    if math.ulp(a) >= math.pi:
        raise CalculatorError("trig_precision")
    return a


def _sin(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        _check_angle(a)
        if abs(a) < Decimal("1e-15"):
            # Float conversion would underflow/lose precision; sin(x) ~ x.
            with localcontext(DECIMAL_CONTEXT):
                return a - (a**3) / Decimal(6)
        value = math.sin(float(a))
        return Decimal(str(value))
    value = math.sin(_check_angle(a))
    return value


def _cos(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        _check_angle(a)
        if abs(a) < Decimal("1e-15"):
            with localcontext(DECIMAL_CONTEXT):
                return Decimal(1) - (a**2) / Decimal(2)
        value = math.cos(float(a))
        return Decimal(str(value))
    value = math.cos(_check_angle(a))
    return value


def _tan(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        _check_angle(a)
        if abs(a) < Decimal("1e-15"):
            with localcontext(DECIMAL_CONTEXT):
                return a + (a**3) / Decimal(3)
        value = math.tan(float(a))
        return Decimal(str(value))
    value = math.tan(_check_angle(a))
    return value


def _sqrt(a: float | Decimal) -> float | Decimal:
    if a < 0:
        return _raise_sqrt_negative()
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.sqrt()
    return math.sqrt(a)


def _cbrt(a: float | Decimal) -> float | Decimal:
    """Real cube root, defined for negative arguments too: cbrt(-8) == -2."""
    if isinstance(a, Decimal):
        if a == 0:
            return Decimal("0")
        with localcontext(DECIMAL_CONTEXT):
            third = Decimal(1) / Decimal(3)
            root = abs(a) ** third
        return root.copy_negate() if a < 0 else root
    if _MATH_CBRT is not None:
        return _MATH_CBRT(a)
    if a == 0.0:
        return 0.0
    magnitude = abs(a)
    root = magnitude ** (1.0 / 3.0)
    root = (2.0 * root + magnitude / (root * root)) / 3.0
    return math.copysign(root, a)


def _log(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_log_negative()
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.log10()
    return math.log10(a)


def _log2(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_log_negative()
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.ln() / Decimal(2).ln()
    return math.log2(a)


def _ln(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_ln_negative()
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.ln()
    return math.log(a)


def _asin(a: float | Decimal) -> float | Decimal:
    # asin/acos are guarded explicitly instead of relying on the message of
    # the ValueError raised by ``math``: that message changed in CPython 3.14
    # ("math domain error" -> "expected a number in range from -1 up to 1,
    # got ..."), and a library-private English string must never reach users.
    if not -1 <= a <= 1:
        return _raise_domain_error()
    value = math.asin(float(a))
    return Decimal(str(value)) if isinstance(a, Decimal) else value


def _acos(a: float | Decimal) -> float | Decimal:
    if not -1 <= a <= 1:
        return _raise_domain_error()
    value = math.acos(float(a))
    return Decimal(str(value)) if isinstance(a, Decimal) else value


def _atan(a: float | Decimal) -> float | Decimal:
    value = math.atan(float(a))
    return Decimal(str(value)) if isinstance(a, Decimal) else value


def _exp(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            result = a.exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    try:
        value = math.exp(a)
    except OverflowError:
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if value == 0.0:
        # exp never returns an exact zero; this is underflow to zero.
        with localcontext(DECIMAL_CONTEXT):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if math.isfinite(value) and _is_normal_float(value):
        return value
    with localcontext(DECIMAL_CONTEXT):
        result = _to_decimal(a).exp()
    return _check_decimal_result(result, nonzero_inputs=True)


def _floor(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.to_integral_value(rounding=ROUND_FLOOR)
    return float(math.floor(a))


def _ceil(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.to_integral_value(rounding=ROUND_CEILING)
    return float(math.ceil(a))


def _round(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.to_integral_value(rounding=ROUND_HALF_EVEN)
    return float(round(a))


def _trunc(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return a.to_integral_value(rounding=ROUND_DOWN)
    return float(math.trunc(a))


def _abs(a: float | Decimal) -> float | Decimal:
    return cast(float | Decimal, abs(a))


def _factorial(a: float | Decimal) -> float | Decimal:
    """Return n! for non-negative integer arguments within binary64 range."""
    if isinstance(a, Decimal):
        if not a.is_finite():
            raise CalculatorError("domain")
    elif not math.isfinite(a):
        raise CalculatorError("domain")
    if a < 0 or a != math.floor(a):
        raise CalculatorError("domain")
    if a > 170:
        raise CalculatorError("overflow")
    return float(math.factorial(int(a)))


_FUNCTIONS: dict[str, Callable[[float | Decimal], float | Decimal]] = {
    "sqrt": _sqrt,
    "cbrt": _cbrt,
    "sin": _sin,
    "cos": _cos,
    "tan": _tan,
    "log": _log,
    "log2": _log2,
    "ln": _ln,
    "abs": _abs,
    "factorial": _factorial,
    "asin": _asin,
    "acos": _acos,
    "atan": _atan,
    "exp": _exp,
    "floor": _floor,
    "ceil": _ceil,
    "round": _round,
    "trunc": _trunc,
}
FUNCTIONS: Mapping[str, Callable[[float | Decimal], float | Decimal]] = (
    MappingProxyType(_FUNCTIONS)
)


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


def _number_token_value(value: object, position: int | None) -> float | Decimal:
    """Validate a NUMBER token from a hand-built token list like eval_rpn does."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_expression", position=position)
        return Decimal("0") if value == 0 else value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CalculatorError("invalid_expression", position=position)  # noqa: TRY004
    try:
        number = float(value)
    except OverflowError:
        raise CalculatorError("overflow", position=position) from None
    if not math.isfinite(number):
        raise CalculatorError("invalid_expression", position=position)
    return number


def to_rpn(
    tokens: list[Token], *, names: Mapping[str, float | Decimal] | None = None
) -> list[str | float | Decimal]:
    """Convert tokens to Reverse Polish Notation using Shunting Yard algorithm.

    Hand-built token lists are checked too: unknown operators or functions,
    non-finite or non-numeric NUMBER tokens, and a function not followed by
    '(' fail here instead of silently taking precedence 0 or reaching RPN.
    Parenthesis and unary tokens are interpreted by their ``TokenType``.
    """
    output: list[str | float | Decimal] = []
    operators: list[str] = []

    for i, token in enumerate(tokens):
        if token.type == TokenType.NUMBER:
            output.append(_number_token_value(token.value, token.position))
        elif token.type == TokenType.CONSTANT:
            name = str(token.value)
            if name in CONSTANTS:
                output.append(CONSTANTS[name])
            elif names is not None and name in names:
                output.append(_named_value(name, names[name], token.position))
            else:
                # Dropping an unknown constant would silently change the result.
                raise CalculatorError(
                    "unknown_constant", name=token.value, position=token.position
                )
        elif token.type in (TokenType.UNARY_MINUS, TokenType.UNARY_PLUS):
            operators.append("u-" if token.type == TokenType.UNARY_MINUS else "u+")
        elif token.type == TokenType.LPAREN:
            operators.append("(")
        elif token.type == TokenType.RPAREN:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators:
                raise CalculatorError("parenthesis", position=token.position)
            operators.pop()  # Remove '('
            # If there's a function on the stack, apply it
            if operators and operators[-1] in FUNCTIONS:
                output.append(operators.pop())
        elif token.type == TokenType.FUNCTION:
            func = str(token.value)
            if func not in FUNCTIONS:
                raise CalculatorError(
                    "unknown_name", name=func, position=token.position
                )
            if i + 1 >= len(tokens) or tokens[i + 1].type != TokenType.LPAREN:
                raise CalculatorError(
                    "function_parenthesis", name=func, position=token.position
                )
            operators.append(func)
        elif token.type == TokenType.OPERATOR:
            # '**' is right-associative: pop only strictly higher precedence.
            # Other operators are left-associative: also pop equal precedence.
            # `token.value` is str | float, so narrow it once to a str.
            op = str(token.value)
            if op not in _PRECEDENCE:
                raise CalculatorError("invalid_expression", position=token.position)
            op_precedence = _PRECEDENCE[op]
            while (
                operators
                and operators[-1] != "("
                and (
                    _PRECEDENCE.get(operators[-1], 0) > op_precedence
                    or (
                        op != "**"
                        and _PRECEDENCE.get(operators[-1], 0) == op_precedence
                    )
                )
            ):
                output.append(operators.pop())
            operators.append(op)
        else:
            # Unknown token types can only come from a hand-built token list;
            # treat them as invalid rather than silently discarding them.
            raise CalculatorError("invalid_expression", position=token.position)

    while operators:
        if operators[-1] == "(":
            raise CalculatorError("parenthesis")
        output.append(operators.pop())

    return output


def _display_trig(
    name: str, argument: float | Decimal, value: float | Decimal
) -> float | Decimal:
    """Apply exact-root zeros and tangent poles for display-mode evaluation."""
    if isinstance(argument, Decimal):
        # Decimal arguments (extremes beyond float range) snap against the
        # Decimal spelling of pi; tiny/huge values never match a multiple.
        with localcontext(DECIMAL_CONTEXT):
            dec_pi = Decimal(str(math.pi))
            dec_half_pi = dec_pi / Decimal(2)
            dec_half_turns = int((argument / dec_half_pi).to_integral_value())
            if (
                name == "tan"
                and abs(dec_half_turns) <= MAX_EXACT_TRIG_MULTIPLE
                and dec_half_turns % 2 == 1
                and argument == dec_half_turns * dec_half_pi
            ):
                raise CalculatorError("tan_pole")
            dec_unit = dec_half_pi if name == "cos" else dec_pi
            dec_multiple = int((argument / dec_unit).to_integral_value())
            if (
                abs(dec_multiple) <= MAX_EXACT_TRIG_MULTIPLE
                and argument == dec_multiple * dec_unit
                and (name != "cos" or dec_multiple % 2)
            ):
                return Decimal("0")
        return value
    half_pi = math.pi / 2
    half_turns = round(argument / half_pi)
    if (
        name == "tan"
        and abs(half_turns) <= MAX_EXACT_TRIG_MULTIPLE
        and half_turns % 2 == 1
        and argument == half_turns * half_pi
    ):
        raise CalculatorError("tan_pole")
    unit = half_pi if name == "cos" else math.pi
    multiple = round(argument / unit)
    if (
        abs(multiple) <= MAX_EXACT_TRIG_MULTIPLE
        and argument == multiple * unit
        and (name != "cos" or multiple % 2)
    ):
        return 0.0
    return value


def eval_rpn(
    rpn: list[str | float | Decimal], *, display_roots: bool = False
) -> float | Decimal:
    """Evaluate Reverse Polish Notation expression.

    ``int`` and ``Decimal`` operands are accepted alongside ``float``
    (``bool`` is not): the tokenizer only emits ``float``/``Decimal``, but
    hand-built RPN lists in tests and embedders commonly use ``int``
    literals such as ``[2, 3, "+"]``.
    """
    stack: list[float | Decimal] = []

    for token in rpn:
        if isinstance(token, Decimal):
            if not token.is_finite():
                raise CalculatorError("invalid_expression")
            stack.append(Decimal("0") if token == 0 else token)
        elif isinstance(token, (int, float)) and not isinstance(token, bool):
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
            unary_value = (
                a.copy_negate()
                if token == "u-" and isinstance(a, Decimal)
                else -a
                if token == "u-"
                else a
            )
            stack.append(_checked(unary_value))
        elif token in FUNCTIONS:
            # Functions - one operand
            if len(stack) < 1:
                raise CalculatorError("invalid_expression")
            a = stack.pop()
            try:
                value = _checked(FUNCTIONS[token](a))
                if display_roots and token in _TRIG_NAMES:
                    value = _display_trig(token, a, value)
                stack.append(value)
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except DecimalDivisionByZero:
                raise CalculatorError("division_zero") from None
            except InvalidOperation:
                raise CalculatorError("domain") from None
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
            try:
                stack.append(OPERATORS[token](a, b))
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except DecimalDivisionByZero:
                raise CalculatorError("division_zero") from None
            except InvalidOperation:
                raise CalculatorError("domain") from None
        else:
            raise CalculatorError("invalid_expression")

    if len(stack) != 1:
        raise CalculatorError("invalid_expression")

    # Match parse_number() and display formatting: signed zero is normalized
    # at the public evaluation boundary so equivalent zero inputs agree.
    result = stack[0]
    if result == 0:
        return Decimal("0") if isinstance(result, Decimal) else 0.0
    return result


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
            result.append(Token(TokenType.OPERATOR, "*", position=token.position))
        result.append(token)
    return result


def evaluate_expression(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, float | Decimal] | None = None,
) -> float | Decimal:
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
    - Functions: sqrt, cbrt, sin, cos, tan, asin, acos, atan, log, log2, ln,
      exp, abs, floor, ceil, round, trunc. They must be called with
      parentheses (e.g., sqrt(25)).
    - Constants: pi, e, tau
    - Scientific notation: 1e5, 2.5E-3
    - Decimal comma between digits in comma or auto mode
    - Exponentiation binds tighter than unary minus, so -2 ** 2 == -4 (like Python)

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default is ``NumberStyle.DECIMAL_POINT``. Pass ``NumberStyle.DECIMAL_COMMA``
    to use a decimal comma, or ``NumberStyle.AUTO`` to accept either separator
    while rejecting potentially ambiguous literals such as ``1.000e2``.
    Thousands separators are not supported.

    ``names`` optionally binds extra finite real constants for this call,
    keyed by lowercase canonical name (for example ``names={"ans": previous}``;
    identifiers in ``expr`` match case-insensitively). The API is stateless by
    default; built-in functions and ``pi``/``e``/``tau`` cannot be shadowed.
    """
    return eval_rpn(_parse_expression(expr, style, names=names))


def _parse_expression(
    expr: str,
    style: NumberStyle | str,
    *,
    names: Mapping[str, float | Decimal] | None = None,
) -> list[str | float | Decimal]:
    """Build validated RPN once, shared by raw and display evaluation."""
    # Check the length limit first: it includes whitespace, so an oversized
    # whitespace-only expression is "too long", not "empty".
    _check_length(expr)
    if not expr or not expr.strip():
        raise CalculatorError("empty_expression")
    tokens = insert_implicit_multiplication(tokenize(expr, style, names=names))
    _validate_tokens(tokens)
    return to_rpn(tokens, names=names)


def _eval_display_rpn(
    rpn: list[str | float | Decimal], raw_result: float | Decimal | None = None
) -> float | Decimal:
    """Evaluate validated RPN under the CLI display convention.

    Expressions without sin/cos/tan need only one raw evaluation. When raw
    evaluation fails (for example ``(-1) ** sin(pi)`` or ``1e-320 * sin(pi)``),
    exact-root evaluation may rescue it; if both fail, the raw error is kept
    so genuine domain errors are not masked. When raw evaluation succeeds,
    the exact-root convention is authoritative: operations that become
    undefined at an exact root or tangent pole (``1 / sin(pi)``,
    ``tan(pi / 2)``, ``log(sin(pi))``) report that error instead of silently
    returning a huge or misleading raw float. Use ``--raw`` or
    ``evaluate_expression`` for unadjusted IEEE-754 semantics.
    """
    if raw_result is not None:
        actual = eval_rpn(rpn)
        if actual != raw_result:
            raise ValueError("result does not match the expression's raw value")
    if not any(isinstance(token, str) and token in _TRIG_NAMES for token in rpn):
        return actual if raw_result is not None else eval_rpn(rpn)
    if raw_result is None:
        try:
            eval_rpn(rpn)
        except ValueError as raw_error:
            try:
                return eval_rpn(rpn, display_roots=True)
            except (ValueError, OverflowError):
                raise raw_error from None
    return eval_rpn(rpn, display_roots=True)


def evaluate_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    result: float | Decimal | None = None,
    *,
    names: Mapping[str, float | Decimal] | None = None,
) -> float | Decimal:
    """Evaluate with the CLI's exact-root convention, parsing once.

    ``result`` is an optional raw result retained for compatibility. It is
    checked against the expression and a mismatch raises ``ValueError``.
    """
    return _eval_display_rpn(_parse_expression(expr, style, names=names), result)


def evaluate_for_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, float | Decimal] | None = None,
) -> float | Decimal:
    """Apply the CLI convention while parsing only once and retaining raw errors."""
    return _eval_display_rpn(_parse_expression(expr, style, names=names))
