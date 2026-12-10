"""Expression tokenization, parsing and evaluation."""

import math
import operator
import sys
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Context,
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
from decimal import (
    Underflow as DecimalUnderflow,
)
from enum import Enum
from functools import lru_cache
from types import MappingProxyType
from typing import Callable, Mapping, NoReturn, cast

from .errors import AmbiguousNumberError, CalculatorError
from .number import (
    DECIMAL_CONTEXT,
    MAX_DECIMAL_PRECISION,
    NAN_INF_RE,
    NumberStyle,
    _normalize_decimal_digits,
    check_literal_style,
    coerce_style,
    parse_number,
    validate_precision,
)

MAX_EXPRESSION_LENGTH = 100_000
MAX_EXACT_TRIG_MULTIPLE = 1_000_000
MAX_FACTORIAL = 10_000

_ACTIVE_DECIMAL_CONTEXT: ContextVar[Context] = ContextVar(
    "calculator_decimal_context", default=DECIMAL_CONTEXT
)


def _decimal_context() -> Context:
    """Return the context scoped to the current evaluation."""
    return _ACTIVE_DECIMAL_CONTEXT.get()


def _context_for_precision(precision: int | None) -> Context:
    """Create a bounded Decimal context, keeping default behavior at 50 digits."""
    if precision is None:
        return DECIMAL_CONTEXT
    return Context(
        prec=precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )


class AngleUnit(str, Enum):
    """Angle unit used by direct and inverse trigonometric functions."""

    RADIANS = "radians"
    DEGREES = "degrees"


def _coerce_angle_unit(unit: AngleUnit | str) -> AngleUnit:
    """Normalize an angle unit or raise a localized calculator error."""
    try:
        return AngleUnit(unit)
    except (TypeError, ValueError):
        raise CalculatorError("unknown_angle_unit", unit=unit) from None


@lru_cache(maxsize=16)
def _decimal_pi(precision: int) -> Decimal:
    """Compute pi with guard digits using the rapidly convergent Chudnovsky series."""
    context = Context(
        prec=precision + 8,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(context):
        multiplier = 1
        linear = 13_591_409
        power = 1
        coefficient = 6
        series = Decimal(linear)
        for index in range(1, precision // 14 + 2):
            multiplier = (coefficient**3 - 16 * coefficient) * multiplier // index**3
            linear += 545_140_134
            power *= -262_537_412_640_768_000
            series += Decimal(multiplier * linear) / Decimal(power)
            coefficient += 12
        return +(Decimal(426_880) * Decimal(10_005).sqrt() / series)


@lru_cache(maxsize=16)
def _decimal_e(precision: int) -> Decimal:
    """Compute e at the requested precision with Decimal's correctly rounded exp."""
    context = Context(
        prec=precision + 8,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(context):
        return +Decimal(1).exp()


def _constant_value(name: str, precision: int | None) -> float | Decimal:
    """Return a built-in constant in the active numeric mode."""
    if precision is None:
        return CONSTANTS[name]
    context = _context_for_precision(precision)
    with localcontext(context):
        if name == "pi":
            return +_decimal_pi(precision)
        if name == "tau":
            return +(_decimal_pi(precision) * 2)
        if name == "e":
            return +_decimal_e(precision)
    raise CalculatorError("unknown_constant", name=name)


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
_INVERSE_TRIG_NAMES = frozenset(("asin", "acos", "atan", "atan2"))
_OPERATOR_ALIASES = {"−": "-", "–": "-", "×": "*", "·": "*", "÷": "/"}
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
    name: str,
    value: object,
    position: int | None = None,
    *,
    precision: int | None = None,
) -> float | Decimal:
    """Validate an external named value supplied via ``names`` (e.g. ``ans``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise CalculatorError("invalid_name_value", name=name, position=position)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_name_value", name=name, position=position)
        if value == 0:
            return Decimal("0")
        if precision is not None:
            with localcontext(_context_for_precision(precision)):
                return +value
        return value
    if precision is not None:
        if isinstance(value, int):
            with localcontext(_context_for_precision(precision)):
                return +Decimal(value)
        number = float(value)
        if not math.isfinite(number):
            raise CalculatorError("invalid_name_value", name=name, position=position)
        with localcontext(_context_for_precision(precision)):
            return +Decimal(str(number))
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
            with localcontext(_decimal_context()):
                result = _to_decimal(a) * _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        # Subnormal or overflow to inf: retry as Decimal.
        with localcontext(_decimal_context()):
            result = _to_decimal(a) * _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0 and b != 0.0))
    with localcontext(_decimal_context()):
        result = _to_decimal(a) * _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=(a != 0 and b != 0))


def _add(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.add(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        if math.isfinite(value):
            with localcontext(_decimal_context()):
                result = _to_decimal(a) + _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=False)
        with localcontext(_decimal_context()):
            result = _to_decimal(a) + _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(_decimal_context()):
        result = _to_decimal(a) + _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=False)


def _sub(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if isinstance(a, float) and isinstance(b, float):
        value = float(operator.sub(a, b))
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(_decimal_context()):
            result = _to_decimal(a) - _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=False)
    with localcontext(_decimal_context()):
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
            with localcontext(_decimal_context()):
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
            with localcontext(_decimal_context()):
                try:
                    dec_result = _to_decimal(a) ** _to_decimal(b)
                except DecimalOverflow:
                    raise CalculatorError("overflow") from None
                except InvalidOperation:
                    raise CalculatorError("complex_power") from None
            return _check_decimal_result(dec_result, nonzero_inputs=True)
        if math.isfinite(result) and _is_normal_float(result):
            return result
        with localcontext(_decimal_context()):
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
    with localcontext(_decimal_context()):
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
    precision: int | None = None,
) -> list[Token]:
    """Convert expression string into tokens (numbers, operators, parentheses, functions).

    ``style`` selects how numeric literals are read; see ``NumberStyle``. The
    default uses a decimal point; choose ``comma`` for a decimal comma or
    ``auto`` to reject potentially ambiguous literals.
    ``names`` optionally supplies extra constants keyed by lowercase canonical
    name (such as ``{"ans": ...}``); identifiers in ``expr`` match those keys
    case-insensitively. Built-in functions and ``pi``/``e``/``tau`` cannot be
    shadowed. Set ``precision`` to 2..1000 for Decimal literals. The input is
    never stripped, so ``Token.position`` indexes ``expr`` directly. Unicode
    decimal digits are normalized without changing that position.
    """
    _check_length(expr)
    style = coerce_style(style)
    precision = validate_precision(precision)
    source = _normalize_decimal_digits(expr)
    tokens: list[Token] = []
    function_call_parens: list[bool] = []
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
        elif ch in "+-*/%()" or ch in _OPERATOR_ALIASES:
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
            j = i
            mantissa_chars: list[str] = []
            while j < len(source):
                if "0" <= source[j] <= "9" or source[j] == ".":
                    mantissa_chars.append(source[j])
                    j += 1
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
                    while k < len(source) and "0" <= source[k] <= "9":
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
            # Trailing ASCII digits belong to the word only when they complete
            # a registered function name such as log2; otherwise 'pi2' and
            # 'ans2' keep their implicit-multiplication meaning (pi * 2) and
            # 'log10' still diagnoses log without '('.
            if j < len(source) and "0" <= source[j] <= "9":
                k = j
                while k < len(source) and "0" <= source[k] <= "9":
                    k += 1
                candidate = _normalize_word(source[i:k])
                if candidate in FUNCTIONS or (names is not None and candidate in names):
                    j = k
            word = _normalize_word(source[i:j])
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

    operand_end = {TokenType.NUMBER, TokenType.CONSTANT, TokenType.RPAREN}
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
            if token.type not in argument_start:
                raise CalculatorError("missing_operand", position=token.position)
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
            with localcontext(_decimal_context()):
                result = _to_decimal(a) / _to_decimal(b)
            return _check_decimal_result(result, nonzero_inputs=True)
        if math.isfinite(value) and _is_normal_float(value):
            return value
        with localcontext(_decimal_context()):
            result = _to_decimal(a) / _to_decimal(b)
        return _check_decimal_result(result, nonzero_inputs=(a != 0.0))
    with localcontext(_decimal_context()):
        result = _to_decimal(a) / _to_decimal(b)
    return _check_decimal_result(result, nonzero_inputs=(a != 0))


def _modulo(a: float | Decimal, b: float | Decimal) -> float | Decimal:
    if b == 0:
        raise CalculatorError("division_zero")
    if isinstance(a, float) and isinstance(b, float):
        return _checked(a % b)
    # Python-style remainder (sign of divisor) for Decimal, whose % is
    # truncated remainder (sign of dividend).
    with localcontext(_decimal_context()):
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


def _decimal_trig_pair(angle: Decimal) -> tuple[Decimal, Decimal]:
    """Return Decimal sine/cosine using guarded range reduction and Taylor sums."""
    context = _decimal_context()
    precision = context.prec
    adjusted = max(0, angle.adjusted()) if angle else 0
    work_precision = precision + max(12, adjusted + 12)
    if work_precision > MAX_DECIMAL_PRECISION * 2 + 64:
        raise CalculatorError("trig_precision")

    # Treat the rounded pi constant and its exact multiples consistently. This
    # also makes Decimal-mode sin(pi) exactly zero instead of a tiny residue.
    with localcontext(context):
        public_pi = +_decimal_pi(precision)
        public_half_pi = public_pi / 2
        full_turns = (angle / public_pi).to_integral_value()
        half_turns = (angle / public_half_pi).to_integral_value()
        exact_full_turn = angle == full_turns * public_pi
        exact_half_turn = (
            int(half_turns) % 2 == 1 and angle == half_turns * public_half_pi
        )
        if exact_full_turn or exact_half_turn:
            quadrant = (
                (2 * int(full_turns)) % 4 if exact_full_turn else int(half_turns) % 4
            )
            return (
                (Decimal(0), Decimal(1))
                if quadrant == 0
                else (Decimal(1), Decimal(0))
                if quadrant == 1
                else (Decimal(0), Decimal(-1))
                if quadrant == 2
                else (Decimal(-1), Decimal(0))
            )

    work_context = Context(
        prec=work_precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(work_context):
        half_pi = _decimal_pi(work_precision + 4) / 2
        half_turn = int((angle / half_pi).to_integral_value(rounding=ROUND_HALF_EVEN))
        reduced = angle - Decimal(half_turn) * half_pi
        square = reduced * reduced
        sine_term = reduced
        sine = reduced
        cosine_term = Decimal(1)
        cosine = Decimal(1)
        threshold = Decimal(1).scaleb(-(work_precision - 5))
        index = 1
        while True:
            sine_term *= -square / (2 * index * (2 * index + 1))
            cosine_term *= -square / ((2 * index - 1) * 2 * index)
            sine += sine_term
            cosine += cosine_term
            if abs(sine_term) < threshold and abs(cosine_term) < threshold:
                break
            index += 1
            if index > work_precision * 2 + 100:
                raise CalculatorError("trig_precision")
        quadrant = half_turn % 4
        if quadrant == 1:
            sine, cosine = cosine, -sine
        elif quadrant == 2:
            sine, cosine = -sine, -cosine
        elif quadrant == 3:
            sine, cosine = -cosine, sine
    with localcontext(context):
        return +sine, +cosine


def _decimal_atan(value: Decimal) -> Decimal:
    """Compute atan(value) using range reduction and a convergent Taylor series."""
    if value == 0:
        return Decimal(0)
    context = _decimal_context()
    precision = context.prec
    work_precision = precision + max(12, max(0, value.adjusted()) + 12)
    if work_precision > MAX_DECIMAL_PRECISION * 2 + 64:
        raise CalculatorError("trig_precision")
    work_context = Context(
        prec=work_precision,
        Emax=DECIMAL_CONTEXT.Emax,
        Emin=DECIMAL_CONTEXT.Emin,
    )
    with localcontext(work_context):
        sign = -1 if value < 0 else 1
        argument = abs(value)
        complement = argument > 1
        if complement:
            argument = Decimal(1) / argument
        doublings = 0
        # atan(x) = 2*atan(x / (1 + sqrt(1 + x*x))). Repeated application
        # leaves a small argument where the alternating series converges fast.
        while argument > Decimal("0.1"):
            argument = argument / (Decimal(1) + (Decimal(1) + argument**2).sqrt())
            doublings += 1
        square = argument * argument
        term = argument
        total = argument
        index = 1
        threshold = Decimal(1).scaleb(-(work_precision - 5))
        while True:
            term *= -square
            addend = term / (2 * index + 1)
            total += addend
            if abs(addend) < threshold:
                break
            index += 1
            if index > work_precision * 2 + 100:
                raise CalculatorError("trig_precision")
        total *= 2**doublings
        if complement:
            total = _decimal_pi(work_precision + 4) / 2 - total
        if sign < 0:
            total = -total
    with localcontext(context):
        return cast(Decimal, +total)


def _check_angle(a: float) -> float:
    """Return a float angle, rejecting arguments whose binary64 quadrant is lost."""
    if math.ulp(a) >= math.pi:
        raise CalculatorError("trig_precision")
    return a


def _sin(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_trig_pair(a)[0]
    return math.sin(_check_angle(a))


def _cos(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_trig_pair(a)[1]
    return math.cos(_check_angle(a))


def _tan(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        sine, cosine = _decimal_trig_pair(a)
        if cosine == 0:
            raise CalculatorError("tan_pole")
        return _divide(sine, cosine)
    return math.tan(_check_angle(a))


def _sqrt(a: float | Decimal) -> float | Decimal:
    if a < 0:
        return _raise_sqrt_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.sqrt()
    return math.sqrt(a)


def _cbrt(a: float | Decimal) -> float | Decimal:
    """Real cube root, defined for negative arguments too: cbrt(-8) == -2."""
    if isinstance(a, Decimal):
        if a == 0:
            return Decimal("0")
        with localcontext(_decimal_context()):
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
        with localcontext(_decimal_context()):
            return a.log10()
    return math.log10(a)


def _log2(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_log_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.ln() / Decimal(2).ln()
    return math.log2(a)


def _ln(a: float | Decimal) -> float | Decimal:
    if a <= 0:
        return _raise_ln_negative()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.ln()
    return math.log(a)


def _asin(a: float | Decimal) -> float | Decimal:
    # asin/acos are guarded explicitly instead of relying on Python-version-
    # specific math domain error strings.
    if not -1 <= a <= 1:
        return _raise_domain_error()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            if a == 1:
                return +(_decimal_pi(_decimal_context().prec) / 2)
            if a == -1:
                return +(-_decimal_pi(_decimal_context().prec) / 2)
            return _decimal_atan(a / (Decimal(1) - a * a).sqrt())
    return math.asin(a)


def _acos(a: float | Decimal) -> float | Decimal:
    if not -1 <= a <= 1:
        return _raise_domain_error()
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            asin_value = cast(Decimal, _asin(a))
            return +(_decimal_pi(_decimal_context().prec) / 2 - asin_value)
    return math.acos(a)


def _atan(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        return _decimal_atan(a)
    return math.atan(a)


def _exp(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            result = a.exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    try:
        value = math.exp(a)
    except OverflowError:
        with localcontext(_decimal_context()):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if value == 0.0:
        # exp never returns an exact zero; this is underflow to zero.
        with localcontext(_decimal_context()):
            result = _to_decimal(a).exp()
        return _check_decimal_result(result, nonzero_inputs=True)
    if math.isfinite(value) and _is_normal_float(value):
        return value
    with localcontext(_decimal_context()):
        result = _to_decimal(a).exp()
    return _check_decimal_result(result, nonzero_inputs=True)


def _floor(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_FLOOR)
    return float(math.floor(a))


def _ceil(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_CEILING)
    return float(math.ceil(a))


def _round(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_HALF_EVEN)
    return float(round(a))


def _trunc(a: float | Decimal) -> float | Decimal:
    if isinstance(a, Decimal):
        with localcontext(_decimal_context()):
            return a.to_integral_value(rounding=ROUND_DOWN)
    return float(math.trunc(a))


def _abs(a: float | Decimal) -> float | Decimal:
    return cast(float | Decimal, abs(a))


def _factorial(a: float | Decimal) -> float | Decimal:
    """Return n! up to a practical cap, using Decimal beyond binary64 range."""
    if isinstance(a, Decimal):
        if not a.is_finite():
            raise CalculatorError("domain")
    elif not math.isfinite(a):
        raise CalculatorError("domain")
    if a < 0 or a != math.floor(a):
        raise CalculatorError("domain")
    if a > MAX_FACTORIAL:
        raise CalculatorError("overflow")
    integer = int(a)
    exact = math.factorial(integer)
    if isinstance(a, Decimal) or integer > 170:
        with localcontext(_decimal_context()):
            return +Decimal(exact)
    return float(exact)


def _min(*values: float | Decimal) -> float | Decimal:
    return min(values)


def _max(*values: float | Decimal) -> float | Decimal:
    return max(values)


def _log_base(value: float | Decimal, base: float | Decimal) -> float | Decimal:
    """Logarithm of ``value`` to ``base`` (positive base other than one)."""
    if value <= 0 or base <= 0 or base == 1:
        return _raise_domain_error()
    if isinstance(value, Decimal) or isinstance(base, Decimal):
        with localcontext(_decimal_context()):
            return _to_decimal(value).ln() / _to_decimal(base).ln()
    return math.log(value, base)


def _atan2(y: float | Decimal, x: float | Decimal) -> float | Decimal:
    """Two-argument arctangent, with Decimal precision when either input is Decimal."""
    if isinstance(y, Decimal) or isinstance(x, Decimal):
        dec_y = _to_decimal(y)
        dec_x = _to_decimal(x)
        with localcontext(_decimal_context()):
            half_pi = _decimal_pi(_decimal_context().prec) / 2
            pi = _decimal_pi(_decimal_context().prec)
            if dec_x > 0:
                return _decimal_atan(dec_y / dec_x)
            if dec_x < 0:
                return _decimal_atan(dec_y / dec_x) + (pi if dec_y >= 0 else -pi)
            if dec_y > 0:
                return +half_pi
            if dec_y < 0:
                return -half_pi
            return Decimal(0)
    return math.atan2(y, x)


def _hypot(*values: float | Decimal) -> float | Decimal:
    """Euclidean norm for two or more coordinates."""
    if any(isinstance(value, Decimal) for value in values):
        with localcontext(_decimal_context()):
            total = sum((_to_decimal(value) ** 2 for value in values), Decimal(0))
            return total.sqrt()
    return math.hypot(*values)


_FUNCTIONS: dict[str, Callable[..., float | Decimal]] = {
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
    "min": _min,
    "max": _max,
    "atan2": _atan2,
    "hypot": _hypot,
}
_FUNCTION_ARITIES: dict[str, tuple[int, int | None]] = {
    name: (1, 1) for name in _FUNCTIONS
}
_FUNCTION_ARITIES.update(
    {
        "log": (1, 2),
        "min": (2, None),
        "max": (2, None),
        "atan2": (2, 2),
        "hypot": (2, None),
    }
)
FUNCTIONS: Mapping[str, Callable[..., float | Decimal]] = MappingProxyType(_FUNCTIONS)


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


def _number_token_value(
    value: object, position: int | None, precision: int | None = None
) -> float | Decimal:
    """Validate a NUMBER token from a hand-built token list like eval_rpn does."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("invalid_expression", position=position)
        if value == 0:
            return Decimal("0")
        if precision is not None:
            with localcontext(_context_for_precision(precision)):
                return +value
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CalculatorError("invalid_expression", position=position)  # noqa: TRY004
    if precision is not None:
        if isinstance(value, int):
            with localcontext(_context_for_precision(precision)):
                return +Decimal(value)
        if not math.isfinite(value):
            raise CalculatorError("invalid_expression", position=position)
        with localcontext(_context_for_precision(precision)):
            return +Decimal(str(value))
    try:
        number = float(value)
    except OverflowError:
        raise CalculatorError("overflow", position=position) from None
    if not math.isfinite(number):
        raise CalculatorError("invalid_expression", position=position)
    return number


def _check_function_arity(name: str, actual: int, position: int | None) -> None:
    minimum, maximum = _FUNCTION_ARITIES[name]
    if actual < minimum or (maximum is not None and actual > maximum):
        expected = (
            f"at least {minimum}"
            if maximum is None
            else str(minimum)
            if minimum == maximum
            else f"{minimum} or {maximum}"
        )
        raise CalculatorError(
            "function_arity",
            name=name,
            expected=expected,
            actual=actual,
            position=position,
        )


def _function_token(name: str, arity: int) -> str:
    """Keep unary RPN tokens backward-compatible; encode other arities."""
    return name if arity == 1 else f"{name}#{arity}"


def to_rpn(
    tokens: list[Token],
    *,
    names: Mapping[str, float | Decimal] | None = None,
    precision: int | None = None,
) -> list[str | float | Decimal]:
    """Convert tokens to Reverse Polish Notation using Shunting Yard algorithm.

    Hand-built token lists are checked too: unknown operators or functions,
    non-finite or non-numeric NUMBER tokens, and a function not followed by
    '(' fail here instead of silently taking precedence 0 or reaching RPN.
    ``precision`` selects Decimal constants and operands; argument separators
    are converted into function arities in the resulting RPN.
    """
    precision = validate_precision(precision)
    output: list[str | float | Decimal] = []
    operators: list[str] = []
    function_argument_counts: list[int | None] = []

    for i, token in enumerate(tokens):
        if token.type == TokenType.NUMBER:
            output.append(_number_token_value(token.value, token.position, precision))
        elif token.type == TokenType.CONSTANT:
            name = str(token.value)
            if name in CONSTANTS:
                output.append(_constant_value(name, precision))
            elif names is not None and name in names:
                output.append(
                    _named_value(name, names[name], token.position, precision=precision)
                )
            else:
                # Dropping an unknown constant would silently change the result.
                raise CalculatorError(
                    "unknown_constant", name=token.value, position=token.position
                )
        elif token.type in (TokenType.UNARY_MINUS, TokenType.UNARY_PLUS):
            operators.append("u-" if token.type == TokenType.UNARY_MINUS else "u+")
        elif token.type == TokenType.LPAREN:
            is_function_call = i > 0 and tokens[i - 1].type == TokenType.FUNCTION
            function_argument_counts.append(0 if is_function_call else None)
            operators.append("(")
        elif token.type == TokenType.ARGSEP:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if (
                not operators
                or not function_argument_counts
                or function_argument_counts[-1] is None
            ):
                raise CalculatorError("invalid_expression", position=token.position)
            function_argument_counts[-1] += 1
        elif token.type == TokenType.RPAREN:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators or not function_argument_counts:
                raise CalculatorError("parenthesis", position=token.position)
            operators.pop()  # Remove '('
            argument_separators = function_argument_counts.pop()
            # If there's a function on the stack, apply it with its parsed arity.
            if operators and operators[-1] in FUNCTIONS:
                function = operators.pop()
                actual = (
                    0
                    if i > 0 and tokens[i - 1].type == TokenType.LPAREN
                    else (argument_separators or 0) + 1
                )
                _check_function_arity(function, actual, token.position)
                output.append(_function_token(function, actual))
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
        with localcontext(_decimal_context()):
            dec_pi = +_decimal_pi(_decimal_context().prec)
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


def _degrees_to_radians(value: float | Decimal) -> float | Decimal:
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return value * _decimal_pi(_decimal_context().prec) / Decimal(180)
    return math.radians(value)


def _radians_to_degrees(value: float | Decimal) -> float | Decimal:
    if isinstance(value, Decimal):
        with localcontext(_decimal_context()):
            return value * Decimal(180) / _decimal_pi(_decimal_context().prec)
    return math.degrees(value)


def _apply_function(
    name: str,
    arguments: list[float | Decimal],
    *,
    angle_unit: AngleUnit,
    display_roots: bool,
) -> float | Decimal:
    """Call one validated function with its parsed arguments and angle policy."""
    if name in _TRIG_NAMES:
        argument = arguments[0]
        if angle_unit == AngleUnit.DEGREES:
            argument = _degrees_to_radians(argument)
        result = FUNCTIONS[name](argument)
        if display_roots:
            result = _display_trig(name, argument, result)
    elif name == "log" and len(arguments) == 2:
        result = _log_base(arguments[0], arguments[1])
    else:
        result = FUNCTIONS[name](*arguments)
    if name in _INVERSE_TRIG_NAMES and angle_unit == AngleUnit.DEGREES:
        result = _radians_to_degrees(result)
    return _checked(result)


def eval_rpn(
    rpn: list[str | float | Decimal],
    *,
    display_roots: bool = False,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
) -> float | Decimal:
    """Evaluate Reverse Polish Notation with optional Decimal precision and angle units.

    ``int`` and ``Decimal`` operands are accepted alongside ``float``
    (``bool`` is not). When ``precision`` is supplied, numeric operands are
    converted to Decimal and all arithmetic uses that many significant digits.
    """
    precision = validate_precision(precision)
    angle_unit = _coerce_angle_unit(angle_unit)
    context = _context_for_precision(precision)
    context_token = _ACTIVE_DECIMAL_CONTEXT.set(context)
    try:
        with localcontext(context):
            return _eval_rpn(
                rpn,
                display_roots=display_roots,
                precision=precision,
                angle_unit=angle_unit,
            )
    finally:
        _ACTIVE_DECIMAL_CONTEXT.reset(context_token)


def _eval_rpn(
    rpn: list[str | float | Decimal],
    *,
    display_roots: bool,
    precision: int | None,
    angle_unit: AngleUnit,
) -> float | Decimal:
    stack: list[float | Decimal] = []

    for token in rpn:
        if isinstance(token, Decimal) or (
            isinstance(token, (int, float)) and not isinstance(token, bool)
        ):
            stack.append(_number_token_value(token, None, precision))
        elif not isinstance(token, str):
            raise CalculatorError("invalid_expression")  # noqa: TRY004
        elif token in ("u-", "u+"):
            if not stack:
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
        elif token in FUNCTIONS or "#" in token:
            if token in FUNCTIONS:
                name, arity = token, 1
            else:
                name, separator, arity_text = token.rpartition("#")
                if (
                    not separator
                    or name not in FUNCTIONS
                    or not arity_text.isascii()
                    or not arity_text.isdigit()
                ):
                    raise CalculatorError("invalid_expression")
                arity = int(arity_text)
            _check_function_arity(name, arity, None)
            if len(stack) < arity:
                raise CalculatorError("invalid_expression")
            arguments = stack[-arity:]
            del stack[-arity:]
            try:
                stack.append(
                    _apply_function(
                        name,
                        arguments,
                        angle_unit=angle_unit,
                        display_roots=display_roots,
                    )
                )
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except DecimalUnderflow:
                raise CalculatorError("underflow") from None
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
            if len(stack) < 2:
                raise CalculatorError("invalid_expression")
            b = stack.pop()
            a = stack.pop()
            try:
                stack.append(OPERATORS[token](a, b))
            except DecimalOverflow:
                raise CalculatorError("overflow") from None
            except DecimalUnderflow:
                raise CalculatorError("underflow") from None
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
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
) -> float | Decimal:
    """Evaluate an expression using binary64 floats or optional Decimal precision.

    Numeric syntax includes arithmetic, right-associative ``**``/``^``,
    parentheses, implicit multiplication, Unicode decimal digits and the
    common Unicode operators ``×``, ``·``, ``÷`` and ``−``. Functions include
    unary math functions plus ``min``/``max`` (two or more arguments),
    ``hypot`` (two or more), ``atan2(y, x)``, and ``log(value, base)``.
    Arguments are comma-separated except in decimal-comma style, where a
    semicolon separates function arguments. Direct trigonometric functions
    use radians by default; ``angle_unit="degrees"`` selects degrees.

    By default, normal-range arithmetic keeps binary64 behavior, with a
    bounded Decimal fallback for extremes. ``precision`` selects Decimal
    arithmetic at 2..1000 significant digits, including high-precision pi,
    e, and trigonometric functions. This is useful for scientific calculations
    but is not a fixed-point financial rounding policy.

    ``names`` optionally binds extra finite real constants for this call,
    keyed by lowercase canonical name (for example ``names={"ans": previous}``;
    identifiers in ``expr`` match case-insensitively). The API is stateless by
    default; built-in functions and ``pi``/``e``/``tau`` cannot be shadowed.
    """
    precision = validate_precision(precision)
    angle_unit = _coerce_angle_unit(angle_unit)
    rpn = _parse_expression(expr, style, names=names, precision=precision)
    return eval_rpn(rpn, precision=precision, angle_unit=angle_unit)


def _parse_expression(
    expr: str,
    style: NumberStyle | str,
    *,
    names: Mapping[str, float | Decimal] | None = None,
    precision: int | None = None,
) -> list[str | float | Decimal]:
    """Build validated RPN once, shared by raw and display evaluation."""
    _check_length(expr)
    precision = validate_precision(precision)
    if not expr or not expr.strip():
        raise CalculatorError("empty_expression")
    tokens = insert_implicit_multiplication(
        tokenize(expr, style, names=names, precision=precision)
    )
    _validate_tokens(tokens)
    return to_rpn(tokens, names=names, precision=precision)


def _eval_display_rpn(
    rpn: list[str | float | Decimal],
    raw_result: float | Decimal | None = None,
    *,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
) -> float | Decimal:
    """Evaluate validated RPN under the CLI exact-root display convention."""
    precision = validate_precision(precision)
    angle_unit = _coerce_angle_unit(angle_unit)
    if raw_result is not None:
        actual = eval_rpn(rpn, precision=precision, angle_unit=angle_unit)
        if actual != raw_result:
            raise ValueError("result does not match the expression's raw value")
    if not any(
        isinstance(token, str) and token.split("#", 1)[0] in _TRIG_NAMES
        for token in rpn
    ):
        return (
            actual
            if raw_result is not None
            else eval_rpn(rpn, precision=precision, angle_unit=angle_unit)
        )
    if raw_result is None:
        try:
            eval_rpn(rpn, precision=precision, angle_unit=angle_unit)
        except ValueError as raw_error:
            try:
                return eval_rpn(
                    rpn,
                    display_roots=True,
                    precision=precision,
                    angle_unit=angle_unit,
                )
            except (ValueError, OverflowError):
                raise raw_error from None
    return eval_rpn(
        rpn,
        display_roots=True,
        precision=precision,
        angle_unit=angle_unit,
    )


def evaluate_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    result: float | Decimal | None = None,
    *,
    names: Mapping[str, float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
) -> float | Decimal:
    """Evaluate with the CLI exact-root convention, parsing the expression once.

    ``result`` is an optional raw result retained for compatibility. It is
    checked against the expression and a mismatch raises ``ValueError``.
    """
    precision = validate_precision(precision)
    angle_unit = _coerce_angle_unit(angle_unit)
    rpn = _parse_expression(expr, style, names=names, precision=precision)
    return _eval_display_rpn(rpn, result, precision=precision, angle_unit=angle_unit)


def evaluate_for_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
) -> float | Decimal:
    """Apply the CLI convention while parsing once and retaining raw errors."""
    precision = validate_precision(precision)
    angle_unit = _coerce_angle_unit(angle_unit)
    rpn = _parse_expression(expr, style, names=names, precision=precision)
    return _eval_display_rpn(rpn, precision=precision, angle_unit=angle_unit)


class CalculatorSession:
    """An isolated stateful calculator with assignment and previous-result memory.

    ``name = expression`` stores a result for later expressions in this session.
    Assignments are transactional: a failing right-hand side leaves both the
    variable and ``ans`` unchanged. Sessions are independent and never create
    process-global calculator state.
    """

    def __init__(
        self,
        style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
        *,
        precision: int | None = None,
        angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    ) -> None:
        self.style = coerce_style(style)
        self.precision = validate_precision(precision)
        self.angle_unit = _coerce_angle_unit(angle_unit)
        self._variables: dict[str, float | Decimal] = {}
        self._ans: float | Decimal | None = None
        self.last_assignment: str | None = None

    @property
    def variables(self) -> Mapping[str, float | Decimal]:
        """Read-only view of the session's named values (excluding ``ans``)."""
        return MappingProxyType(self._variables.copy())

    @property
    def ans(self) -> float | Decimal | None:
        """Most recent successful expression or assignment result, if any."""
        return self._ans

    def reset(self) -> None:
        """Clear session variables and the previous result."""
        self._variables.clear()
        self._ans = None
        self.last_assignment = None

    def evaluate(self, expression: str, *, raw: bool = False) -> float | Decimal:
        """Evaluate an expression or ``name = expression`` in this session.

        By default the CLI exact-root display convention is used. Set ``raw``
        for the same unadjusted numerical semantics as ``evaluate_expression``.
        """
        _check_length(expression)
        self.last_assignment = None
        equals = expression.find("=")
        names = dict(self._variables)
        if self._ans is not None:
            names["ans"] = self._ans
        evaluator = evaluate_expression if raw else evaluate_for_display
        if equals < 0:
            result = evaluator(
                expression,
                self.style,
                names=names or None,
                precision=self.precision,
                angle_unit=self.angle_unit,
            )
            self._ans = result
            return result

        if expression.find("=", equals + 1) >= 0:
            raise CalculatorError(
                "invalid_assignment", position=expression.find("=", equals + 1)
            )
        target = expression[:equals].strip()
        if (
            not target
            or not target[0].isalpha()
            or any(
                not (
                    character.isalpha()
                    or character == "\\u0307"
                    or "0" <= character <= "9"
                )
                for character in target
            )
        ):
            # Let the expression parser point at the actual invalid '=' token.
            return evaluator(
                expression,
                self.style,
                names=names or None,
                precision=self.precision,
                angle_unit=self.angle_unit,
            )
        name = _normalize_word(target)
        if name in CONSTANTS or name in FUNCTIONS or name == "ans":
            raise CalculatorError("reserved_name", name=name, position=0)
        right_start = equals + 1
        right = expression[right_start:]
        if not right.strip():
            raise CalculatorError("missing_operand", position=right_start)
        try:
            result = evaluator(
                right,
                self.style,
                names=names or None,
                precision=self.precision,
                angle_unit=self.angle_unit,
            )
        except CalculatorError as error:
            if error.position is None:
                raise
            raise _relocate(error, error.position + right_start) from None
        self._variables[name] = result
        self._ans = result
        self.last_assignment = name
        return result
