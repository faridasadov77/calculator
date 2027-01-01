"""Expression parsing, evaluation, and the stateful calculator session."""

from dataclasses import dataclass
from decimal import (
    Decimal,
    InvalidOperation,
    localcontext,
)
from decimal import (
    Overflow as DecimalOverflow,
)
from decimal import (
    Underflow as DecimalUnderflow,
)
from types import MappingProxyType
from typing import Any, Mapping, overload

from .errors import CalculatorError
from .functions import (
    _ACTIVE_DECIMAL_CONTEXT,
    _TRIG_NAMES,
    CONSTANTS,
    DEFAULT_MAX_OPERATIONS,
    FUNCTIONS,
    OPERATORS,
    AngleUnit,
    _apply_function,
    _bitwise_not,
    _check_function_arity,
    _checked,
    _coerce_angle_unit,
    _constant_value,
    _consume_work,
    _context_for_precision,
    _divide,
    _function_token,
    _multiply,
    _named_value,
    _number_token_value,
    _work_budget,
)
from .number import NumberStyle, coerce_style, validate_precision
from .persistence import MAX_HISTORY_ENTRIES
from .tokenizer import (
    _RESERVED_VARIABLE_NAMES,
    Token,
    TokenType,
    _check_length,
    _identifier_end,
    _normalize_word,
    _relocate,
    _validate_tokens,
    insert_implicit_multiplication,
    tokenize,
)
from .units import ENGINEERING_PREFIXES, SIZE_ABBREVIATIONS

_PRECEDENCE = {
    "|": 1,
    # Bitwise XOR ("^^", calcpy's caret convention) sits between '|' and '&',
    # mirroring Python's operator precedence.
    "^^": 2,
    "&": 3,
    "<<": 4,
    ">>": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
    "//": 6,
    "%": 6,
    "u-": 7,
    "u+": 7,
    "bnot": 7,
    "**": 8,
    # The prefix radical binds tighter than "**", so "√2**3" is sqrt(2)**3.
    "sqrt": 9,
    # Implicit products with size/prefix constants ("1MB") group tighter than
    # the surrounding arithmetic so "x/1MB" is x / (1 * MB).
    "*u": 10,
}


def to_rpn(
    tokens: list[Token],
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
) -> list[str | float | Decimal]:
    """Convert tokens to Reverse Polish Notation using Shunting Yard algorithm.

    Hand-built token lists are checked too: unknown operators or functions,
    non-finite or non-numeric NUMBER tokens, and a function not followed by
    '(' fail here instead of silently taking precedence 0 or reaching RPN.
    ``precision`` selects Decimal constants and operands; argument separators
    are converted into function arities in the resulting RPN.
    """
    return _to_rpn(tokens, names=names, precision=precision)


def _to_rpn(
    tokens: list[Token],
    *,
    names: Mapping[str, int | float | Decimal] | None,
    precision: int | None,
    symbols: frozenset[str] = frozenset(),
) -> list[str | float | Decimal]:
    precision = validate_precision(precision)
    output: list[str | float | Decimal] = []
    operators: list[str] = []
    function_argument_counts: list[int | None] = []

    for i, token in enumerate(tokens):
        if token.type == TokenType.NUMBER:
            output.append(_number_token_value(token.value, token.position, precision))
        elif token.type == TokenType.CONSTANT:
            name = str(token.value)
            if name in symbols:
                output.append(name)
            elif name in CONSTANTS:
                output.append(_constant_value(name, precision))
            elif names is not None and name in names:
                output.append(
                    _named_value(name, names[name], token.position, precision=precision)
                )
            elif name in SIZE_ABBREVIATIONS:
                output.append(
                    _number_token_value(
                        SIZE_ABBREVIATIONS[name], token.position, precision
                    )
                )
            elif name in ENGINEERING_PREFIXES:
                output.append(
                    _number_token_value(
                        ENGINEERING_PREFIXES[name], token.position, precision
                    )
                )
            elif name == "deg":
                # The degree factor pi/180 as a named constant ("30deg").
                # A bound session variable named deg was resolved above.
                output.append(_divide(_constant_value("pi", precision), 180.0))
            else:
                # Dropping an unknown constant would silently change the result.
                raise CalculatorError(
                    "unknown_constant", name=token.value, position=token.position
                )
        elif token.type in (
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
            TokenType.UNARY_SQRT,
        ):
            if token.type == TokenType.UNARY_SQRT:
                operators.append("sqrt")
            elif str(token.value) == "bnot":
                operators.append("bnot")
            else:
                operators.append("u-" if token.type == TokenType.UNARY_MINUS else "u+")
        elif token.type == TokenType.FACTORIAL:
            # Postfix operators apply to the operand already in the output.
            output.append("factorial")
        elif token.type == TokenType.DEGREE:
            output.append("degree")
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
        elif token.type == TokenType.PERCENT:
            output.append("percent")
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


def _validate_operation_limit(limit: int | None) -> None:
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
    ):
        raise ValueError("max_operations must be a non-negative integer or None")


def eval_rpn(
    rpn: list[str | float | Decimal],
    *,
    display_roots: bool = False,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
) -> float | Decimal | str:
    """Evaluate Reverse Polish Notation with a bounded per-call work budget.

    ``int`` and ``Decimal`` operands are accepted alongside ``float``
    (``bool`` is not). When ``precision`` is supplied, numeric operands are
    converted to Decimal and all arithmetic uses that many significant digits.
    Display functions return strings. ``max_operations=None`` disables the
    work budget for trusted input; it is an abstract work limit, not a timer.
    """
    precision = validate_precision(precision)
    _validate_operation_limit(max_operations)
    angle_unit = _coerce_angle_unit(angle_unit)
    context = _context_for_precision(precision)
    with _work_budget(max_operations):
        context_token = _ACTIVE_DECIMAL_CONTEXT.set(context)
        try:
            with localcontext(context):
                return _eval_rpn(
                    rpn,
                    display_roots=display_roots,
                    precision=precision,
                    angle_unit=angle_unit,
                )
        except (DecimalOverflow, OverflowError):
            raise CalculatorError("overflow") from None
        except DecimalUnderflow:
            raise CalculatorError("underflow") from None
        except ZeroDivisionError:  # Also covers decimal.DivisionByZero.
            raise CalculatorError("division_zero") from None
        except InvalidOperation:
            raise CalculatorError("domain") from None
        finally:
            _ACTIVE_DECIMAL_CONTEXT.reset(context_token)


@dataclass(frozen=True, slots=True)
class _Percentage:
    """Keep the relative-percent marker until consumed by a binary operation."""

    value: float | Decimal


def _numeric_operand(value: float | Decimal | str | _Percentage) -> float | Decimal:
    """Display strings can be final results, but not operands."""
    if isinstance(value, str):
        raise CalculatorError("integer_expected")
    return value.value if isinstance(value, _Percentage) else value


def _eval_rpn(
    rpn: list[str | float | Decimal],
    *,
    display_roots: bool,
    precision: int | None,
    angle_unit: AngleUnit,
) -> float | Decimal | str:
    stack: list[float | Decimal | str | _Percentage] = []

    for token in rpn:
        if isinstance(token, str) and token != "(":
            _consume_work()
        if isinstance(token, Decimal) or (
            isinstance(token, (int, float)) and not isinstance(token, bool)
        ):
            stack.append(_number_token_value(token, None, precision))
        elif not isinstance(token, str):
            raise CalculatorError("invalid_expression")  # noqa: TRY004
        elif token in ("u-", "u+", "bnot", "percent", "degree"):
            if not stack:
                raise CalculatorError("invalid_expression")
            operand = stack.pop()
            a = _numeric_operand(operand)
            if token == "percent":
                stack.append(_Percentage(_divide(a, 100.0)))
                continue
            if token == "degree":
                # The degree sign converts to radians: value * (pi / 180).
                factor = _divide(_constant_value("pi", precision), 180.0)
                degrees_value = _multiply(a, factor)
                stack.append(
                    _Percentage(degrees_value)
                    if isinstance(operand, _Percentage)
                    else degrees_value
                )
                continue
            if token == "bnot":
                bitwise_value = _bitwise_not(a)
                checked = _checked(bitwise_value)
                stack.append(
                    _Percentage(checked)
                    if isinstance(operand, _Percentage)
                    else checked
                )
                continue
            unary_value: float | Decimal = (
                a.copy_negate()
                if token == "u-" and isinstance(a, Decimal)
                else -a
                if token == "u-"
                else a
            )
            checked = _checked(unary_value)
            stack.append(
                _Percentage(checked) if isinstance(operand, _Percentage) else checked
            )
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
            arguments = [_numeric_operand(value) for value in stack[-arity:]]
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
            except CalculatorError:
                raise
            except ValueError:
                raise CalculatorError("domain") from None
        elif token in OPERATORS or token == "*u":
            if len(stack) < 2:
                raise CalculatorError("invalid_expression")
            right = stack.pop()
            a = _numeric_operand(stack.pop())
            b = _numeric_operand(right)
            if token in ("+", "-") and isinstance(right, _Percentage):
                b = _multiply(a, b)
            # "*u" only exists to group implicit unit products tighter in
            # RPN; at evaluation time it is ordinary multiplication.
            operation = OPERATORS["*" if token == "*u" else token]
            stack.append(operation(a, b))
        else:
            raise CalculatorError("invalid_expression")

    if len(stack) != 1:
        raise CalculatorError("invalid_expression")

    # Match parse_number() and display formatting: signed zero is normalized
    # at the public evaluation boundary so equivalent zero inputs agree.
    if isinstance(stack[0], str):
        return stack[0]
    result = _numeric_operand(stack[0])
    if isinstance(result, Decimal) and result.is_zero():
        return Decimal("0")
    if isinstance(result, float) and result == 0:
        return 0.0
    return result


def evaluate_expression(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
    unit_prefixes: bool = False,
) -> float | Decimal | str:
    """Evaluate an expression using binary64 floats or optional Decimal precision.

    Numeric syntax includes arithmetic, right-associative ``**``/``^``,
    parentheses, implicit multiplication, Unicode decimal digits and the
    common Unicode operators ``×``, ``·``, ``⋅``, ``∙``, ``•``, ``÷`` and ``−``.
    Postfix ``!`` computes factorials, ``√`` is a prefix square root,
    Unicode superscripts such as ``x²`` and ``10⁻²`` are exponents, and the
    degree sign ``°`` converts to radians (multiplication by pi/180).
    The size abbreviations ``KB``, ``MB``, ``GB`` and ``TB`` resolve to
    numeric constants; ``unit_prefixes=True`` additionally enables the
    engineering prefixes ``k``, ``M``, ``G``, ``m``, ``u``/``µ``/``μ``, ``n``
    and ``p`` (for example ``2k`` is 2000). Functions include
    unary math functions plus ``min``/``max`` (two or more arguments),
    ``hypot`` (two or more), ``atan2(y, x)``, ``log(value, base)``, the
    statistics functions ``mean``, ``median``, ``stdev`` and ``variance``
    (two or more), and the combinatorics functions ``ncr(n, r)`` and
    ``npr(n, r)`` (exactly two), ``gcd``/``lcm`` (two or more integers), and
    ``sum``/``product`` (one or more numbers). Binary ``%`` is remainder;
    postfix ``%`` is a percentage, relative to the left operand for ``+``
    and ``-``. Arguments are comma-separated except in
    decimal-comma style, where a semicolon separates function arguments.
    Direct trigonometric functions use radians by default;
    ``angle_unit="degrees"`` selects degrees.

    By default, normal-range arithmetic keeps binary64 behavior, with a
    bounded Decimal fallback for extremes. ``precision`` selects Decimal
    arithmetic at 2..1000 significant digits, including high-precision pi,
    e, and trigonometric functions. This is useful for scientific calculations
    but is not a fixed-point financial rounding policy.

    ``names`` optionally binds extra finite real constants for this call,
    keyed by lowercase canonical name (for example ``names={"ans": previous}``;
    identifiers in ``expr`` match case-insensitively). The API is stateless by
    default; built-in functions and ``pi``/``e``/``tau`` cannot be shadowed.

    Each call has a ``DEFAULT_MAX_OPERATIONS`` work budget unless overridden.
    Ordinary operators cost one unit and expensive primitives may consume
    more. This deterministic work count is not a wall-clock timeout; pass
    ``max_operations=None`` only for trusted input that needs unlimited work.
    """
    precision = validate_precision(precision)
    _validate_operation_limit(max_operations)
    angle_unit = _coerce_angle_unit(angle_unit)
    with _work_budget(max_operations):
        rpn = _parse_expression(
            expr,
            style,
            names=names,
            precision=precision,
            unit_prefixes=unit_prefixes,
        )
        return eval_rpn(
            rpn,
            precision=precision,
            angle_unit=angle_unit,
            max_operations=max_operations,
        )


def _parse_expression(
    expr: str,
    style: NumberStyle | str,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    symbols: frozenset[str] = frozenset(),
    unit_prefixes: bool = False,
) -> list[str | float | Decimal]:
    """Build validated RPN once, shared by raw and display evaluation."""
    _check_length(expr)
    precision = validate_precision(precision)
    if not expr or not expr.strip():
        raise CalculatorError("empty_expression")
    tokens = insert_implicit_multiplication(
        tokenize(
            expr,
            style,
            names=names,
            precision=precision,
            unit_prefixes=unit_prefixes,
        )
    )
    _validate_tokens(tokens)
    return _to_rpn(tokens, names=names, precision=precision, symbols=symbols)


def _eval_display_rpn(
    rpn: list[str | float | Decimal],
    raw_result: float | Decimal | str | None = None,
    *,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
) -> float | Decimal | str:
    """Evaluate validated RPN under the CLI exact-root display convention."""
    precision = validate_precision(precision)
    _validate_operation_limit(max_operations)
    angle_unit = _coerce_angle_unit(angle_unit)
    if raw_result is not None:
        actual = eval_rpn(
            rpn,
            precision=precision,
            angle_unit=angle_unit,
            max_operations=max_operations,
        )
        if (
            not isinstance(actual, str)
            and not isinstance(raw_result, str)
            and actual != raw_result
        ):
            raise ValueError("result does not match the expression's raw value")
    if not any(
        isinstance(token, str) and token.split("#", 1)[0] in _TRIG_NAMES
        for token in rpn
    ):
        return (
            actual
            if raw_result is not None
            else eval_rpn(
                rpn,
                precision=precision,
                angle_unit=angle_unit,
                max_operations=max_operations,
            )
        )
    if raw_result is None:
        try:
            eval_rpn(
                rpn,
                precision=precision,
                angle_unit=angle_unit,
                max_operations=max_operations,
            )
        except ValueError as raw_error:
            try:
                return eval_rpn(
                    rpn,
                    display_roots=True,
                    precision=precision,
                    angle_unit=angle_unit,
                    max_operations=max_operations,
                )
            except (ValueError, OverflowError):
                raise raw_error from None
    return eval_rpn(
        rpn,
        display_roots=True,
        precision=precision,
        angle_unit=angle_unit,
        max_operations=max_operations,
    )


def evaluate_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    result: float | Decimal | str | None = None,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
    unit_prefixes: bool = False,
) -> float | Decimal | str:
    """Evaluate with the CLI exact-root convention, parsing the expression once.

    ``result`` is an optional raw result retained for compatibility. It is
    checked against the expression and a mismatch raises ``ValueError``.
    ``max_operations`` shares one work budget across validation and display.
    """
    precision = validate_precision(precision)
    _validate_operation_limit(max_operations)
    angle_unit = _coerce_angle_unit(angle_unit)
    with _work_budget(max_operations):
        rpn = _parse_expression(
            expr, style, names=names, precision=precision, unit_prefixes=unit_prefixes
        )
        return _eval_display_rpn(
            rpn,
            result,
            precision=precision,
            angle_unit=angle_unit,
            max_operations=max_operations,
        )


def evaluate_for_display(
    expr: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, int | float | Decimal] | None = None,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
    unit_prefixes: bool = False,
) -> float | Decimal | str:
    """Apply the CLI convention while parsing once and retaining raw errors."""
    precision = validate_precision(precision)
    _validate_operation_limit(max_operations)
    angle_unit = _coerce_angle_unit(angle_unit)
    with _work_budget(max_operations):
        rpn = _parse_expression(
            expr, style, names=names, precision=precision, unit_prefixes=unit_prefixes
        )
        return _eval_display_rpn(
            rpn,
            precision=precision,
            angle_unit=angle_unit,
            max_operations=max_operations,
        )


_MAX_PRESENTATION_BITS = 4096
"""Largest integer whose radix renderings are built for display.

``describe_number`` and ``format_integer_bases`` turn integral values into
Python ints and materialise decimal/hex/octal/binary strings. The parser
accepts compact Decimals such as ``1e999999999``; expanding those would
request multi-gigabyte strings and can exhaust the process, so presentation
is bounded instead: the report omits the size-dependent fields and the base
formatter raises ``display_limit``. The bound also stays under CPython's
own 4300-digit ``str(int)`` guard, so an accepted value never trips that
raw ``ValueError`` while rendering its decimal part.
"""


def _presentation_bit_bound(value: Decimal) -> int:
    """Cheap upper bound on ``abs(int(value)).bit_length()`` for a Decimal.

    For a finite nonzero Decimal, ``value.adjusted()`` is
    ``floor(log10(abs(value)))``, so ``abs(value) < 10 ** (adjusted + 1)``
    and the bit length is strictly below ``(adjusted + 1) * log2(10)``.
    ``3.322`` over-estimates ``log2(10)`` and the division rounds up, so
    the bound is never smaller than the true bit length. Crucially the
    calculation uses no Python int: checking this bound *before* ``int()``
    is what keeps compact Decimals cheap.
    """
    return ((value.adjusted() + 1) * 3322 + 999) // 1000 + 1


def describe_number(value: float | Decimal | str) -> dict[str, Any]:
    """Descriptive report for a numeric result (the numeric-mode ``?``).

    Integers gain sign, bit length, base renderings, and — when SymPy is
    available and the value fits the CAS factor budget — a prime
    factorization. Everything is best-effort: missing optional pieces are
    simply absent from the report. A value whose renderings would exceed
    the presentation limit keeps only the cheap fields: ``bit_length``,
    ``hex``, ``octal``, ``binary`` and ``factorint`` are omitted rather
    than materialised.
    """
    report: dict[str, Any] = {"value": value}
    if isinstance(value, str):
        report["type"] = "string"
        return report
    if isinstance(value, Decimal):
        report["type"] = "decimal"
        integral = value == value.to_integral_value()
        report["is_integer"] = integral
        report["is_finite"] = value.is_finite()
        if not value.is_finite():
            return report
    else:
        report["type"] = "float"
        try:
            integral = float(value).is_integer()
        except OverflowError:
            # Large ints (and other exact numeric types) overflow binary64;
            # check integrality exactly instead of converting to float.
            integral = value == int(value)
        report["is_integer"] = integral
        report["is_finite"] = value == value and value not in (
            float("inf"),
            float("-inf"),
        )
        if not report["is_finite"]:
            return report
        if integral:
            report.setdefault("bit_length", abs(int(value)).bit_length())
    if integral:
        if isinstance(value, Decimal) and (
            _presentation_bit_bound(value) > _MAX_PRESENTATION_BITS
        ):
            # A compact Decimal such as 1e999999999 must not be expanded
            # into a Python int just to build radix strings: report the
            # sign (cheap to derive) and omit the size-dependent fields.
            report["sign"] = (value > 0) - (value < 0)
            return report
        integer = int(value)
        report["sign"] = (integer > 0) - (integer < 0)
        report["bit_length"] = abs(integer).bit_length()
        report["hex"] = format(abs(integer), "x")
        report["octal"] = format(abs(integer), "o")
        report["binary"] = format(abs(integer), "b")
        if integer != 1 and integer != -1:
            try:
                import sympy as _sympy_module

                if abs(integer).bit_length() <= 256:
                    factors = _sympy_module.factorint(integer)
                    report["factorint"] = {int(k): int(v) for k, v in factors.items()}
            except (
                ArithmeticError,
                ImportError,
                NotImplementedError,
                TypeError,
                ValueError,
            ):
                pass
    return report


def format_integer_bases(
    value: float | Decimal | int, *, bit_width: int | None = None
) -> str:
    """Render an integer in decimal, hex, and binary on one line.

    With ``bit_width`` (1–64) the binary part is zero-padded to that width
    and a trailing ``≠`` marks values outside the signed range, mirroring
    calcpy's triple display. Non-integral values raise ``integer_expected``;
    integers larger than the presentation limit raise ``display_limit``
    instead of materialising multi-gigabyte strings.
    """
    if isinstance(value, bool):
        raise CalculatorError("integer_expected")
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise CalculatorError("integer_expected")
        # Bound the presentation size before int(): a compact Decimal such
        # as 1e999999999 would otherwise expand into a multi-gigabyte int
        # and equally large radix strings.
        if _presentation_bit_bound(value) > _MAX_PRESENTATION_BITS:
            raise CalculatorError("display_limit", limit=_MAX_PRESENTATION_BITS)
        integer = int(value)
    elif isinstance(value, int):
        if value.bit_length() > _MAX_PRESENTATION_BITS:
            raise CalculatorError("display_limit", limit=_MAX_PRESENTATION_BITS)
        integer = value
    elif isinstance(value, float):
        if not float(value).is_integer():
            raise CalculatorError("integer_expected")
        # Floats are bounded by the binary64 range (~1024 bits), so they
        # always fit the presentation limit.
        integer = int(value)
    else:
        raise CalculatorError("integer_expected")
    if bit_width is not None and (
        not isinstance(bit_width, int)
        or isinstance(bit_width, bool)
        or not 1 <= bit_width <= 64
    ):
        raise CalculatorError("bit_width_range", minimum=1, maximum=64)
    sign = "-" if integer < 0 else ""
    magnitude = abs(integer)
    binary = format(magnitude, "b")
    overflow = ""
    if bit_width is not None:
        binary = binary.rjust(bit_width, "0")
        low = -(1 << (bit_width - 1))
        high = (1 << (bit_width - 1)) - 1
        if not low <= integer <= high:
            overflow = " ≠"
    return f"{sign}{magnitude} = {sign}0x{magnitude:x} = {sign}0b{binary}{overflow}"


class _DefaultOperationBudget:
    """Distinguish an omitted session budget from an explicit ``None``."""


_DEFAULT_OPERATION_BUDGET = _DefaultOperationBudget()


class CalculatorSession:
    """An isolated stateful calculator with assignment and previous-result memory.

    ``name = expression`` stores a result for later expressions in this session.
    Assignments are transactional: a failing right-hand side leaves both the
    variable and ``ans`` unchanged. Sessions are independent and never create
    process-global calculator state.

    ``bit_width`` (1–64, default 32) only controls the ``bit_overflow`` warning.
    The flag is true when the integer part of a numeric result is outside the
    signed range for that width. The setting does not affect arithmetic or the
    strings returned by display functions such as ``to_binary`` and ``to_hex``.

    ``unit_prefixes=True`` enables the engineering prefixes ``k``, ``M``,
    ``G``, ``m``, ``u``/``µ``/``μ``, ``n`` and ``p`` for expressions in this
    session. An equation whose left side is not an assignment target, such as
    ``x + 1 = 0``, is solved symbolically instead of failing.

    Successful results are recorded in ``history``: ``_`` is the most recent
    result (like ``ans``) and ``_n`` is the n-th result, as in IPython's
    ``Out``. History keeps at most the most recent ``MAX_HISTORY_ENTRIES``
    results — the same collection limit a session file accepts — so a very
    long-lived session stays saveable instead of failing at exit. The
    statements ``del name`` (also :meth:`delete`) and ``who`` are
    session-only.
    """

    def __init__(
        self,
        style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
        *,
        precision: int | None = None,
        angle_unit: AngleUnit | str = AngleUnit.RADIANS,
        bit_width: int = 32,
        unit_prefixes: bool = False,
    ) -> None:
        self.style = coerce_style(style)
        self.precision = validate_precision(precision)
        self.angle_unit = _coerce_angle_unit(angle_unit)
        if type(unit_prefixes) is not bool:
            raise CalculatorError(
                "calculator_input", parameter="unit_prefixes", expected="a boolean"
            )
        self._variables: dict[str, float | Decimal] = {}
        self._ans: float | Decimal | str | None = None
        self._history: list[float | Decimal | str] = []
        self.last_assignment: str | None = None
        # True when the last evaluate() returned a ``?`` report; the session
        # still recorded the underlying value (see ``evaluate``).
        self.last_query: bool = False
        self._bit_width: int = 32
        self.bit_overflow: bool = False
        self._unit_prefixes = unit_prefixes
        self.set_bit_width(bit_width)

    @property
    def bit_width(self) -> int:
        """Signed bit width used for the ``bit_overflow`` warning only."""
        return self._bit_width

    def set_bit_width(self, width: int) -> None:
        """Set the signed bit width (1–64) for subsequent overflow warnings."""
        if (
            not isinstance(width, int)
            or isinstance(width, bool)
            or not (1 <= width <= 64)
        ):
            raise CalculatorError("bit_width_range", minimum=1, maximum=64)
        self._bit_width = width

    @property
    def variables(self) -> Mapping[str, int | float | Decimal]:
        """Read-only view of the session's named values (excluding ``ans``)."""
        return MappingProxyType(self._variables.copy())

    @property
    def ans(self) -> float | Decimal | str | None:
        """Most recent successful expression or assignment result, if any."""
        return self._ans

    @property
    def history(self) -> tuple[float | Decimal | str, ...]:
        """Successful results in order, capped at ``MAX_HISTORY_ENTRIES``.

        ``_1`` is the oldest retained result and ``_`` the newest; results
        older than the cap are dropped as new ones arrive.
        """
        return tuple(self._history)

    def save_to(self, path: Any) -> Any:
        """Persist this session's variables, ``ans``, and history as JSON.

        The format is the eval-free encoding from
        :mod:`faridasadov_calculator.persistence`; only numeric values
        (float/Decimal/display strings) are supported here.
        """
        from .persistence import save_session

        return save_session(self, path)

    def load_from(self, path: Any) -> None:
        """Restore a numeric session previously written with :meth:`save_to`."""
        from .persistence import load_session

        load_session(self, path)

    def reset(self) -> None:
        """Clear session variables and the previous result."""
        self._variables.clear()
        self._ans = None
        self._history.clear()
        self.last_assignment = None
        self.last_query = False
        self.bit_overflow = False

    def _names(self) -> dict[str, float | Decimal | str]:
        """Scope for evaluation: variables, ``ans``, and result history.

        ``_`` mirrors ``ans`` (the most recent result) and ``_n`` is the
        n-th successful result of this session, as in IPython's ``Out``.
        """
        names: dict[str, float | Decimal | str] = dict(self._variables)
        if self._ans is not None:
            names["ans"] = self._ans
        for index, value in enumerate(self._history, start=1):
            names[f"_{index}"] = value
        if self._history:
            names["_"] = self._history[-1]
        return names

    def _commit(self, result: float | Decimal | str) -> float | Decimal | str:
        """Record a successful result as ``ans`` and history, then return it.

        History is bounded to ``MAX_HISTORY_ENTRIES`` so it can never grow
        past the session-file collection limit: the oldest entry is dropped
        instead of making the eventual save fail.
        """
        self._ans = result
        self._history.append(result)
        if len(self._history) > MAX_HISTORY_ENTRIES:
            del self._history[: len(self._history) - MAX_HISTORY_ENTRIES]
        self._check_bit_overflow(result)
        return result

    def delete(self, name: str) -> float | Decimal | str:
        """Remove a session variable (or ``ans``), returning its old value."""
        normalized = _normalize_word(name)
        if normalized == "ans":
            if self._ans is None:
                raise CalculatorError("unknown_name", name=normalized)
            removed = self._ans
            self._ans = None
            return removed
        if normalized not in self._variables:
            raise CalculatorError("unknown_name", name=normalized)
        return self._variables.pop(normalized)

    # Syntax problems in a "?"" query expression are reported against the
    # "?" itself, preserving the pre-query tokenizer diagnostic.
    _QUERY_SYNTAX_CODES = frozenset(
        {
            "empty_expression",
            "function_parenthesis",
            "invalid_assignment",
            "invalid_expression",
            "missing_operand",
            "missing_operator",
        }
    )

    @overload
    def evaluate(
        self, expression: str, *, raw: bool = False
    ) -> float | Decimal | str | dict[str, Any]: ...

    @overload
    def evaluate(
        self,
        expression: str,
        *,
        raw: bool = False,
        max_operations: int | None,
    ) -> float | Decimal | str | dict[str, Any]: ...

    def evaluate(
        self,
        expression: str,
        *,
        raw: bool = False,
        max_operations: int | None | _DefaultOperationBudget = (
            _DEFAULT_OPERATION_BUDGET
        ),
    ) -> float | Decimal | str | dict[str, Any]:
        """Evaluate an expression or ``name = expression`` in this session.

        By default the CLI exact-root display convention is used. Set ``raw``
        for the same unadjusted numerical semantics as ``evaluate_expression``.
        Omitting ``max_operations`` applies ``DEFAULT_MAX_OPERATIONS`` to
        numeric work and keeps the CAS default for automatic equation solving;
        an explicit ``None`` disables the numeric work budget. A failed
        assignment leaves variables and ``ans``
        unchanged. Display functions like ``to_binary`` return strings. A
        trailing ``?`` returns a :func:`describe_number` report *about the
        result*: the session records exactly what the input without ``?``
        would record — ``ans``, history, and any assignment — and only the
        returned value becomes the report (the report itself never enters
        ``ans``).
        """
        if isinstance(max_operations, _DefaultOperationBudget):
            default_budget = True
            operation_limit: int | None = DEFAULT_MAX_OPERATIONS
        else:
            default_budget = False
            operation_limit = max_operations
        # Validate before string methods so non-string input fails with the
        # documented TypeError rather than a raw AttributeError.
        _check_length(expression)
        query_position = (
            expression.index("?") if expression.rstrip().endswith("?") else -1
        )
        if query_position >= 0 and not expression.rstrip()[:-1].strip():
            # A bare "?" is not a query; keep the tokenizer's error.
            raise CalculatorError(
                "invalid_character", character="?", position=query_position
            )
        stripped = expression.rstrip()[:-1] if query_position >= 0 else expression
        try:
            return self._evaluate_inner(
                stripped,
                raw=raw,
                max_operations=operation_limit,
                default_budget=default_budget,
                query=query_position >= 0,
            )
        except CalculatorError as error:
            if query_position >= 0 and error.code in self._QUERY_SYNTAX_CODES:
                raise CalculatorError(
                    "invalid_character", character="?", position=query_position
                ) from None
            raise

    def _evaluate_inner(
        self,
        expression: str,
        *,
        raw: bool,
        max_operations: int | None,
        default_budget: bool,
        query: bool,
    ) -> float | Decimal | str | dict[str, Any]:
        """Evaluate one (already query-stripped) session statement."""
        _check_length(expression)
        _validate_operation_limit(max_operations)
        self.last_assignment = None
        self.last_query = False
        self.bit_overflow = False
        # Session statements (calcpy/IPython style): ``del name`` removes a
        # variable and ``who`` lists the defined names. Neither creates a
        # history entry nor changes ``ans`` (except ``del ans`` itself).
        statement = expression.strip()
        words = statement.split()
        if words and _normalize_word(words[0]) == "del" and len(words) == 2:
            target_word = words[1]
            if target_word[0].isalpha() and _identifier_end(target_word, 1) == len(
                target_word
            ):
                return self.delete(target_word)
        if _normalize_word(statement) in {"who", "who_ls"}:
            listed = sorted(self._variables)
            if self._ans is not None:
                listed.append("ans")
            return ", ".join(listed)
        equals = expression.find("=")
        names = self._names()
        evaluator = evaluate_expression if raw else evaluate_for_display
        if equals < 0:
            result = evaluator(
                expression,
                self.style,
                names=names or None,  # type: ignore[arg-type]
                precision=self.precision,
                angle_unit=self.angle_unit,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
            return self._queried(self._commit(result), query)

        if expression.find("=", equals + 1) >= 0:
            raise CalculatorError(
                "invalid_assignment", position=expression.find("=", equals + 1)
            )
        target = expression[:equals].strip()
        if (
            not target
            or not target[0].isalpha()
            or _identifier_end(target, 1) != len(target)
        ):
            if target.startswith("_"):
                # History names (_12) are read-only session references.
                raise CalculatorError(
                    "reserved_name",
                    name=_normalize_word(target),
                    position=expression.find(target),
                )
            if target:
                # Not an assignment: treat the input as an equation and solve
                # it symbolically (calcpy-style automatic equation solving).
                result = self._solve_equation(
                    expression,
                    max_operations=None if default_budget else max_operations,
                )
                return self._queried(self._commit(result), query)
            # A leading '=' is a character error, not an assignment: the split
            # point must be strictly greater than zero.
            return evaluator(
                expression,
                self.style,
                names=names or None,  # type: ignore[arg-type]
                precision=self.precision,
                angle_unit=self.angle_unit,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
        name = _normalize_word(target)
        if name in _RESERVED_VARIABLE_NAMES:
            target_start = expression.find(target)
            raise CalculatorError("reserved_name", name=name, position=target_start)
        right_start = equals + 1
        right = expression[right_start:]
        if not right.strip():
            raise CalculatorError("missing_operand", position=right_start)
        try:
            result = evaluator(
                right,
                self.style,
                names=names or None,  # type: ignore[arg-type]
                precision=self.precision,
                angle_unit=self.angle_unit,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
        except CalculatorError as error:
            if error.position is None:
                raise
            raise _relocate(error, error.position + right_start) from None
        self._variables[name] = result  # type: ignore[assignment]
        self.last_assignment = name
        return self._queried(self._commit(result), query)

    def _queried(
        self, committed: float | Decimal | str, query: bool
    ) -> float | Decimal | str | dict[str, Any]:
        """Apply the ``?`` policy: record the value, return its report.

        A query changes only what is *returned*: ``ans``, history, and
        variables record exactly what the same input without ``?`` would
        record, and the session returns :func:`describe_number`'s report
        about that value instead of the value itself. The report itself
        never enters ``ans``.
        """
        if not query:
            return committed
        self.last_query = True
        return describe_number(committed)

    def _solve_equation(
        self,
        expression: str,
        *,
        max_operations: int | None,
    ) -> str:
        """Solve ``left = right`` through the safe CAS and render the solutions.

        This is equation solving, not substitution: a session variable is a
        *name to solve for*, not a constant to plug in. Binding ``x = 5`` and
        then asking ``x + 1 = 0`` must still produce ``[-1]`` rather than
        substituting 5 into both sides and reporting "no solutions". Session
        values are therefore deliberately **not** forwarded to the solver —
        only their names matter, and the safe CAS grammar treats any unknown
        identifier as a free symbol. String results from display functions are
        skipped for the same reason (they were already only symbols).

        Numeric constants outside the session (``pi``, ``e``, ``MB``, ...) are
        still resolved by the CAS parser, and equations are bounded by the
        same operation budget as evaluation.
        """
        # Imported here because ``cas`` imports this module at import time.
        from .cas import (
            MAX_CAS_OPERATIONS,
            format_symbolic_result,
            symbolic_operation,
        )

        solutions = symbolic_operation(
            expression,
            "solve",
            self.style,
            max_operations=(
                MAX_CAS_OPERATIONS if max_operations is None else max_operations
            ),
            unit_prefixes=self._unit_prefixes,
        )
        return format_symbolic_result(solutions)

    def _check_bit_overflow(self, result: float | Decimal | str) -> None:
        """Set bit_overflow flag if a numeric result exceeds the bit width.

        NaN and infinity are rejected earlier by the expression evaluator,
        so this method only needs to handle finite numeric and string results.
        """
        if isinstance(result, str):
            return
        # Preserve truncation toward zero for fractional results without
        # expanding a compact Decimal such as 1e999999999 into a Python int.
        bound = 1 << (self._bit_width - 1)
        self.bit_overflow = not -bound - 1 < result < bound
