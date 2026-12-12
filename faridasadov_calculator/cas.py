"""Bounded symbolic algebra built on SymPy and the calculator's safe grammar.

Unlike ``sympy.sympify`` or IPython, this module never evaluates Python source.
It translates calculator tokens into an allow-listed set of SymPy objects and
functions, so names, attributes, imports, and Python statements are not executable.
"""

from __future__ import annotations

import importlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Callable

from .errors import CalculatorError
from .evaluator import _PRECEDENCE, _validate_operation_limit
from .functions import FUNCTIONS
from .number import MAX_DECIMAL_PRECISION, NumberStyle, coerce_style
from .tokenizer import (
    Token,
    TokenType,
    _check_length,
    _normalize_word,
    _validate_tokens,
    insert_implicit_multiplication,
    tokenize,
)
from .units import ENGINEERING_PREFIXES, SIZE_ABBREVIATIONS

# The CAS emits "sqrt#1" for the prefix radical, which needs the same
# tighter-than-power precedence as the numeric "sqrt" operator token.
_CAS_PRECEDENCE = {**_PRECEDENCE, "sqrt#1": 8}

MAX_CAS_EXPRESSION_LENGTH = 4096
MAX_CAS_OPERATIONS = 512
MAX_CAS_SYMBOLS = 64
MAX_CAS_RESULT_OPERATIONS = 20_000
MAX_CAS_RESULT_LENGTH = 20_000
MAX_CAS_SERIES_ORDER = 32
MAX_CAS_EXPANSION_POWER = 64
MAX_CAS_MATRIX_DIMENSION = 32
MAX_CAS_NUMERIC_EXPONENT = 10_000
MAX_CAS_FACTORIAL_ARGUMENT = 5_000

_SYMPY_FUNCTION_NAMES_TEXT = """
acot acsc asec acosh acoth acsch asech asinh atanh airyai airybi arg
assoc_legendre besselj besseli besselk bessely beta bernoulli binomial
cancel catalan ceiling chebyshevt chebyshevu collect conjugate cosh coth
csc csch cot diff derivative digamma diracdelta erf erfc erfi exp expand
expand_trig factor factor_terms factorial2 fibonacci gamma gcd hermite hyper
harmonic integrate integral lcm legendre limit logcombine loggamma lucas
meijerg min max nonlinsolve nsolve nsimplify polygamma powdenest product
powsimp radsimp re real_root resultant rf root sec sech sign sinc solveset
solve sqrtdenest stieltjes summation sum trigsimp together transpose zeta
"""
_SYMPY_FUNCTION_NAMES = frozenset(_SYMPY_FUNCTION_NAMES_TEXT.split())
_CAS_FUNCTION_NAMES = (
    frozenset(FUNCTIONS)
    | _SYMPY_FUNCTION_NAMES
    | {
        "eq",
        "rational",
        "mod",
        "derivative",
        "integral",
        "series",
        "ncr",
        "npr",
        "mean",
        "median",
        "stdev",
        "variance",
        "log2",
        "cbrt",
        "atan2",
        "abs",
        "ceil",
        "floor",
        "ln",
        "sqrt",
        "ln",
        "summation",
        "product",
        "limit",
        "integrate",
        "differentiate",
        "simplify",
        "expand",
        "factor",
        "apart",
        "trigsimp",
        "expand_trig",
        "cancel",
        "together",
        "powsimp",
        "powdenest",
        "radsimp",
        "sqrtdenest",
        "logcombine",
        "factor_terms",
        "nsimplify",
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
        "n",
        "matrix",
        "det",
        "trace",
        "rank",
        "inv",
        "inverse",
        "eigenvals",
        "eigenvects",
        "charpoly",
        "diagonalize",
        "rref",
        "nullspace",
        "pinv",
        "norm",
    }
)

_FUNCTION_ARITIES: dict[str, tuple[int, int | None]] = {
    **{name: (1, 1) for name in FUNCTIONS if name not in {"min", "max", "log"}},
    **{name: (1, 1) for name in _SYMPY_FUNCTION_NAMES},
    "log": (1, 2),
    "log2": (1, 1),
    "atan2": (2, 2),
    "hypot": (2, None),
    "ncr": (2, 2),
    "npr": (2, 2),
    "xor": (2, 2),
    "to_signed": (2, 2),
    "twos_complement": (2, 2),
    "mean": (1, None),
    "median": (1, None),
    "stdev": (2, None),
    "variance": (2, None),
    "min": (1, None),
    "max": (1, None),
    "gcd": (2, None),
    "lcm": (2, None),
    "sum": (1, None),
    "product": (1, None),
    "diff": (1, None),
    "differentiate": (1, None),
    "integrate": (1, None),
    "integral": (1, None),
    "limit": (3, 4),
    "series": (3, 4),
    "solve": (1, None),
    "solveset": (2, 3),
    "nonlinsolve": (2, 2),
    "nsolve": (2, 3),
    "rational": (1, 2),
    "eq": (2, 2),
    "ne": (2, 2),
    "lt": (2, 2),
    "le": (2, 2),
    "gt": (2, 2),
    "ge": (2, 2),
    "n": (1, 2),
    "beta": (2, 2),
    "binomial": (2, 2),
    "assoc_legendre": (3, 3),
    "besselj": (2, 2),
    "besseli": (2, 2),
    "besselk": (2, 2),
    "bessely": (2, 2),
    "polygamma": (2, 2),
    "legendre": (2, 2),
    "hermite": (2, 2),
    "laguerre": (2, 3),
    "chebyshevt": (2, 2),
    "chebyshevu": (2, 2),
    "hyper": (3, 3),
    "meijerg": (4, 5),
    "root": (2, 3),
    "real_root": (2, 3),
    "fibonacci": (1, 2),
    "harmonic": (1, 2),
    "stieltjes": (1, 2),
    "bernoulli": (1, 2),
    "collect": (2, 5),
    "diracdelta": (1, 2),
    "resultant": (2, 3),
    "rf": (2, 2),
    "zeta": (1, 2),
    "matrix": (1, None),
    "det": (1, 1),
    "trace": (1, 1),
    "rank": (1, 1),
    "inv": (1, 1),
    "inverse": (1, 1),
    "eigenvals": (1, 1),
    "eigenvects": (1, 1),
    "charpoly": (1, 1),
    "diagonalize": (1, 1),
    "rref": (1, 1),
    "nullspace": (1, 1),
    "pinv": (1, 1),
    "norm": (1, 1),
}

_ALLOWED_ASSUMPTIONS = frozenset(
    {
        "algebraic",
        "composite",
        "even",
        "finite",
        "imaginary",
        "infinite",
        "integer",
        "irrational",
        "negative",
        "noninteger",
        "nonnegative",
        "nonpositive",
        "nonzero",
        "odd",
        "positive",
        "prime",
        "rational",
        "real",
        "transcendental",
    }
)
_NAME_RE = re.compile(r"^[^\W\d]\w*$", re.UNICODE)
_RESERVED_CONSTANTS = frozenset(
    {"pi", "e", "tau", "i", "j", "oo", "inf", "infinity", "zoo", "nan", "true", "false"}
)


def _sympy() -> Any:
    """Load SymPy lazily so importing the ordinary numeric API stays lightweight."""
    try:
        return importlib.import_module("sympy")
    except ImportError:
        raise CalculatorError("cas_unavailable") from None


def _normalise_assumptions(
    assumptions: Mapping[str, Mapping[str, bool]] | None,
) -> dict[str, dict[str, bool]]:
    normalized: dict[str, dict[str, bool]] = {}
    if assumptions is None:
        return normalized
    if not isinstance(assumptions, Mapping):
        raise CalculatorError("cas_invalid_assumptions")
    for name, properties in assumptions.items():
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            raise CalculatorError("cas_invalid_name", name=str(name))
        if not isinstance(properties, Mapping):
            raise CalculatorError("cas_invalid_assumptions")
        values: dict[str, bool] = {}
        for key, value in properties.items():
            property_name = _normalize_word(str(key))
            if property_name not in _ALLOWED_ASSUMPTIONS or not isinstance(value, bool):
                raise CalculatorError("cas_invalid_assumptions")
            values[property_name] = value
        normalized[_normalize_word(name)] = values
    return normalized


def _normalise_names(names: Mapping[str, Any] | None) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    if names is None:
        return normalized
    if not isinstance(names, Mapping):
        raise CalculatorError("cas_invalid_names")
    for name, value in names.items():
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            raise CalculatorError("cas_invalid_name", name=str(name))
        key = _normalize_word(name)
        if key in _RESERVED_CONSTANTS or key in _CAS_FUNCTION_NAMES:
            raise CalculatorError("cas_reserved_name", name=key)
        normalized[key] = value
    return normalized


def _integer_digit_count(value: int) -> int:
    if value == 0:
        return 1
    return int(abs(value).bit_length() * math.log10(2)) + 1


def _check_exact_size(digits: int) -> None:
    if digits > MAX_CAS_RESULT_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_LENGTH)


def _exact_decimal(sympy: Any, value: Decimal) -> Any:
    if value.is_zero():
        return sympy.Integer(0)
    _, digits, exponent = value.as_tuple()
    _check_exact_size(len(digits) + abs(int(exponent)))
    return sympy.Rational(str(value))


def _exact_number(sympy: Any, value: Any, name: str = "value") -> Any:
    if isinstance(value, bool):
        raise CalculatorError("cas_invalid_value", name=name)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalculatorError("cas_invalid_value", name=name)
        return _exact_decimal(sympy, value)
    if isinstance(value, Fraction):
        _check_exact_size(
            _integer_digit_count(value.numerator)
            + _integer_digit_count(value.denominator)
            + 1
        )
        return sympy.Rational(value.numerator, value.denominator)
    if isinstance(value, int):
        _check_exact_size(_integer_digit_count(value))
        return sympy.Integer(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise CalculatorError("cas_invalid_value", name=name)
        return _exact_decimal(sympy, Decimal(str(value)))
    if isinstance(value, sympy.MatrixBase):
        return sympy.ImmutableMatrix(value)
    if isinstance(value, sympy.Basic):
        return value
    raise CalculatorError("cas_invalid_value", name=name)


def _symbol(
    sympy: Any,
    name: str,
    assumptions: Mapping[str, Mapping[str, bool]],
    cache: dict[str, Any],
) -> Any:
    if name not in cache:
        properties = assumptions.get(name, {})
        try:
            cache[name] = sympy.Symbol(name, **dict(properties))
        except (TypeError, ValueError):
            raise CalculatorError("cas_invalid_assumptions") from None
    return cache[name]


def _to_cas_rpn(
    tokens: list[Token], *, callable_names: frozenset[str] = frozenset()
) -> list[str | Decimal]:
    """Convert validated symbolic tokens to RPN without evaluating Python.

    ``callable_names`` adds session functions defined with ``:=`` to the
    registry names that may be applied to their parsed arguments.
    """
    output: list[str | Decimal] = []
    operators: list[str] = []
    argument_counts: list[int | None] = []
    apply_names = _CAS_FUNCTION_NAMES | callable_names

    for index, token in enumerate(tokens):
        if token.type == TokenType.NUMBER:
            if not isinstance(token.value, Decimal):
                raise CalculatorError("invalid_expression", position=token.position)
            output.append(token.value)
        elif token.type == TokenType.CONSTANT:
            output.append(str(token.value))
        elif token.type in (
            TokenType.UNARY_MINUS,
            TokenType.UNARY_PLUS,
            TokenType.UNARY_SQRT,
        ):
            if token.type == TokenType.UNARY_SQRT:
                operators.append("sqrt#1")
            else:
                operators.append("u-" if token.type == TokenType.UNARY_MINUS else "u+")
        elif token.type == TokenType.FACTORIAL:
            output.append("factorial#1")
        elif token.type == TokenType.DEGREE:
            output.append("degree")
        elif token.type == TokenType.FUNCTION:
            operators.append(str(token.value))
        elif token.type == TokenType.LPAREN:
            is_call = index > 0 and tokens[index - 1].type == TokenType.FUNCTION
            argument_counts.append(0 if is_call else None)
            operators.append("(")
        elif token.type == TokenType.ARGSEP:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators or not argument_counts or argument_counts[-1] is None:
                raise CalculatorError("invalid_expression", position=token.position)
            argument_counts[-1] += 1
        elif token.type == TokenType.RPAREN:
            while operators and operators[-1] != "(":
                output.append(operators.pop())
            if not operators or not argument_counts:
                raise CalculatorError("parenthesis", position=token.position)
            operators.pop()
            separators = argument_counts.pop()
            if operators and operators[-1] in apply_names:
                function = operators.pop()
                actual = (
                    0
                    if index > 0 and tokens[index - 1].type == TokenType.LPAREN
                    else (separators or 0) + 1
                )
                output.append(f"{function}#{actual}")
        elif token.type == TokenType.OPERATOR:
            operator = str(token.value)
            if operator not in _CAS_PRECEDENCE:
                raise CalculatorError("invalid_expression", position=token.position)
            precedence = _CAS_PRECEDENCE[operator]
            while (
                operators
                and operators[-1] != "("
                and (
                    _CAS_PRECEDENCE.get(operators[-1], 0) > precedence
                    or (
                        operator != "**"
                        and _CAS_PRECEDENCE.get(operators[-1], 0) == precedence
                    )
                )
            ):
                output.append(operators.pop())
            operators.append(operator)
        elif token.type == TokenType.PERCENT:
            output.append("percent")
        else:
            raise CalculatorError("invalid_expression", position=token.position)

    while operators:
        if operators[-1] == "(":
            raise CalculatorError("parenthesis")
        output.append(operators.pop())
    return output


def _cas_tokens(
    expression: str,
    style: NumberStyle | str,
    *,
    names: Mapping[str, Any] | None = None,
    unit_prefixes: bool = False,
) -> list[str | Decimal]:
    _check_length(expression)
    if len(expression) > MAX_CAS_EXPRESSION_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_EXPRESSION_LENGTH)
    normalized_style = coerce_style(style)
    normalized_names = _normalise_names(names) if names is not None else {}
    name_hints = {name: 0 for name in normalized_names}
    # Session functions defined with "f(x) := ..." are callable names too.
    user_functions = frozenset(
        name
        for name, value in normalized_names.items()
        if isinstance(value, _sympy().Lambda)
    )
    tokens = tokenize(
        expression,
        normalized_style,
        names=name_hints,
        precision=MAX_DECIMAL_PRECISION,
        allow_unknown_names=True,
        function_names=_CAS_FUNCTION_NAMES | user_functions,
        unit_prefixes=unit_prefixes,
    )
    tokens = insert_implicit_multiplication(tokens)
    _validate_tokens(tokens)
    return _to_cas_rpn(tokens, callable_names=user_functions)


def _split_top_level(source: str, separator: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for index, character in enumerate(source):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == separator and depth == 0:
            parts.append(source[start:index].strip())
            start = index + 1
    if depth != 0:
        return []
    parts.append(source[start:].strip())
    return parts


def _matrix_rows(source: str, style: NumberStyle) -> list[list[str]] | None:
    stripped = source.strip()
    if len(stripped) < 6 or stripped[0] != "(" or stripped[-1] != ")":
        return None
    row_parts = _split_top_level(stripped[1:-1], ",")
    if len(row_parts) < 2:
        return None
    cell_separator = (
        ";"
        if style
        in (
            NumberStyle.DECIMAL_COMMA,
            NumberStyle.GROUPED_POINT,
            NumberStyle.GROUPED_COMMA,
        )
        else ","
    )
    rows: list[list[str]] = []
    for row in row_parts:
        if len(row) < 2 or row[0] != "(" or row[-1] != ")":
            return None
        cells = _split_top_level(row[1:-1], cell_separator)
        if not cells or any(not cell for cell in cells):
            raise CalculatorError("cas_invalid_matrix")
        rows.append(cells)
    if any(len(row) != len(rows[0]) for row in rows):
        raise CalculatorError("cas_matrix_shape")
    if len(rows) > MAX_CAS_MATRIX_DIMENSION or len(rows[0]) > MAX_CAS_MATRIX_DIMENSION:
        raise CalculatorError("cas_limit", limit=MAX_CAS_MATRIX_DIMENSION)
    return rows


def _replace_matrix_literals(
    expression: str,
    style: NumberStyle,
    *,
    names: Mapping[str, Any] | None,
    parse_cell: Callable[[str], Any],
) -> tuple[str, dict[str, Any]]:
    candidates: list[tuple[int, int, list[list[str]]]] = []
    opening: list[int] = []
    for end, character in enumerate(expression):
        if character == "(":
            opening.append(end)
        elif character == ")" and opening:
            start = opening.pop()
            rows = _matrix_rows(expression[start : end + 1], style)
            if rows is not None:
                # A nested literal is parsed with its containing cell. Don't
                # evaluate it here as well or charge its operations twice.
                while candidates and candidates[-1][0] > start:
                    candidates.pop()
                candidates.append((start, end + 1, rows))

    prepared = expression
    matrices: dict[str, Any] = {}
    normalized_names = _normalise_names(names)
    sympy = _sympy()
    for start, end, rows in reversed(candidates):
        values = [[parse_cell(cell) for cell in row] for row in rows]
        matrix = sympy.ImmutableMatrix(values)
        index = 0
        placeholder = f"casmatrix_{index}"
        while placeholder in normalized_names or placeholder in expression.casefold():
            index += 1
            placeholder = f"casmatrix_{index}"
        matrices[placeholder] = matrix
        normalized_names[placeholder] = matrix
        prepared = prepared[:start] + placeholder + prepared[end:]
    return prepared, matrices


_SYMPY_REGISTRY_NAMES = """
acot acsc asec acosh acoth acsch asech asinh atanh airyai airybi arg
assoc_legendre besselj besseli besselk bessely beta bernoulli binomial cancel
catalan ceiling chebyshevt chebyshevu collect conjugate cosh coth csc csch cot
digamma DiracDelta erf erfc erfi exp expand expand_trig factor factor_terms
factorial factorial2 fibonacci gamma gcd hermite harmonic hyper integrate lcm
legendre limit log logcombine loggamma lucas meijerg nonlinsolve nsolve nsimplify
polygamma powdenest powsimp radsimp re resultant rf root sec sech sign sinc
solveset solve sqrtdenest stieltjes summation trigsimp together transpose zeta
sin cos tan asin acos atan atan2 sinh tanh floor Min Max Mod Eq Ne Lt Le Gt Ge
Integral Derivative Sum Product Rational
"""


def _function_registry(sympy: Any) -> dict[str, Callable[..., Any]]:
    names = _SYMPY_REGISTRY_NAMES.split()
    registry: dict[str, Callable[..., Any]] = {
        name.casefold(): getattr(sympy, name) for name in names
    }
    registry.update(
        {
            "abs": sympy.Abs,
            "matrix": lambda *values: _matrix(sympy, values),
            "det": lambda matrix: matrix.det(),
            "trace": lambda matrix: matrix.trace(),
            "rank": lambda matrix: matrix.rank(),
            "inv": lambda matrix: matrix.inv(),
            "inverse": lambda matrix: matrix.inv(),
            "eigenvals": lambda matrix: matrix.eigenvals(),
            "eigenvects": lambda matrix: matrix.eigenvects(),
            "charpoly": lambda matrix: matrix.charpoly(),
            "diagonalize": lambda matrix: matrix.diagonalize(),
            "rref": lambda matrix: matrix.rref(),
            "nullspace": lambda matrix: matrix.nullspace(),
            "pinv": lambda matrix: matrix.pinv(),
            "norm": lambda matrix: matrix.norm(),
            "ceil": sympy.ceiling,
            "cbrt": lambda value: sympy.real_root(value, 3),
            "derivative": sympy.diff,
            "differentiate": sympy.diff,
            "eq": sympy.Eq,
            "floor": sympy.floor,
            "hypot": lambda *values: sympy.sqrt(
                sympy.Add(*(value**2 for value in values))
            ),
            "diff": sympy.diff,
            "integral": sympy.Integral,
            "ln": sympy.log,
            "log2": lambda value: sympy.log(value, 2),
            "max": sympy.Max,
            "mean": lambda *values: sympy.Add(*values) / len(values),
            "median": lambda *values: _median(sympy, values),
            "min": sympy.Min,
            "n": sympy.N,
            "ncr": sympy.binomial,
            "npr": lambda n, r: sympy.factorial(n) / sympy.factorial(n - r),
            "product": sympy.Mul,
            "rational": sympy.Rational,
            "real_root": sympy.real_root,
            "round": lambda value: sympy.Function("round")(value),
            "trunc": lambda value: sympy.sign(value) * sympy.floor(sympy.Abs(value)),
            "series": sympy.series,
            "stdev": lambda *values: _sample_stdev(sympy, values),
            "sum": sympy.Add,
            "variance": lambda *values: _sample_variance(sympy, values),
            "sqrt": sympy.sqrt,
            "log": sympy.log,
            "limit": sympy.limit,
            "integrate": sympy.integrate,
            "solve": sympy.solve,
            "simplify": sympy.simplify,
            "expand": sympy.expand,
            "factor": sympy.factor,
            "apart": sympy.apart,
            "cancel": sympy.cancel,
            "together": sympy.together,
            "trigsimp": sympy.trigsimp,
            "expand_trig": sympy.expand_trig,
            "powsimp": sympy.powsimp,
            "powdenest": sympy.powdenest,
            "radsimp": sympy.radsimp,
            "sqrtdenest": sympy.sqrtdenest,
            "logcombine": sympy.logcombine,
            "factor_terms": sympy.factor_terms,
            "nsimplify": sympy.nsimplify,
            "mod": sympy.Mod,
            "popcount": lambda value: sympy.Function("popcount")(value),
            "trailing_zeros": lambda value: sympy.Function("trailing_zeros")(value),
            "xor": lambda a, b: sympy.Function("xor")(a, b),
            "to_signed": lambda value, width: sympy.Function("to_signed")(value, width),
            "twos_complement": lambda value, width: sympy.Function("twos_complement")(
                value, width
            ),
            "to_binary": lambda value: sympy.Function("to_binary")(value),
            "to_hex": lambda value: sympy.Function("to_hex")(value),
            "to_octal": lambda value: sympy.Function("to_octal")(value),
            "bytes_to_hex": lambda value: sympy.Function("bytes_to_hex")(value),
            "ne": sympy.Ne,
            "lt": sympy.Lt,
            "le": sympy.Le,
            "gt": sympy.Gt,
            "ge": sympy.Ge,
        }
    )
    guarded_names = {
        "apart",
        "binomial",
        "cancel",
        "diff",
        "differentiate",
        "derivative",
        "expand",
        "expand_trig",
        "factor",
        "factor_terms",
        "factorial",
        "factorial2",
        "fibonacci",
        "gamma",
        "integrate",
        "limit",
        "logcombine",
        "lucas",
        "n",
        "ncr",
        "nonlinsolve",
        "npr",
        "nsimplify",
        "powsimp",
        "powdenest",
        "radsimp",
        "series",
        "simplify",
        "solve",
        "solveset",
        "sqrtdenest",
        "together",
        "trigsimp",
    }
    for name in guarded_names:
        function = registry.get(name)
        if function is not None:

            def guarded(
                *arguments: Any,
                operation: str = name,
                implementation: Callable[..., Any] = function,
            ) -> Any:
                return _guarded_function(sympy, operation, implementation, arguments)

            registry[name] = guarded
    return registry


def _median(sympy: Any, values: Sequence[Any]) -> Any:
    if not all(getattr(value, "is_number", False) for value in values):
        raise CalculatorError("cas_function_error", function="median")
    ordered = sorted(values, key=lambda value: value.evalf(40))
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _sample_variance(sympy: Any, values: Sequence[Any]) -> Any:
    if len(values) < 2:
        raise CalculatorError("cas_function_error", function="variance")
    mean = sympy.Add(*values) / len(values)
    return sympy.Add(*((value - mean) ** 2 for value in values)) / (len(values) - 1)


def _sample_stdev(sympy: Any, values: Sequence[Any]) -> Any:
    return sympy.sqrt(_sample_variance(sympy, values))


def _matrix(sympy: Any, values: Sequence[Any]) -> Any:
    if len(values) == 1 and isinstance(values[0], sympy.MatrixBase):
        return sympy.ImmutableMatrix(values[0])
    if len(values) > MAX_CAS_MATRIX_DIMENSION:
        raise CalculatorError("cas_limit", limit=MAX_CAS_MATRIX_DIMENSION)
    return sympy.ImmutableMatrix([list(values)])


def _guarded_function(
    sympy: Any, name: str, function: Callable[..., Any], arguments: Sequence[Any]
) -> Any:
    if (
        name
        in {
            "expand",
            "expand_trig",
            "simplify",
            "factor",
            "factor_terms",
            "apart",
            "cancel",
            "together",
            "trigsimp",
            "powsimp",
            "powdenest",
            "radsimp",
            "sqrtdenest",
            "logcombine",
            "nsimplify",
            "solve",
            "solveset",
            "nonlinsolve",
        }
        and arguments
        and isinstance(arguments[0], sympy.Basic)
    ):
        _guard_expansion(sympy, arguments[0], name)

    if name in {"diff", "differentiate", "derivative"} and arguments:
        order = arguments[-1]
        if (
            len(arguments) >= 3
            and getattr(order, "is_Integer", False)
            and int(order) > MAX_CAS_SERIES_ORDER
        ):
            raise CalculatorError("cas_order_range", maximum=MAX_CAS_SERIES_ORDER)
    elif name == "series" and len(arguments) >= 4:
        order = arguments[3]
        if getattr(order, "is_Integer", False) and not (
            1 <= int(order) <= MAX_CAS_SERIES_ORDER
        ):
            raise CalculatorError("cas_order_range", maximum=MAX_CAS_SERIES_ORDER)
    elif name == "n" and len(arguments) >= 2:
        precision = arguments[1]
        if getattr(precision, "is_Integer", False) and not (
            2 <= int(precision) <= MAX_DECIMAL_PRECISION
        ):
            raise CalculatorError("cas_limit", limit=MAX_DECIMAL_PRECISION)
    elif name in {"factorial", "factorial2", "gamma"} and arguments:
        value = arguments[0]
        limit = MAX_CAS_FACTORIAL_ARGUMENT + (1 if name == "gamma" else 0)
        if getattr(value, "is_Integer", False) and int(value) > limit:
            raise CalculatorError("cas_limit", limit=limit)
    elif name in {"binomial", "ncr", "npr"} and arguments:
        value = arguments[0]
        if getattr(value, "is_Integer", False) and int(value) > 50_000:
            raise CalculatorError("cas_limit", limit=50_000)
    elif name in {"fibonacci", "lucas"} and arguments:
        value = arguments[0]
        if getattr(value, "is_Integer", False) and int(value) > 80_000:
            raise CalculatorError("cas_limit", limit=80_000)

    result = function(*arguments)
    _check_result_size(sympy, result)
    return result


def _constants(sympy: Any) -> dict[str, Any]:
    return {
        "pi": sympy.pi,
        "e": sympy.E,
        "tau": 2 * sympy.pi,
        "i": sympy.I,
        "j": sympy.I,
        "oo": sympy.oo,
        "inf": sympy.oo,
        "infinity": sympy.oo,
        "zoo": sympy.zoo,
        "nan": sympy.nan,
        "true": sympy.true,
        "false": sympy.false,
    }


def _validate_arity(name: str, arity: int) -> None:
    minimum, maximum = _FUNCTION_ARITIES.get(name, (1, None))
    if arity < minimum or (maximum is not None and arity > maximum):
        raise CalculatorError("cas_function_arguments", function=name)


@dataclass(slots=True)
class _OperationBudget:
    """One counter for an expression, including every matrix cell."""

    limit: int
    used: int = 0

    def consume(self) -> None:
        if self.used >= self.limit:
            raise CalculatorError("resource_limit", limit=self.limit)
        self.used += 1


def _is_operation(token: str) -> bool:
    return (
        token in {"u+", "u-", "percent", "degree", "+", "-", "*", "*u", "/", "%", "**"}
        or "#" in token
    )


def _check_power_size(base: Any, exponent: Any) -> None:
    if not getattr(exponent, "is_Integer", False):
        return
    power = abs(int(exponent))
    if power == 0 or base in (0, 1, -1):
        return
    if getattr(base, "is_Rational", False):
        numerator = abs(int(base.p))
        denominator = int(base.q)
        binary_digits = sum(
            math.log2(value) for value in (numerator, denominator) if value > 1
        )
        digit_factor = binary_digits * math.log10(2)
        if digit_factor and power > (MAX_CAS_RESULT_LENGTH - 2) / digit_factor:
            raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_LENGTH)
    elif getattr(base, "is_number", False) and power > MAX_CAS_NUMERIC_EXPONENT:
        raise CalculatorError("cas_limit", limit=MAX_CAS_NUMERIC_EXPONENT)


def _evaluate_rpn(
    rpn: list[str | Decimal],
    *,
    names: Mapping[str, Any] | None,
    assumptions: Mapping[str, Mapping[str, bool]] | None,
    budget: _OperationBudget,
    unit_prefixes: bool = False,
) -> Any:
    sympy = _sympy()
    values = _normalise_names(names)
    symbol_assumptions = _normalise_assumptions(assumptions)
    constants = _constants(sympy)
    functions = _function_registry(sympy)
    symbols: dict[str, Any] = {}
    stack: list[Any] = []

    for token in rpn:
        if isinstance(token, Decimal):
            stack.append(_exact_decimal(sympy, token))
            continue
        if not isinstance(token, str):
            raise CalculatorError("invalid_expression")
        if _is_operation(token):
            budget.consume()
        if token in {"u+", "u-", "percent", "degree"}:
            if not stack:
                raise CalculatorError("invalid_expression")
            value = stack.pop()
            if token == "u-":
                stack.append(-value)
            elif token == "percent":
                stack.append(value / 100)
            elif token == "degree":
                # The degree sign converts to radians: value * (pi / 180).
                stack.append(value * constants["pi"] / 180)
            else:
                stack.append(value)
            continue
        if token in {"+", "-", "*", "*u", "/", "%", "**"}:
            if len(stack) < 2:
                raise CalculatorError("invalid_expression")
            right = stack.pop()
            left = stack.pop()
            if token == "+":
                stack.append(left + right)
            elif token == "-":
                stack.append(left - right)
            elif token in ("*", "*u"):
                # "*u" grouped implicit unit products; it multiplies here.
                stack.append(left * right)
            elif token == "/":
                stack.append(left / right)
            elif token == "%":
                stack.append(sympy.Mod(left, right))
            else:
                _check_power_size(left, right)
                stack.append(left**right)
            continue
        if "#" in token:
            name, separator, arity_text = token.rpartition("#")
            if not separator or not arity_text.isascii() or not arity_text.isdigit():
                raise CalculatorError("invalid_expression")
            arity = int(arity_text)
            user_function = values.get(name)
            if isinstance(user_function, _sympy().Lambda):
                # A session function defined with "f(x) := ..." is applied by
                # substitution into its already-parsed body; the arity must
                # match the definition exactly.
                if arity != len(user_function.variables):
                    raise CalculatorError("cas_function_arguments", function=name)
                function: Callable[..., Any] = user_function
            else:
                _validate_arity(name, arity)
                registry_function = functions.get(name)
                if registry_function is None:
                    raise CalculatorError("cas_unknown_function", function=name)
                function = registry_function
            if len(stack) < arity:
                raise CalculatorError("invalid_expression")
            arguments = stack[-arity:] if arity else []
            del stack[len(stack) - arity :]
            try:
                stack.append(function(*arguments))
            except CalculatorError:
                raise
            except Exception:
                raise CalculatorError("cas_function_error", function=name) from None
            continue
        if token in constants:
            stack.append(constants[token])
        elif token in values:
            stack.append(_exact_number(sympy, values[token], token))
        elif token in SIZE_ABBREVIATIONS:
            stack.append(sympy.Integer(SIZE_ABBREVIATIONS[token]))
        elif unit_prefixes and token in ENGINEERING_PREFIXES:
            # Prefixes resolve only when the tokenizer was allowed to emit
            # them; otherwise the name stays a free symbol ("2*k").
            stack.append(_exact_number(sympy, ENGINEERING_PREFIXES[token], token))
        else:
            stack.append(_symbol(sympy, token, symbol_assumptions, symbols))
            if len(symbols) > MAX_CAS_SYMBOLS:
                raise CalculatorError("cas_limit", limit=MAX_CAS_SYMBOLS)

    if len(stack) != 1:
        raise CalculatorError("invalid_expression")
    result = stack[0]
    _check_result_size(sympy, result)
    return result


def _check_result_size(sympy: Any, result: Any) -> None:
    """Reject results whose expression tree or rendered form exceeds the budget.

    ``sympy.count_ops`` is undefined (and effectively hangs) for the ``Set``
    objects a ``solve`` returns for infinite solution families, so sets are
    measured by their finite argument structure and bounded by the length of
    their rendered form instead.
    """

    # ``sympy`` may be a stand-in namespace in tests, so resolve the set types
    # defensively; a missing attribute just means "not a set".
    set_type = getattr(sympy, "Set", None)
    lambda_type = getattr(sympy, "Lambda", None)

    def operation_count(value: Any) -> int:
        if isinstance(value, Mapping):
            return sum(
                operation_count(key) + operation_count(item)
                for key, item in value.items()
            )
        if isinstance(value, (list, tuple, set, frozenset)):
            return sum(operation_count(item) for item in value)
        if set_type is not None and isinstance(value, set_type):
            # A set's complexity lives in its finite base sets and lambda
            # bodies; recursing into those avoids count_ops' set hang.
            return sum(operation_count(argument) for argument in value.args)
        if lambda_type is not None and isinstance(value, lambda_type):
            return sum(operation_count(argument) for argument in value.args)
        return int(sympy.count_ops(value))

    try:
        count = operation_count(result)
        rendered = sympy.sstr(result)
    except Exception:
        raise CalculatorError("cas_result_error") from None
    if count > MAX_CAS_RESULT_OPERATIONS or len(rendered) > MAX_CAS_RESULT_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_OPERATIONS)


def parse_symbolic(
    expression: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, Any] | None = None,
    assumptions: Mapping[str, Mapping[str, bool]] | None = None,
    max_operations: int = MAX_CAS_OPERATIONS,
    unit_prefixes: bool = False,
) -> Any:
    """Parse a calculator expression into an exact SymPy expression safely.

    Unknown identifiers become symbols; decimal literals become exact
    rationals. Only the allow-listed SymPy functions listed in the docs can be
    called. Python source, attribute access, keywords, imports, and statements
    are not accepted. ``max_operations`` bounds arithmetic and function calls
    across the entire expression, including all matrix cells.
    ``unit_prefixes=True`` resolves the engineering prefixes ``k``, ``M``,
    ``G``, ``m``, ``u``/``µ``/``μ``, ``n`` and ``p`` to numeric constants.
    """
    if len(expression) > MAX_CAS_EXPRESSION_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_EXPRESSION_LENGTH)
    _validate_operation_limit(max_operations)
    budget = _OperationBudget(
        MAX_CAS_OPERATIONS if max_operations is None else max_operations
    )
    normalized_style = coerce_style(style)

    def parse_part(source: str) -> Any:
        prepared, matrices = _replace_matrix_literals(
            source, normalized_style, names=names, parse_cell=parse_part
        )
        combined_names = dict(names or {})
        combined_names.update(matrices)
        rpn = _cas_tokens(
            prepared,
            normalized_style,
            names=combined_names,
            unit_prefixes=unit_prefixes,
        )
        return _evaluate_rpn(
            rpn,
            names=combined_names,
            assumptions=assumptions,
            budget=budget,
            unit_prefixes=unit_prefixes,
        )

    return parse_part(expression)


def _split_equation(expression: str) -> tuple[str, str] | None:
    depth = 0
    position: int | None = None
    for index, character in enumerate(expression):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "=":
            if (
                position is not None
                or depth != 0
                or (index > 0 and expression[index - 1] in "=!<>")
                or (index + 1 < len(expression) and expression[index + 1] == "=")
            ):
                raise CalculatorError("cas_invalid_equation", position=index)
            position = index
    if position is None:
        return None
    left, right = expression[:position].strip(), expression[position + 1 :].strip()
    if not left or not right:
        raise CalculatorError("cas_invalid_equation", position=position)
    return left, right


def _valid_name(name: str) -> bool:
    return bool(
        name
        and name[0].isalpha()
        and all(character.isalnum() or character in "_\u0307" for character in name[1:])
    )


# "f(a, b) := a^2 + b^2" style definitions: a name, a parenthesis parameter
# list, then ":=" and a non-empty body that does not itself start with "=".
_FUNCTION_DEFINITION = re.compile(r"^\s*([^\W\d]\w*)\s*\(([^()]*)\)\s*:=\s*(?!=)(.+)$")


def _find_variable(sympy: Any, expression: Any, name: str) -> Any:
    if not isinstance(name, str) or not _valid_name(name):
        raise CalculatorError("cas_invalid_name", name=str(name))
    normalized = _normalize_word(name)
    for symbol in getattr(expression, "free_symbols", set()):
        if _normalize_word(symbol.name) == normalized:
            return symbol
    return sympy.Symbol(normalized)


def _auto_simplify(sympy: Any, expression: Any) -> Any:
    try:
        if expression.is_polynomial():
            return sympy.expand(expression)
    except (AttributeError, TypeError, ValueError):
        pass
    return sympy.simplify(expression)


def _expanded_term_estimate(sympy: Any, expression: Any) -> int:
    """Conservatively estimate polynomial terms without constructing an expansion."""
    if not isinstance(expression, sympy.Basic) or expression.is_Atom:
        return 1
    if expression.is_Add:
        return min(
            MAX_CAS_RESULT_OPERATIONS + 1,
            sum(_expanded_term_estimate(sympy, term) for term in expression.args),
        )
    if expression.is_Mul:
        count = 1
        for factor in expression.args:
            count *= _expanded_term_estimate(sympy, factor)
            if count > MAX_CAS_RESULT_OPERATIONS:
                return MAX_CAS_RESULT_OPERATIONS + 1
        return count
    if expression.is_Pow and expression.exp.is_Integer:
        exponent = int(expression.exp)
        if exponent <= 0:
            return 1
        base_terms = _expanded_term_estimate(sympy, expression.base)
        if expression.base.is_Add:
            estimated = math.comb(base_terms + exponent - 1, exponent)
        else:
            estimated = base_terms**exponent
        return min(estimated, MAX_CAS_RESULT_OPERATIONS + 1)
    return min(
        MAX_CAS_RESULT_OPERATIONS + 1,
        sum(_expanded_term_estimate(sympy, argument) for argument in expression.args),
    )


def _guard_expansion(sympy: Any, expression: Any, operation: str) -> None:
    if operation not in {
        "evaluate",
        "expand",
        "simplify",
        "factor",
        "solve",
        "analyze",
    }:
        return
    if operation in {"factor", "solve", "analyze"}:
        for power in expression.atoms(sympy.Pow):
            exponent = power.exp
            if exponent.is_Integer and (
                exponent > MAX_CAS_EXPANSION_POWER
                or exponent < -MAX_CAS_EXPANSION_POWER
            ):
                raise CalculatorError("cas_limit", limit=MAX_CAS_EXPANSION_POWER)
    if _expanded_term_estimate(sympy, expression) > MAX_CAS_RESULT_OPERATIONS:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_OPERATIONS)


def _solve_expression(
    sympy: Any,
    expression: str,
    style: NumberStyle | str,
    *,
    variables: Sequence[str] | None,
    names: Mapping[str, Any] | None,
    assumptions: Mapping[str, Mapping[str, bool]] | None,
    max_operations: int,
    unit_prefixes: bool = False,
) -> Any:
    equality = _split_equation(expression)
    if equality is None:
        equation = parse_symbolic(
            expression,
            style,
            names=names,
            assumptions=assumptions,
            max_operations=max_operations,
            unit_prefixes=unit_prefixes,
        )
    else:
        left, right = equality
        left_expression = parse_symbolic(
            left,
            style,
            names=names,
            assumptions=assumptions,
            max_operations=max_operations,
            unit_prefixes=unit_prefixes,
        )
        right_expression = parse_symbolic(
            right,
            style,
            names=names,
            assumptions=assumptions,
            max_operations=max_operations,
            unit_prefixes=unit_prefixes,
        )
        equation = sympy.Eq(left_expression, right_expression)
    _guard_expansion(sympy, equation, "solve")
    free_symbols = sorted(
        getattr(equation, "free_symbols", set()), key=lambda symbol: symbol.name
    )
    if variables:
        solve_variables = [_find_variable(sympy, equation, name) for name in variables]
    else:
        solve_variables = free_symbols
    if not solve_variables:
        return []
    try:
        if len(solve_variables) == 1:
            result = sympy.solve(equation, solve_variables[0])
        else:
            result = sympy.solve(equation, solve_variables, dict=True)
    except Exception:
        raise CalculatorError("cas_operation_error", operation="solve") from None
    if len(solve_variables) == 1:
        # ``solve`` returns a finite sample of periodic (or otherwise
        # infinite) solution families: ``sin(x) = 0`` yields ``[0, pi]``
        # instead of the real solution set ``n*pi``. Reporting that sample as
        # if it were the whole answer is silently wrong, so check the set
        # solver for a complete description and prefer it when it is infinite.
        result = _complete_solution_set(sympy, equation, solve_variables[0], result)
    _check_result_size(sympy, result)
    return result


def _complete_solution_set(
    sympy: Any, equation: Any, variable: Any, finite_result: Any
) -> Any:
    """Replace a truncated finite sample with a complete infinite solution set.

    ``sympy.solve`` is the primary solver because it covers the cases the
    calculator documents (polynomials, rational equations, small systems) and
    is what existing callers and tests pin. It returns only a *sample* for
    periodic equations, though: ``sin(x) = 0`` gives ``[0, pi]`` and hides the
    ``2*n*pi`` family. When ``solveset`` over the reals reports a solution
    object that is not a ``FiniteSet`` (an ``ImageSet``, a ``Union`` of them,
    ``Reals``, or an ``EmptySet``), that description is complete and is used
    instead. Every failure falls back to the ``solve`` result: ``solveset`` is
    slower and less reliable for systems and transcendental equations, so it
    only overrides when it has something better to say.
    """
    free: Any = getattr(equation, "free_symbols", set())
    if len(free) != 1:
        return finite_result
    try:
        complete = sympy.solveset(equation, variable, domain=sympy.S.Reals)
    except Exception:
        return finite_result
    if isinstance(complete, sympy.FiniteSet):
        # A finite complete set already agrees with ``solve`` (or is a better
        # answer for rational equations); render it in the familiar list form.
        return list(complete)
    if isinstance(complete, sympy.ConditionSet):
        # Conditions such as ``x != 0`` add nothing over ``solve`` here.
        return finite_result
    if complete is sympy.S.EmptySet or complete.is_empty:
        # ``solve`` already reports [] for a contradiction; keep that shape.
        return []
    return complete


def _analyse(sympy: Any, expression: Any) -> dict[str, Any]:
    _guard_expansion(sympy, expression, "analyze")
    symbols = sorted(expression.free_symbols, key=lambda symbol: symbol.name)
    analysis: dict[str, Any] = {
        "expression": expression,
        "simplified": _auto_simplify(sympy, expression),
        "expanded": sympy.expand(expression),
        "factored": sympy.factor(expression),
        "variables": tuple(symbols),
    }
    try:
        approximation = sympy.N(expression, 16)
        if approximation != expression:
            analysis["approximation"] = approximation
    except Exception:
        pass
    if symbols:
        analysis["derivatives"] = {
            symbol.name: sympy.diff(expression, symbol) for symbol in symbols
        }
        analysis["integrals"] = {
            symbol.name: sympy.integrate(expression, symbol) for symbol in symbols
        }
        if len(symbols) == 1:
            try:
                analysis["solutions"] = sympy.solve(expression, symbols[0])
            except Exception:
                analysis["solutions"] = []
            analysis["series"] = sympy.series(expression, symbols[0], 0, 6)
    _check_result_size(sympy, analysis)
    return analysis


def symbolic_operation(
    expression: str,
    operation: str = "evaluate",
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    variable: str = "x",
    variables: Sequence[str] | None = None,
    point: str | int | float | Decimal = "0",
    order: int = 1,
    direction: str = "+",
    names: Mapping[str, Any] | None = None,
    assumptions: Mapping[str, Mapping[str, bool]] | None = None,
    max_operations: int = MAX_CAS_OPERATIONS,
    unit_prefixes: bool = False,
) -> Any:
    """Apply a bounded symbolic/CAS operation to a safe calculator expression.

    Operations include ``evaluate``, ``simplify``, ``expand``, ``factor``,
    ``cancel``, ``apart``, ``trigsimp``, ``differentiate``, ``integrate``,
    ``solve``, ``limit``, ``series``, and ``analyze``. The syntax parser is
    independent of Python evaluation; only explicitly allow-listed SymPy
    functions are callable from an expression. ``unit_prefixes=True``
    resolves the engineering prefixes to numeric constants.
    """
    if len(expression) > MAX_CAS_EXPRESSION_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_EXPRESSION_LENGTH)
    _validate_operation_limit(max_operations)
    limit = MAX_CAS_OPERATIONS if max_operations is None else max_operations
    normalized_operation = operation.casefold()
    aliases = {"diff": "differentiate", "auto": "evaluate"}
    normalized_operation = aliases.get(normalized_operation, normalized_operation)
    supported = {
        "evaluate",
        "simplify",
        "expand",
        "factor",
        "cancel",
        "apart",
        "trigsimp",
        "differentiate",
        "integrate",
        "solve",
        "limit",
        "series",
        "analyze",
    }
    if normalized_operation not in supported:
        raise CalculatorError("cas_unknown_operation", operation=operation)
    normalized_style = coerce_style(style)
    sympy = _sympy()
    if normalized_operation == "solve":
        return _solve_expression(
            sympy,
            expression,
            normalized_style,
            variables=variables,
            names=names,
            assumptions=assumptions,
            max_operations=limit,
            unit_prefixes=unit_prefixes,
        )
    parsed = parse_symbolic(
        expression,
        normalized_style,
        names=names,
        assumptions=assumptions,
        max_operations=limit,
        unit_prefixes=unit_prefixes,
    )
    if normalized_operation == "analyze":
        return _analyse(sympy, parsed)
    _guard_expansion(sympy, parsed, normalized_operation)
    if normalized_operation in {"evaluate", "simplify"}:
        result = _auto_simplify(sympy, parsed)
    elif normalized_operation == "expand":
        result = sympy.expand(parsed)
    elif normalized_operation == "factor":
        result = sympy.factor(parsed)
    elif normalized_operation == "cancel":
        result = sympy.cancel(parsed)
    elif normalized_operation == "apart":
        result = sympy.apart(parsed)
    elif normalized_operation == "trigsimp":
        result = sympy.trigsimp(parsed)
    else:
        target = _find_variable(sympy, parsed, variable)
        if normalized_operation == "differentiate":
            if (
                isinstance(order, bool)
                or not isinstance(order, int)
                or not 1 <= order <= MAX_CAS_SERIES_ORDER
            ):
                raise CalculatorError("cas_order_range", maximum=MAX_CAS_SERIES_ORDER)
            result = sympy.diff(parsed, target, order)
        elif normalized_operation == "integrate":
            result = sympy.integrate(parsed, target)
        elif normalized_operation == "limit":
            if direction not in {"+", "-"}:
                raise CalculatorError("cas_invalid_direction")
            point_expression = (
                parse_symbolic(
                    point,
                    normalized_style,
                    names=names,
                    assumptions=assumptions,
                    max_operations=limit,
                )
                if isinstance(point, str)
                else _exact_number(sympy, point, "point")
            )
            result = sympy.limit(parsed, target, point_expression, dir=direction)
        else:
            if (
                isinstance(order, bool)
                or not isinstance(order, int)
                or not 1 <= order <= MAX_CAS_SERIES_ORDER
            ):
                raise CalculatorError("cas_order_range", maximum=MAX_CAS_SERIES_ORDER)
            point_expression = (
                parse_symbolic(
                    point,
                    normalized_style,
                    names=names,
                    assumptions=assumptions,
                    max_operations=limit,
                )
                if isinstance(point, str)
                else _exact_number(sympy, point, "point")
            )
            result = sympy.series(parsed, target, point_expression, order)
    _check_result_size(sympy, result)
    return result


def _needs_approximation(sympy: Any, result: Any) -> bool:
    if not isinstance(result, sympy.Basic) or not getattr(result, "is_number", False):
        return False
    return not (result.is_Rational or result.is_Float or result in (sympy.I, -sympy.I))


def _render_infinite_set(sympy: Any, value: Any) -> str | None:
    """Render a solution ``Set`` in calculator-friendly set-builder notation.

    SymPy's default ``Union(ImageSet(Lambda(_n, 2*_n*pi), Integers), ...)`` is
    accurate but unreadable in a calculator. Recognisable unions of integer
    families are rendered as a brace-delimited set-builder expression, e.g.
    ``sin(x) = 0`` becomes ``{n*pi | n ∈ Z}``. Anything unrecognisable, and
    every finite or empty set, returns ``None`` so the caller falls back to
    SymPy's own formatting.
    """
    if not isinstance(value, sympy.Set):
        return None
    members = value.args if value.is_Union else (value,)
    if not members or not all(isinstance(item, sympy.ImageSet) for item in members):
        return None
    rendered: list[str] = []
    for member in members:
        if len(member.args) != 2:
            return None
        lamda, base = member.args
        if not isinstance(lamda, sympy.Lambda) or base is not sympy.S.Integers:
            return None
        # ``member.args`` has exactly one Lambda and one base set here, so the
        # Lambda necessarily has a single integer parameter; ImageSet rejects
        # any other signature at construction time.
        # SymPy prints the bound integer variable as ``_n`` regardless of its
        # stored name (usually ``n``); normalise both spellings to ``n``.
        printed = sympy.sstr(lamda.expr).replace("**", "^")
        rendered.append(re.sub(r"\b_?n\b", "n", printed))
    return "{" + " or ".join(rendered) + " | n in Z}"


def format_symbolic_result(result: Any, precision: int = 15) -> str:
    """Render a SymPy value in calculator notation, with a useful numeric view."""
    sympy = _sympy()

    def render(value: Any) -> str:
        if isinstance(value, Mapping):
            body = ", ".join(
                f"{render(key)}: {render(item)}" for key, item in value.items()
            )
            return "{" + body + "}"
        if isinstance(value, (list, tuple, set)):
            left, right = ("[", "]") if isinstance(value, list) else ("(", ")")
            return left + ", ".join(render(item) for item in value) + right
        infinite = _render_infinite_set(sympy, value)
        if infinite is not None:
            return infinite
        text = sympy.sstr(value).replace("**", "^")
        return re.sub(r"\bI\b", "i", text)

    exact = render(result)
    if _needs_approximation(sympy, result):
        try:
            approximate = sympy.N(result, precision)
            approximate_text = render(approximate)
            if approximate_text != exact:
                return f"{exact} ≈ {approximate_text}"
        except Exception:
            pass
    return exact


def symbolic_json_result(result: Any, *, precision: int = 15) -> dict[str, Any]:
    """Create JSON-safe output for symbolic values without losing exact text."""
    sympy = _sympy()

    def encode(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {str(encode(key)): encode(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [encode(item) for item in value]
        if isinstance(value, sympy.Basic):
            infinite = _render_infinite_set(sympy, value)
            if infinite is not None:
                return infinite
            return re.sub(r"\bI\b", "i", sympy.sstr(value).replace("**", "^"))
        return str(value)

    payload: dict[str, Any] = {
        "ok": True,
        "result": encode(result),
        "number_type": "symbolic",
    }
    if _needs_approximation(sympy, result):
        try:
            approximation = sympy.N(result, precision)
            if approximation != result:
                payload["approx"] = encode(approximation)
        except Exception:
            pass
    return payload


def format_symbolic_latex(result: Any) -> str:
    """Return LaTeX output for a symbolic result."""
    return str(_sympy().latex(result))


class SymbolicSession:
    """Isolated CAS session with automatic symbols, assignments, and ``ans``.

    Besides assignments and equations, the session accepts safe function
    definitions written as ``f(a, b) := a^2 + b^2``: the body is parsed with
    the safe symbolic grammar and stored as a substitution function, never as
    executable Python. ``unit_prefixes=True`` resolves the engineering
    prefixes (``k``, ``M``, ``G``, ``m``, ``u``/``µ``/``μ``, ``n``, ``p``)
    to numeric constants in this session.
    """

    def __init__(
        self,
        style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
        *,
        assumptions: Mapping[str, Mapping[str, bool]] | None = None,
        unit_prefixes: bool = False,
    ) -> None:
        self.style = coerce_style(style)
        self.assumptions = _normalise_assumptions(assumptions)
        self._variables: dict[str, Any] = {}
        self._ans: Any = None
        self.last_assignment: str | None = None
        self._unit_prefixes = bool(unit_prefixes)

    @property
    def variables(self) -> Mapping[str, Any]:
        """Read-only view of the symbolic values stored in this session."""
        return MappingProxyType(self._variables.copy())

    @property
    def ans(self) -> Any:
        """Most recent successful symbolic result, if any."""
        return self._ans

    def reset(self) -> None:
        """Clear symbolic variables and the previous result."""
        self._variables.clear()
        self._ans = None
        self.last_assignment = None

    def _scope(self) -> dict[str, Any]:
        scope = self._variables.copy()
        if self._ans is not None:
            scope["ans"] = self._ans
        return scope

    def _define_function(self, source: str, *, max_operations: int) -> Any:
        """Store a safe ``name(parameters) := body`` function definition.

        The body is parsed through the same allow-listed grammar as any other
        symbolic expression; parameters become symbols and the stored value is
        a SymPy substitution function, so nothing here executes Python.
        """
        match = _FUNCTION_DEFINITION.match(source)
        if match is None:
            raise CalculatorError("cas_invalid_function_definition")
        name_raw, parameters_raw, body = match.groups()
        if not _valid_name(name_raw):
            raise CalculatorError("cas_invalid_name", name=name_raw)
        name = _normalize_word(name_raw)
        if name in _RESERVED_CONSTANTS or name in _CAS_FUNCTION_NAMES or name == "ans":
            raise CalculatorError("cas_reserved_name", name=name)
        parameters: list[str] = []
        if parameters_raw.strip():
            for text in parameters_raw.split(","):
                text = text.strip()
                if not _valid_name(text):
                    raise CalculatorError("cas_invalid_name", name=text)
                parameter = _normalize_word(text)
                if (
                    parameter in _RESERVED_CONSTANTS
                    or parameter in _CAS_FUNCTION_NAMES
                    or parameter == "ans"
                ):
                    raise CalculatorError("cas_reserved_name", name=parameter)
                if parameter in parameters:
                    raise CalculatorError("cas_invalid_function_definition")
                parameters.append(parameter)
        # Parameters are local: a same-named session value must not replace
        # them inside the body.
        scope = {
            key: value for key, value in self._scope().items() if key not in parameters
        }
        body_expression = parse_symbolic(
            body,
            self.style,
            names=scope,
            assumptions=self.assumptions,
            max_operations=max_operations,
            unit_prefixes=self._unit_prefixes,
        )
        sympy = _sympy()
        assumption_map = _normalise_assumptions(self.assumptions)
        symbols = tuple(
            _symbol(sympy, parameter, assumption_map, {}) for parameter in parameters
        )
        function = sympy.Lambda(symbols, body_expression)
        self._variables[name] = function
        self._ans = function
        self.last_assignment = name
        return function

    def evaluate(
        self, expression: str, *, max_operations: int = MAX_CAS_OPERATIONS
    ) -> Any:
        """Evaluate a symbolic expression, assignment, equation, or ``?`` query."""
        _check_length(expression)
        self.last_assignment = None
        query = expression.rstrip().endswith("?")
        source = expression.rstrip()[:-1].rstrip() if query else expression
        if not source.strip():
            raise CalculatorError("empty_expression")
        names = self._scope()
        if ":=" in source:
            return self._define_function(source, max_operations=max_operations)
        if query:
            result = symbolic_operation(
                source,
                "analyze",
                self.style,
                names=names,
                assumptions=self.assumptions,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
        else:
            equality = _split_equation(source)
            if equality is not None and _valid_name(equality[0]):
                name = _normalize_word(equality[0])
                if name in _RESERVED_CONSTANTS or name in _CAS_FUNCTION_NAMES:
                    raise CalculatorError("cas_reserved_name", name=name)
                result = parse_symbolic(
                    equality[1],
                    self.style,
                    names=names,
                    assumptions=self.assumptions,
                    max_operations=max_operations,
                    unit_prefixes=self._unit_prefixes,
                )
                self._variables[name] = result
                self._ans = result
                self.last_assignment = name
                return result
            if equality is not None:
                result = symbolic_operation(
                    source,
                    "solve",
                    self.style,
                    names=names,
                    assumptions=self.assumptions,
                    max_operations=max_operations,
                    unit_prefixes=self._unit_prefixes,
                )
            else:
                result = symbolic_operation(
                    source,
                    "evaluate",
                    self.style,
                    names=names,
                    assumptions=self.assumptions,
                    max_operations=max_operations,
                    unit_prefixes=self._unit_prefixes,
                )
        self._ans = result
        return result


# Public alias emphasizing that this is a safe expression evaluator, not Python eval.
evaluate_symbolic = symbolic_operation
