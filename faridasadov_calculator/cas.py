"""Bounded symbolic algebra built on SymPy and the calculator's safe grammar.

Unlike ``sympy.sympify`` or IPython, this module never evaluates Python source.
It translates calculator tokens into an allow-listed set of SymPy objects and
functions, so names, attributes, imports, and Python statements are not executable.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import timedelta as _timedelta
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Callable, ParamSpec, TypeVar

from .errors import CalculatorError
from .evaluator import _PRECEDENCE, _validate_operation_limit
from .functions import _MAX_BIT_WIDTH, FUNCTIONS, MAX_PERMUTATION_DEGREE
from .number import MAX_DECIMAL_PRECISION, NumberStyle, coerce_style
from .persistence import MAX_HISTORY_ENTRIES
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
# Keep recursive matrix/LaTeX/bound-call preprocessing and SymPy tree walks
# comfortably below Python's recursion limit on every supported interpreter.
MAX_CAS_NESTING_DEPTH = 192
MAX_CAS_SYMBOLS = 64
MAX_CAS_RESULT_OPERATIONS = 20_000
MAX_CAS_RESULT_LENGTH = 20_000
MAX_CAS_SERIES_ORDER = 32
MAX_CAS_EXPANSION_POWER = 64
MAX_CAS_MATRIX_DIMENSION = 32
MAX_CAS_NUMERIC_EXPONENT = 10_000
MAX_CAS_FACTORIAL_ARGUMENT = 5_000
# Factoring stays predictable: factorint rejects integers needing more bits
# than this (a 256-bit semiprime cannot be factored in bounded time).
MAX_CAS_FACTORINT_BITS = 256

_SYMPY_FUNCTION_NAMES_TEXT = """
acot acsc asec acosh acoth acsch asech asinh atanh airyai airybi arg
assoc_legendre besselj besseli besselk bessely beta bernoulli binomial
cancel catalan ceiling chebyshevt chebyshevu collect conjugate cosh coth
csc csch cot diff derivative digamma diracdelta erf erfc erfi exp expand
expand_trig factor factor_terms factorial2 factorint fibonacci gamma gcd hermite
harmonic integrate integral lcm legendre limit logcombine loggamma lucas periodicity
meijerg min max nonlinsolve nsolve nsimplify polygamma powdenest product
powsimp radsimp re im real_root resultant rf root sec sech sign sinc solveset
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
        # Internal bound-call targets produced by _replace_bound_calls for
        # Sum/Product/Integral/Derivative with tuple limits.
        "casbound_summation",
        "casbound_product",
        "casbound_integral",
        "casbound_derivative",
        # ``symbols(...)`` is intercepted by SymbolicSession before parsing;
        # permutation/cycle are ordinary allow-listed CAS functions.
        "symbols",
        "permutation",
        "cycle",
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
    "choose": (2, 2),
    "npr": (2, 2),
    "xor": (2, 2),
    "to_signed": (2, 2),
    "twos_complement": (2, 2),
    "mean": (2, None),
    "median": (2, None),
    "stdev": (2, None),
    "variance": (2, None),
    "min": (1, None),
    "max": (1, None),
    "gcd": (2, None),
    "lcm": (2, None),
    "sum": (1, None),
    "product": (1, None),
    "summation": (2, 2),
    "casbound_summation": (2, 2),
    "casbound_product": (2, 2),
    "casbound_integral": (2, 2),
    "casbound_derivative": (2, 2),
    "chop": (1, 2),
    "permutation": (2, None),
    "cycle": (2, None),
    "diff": (1, None),
    "derivative": (1, None),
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
    "periodicity": (2, 2),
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
# One reserved-name set for every kind of SymbolicSession definition:
# assignment, ``name(params) := body``, and ``symbols(...)``. Constants and
# CAS functions cannot be shadowed, and ``ans``/``who``/``who_ls`` are
# session built-ins rather than assignable names.
_CAS_RESERVED_NAMES = (
    _RESERVED_CONSTANTS | _CAS_FUNCTION_NAMES | frozenset({"ans", "who", "who_ls"})
)


def _sympy() -> Any:
    """Load SymPy lazily so importing the ordinary numeric API stays lightweight."""
    try:
        return importlib.import_module("sympy")
    except ImportError:
        raise CalculatorError("cas_unavailable") from None


def _expected_sympy_errors() -> tuple[type[Exception], ...]:
    """Errors caused by unsupported symbolic inputs or transformations."""
    pole_error = importlib.import_module("sympy.core.function").PoleError
    sympify_error = importlib.import_module("sympy.core.sympify").SympifyError
    matrix_error = importlib.import_module("sympy.matrices.exceptions").MatrixError
    polynomial_error = importlib.import_module("sympy.polys.polyerrors").PolynomialError

    return (
        ArithmeticError,
        AttributeError,
        IndexError,
        KeyError,
        matrix_error,
        NotImplementedError,
        polynomial_error,
        sympify_error,
        TypeError,
        ValueError,
        RuntimeError,
        pole_error,
    )


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _backend_failure(operation: str, error: BaseException) -> CalculatorError:
    """Describe an unexpected SymPy failure with a stable calculator code."""
    return CalculatorError(
        "cas_backend_error", operation=operation, error=type(error).__name__
    )


def _backend_error_boundary(
    operation: str,
) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Translate backend exceptions at a public CAS boundary.

    SymPy raises a wide and version-dependent set of exceptions (``KeyError``,
    ``AttributeError``, ``PoleError``, ``NotImplementedError``, ...) from calls
    the existing best-effort guards do not wrap. Callers must only ever see
    :class:`CalculatorError`, so every public entry point converts anything
    else into ``cas_backend_error`` instead of leaking a traceback. Intentional
    calculator errors pass through untouched.

    ``ParamSpec`` keeps each decorated function's own signature, so the
    wrappers stay type-checked against their real parameters.
    """

    def decorate(function: Callable[_P, _R]) -> Callable[_P, _R]:
        @functools.wraps(function)
        def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            try:
                return function(*args, **kwargs)
            except CalculatorError:
                raise
            except Exception as error:  # noqa: BLE001 - backend translation
                raise _backend_failure(operation, error) from None

        return wrapper

    return decorate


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
    if isinstance(value, (_datetime, _date, _timedelta)):
        # Date/time literals (d"...") participate in +- arithmetic only;
        # they pass through untouched instead of becoming symbols.
        return value
    if isinstance(value, sympy.Basic):
        return value
    # Permutation values are Basic expressions and returned above.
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


# --- inserted into cas.py before _matrix_rows ---
_LATEX_GREEK = {
    "alpha": "alpha",
    "beta": "beta",
    "gamma": "gamma",
    "delta": "delta",
    "epsilon": "epsilon",
    "varepsilon": "epsilon",
    "zeta": "zeta",
    "eta": "eta",
    "theta": "theta",
    "vartheta": "theta",
    "iota": "iota",
    "kappa": "kappa",
    "lambda": "lambda",
    "mu": "mu",
    "nu": "nu",
    "xi": "xi",
    "omicron": "omicron",
    "pi": "pi",
    "varpi": "pi",
    "rho": "rho",
    "varrho": "rho",
    "sigma": "sigma",
    "varsigma": "sigma",
    "tau": "tau",
    "upsilon": "upsilon",
    "phi": "phi",
    "varphi": "phi",
    "chi": "chi",
    "psi": "psi",
    "omega": "omega",
    "infty": "oo",
    "infin": "oo",
}

_LATEX_FUNCTIONS = {
    "sin": "sin",
    "cos": "cos",
    "tan": "tan",
    "csc": "csc",
    "sec": "sec",
    "cot": "cot",
    "sinh": "sinh",
    "cosh": "cosh",
    "tanh": "tanh",
    "csch": "csch",
    "sech": "sech",
    "coth": "coth",
    "arcsin": "asin",
    "arccos": "acos",
    "arctan": "atan",
    "asin": "asin",
    "acos": "acos",
    "atan": "atan",
    "ln": "ln",
    "log": "log",
    "lg": "log",
    "exp": "exp",
    "abs": "abs",
    "sqrt": "sqrt",
    "min": "min",
    "max": "max",
    "gcd": "gcd",
    "lcm": "lcm",
    "gamma": "gamma",
    "beta": "beta",
}

# Plain (no backslash) words that mean a function in "$sin(x)$" style input.
_LATEX_PLAIN_FUNCTIONS = frozenset(
    {
        "sin",
        "cos",
        "tan",
        "csc",
        "sec",
        "cot",
        "sinh",
        "cosh",
        "tanh",
        "asin",
        "acos",
        "atan",
        "ln",
        "log",
        "exp",
        "sqrt",
        "abs",
        "min",
        "max",
        "gcd",
        "lcm",
    }
)

_LATEX_BINARY_COMMANDS = frozenset(
    {"cdot", "times", "div", "pm", "mp", "oplus", "otimes"}
)
_LATEX_TRANSPARENT_COMMANDS = frozenset(
    {"displaystyle", "limits", "nolimits", "limits", "textstyle", "scriptstyle"}
)


def _latex_tokens(source: str) -> list[tuple[str, str]]:
    """Tokenize LaTeX into (kind, value) pairs: num/cmd/char/eof."""
    tokens: list[tuple[str, str]] = []
    index = 0
    while index < len(source):
        character = source[index]
        if character.isspace():
            index += 1
        elif character == "\\":
            index += 1
            if index >= len(source):
                raise CalculatorError("invalid_expression")
            if source[index].isalpha():
                start = index
                while index < len(source) and source[index].isalpha():
                    index += 1
                tokens.append(("cmd", source[start:index]))
            else:
                tokens.append(("cmd", source[index]))
                index += 1
        elif character.isdigit() or (
            character == "." and index + 1 < len(source) and source[index + 1].isdigit()
        ):
            start = index
            seen_dot = False
            while index < len(source) and (
                source[index].isdigit() or (source[index] == "." and not seen_dot)
            ):
                seen_dot = seen_dot or source[index] == "."
                index += 1
            tokens.append(("num", source[start:index]))
        elif character.isalpha():
            start = index
            while index < len(source) and source[index].isalpha():
                index += 1
            run = source[start:index]
            if run.casefold() in _LATEX_PLAIN_FUNCTIONS:
                tokens.append(("cmd", run.casefold()))
            else:
                tokens.extend(("char", letter) for letter in run)
        else:
            tokens.append(("char", character))
            index += 1
    tokens.append(("eof", ""))
    return tokens


class _LatexParser:
    """Recursive-descent conversion of LaTeX tokens to calculator syntax."""

    def __init__(
        self,
        tokens: list[tuple[str, str]],
        style: NumberStyle = NumberStyle.DECIMAL_POINT,
    ) -> None:
        self.tokens = tokens
        self.pos = 0
        self.style = style
        self._bar_depth = 0

    def _peek(self) -> tuple[str, str]:
        return self.tokens[self.pos]

    def _next(self) -> tuple[str, str]:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def _error(self) -> CalculatorError:
        return CalculatorError("invalid_expression")

    def _expect_char(self, character: str) -> None:
        kind, value = self._next()
        if (kind, value) != ("char", character):
            raise self._error()

    def parse(self) -> str:
        result = self._parse_expr()
        if self._peek()[0] != "eof":
            raise self._error()
        return result

    def _parse_expr(self) -> str:
        result = self._parse_term()
        while self._peek()[0] == "char" and self._peek()[1] in "+-":
            operator = self._next()[1]
            result = f"({result}{operator}{self._parse_term()})"
        return result

    def _starts_factor(self) -> bool:
        kind, value = self._peek()
        if kind == "num":
            return True
        if kind == "char":
            if value == "|":
                # An opening bar starts a factor only outside an absolute
                # value; inside one, "|" is the closing bar.
                return self._bar_depth == 0
            return value.isalpha() or value in "([{"
        if kind == "cmd":
            return value not in _LATEX_BINARY_COMMANDS and value not in {
                "right",
                "end",
                "\\",
                ",",
                ";",
                ":",
                "!",
            }
        return False

    def _parse_term(self) -> str:
        result = self._parse_factor()
        while True:
            kind, value = self._peek()
            if kind == "char" and value in "*/":
                self._next()
                operator = value
            elif kind == "cmd" and value in {"cdot", "times"}:
                self._next()
                operator = "*"
            elif kind == "cmd" and value == "div":
                self._next()
                operator = "/"
            elif self._starts_factor():
                operator = "*"
            else:
                break
            result = f"({result}{operator}{self._parse_factor()})"
        return result

    def _parse_factor(self) -> str:
        kind, value = self._peek()
        if kind == "char" and value in "+-":
            self._next()
            operand = self._parse_factor()
            return f"({value}{operand})" if value == "-" else operand
        return self._parse_power()

    def _parse_power(self) -> str:
        result = self._parse_postfix()
        while self._peek()[0] == "char" and self._peek()[1] in "^_":
            operator = self._next()[1]
            if operator == "^":
                if self._peek() == ("cmd", "circ"):
                    self._next()
                    result = f"({result}°)"
                    continue
                exponent = self._parse_script_atom()
                result = f"({result}**({exponent}))"
            else:
                subscript = self._parse_subscript_text()
                if not _NAME_LIKE_RE.fullmatch(result):
                    raise self._error()
                result = f"{result}_{subscript}"
        return result

    def _parse_script_atom(self) -> str:
        sign = ""
        if self._peek()[0] == "char" and self._peek()[1] in "+-":
            sign = self._next()[1]
        atom = self._parse_atom()
        return f"({sign}{atom})" if sign == "-" else atom

    def _parse_subscript_text(self) -> str:
        """Subscript content flattened to an identifier-safe string."""
        if self._peek() == ("char", "{"):
            self._next()
            parts: list[str] = []
            while self._peek() != ("char", "}"):
                kind, value = self._next()
                if kind == "eof":
                    raise self._error()
                if kind == "cmd":
                    parts.append(_LATEX_GREEK.get(value, value))
                elif kind == "num" or (kind == "char" and value.isalnum()):
                    parts.append(value)
                # Operators inside a subscript are flattened away:
                # x_{n+1} becomes the symbol x_n_1.
            self._next()
            if not parts:
                raise self._error()
            return "_".join(parts)
        kind, value = self._next()
        if kind == "cmd":
            return _LATEX_GREEK.get(value, value)
        if kind in {"num", "char"} and value:
            return value
        raise self._error()

    def _parse_postfix(self) -> str:
        result = self._parse_atom()
        while True:
            kind, value = self._peek()
            if (kind, value) in {("char", "!"), ("char", "%"), ("cmd", "%")}:
                self._next()
                result = f"({result}{value})"
            else:
                return result

    def _parse_group_expr(self) -> str:
        """A ``{expr}`` group, or a single atom as a shorthand argument."""
        if self._peek() == ("char", "{"):
            self._next()
            result = self._parse_expr()
            self._expect_char("}")
            return result
        return self._parse_atom()

    def _parse_atom(self) -> str:
        kind, value = self._peek()
        if kind == "num":
            self._next()
            return value
        if kind == "char":
            if value.isalpha():
                self._next()
                return value
            if value in "([{":
                self._next()
                result = self._parse_expr()
                self._expect_char({"(": ")", "[": "]", "{": "}"}[value])
                return f"({result})"
            if value == "|":
                self._next()
                self._bar_depth += 1
                try:
                    result = self._parse_expr()
                finally:
                    self._bar_depth -= 1
                self._expect_char("|")
                return f"abs({result})"
            raise self._error()
        if kind != "cmd":
            raise self._error()
        self._next()
        if value == "left":
            return self._parse_left()
        if value in {"frac", "dfrac", "tfrac"}:
            numerator = self._parse_group_expr()
            denominator = self._parse_group_expr()
            return f"(({numerator})/({denominator}))"
        if value == "sqrt":
            if self._peek() == ("char", "["):
                self._next()
                root = self._parse_expr()
                self._expect_char("]")
                radicand = self._parse_group_expr()
                return f"(({radicand})**(1/({root})))"
            radicand = self._parse_group_expr()
            return f"sqrt(({radicand}))"
        if value in _LATEX_GREEK:
            return _LATEX_GREEK[value]
        if value in _LATEX_FUNCTIONS:
            return self._parse_function(_LATEX_FUNCTIONS[value])
        if value == "begin":
            return self._parse_environment()
        if value in {"mathrm", "mathbf", "mathit", "mathbb", "mathcal"}:
            # A styled letter/name: \mathrm{d} is just d, \mathbb{R} keeps R.
            text = self._parse_group_raw()
            if _NAME_LIKE_RE.fullmatch(text):
                return text
            raise self._error()
        if value in _LATEX_TRANSPARENT_COMMANDS:
            return self._parse_atom()
        raise self._error()

    def _parse_group_raw(self) -> str:
        if self._peek() != ("char", "{"):
            raise self._error()
        self._next()
        parts: list[str] = []
        while self._peek() != ("char", "}"):
            kind, value = self._next()
            if kind == "eof":
                raise self._error()
            parts.append(value)
        self._next()
        return "".join(parts)

    def _parse_function(self, name: str) -> str:
        base: str | None = None
        if name == "log" and self._peek() == ("char", "_"):
            self._next()
            if self._peek() == ("char", "{"):
                self._next()
                base = self._parse_expr()
                self._expect_char("}")
            else:
                base = self._parse_atom()
        exponent: str | None = None
        if self._peek() == ("char", "^"):
            self._next()
            exponent = self._parse_script_atom()
        kind, value = self._peek()
        if kind == "char" and value in "([{":
            self._next()
            argument = self._parse_expr()
            self._expect_char({"(": ")", "[": "]", "{": "}"}[value])
        elif kind == "cmd" and value == "left":
            argument = self._parse_atom()
        else:
            argument = self._parse_power()
        if base is not None:
            result = f"log({argument},{base})"
        else:
            result = f"{name}({argument})"
        if exponent is not None:
            result = f"(({result})**({exponent}))"
        return result

    def _parse_left(self) -> str:
        kind, delimiter = self._next()
        if kind != "char" or delimiter not in "([{|.":
            raise self._error()
        result = self._parse_expr()
        closer_kind, closer = self._next()
        if (closer_kind, closer) != ("cmd", "right"):
            raise self._error()
        _close_kind, _close_value = self._next()
        if delimiter == "|":
            return f"abs({result})"
        return f"({result})"

    def _parse_environment(self) -> str:
        """Matrix environments: \\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}."""
        environment = self._parse_group_raw()
        if environment not in {"matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix"}:
            raise self._error()
        rows: list[list[str]] = []
        row: list[str] = []
        while True:
            row.append(self._parse_expr())
            kind, value = self._peek()
            if (kind, value) == ("char", "&"):
                self._next()
                continue
            rows.append(row)
            row = []
            if (kind, value) == ("cmd", "\\"):
                self._next()
                if self._peek()[0] == "cmd" and self._peek()[1] == "end":
                    break
                continue
            if (kind, value) == ("cmd", "end"):
                break
            raise self._error()
        self._next()  # \end
        self._parse_group_raw()
        # Rows are always ','-separated; cells follow the number style, so a
        # decimal-comma session keeps ',' for decimals and uses ';' for cells.
        cell_separator = _cell_separator(self.style)
        return (
            "("
            + ",".join("(" + cell_separator.join(cells) + ")" for cells in rows)
            + ")"
        )


_NAME_LIKE_RE = re.compile(r"^[^\W\d][\w]*$", re.UNICODE)


def _latex_to_expression(
    source: str, style: NumberStyle | str = NumberStyle.DECIMAL_POINT
) -> str:
    """Convert a LaTeX math string to calculator expression syntax.

    Supports fractions, roots, powers/subscripts, Greek names, common
    functions (including ``\\log_2 x`` and ``\\sin^2 x``), ``\\left(..\\right)``
    and ``|..|`` absolutes, factorial/percent postfixes, ``^\\circ`` degrees,
    and matrix environments. Conversion is purely textual; the result is
    parsed by the safe calculator grammar, never evaluated as Python.
    ``style`` selects the matrix cell separator the converted text uses.
    """
    if not isinstance(source, str) or not source.strip():
        raise CalculatorError("invalid_expression")
    try:
        return _LatexParser(_latex_tokens(source), coerce_style(style)).parse()
    except RecursionError:
        # Recursive descent must report deeply nested user input through the
        # calculator's ValueError family rather than leaking a traceback.
        raise CalculatorError("invalid_expression") from None


@_backend_error_boundary("latex input")
def parse_latex(
    expression: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    names: Mapping[str, Any] | None = None,
    assumptions: Mapping[str, Mapping[str, bool]] | None = None,
    max_operations: int = MAX_CAS_OPERATIONS,
    unit_prefixes: bool = False,
) -> Any:
    """Parse a LaTeX math string into an exact SymPy expression safely.

    This is the offline counterpart of ``sympy.parsing.latex.parse_latex``
    (which needs the antlr4 runtime): a small recursive-descent converter
    turns the LaTeX into calculator syntax and the result goes through
    ``parse_symbolic``, so unknown names become symbols and decimal
    literals are exact rationals, with ``i`` as the imaginary unit.
    """
    return parse_symbolic(
        _latex_to_expression(expression, style),
        style,
        names=names,
        assumptions=assumptions,
        max_operations=max_operations,
        unit_prefixes=unit_prefixes,
    )


def _replace_datetime_literals(
    expression: str,
    *,
    names: Mapping[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Replace ``d"..."`` literals with placeholders bound to datetimes.

    Off-line natural-language dates (``d"15 Jan 2026"``) and durations
    (``d"3 days"``) are parsed by the dates module's dictionary parser —
    never evaluated — and bound to ``casdatetime_N`` placeholders, exactly
    like LaTeX segments. Arithmetic on the resulting values (adding days,
    subtracting dates) happens in :func:`_evaluate_rpn`.
    """
    from .dates import parse_datetime_text, parse_duration_text

    normalized_names = _normalise_names(names)
    values: dict[str, Any] = {}
    pieces: list[str] = []
    cursor = 0
    index = 0
    while index < len(expression):
        is_literal = (
            expression[index] in "dD"
            and index + 1 < len(expression)
            and expression[index + 1] == '"'
            and (
                index == 0
                or not (expression[index - 1].isalnum() or expression[index - 1] == "_")
            )
        )
        if not is_literal:
            index += 1
            continue
        content_start = index + 2
        content_end = index + 2
        while content_end < len(expression) and expression[content_end] != '"':
            content_end += 2 if expression[content_end] == "\\" else 1
        if content_end >= len(expression):
            break
        content = expression[content_start:content_end]
        value: _datetime | _timedelta
        try:
            value = parse_datetime_text(content)
        except CalculatorError:
            try:
                value = parse_duration_text(content)
            except CalculatorError:
                raise CalculatorError(
                    "calculator_input",
                    parameter="date",
                    expected="a date, datetime, or duration",
                ) from None
        placeholder_index = 0
        placeholder = f"casdatetime_{placeholder_index}"
        while (
            placeholder in normalized_names
            or placeholder in values
            or (placeholder in expression.casefold())
        ):
            placeholder_index += 1
            placeholder = f"casdatetime_{placeholder_index}"
        values[placeholder] = value
        pieces.append(expression[cursor:index])
        pieces.append(placeholder)
        index = content_end + 1
        cursor = index
    pieces.append(expression[cursor:])
    return "".join(pieces), values


def _datetime_binary(sympy: Any, operator: str, left: Any, right: Any) -> Any | None:
    """Datetime/timedelta arithmetic for ``+``/``-``; None means "not dates"."""
    left_is_dt = isinstance(left, (_datetime, _timedelta))
    right_is_dt = isinstance(right, (_datetime, _timedelta))
    if not (left_is_dt or right_is_dt):
        return None
    try:
        if operator == "+":
            if isinstance(left, _datetime) and isinstance(right, _timedelta):
                return left + right
            if isinstance(left, _timedelta) and isinstance(right, _datetime):
                return left + right
            if isinstance(left, _datetime) and isinstance(right, sympy.Basic):
                return left + _timedelta(days=float(right.evalf()))
            if isinstance(right, _datetime) and isinstance(left, sympy.Basic):
                return right + _timedelta(days=float(left.evalf()))
            if isinstance(left, _timedelta) and isinstance(right, _timedelta):
                return left + right
        elif operator == "-":
            if isinstance(left, _datetime) and isinstance(right, _datetime):
                delta = left - right
                numerator = (
                    delta.days * 86_400_000_000
                    + delta.seconds * 1_000_000
                    + delta.microseconds
                )
                return sympy.Rational(numerator, 86_400_000_000)
            if isinstance(left, _datetime) and isinstance(right, _timedelta):
                return left - right
            if isinstance(left, _datetime) and isinstance(right, sympy.Basic):
                return left - _timedelta(days=float(right.evalf()))
            if isinstance(left, _timedelta) and isinstance(right, _timedelta):
                return left - right
    except (OverflowError, ValueError, TypeError):
        raise CalculatorError("overflow") from None
    raise CalculatorError("invalid_expression")


def _replace_latex_segments(
    expression: str,
    *,
    names: Mapping[str, Any] | None,
    parse_cell: Callable[[str], Any],
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
) -> tuple[str, dict[str, Any]]:
    """Replace ``$...$`` / ``$$...$$`` segments with parsed placeholders.

    ``style`` is the session number style, used only to decide whether matrix
    literals inside a converted segment separate cells with ``,`` or ``;``.
    """
    normalized_names = _normalise_names(names)
    latex_values: dict[str, Any] = {}
    pieces: list[str] = []
    cursor = 0
    index = 0
    while index < len(expression):
        character = expression[index]
        if character == '"':
            # Skip datetime string spans.
            index += 1
            while index < len(expression) and expression[index] != '"':
                index += 2 if expression[index] == "\\" else 1
            index += 1
            continue
        if (
            character == "\\"
            and index + 1 < len(expression)
            and (expression[index + 1] == "$")
        ):
            index += 2
            continue
        if character != "$":
            index += 1
            continue
        double = expression.startswith("$$", index)
        delimiter = "$$" if double else "$"
        content_start = index + len(delimiter)
        content_end = expression.find(delimiter, content_start)
        if content_end < 0:
            break
        content = expression[content_start:content_end]
        converted = _latex_to_expression(content, style=style)
        placeholder_index = 0
        placeholder = f"caslatex_{placeholder_index}"
        while (
            placeholder in normalized_names
            or placeholder in latex_values
            or (placeholder in expression.casefold())
        ):
            placeholder_index += 1
            placeholder = f"caslatex_{placeholder_index}"
        latex_values[placeholder] = parse_cell(converted)
        pieces.append(expression[cursor:index])
        pieces.append(placeholder)
        index = content_end + len(delimiter)
        cursor = index
    pieces.append(expression[cursor:])
    return "".join(pieces), latex_values


def _cell_separator(style: NumberStyle) -> str:
    """Separator between cells of a literal matrix row for ``style``."""
    return ";" if style in _SEMICOLON_CELL_STYLES else ","


def _matrix_rows(source: str, style: NumberStyle) -> list[list[str]] | None:
    stripped = source.strip()
    if len(stripped) < 6 or stripped[0] != "(" or stripped[-1] != ")":
        return None
    row_parts = _split_top_level(stripped[1:-1], ",")
    if len(row_parts) < 2:
        return None
    cell_separator = _cell_separator(style)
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


def _matching_paren(source: str, open_index: int) -> int | None:
    """Index of the paren matching ``source[open_index]``, or None.

    Double-quoted spans (datetime literals) are skipped so parentheses or
    commas inside them never affect nesting.
    """
    depth = 0
    index = open_index
    while index < len(source):
        character = source[index]
        if character == '"':
            index += 1
            while index < len(source) and source[index] != '"':
                index += 2 if source[index] == "\\" else 1
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _split_top_level_spans(source: str, separator: str) -> list[tuple[int, int]]:
    """``(start, end)`` spans of top-level segments split by ``separator``."""
    spans: list[tuple[int, int]] = []
    depth = 0
    start = 0
    index = 0
    while index < len(source):
        character = source[index]
        if character == '"':
            index += 1
            while index < len(source) and source[index] != '"':
                index += 2 if source[index] == "\\" else 1
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == separator and depth == 0:
            spans.append((start, index))
            start = index + 1
        index += 1
    spans.append((start, len(source)))
    return spans


_BOUND_CALL_RE = re.compile(
    r"\b(summation|sum|product|integral|integrate|derivative)\s*\(", re.IGNORECASE
)


def _replace_bound_calls(
    expression: str,
    style: NumberStyle,
    *,
    names: Mapping[str, Any] | None,
    assumptions: Mapping[str, Mapping[str, bool]] | None,
    parse_cell: Callable[[str], Any],
) -> tuple[str, dict[str, Any]]:
    """Rewrite ``Sum(f, (n, 1, 4))`` style calls to placeholder form.

    The calculator grammar has no tuple values, so the limits tuple is
    parsed separately (bound variable directly, limits through
    ``parse_cell``) into a SymPy ``Tuple`` bound to a placeholder name, and
    the call is retargeted at an internal bound function. Occurrences of
    the bound variable inside the body ``f`` are renamed to a placeholder
    bound to the dummy symbol, so a session variable or function of the
    same name (``n`` is also the numeric-evaluation function) can neither
    leak into nor break the body. Capitalized SymPy class names (``Sum``,
    ``Product``, ``Integral``, ``Derivative``) also accept the flat
    ``f, var, lo, hi`` form, as does lowercase ``summation``/``integrate``;
    lowercase ``sum``/``product`` keep their established aggregate meanings
    unless a tuple limit is present.
    """
    sympy = _sympy()
    separator = (
        ";"
        if style
        in (
            NumberStyle.DECIMAL_COMMA,
            NumberStyle.GROUPED_POINT,
            NumberStyle.GROUPED_COMMA,
        )
        else ","
    )
    normalized_names = _normalise_names(names)
    assumption_map = _normalise_assumptions(assumptions)
    bounds: dict[str, Any] = {}

    def fresh_placeholder(prefix: str) -> str:
        index = 0
        placeholder = f"{prefix}_{index}"
        while (
            placeholder in normalized_names
            or placeholder in bounds
            or (placeholder in expression.casefold())
        ):
            index += 1
            placeholder = f"{prefix}_{index}"
        return placeholder

    def bound_variable(text: str) -> tuple[str, Any] | None:
        stripped = text.strip()
        if _valid_name(stripped):
            normalized = _normalize_word(stripped)
            return normalized, _symbol(sympy, normalized, assumption_map, {})
        return None

    def render_body(body: str, var_name: str, variable: Any) -> str:
        """Rename dummy-variable occurrences in ``body`` to a placeholder."""
        placeholder = fresh_placeholder("casvar")
        bounds[placeholder] = variable
        pattern = re.compile(rf"(?<!\w){re.escape(var_name)}(?!\w)", re.IGNORECASE)
        return pattern.sub(placeholder, body)

    pieces: list[str] = []
    cursor = 0
    search_pos = 0
    while True:
        match = _BOUND_CALL_RE.search(expression, search_pos)
        if match is None:
            break
        open_index = match.end() - 1
        close_index = _matching_paren(expression, open_index)
        if close_index is None:
            break
        inner = expression[open_index + 1 : close_index]
        spans = _split_top_level_spans(inner, separator)
        args = [inner[start:end] for start, end in spans]
        raw_name = match.group(1)
        lowered = raw_name.casefold()
        capitalized = raw_name[:1].isupper()
        new_name: str | None = None
        value: Any = None
        var_info: tuple[str, Any] | None = None
        replace_start = replace_end = -1

        last_text = args[-1].strip() if args else ""
        tuple_form = (
            len(args) >= 2
            and last_text.startswith("(")
            and last_text.endswith(")")
            and _matching_paren(last_text, 0) == len(last_text) - 1
        )
        if tuple_form:
            parts = [
                part.strip() for part in _split_top_level(last_text[1:-1], separator)
            ]
            if len(parts) > 1 and parts[-1] == "":
                # A trailing comma, as in Derivative(f, (x,)).
                parts.pop()
            var_info = bound_variable(parts[0]) if parts else None
            if var_info is not None:
                variable = var_info[1]
                if lowered in {"sum", "summation"} and len(parts) == 3:
                    value = sympy.Tuple(
                        variable, parse_cell(parts[1]), parse_cell(parts[2])
                    )
                    new_name = "casbound_summation"
                elif lowered == "product" and len(parts) == 3:
                    value = sympy.Tuple(
                        variable, parse_cell(parts[1]), parse_cell(parts[2])
                    )
                    new_name = "casbound_product"
                elif lowered in {"integral", "integrate"} and len(parts) == 3:
                    value = sympy.Tuple(
                        variable, parse_cell(parts[1]), parse_cell(parts[2])
                    )
                    new_name = (
                        "casbound_integral" if lowered == "integral" else "integrate"
                    )
                elif lowered == "derivative" and len(parts) in (1, 2):
                    if len(parts) == 2:
                        value = sympy.Tuple(variable, parse_cell(parts[1]))
                    else:
                        value = variable
                    new_name = "casbound_derivative" if capitalized else "derivative"
            if value is not None:
                replace_start, replace_end = spans[-1]
        elif len(args) == 4 and (var_info := bound_variable(args[1])) is not None:
            variable = var_info[1]
            if lowered == "summation" or (lowered == "sum" and capitalized):
                value = sympy.Tuple(variable, parse_cell(args[2]), parse_cell(args[3]))
                new_name = "casbound_summation"
            elif lowered == "product" and capitalized:
                value = sympy.Tuple(variable, parse_cell(args[2]), parse_cell(args[3]))
                new_name = "casbound_product"
            elif lowered == "integral" and capitalized:
                value = sympy.Tuple(variable, parse_cell(args[2]), parse_cell(args[3]))
                new_name = "casbound_integral"
            elif lowered == "integrate":
                value = sympy.Tuple(variable, parse_cell(args[2]), parse_cell(args[3]))
                new_name = "integrate"
            if value is not None:
                replace_start, replace_end = spans[1][0], spans[-1][1]
        elif (
            lowered == "derivative"
            and capitalized
            and len(args) == 2
            and (var_info := bound_variable(args[1])) is not None
        ):
            value = var_info[1]
            new_name = "casbound_derivative"
            replace_start, replace_end = spans[1][0], spans[-1][1]

        if new_name is None or value is None or var_info is None:
            search_pos = match.end()
            continue
        placeholder = fresh_placeholder("casbounds")
        bounds[placeholder] = value
        body_start, body_end = spans[0]
        new_inner = (
            inner[:body_start]
            + render_body(args[0], var_info[0], var_info[1])
            + inner[body_end:replace_start]
            + placeholder
            + inner[replace_end:]
        )
        pieces.append(expression[cursor : match.start(1)])
        pieces.append(f"{new_name}({new_inner})")
        cursor = close_index + 1
        search_pos = cursor
    pieces.append(expression[cursor:])
    return "".join(pieces), bounds


_CYCLE_LITERAL_RE = re.compile(r"\(\d+(?:\s+\d+)+\)")


def _replace_permutation_cycles(
    expression: str,
    *,
    names: Mapping[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Replace permutation cycle literals ``(0 1)`` with placeholder names.

    Pure integer cycles in parentheses (calcpy's ``auto_permutation``, on
    by default here in CAS mode only) become ``Permutation`` objects; adjacent
    cycles are joined with ``*`` (composition), so ``(0 1)(2 3)`` is the
    product of the two disjoint swaps. Parentheses containing anything but
    whitespace-separated integers are left to the normal grammar.
    """
    combinatorics = _combinatorics()
    normalized_names = _normalise_names(names)
    permutations: dict[str, Any] = {}
    pieces: list[str] = []
    cursor = 0
    previous_end = -1
    for match in _CYCLE_LITERAL_RE.finditer(expression):
        numbers = [int(part) for part in match.group().strip("()").split()]
        if len(set(numbers)) != len(numbers):
            raise CalculatorError("cas_function_error", function="permutation")
        if max(numbers) >= MAX_PERMUTATION_DEGREE:
            # Bound the degree before SymPy materialises the slot array: the
            # literal is built during parsing, before any operation budget is
            # charged, so an unbounded index here is a memory hazard.
            raise CalculatorError("cas_limit", limit=MAX_PERMUTATION_DEGREE)
        index = 0
        placeholder = f"casperm_{index}"
        while (
            placeholder in normalized_names
            or placeholder in permutations
            or (placeholder in expression.casefold())
        ):
            index += 1
            placeholder = f"casperm_{index}"
        try:
            permutations[placeholder] = combinatorics.Permutation(*numbers)
        except _expected_sympy_errors():
            raise CalculatorError(
                "cas_function_error", function="permutation"
            ) from None
        pieces.append(expression[cursor : match.start()])
        if match.start() == previous_end:
            pieces.append("*")
        pieces.append(placeholder)
        cursor = match.end()
        previous_end = match.end()
    pieces.append(expression[cursor:])
    return "".join(pieces), permutations


_SYMPY_REGISTRY_NAMES = """
acot acsc asec acosh acoth acsch asech asinh atanh airyai airybi arg
assoc_legendre besselj besseli besselk bessely beta bernoulli binomial cancel
catalan ceiling chebyshevt chebyshevu collect conjugate cosh coth csc csch cot
digamma DiracDelta erf erfc erfi exp expand expand_trig factor factor_terms
factorial factorial2 factorint fibonacci gamma gcd hermite harmonic hyper integrate lcm
legendre limit log logcombine loggamma lucas meijerg nonlinsolve nsolve nsimplify periodicity
polygamma powdenest powsimp radsimp re im resultant rf root sec sech sign sinc
solveset solve sqrtdenest stieltjes summation trigsimp together transpose zeta
sin cos tan asin acos atan atan2 sinh tanh floor Min Max Mod Eq Ne Lt Le Gt Ge
Integral Derivative Sum Product Rational
"""


def _heurisch_antiderivative(sympy: Any, expression: Any, variable: Any) -> Any:
    """Use SymPy's heuristic integrator as a fallback for missed antiderivatives."""
    heuristic = importlib.import_module("sympy.integrals.heurisch").heurisch
    return heuristic(expression, variable)


def _integrate_with_fallback(sympy: Any, *arguments: Any) -> Any:
    """Avoid returning a spurious zero when SymPy's rational integrator regresses.

    SymPy 1.14.0 returns zero for some nonzero rational integrands such as
    ``1/(1 + x**8)``. A zero antiderivative cannot differentiate to a nonzero
    integrand, so retry supported one-variable integrals with ``heurisch`` and
    verify the candidate before exposing it. If the fallback cannot produce a
    verified primitive, keep the unevaluated integral instead of claiming zero.
    """
    result = sympy.integrate(*arguments)
    if result != 0:
        return result
    expression, *limits = arguments
    if (
        expression == 0
        or not isinstance(expression, sympy.Expr)
        or getattr(expression, "is_Matrix", False)
        or len(limits) != 1
    ):
        return result

    limit = limits[0]
    bounds: tuple[Any, Any] | None = None
    if isinstance(limit, sympy.Symbol):
        variable = limit
    elif (
        isinstance(limit, (tuple, sympy.Tuple))
        and len(limit) == 3
        and isinstance(limit[0], sympy.Symbol)
    ):
        variable = limit[0]
        bounds = (limit[1], limit[2])
    else:
        return result

    try:
        candidate = _heurisch_antiderivative(sympy, expression, variable)
        if (
            candidate is not None
            and sympy.simplify(sympy.diff(candidate, variable) - expression) == 0
        ):
            if bounds is None:
                return candidate
            lower, upper = bounds
            return sympy.simplify(
                candidate.subs(variable, upper) - candidate.subs(variable, lower)
            )
    except _expected_sympy_errors():
        pass
    return sympy.Integral(expression, limit)


def _function_registry(sympy: Any) -> dict[str, Callable[..., Any]]:
    names = _SYMPY_REGISTRY_NAMES.split()
    registry: dict[str, Callable[..., Any]] = {
        name.casefold(): getattr(sympy, name) for name in names
    }
    registry.update(
        {
            "abs": sympy.Abs,
            # SymbolicSession intercepts symbols(...) before parsing (it
            # needs the session); this registry entry only satisfies the
            # allow-list completeness invariant for direct parse calls.
            "chop": lambda *values: _cas_chop(sympy, *values),
            "symbols": lambda *values: sympy.symbols(*[str(value) for value in values]),
            "permutation": lambda *values: _cas_permutation(sympy, values),
            "cycle": lambda *values: _cas_cycle(sympy, values),
            "casbound_summation": sympy.summation,
            "casbound_product": sympy.Product,
            "casbound_integral": sympy.Integral,
            "casbound_derivative": sympy.Derivative,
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
            "round": lambda value: _cas_round(sympy, value),
            "trunc": lambda value: sympy.sign(value) * sympy.floor(sympy.Abs(value)),
            "series": sympy.series,
            "stdev": lambda *values: _sample_stdev(sympy, values),
            "sum": sympy.Add,
            "variance": lambda *values: _sample_variance(sympy, values),
            "sqrt": sympy.sqrt,
            "log": lambda *values: (
                sympy.log(values[0])
                if len(values) == 1
                else sympy.simplify(sympy.log(values[0]) / sympy.log(values[1]))
            ),
            "limit": sympy.limit,
            "integrate": lambda *arguments: _integrate_with_fallback(sympy, *arguments),
            "solve": lambda *values: _cas_solve(sympy, values),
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
            "im": sympy.im,
            "choose": sympy.binomial,
            "popcount": lambda value: _cas_popcount(sympy, value),
            "ctz": lambda value: _cas_ctz(sympy, value),
            "bin2int": lambda value: _cas_bin2int(sympy, value),
            "trailing_zeros": lambda value: sympy.Function("trailing_zeros")(value),
            "xor": lambda a, b: _cas_xor(sympy, a, b),
            "to_signed": lambda value, width: _cas_bit_format(
                sympy, "to_signed", (value, width)
            ),
            "twos_complement": lambda value, width: _cas_bit_format(
                sympy, "twos_complement", (value, width)
            ),
            "to_binary": lambda value: _cas_bit_format(sympy, "to_binary", (value,)),
            "to_hex": lambda value: _cas_bit_format(sympy, "to_hex", (value,)),
            "to_octal": lambda value: _cas_bit_format(sympy, "to_octal", (value,)),
            "bytes_to_hex": lambda value: _cas_bit_format(
                sympy, "bytes_to_hex", (value,)
            ),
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
        "factorint",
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
        "periodicity",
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
        "summation",
        "casbound_summation",
        "casbound_product",
        "casbound_integral",
        "casbound_derivative",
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


def _combinatorics() -> Any:
    return importlib.import_module("sympy.combinatorics")


def _cycle_values(sympy: Any, values: Sequence[Any], function: str) -> list[int]:
    """Validate cycle elements: distinct exact integers below the degree cap."""
    numbers: list[int] = []
    for value in values:
        if not getattr(value, "is_Integer", False) or int(value) < 0:
            raise CalculatorError("cas_function_error", function=function)
        numbers.append(int(value))
    if len(set(numbers)) != len(numbers):
        raise CalculatorError("cas_function_error", function=function)
    if max(numbers, default=0) >= MAX_PERMUTATION_DEGREE:
        # Reject before Permutation() allocates its degree-sized array.
        raise CalculatorError("cas_limit", limit=MAX_PERMUTATION_DEGREE)
    return numbers


def _cas_permutation(sympy: Any, values: Sequence[Any]) -> Any:
    numbers = _cycle_values(sympy, values, "permutation")
    try:
        return _combinatorics().Permutation(*numbers)
    except _expected_sympy_errors():
        raise CalculatorError("cas_function_error", function="permutation") from None


def _cas_cycle(sympy: Any, values: Sequence[Any]) -> Any:
    numbers = _cycle_values(sympy, values, "cycle")
    try:
        return _combinatorics().Permutation(*numbers)
    except _expected_sympy_errors():
        raise CalculatorError("cas_function_error", function="cycle") from None


def _cas_chop(sympy: Any, value: Any, epsilon: Any = None) -> Any:
    """Snap near-zero (real/imaginary) parts to zero, then rationalize."""
    if not isinstance(value, sympy.Basic) or not callable(
        getattr(value, "evalf", None)
    ):
        raise CalculatorError("cas_function_error", function="chop")
    try:
        threshold = float(epsilon.evalf()) if epsilon is not None else 1e-10
    except _expected_sympy_errors():
        raise CalculatorError("cas_function_error", function="chop") from None
    try:
        numeric = sympy.N(value, 30)
        real, imag = numeric.as_real_imag()
    except _expected_sympy_errors():
        raise CalculatorError("cas_function_error", function="chop") from None

    def snap(part: Any) -> Any:
        try:
            return sympy.S.Zero if abs(float(part.evalf())) < threshold else part
        except (TypeError, ValueError):
            return part

    chopped = snap(real) + snap(imag) * sympy.I
    try:
        rationalized = sympy.nsimplify(
            chopped, rational=True, tolerance=max(threshold, 1e-12)
        )
        # Only keep the rationalized form when it is genuinely close;
        # nsimplify can otherwise invent misleading fractions.
        if abs(float((rationalized - chopped).evalf())) <= max(threshold, 1e-12):
            return rationalized
    except _expected_sympy_errors():
        pass
    return chopped


def _cas_xor(sympy: Any, a: Any, b: Any) -> Any:
    """Evaluate xor for exact integers; keep an unevaluated form otherwise."""
    if getattr(a, "is_Integer", False) and getattr(b, "is_Integer", False):
        return sympy.Integer(int(a) ^ int(b))
    return sympy.Function("xor")(a, b)


def _cas_popcount(sympy: Any, value: Any) -> Any:
    if getattr(value, "is_Integer", False):
        return sympy.Integer(int(value).bit_count())
    return sympy.Function("popcount")(value)


def _cas_ctz(sympy: Any, value: Any) -> Any:
    """Trailing zero bits of an exact integer (``ctz``), else unevaluated."""
    if getattr(value, "is_Integer", False):
        number = int(value)
        if number == 0:
            return sympy.Integer(0)
        return sympy.Integer((number & -number).bit_length() - 1)
    return sympy.Function("trailing_zeros")(value)


def _cas_bin2int(sympy: Any, value: Any) -> Any:
    """Read an exact integer's decimal digits as binary, else unevaluated."""
    if getattr(value, "is_Integer", False):
        number = int(value)
        digits = str(number)
        if number < 0 or any(character not in "01" for character in digits):
            raise CalculatorError("domain")
        return sympy.Integer(int(digits, 2) if digits else 0)
    return sympy.Function("bin2int")(value)


def _bound_value(sympy: Any, value: Any, name: str) -> Any:
    """Resolve a session value for the RPN stack.

    Text results (``b = to_binary(5)``) are not algebra, so a later reference
    treats the name as a symbol — the same choice the numeric session's solver
    makes — instead of failing on a value the session itself stored.
    """
    if isinstance(value, str):
        return sympy.Symbol(name)
    return _exact_number(sympy, value, name)


def _cas_bit_modulus(width: int) -> int:
    """Return ``2 ** width`` for the widths the numeric helpers accept."""
    if width < 1:
        raise CalculatorError("domain")
    if width > _MAX_BIT_WIDTH:
        raise CalculatorError("overflow")
    return 1 << width


def _cas_bit_text(name: str, value: int) -> str:
    """Render one exact integer exactly like the numeric display helpers."""
    if name == "to_binary":
        text = bin(value)
    elif name == "to_hex":
        text = hex(value)
    elif name == "to_octal":
        text = oct(value)
    else:
        if value < 0:
            raise CalculatorError("domain")
        byte_count = max(1, (value.bit_length() + 7) // 8)
        text = value.to_bytes(byte_count, byteorder="big").hex()
    if len(text) > MAX_CAS_RESULT_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_LENGTH)
    return text


def _cas_bit_format(sympy: Any, name: str, values: Sequence[Any]) -> Any:
    """Exact-integer bit formatting for the symbolic session.

    Exact integers give the same text (``to_binary``, ``to_hex``, ``to_octal``,
    ``bytes_to_hex``) or width-limited integer (``to_signed``,
    ``twos_complement``) the numeric session shows. A non-integer number is an
    input error, exactly as on the numeric side, while a symbolic argument
    keeps the unevaluated node so it can be printed and saved.
    """
    for value in values:
        if getattr(value, "is_Integer", False):
            continue
        if getattr(value, "is_number", False):
            raise CalculatorError("integer_expected")
        return sympy.Function(name)(*values)
    numbers = [int(value) for value in values]
    if name == "to_signed":
        modulus = _cas_bit_modulus(numbers[1])
        number = numbers[0] & (modulus - 1)
        if number >= modulus // 2:
            number -= modulus
        return sympy.Integer(number)
    if name == "twos_complement":
        modulus = _cas_bit_modulus(numbers[1])
        return sympy.Integer((-numbers[0]) & (modulus - 1))
    return _cas_bit_text(name, numbers[0])


def _cas_round(sympy: Any, value: Any) -> Any:
    """Round to the nearest whole number with ties to even.

    SymPy's own ``round`` already implements the half-to-even rule the README
    documents (``round(2.5)`` is 2, ``round(3.5)`` is 4) and maps infinities
    and ``nan`` through; only symbolic arguments cannot be rounded.
    """
    if getattr(value, "is_number", False) is not True:
        raise CalculatorError("cas_function_error", function="round")
    return round(value)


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
            "periodicity",
            "summation",
            "casbound_summation",
            "casbound_product",
            "casbound_integral",
            "casbound_derivative",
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
    elif name == "factorint" and arguments:
        value = arguments[0]
        if getattr(value, "is_Integer", False) and abs(int(value)).bit_length() > (
            MAX_CAS_FACTORINT_BITS
        ):
            raise CalculatorError("cas_limit", limit=MAX_CAS_FACTORINT_BITS)

    result = function(*arguments)
    if name == "periodicity" and result is None:
        # No period was found; an expression-level call cannot return None.
        raise CalculatorError("cas_function_error", function=name)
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


def _guarded_operand(sympy: Any, value: Any) -> Any:
    """Wrap a container operand so arithmetic failures stay calculator errors.

    Matrix arithmetic raises before the RPN loop can catch it (``Matrix ^
    Matrix``, or adding matrices of different shapes), so container operands
    are wrapped in a proxy that converts any exception from an operator into
    ``cas_operation_error``. Everything else — including plain SymPy numbers —
    is returned unchanged.
    """
    if not isinstance(value, sympy.MatrixBase):
        return value
    binary = {
        "+": lambda other: value + other,
        "-": lambda other: value - other,
        "*": lambda other: value * other,
        "/": lambda other: value / other,
        "**": lambda other: value**other,
        "%": lambda other: sympy.Mod(value, other),
    }

    class _GuardedMatrix:
        """A matrix operand whose raised operators report calculator errors."""

        matrix = value

        def _apply(self, operation: str, other: Any) -> Any:
            other = getattr(other, "matrix", other)
            try:
                return binary[operation](other)
            except _expected_sympy_errors():
                # ShapeError, TypeError, ...: the operators below only compute
                # matrix arithmetic, so any failure is an operation error.
                raise CalculatorError(
                    "cas_operation_error", operation=operation
                ) from None

        def __add__(self, other: Any) -> Any:
            return self._apply("+", other)

        def __sub__(self, other: Any) -> Any:
            return self._apply("-", other)

        def __mul__(self, other: Any) -> Any:
            return self._apply("*", other)

        def __truediv__(self, other: Any) -> Any:
            return self._apply("/", other)

        def __pow__(self, other: Any) -> Any:
            return self._apply("**", other)

        def __mod__(self, other: Any) -> Any:
            return self._apply("%", other)

    return _GuardedMatrix()


def _is_operation(token: str) -> bool:
    return (
        token
        in {"u+", "u-", "percent", "degree", "+", "-", "*", "*u", "/", "%", "**", "^^"}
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


def _binary(sympy: Any, operator: str, left: Any, right: Any) -> Any:
    """Apply one arithmetic operator, mapping failures to calculator errors.

    Allow-listed functions may return containers (solution lists returned by
    ``solve(...)``, matrices), so operands are not always SymPy numbers:
    ``solve(...) + 1``, ``%`` of a list, or a power of two differently shaped
    matrices must report ``cas_operation_error`` instead of leaking a Python
    ``TypeError``/``ShapeError`` traceback.
    """
    if isinstance(left, str) or isinstance(right, str):
        # Display helpers return text; like the numeric evaluator, such a
        # value may be a final result but never an operand.
        raise CalculatorError("integer_expected")
    left, right = _guarded_operand(sympy, left), _guarded_operand(sympy, right)
    try:
        if operator == "%":
            return sympy.Mod(left, right)
        if operator == "+":
            return left + right
        if operator == "-":
            return left - right
        if operator == "/":
            return left / right
        if operator == "**":
            return left**right
        return left * right
    except _expected_sympy_errors():
        raise CalculatorError("cas_operation_error", operation=operator) from None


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
        if token in {"+", "-", "*", "*u", "/", "%", "**", "^^"}:
            if len(stack) < 2:
                raise CalculatorError("invalid_expression")
            right = stack.pop()
            left = stack.pop()
            if token == "^^":
                # Bitwise xor, mirroring the numeric evaluator; stays an
                # unevaluated xor function for non-integer operands.
                stack.append(functions["xor"](left, right))
            elif token == "+":
                dated = _datetime_binary(sympy, "+", left, right)
                stack.append(
                    dated if dated is not None else _binary(sympy, "+", left, right)
                )
            elif token == "-":
                dated = _datetime_binary(sympy, "-", left, right)
                stack.append(
                    dated if dated is not None else _binary(sympy, "-", left, right)
                )
            elif token in ("*", "*u"):
                if isinstance(left, (_datetime, _timedelta)) or isinstance(
                    right, (_datetime, _timedelta)
                ):
                    raise CalculatorError("invalid_expression")
                # "*u" grouped implicit unit products; it multiplies here.
                stack.append(_binary(sympy, "*", left, right))
            elif token == "/":
                if isinstance(left, (_datetime, _timedelta)) or isinstance(
                    right, (_datetime, _timedelta)
                ):
                    raise CalculatorError("invalid_expression")
                stack.append(_binary(sympy, "/", left, right))
            elif token == "%":
                stack.append(_binary(sympy, "%", left, right))
            elif isinstance(left, (_datetime, _timedelta)) or isinstance(
                right, (_datetime, _timedelta)
            ):
                raise CalculatorError("invalid_expression")
            else:
                _check_power_size(left, right)
                stack.append(_binary(sympy, "**", left, right))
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
            except _expected_sympy_errors():
                raise CalculatorError("cas_function_error", function=name) from None
            continue
        if token in constants:
            stack.append(constants[token])
        elif token in values:
            stack.append(_bound_value(sympy, values[token], token))
        elif token == "deg":
            # Named degree factor (pi/180); a bound session value named deg
            # was resolved through ``values`` above.
            stack.append(constants["pi"] / 180)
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


def _format_datetime_value(value: Any) -> str:
    """Human-readable date/duration rendering for CAS results."""
    if isinstance(value, _timedelta):
        return str(value)
    if isinstance(value, _datetime):
        if (
            value.hour == 0
            and value.minute == 0
            and value.second == 0
            and value.microsecond == 0
            and value.tzinfo is None
        ):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    return str(value.isoformat())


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
        if isinstance(value, (_datetime, _date, _timedelta)):
            return 0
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
        rendered = (
            _format_datetime_value(result)
            if isinstance(result, (_datetime, _date, _timedelta))
            else sympy.sstr(result)
        )
    except _expected_sympy_errors():
        raise CalculatorError("cas_result_error") from None
    if count > MAX_CAS_RESULT_OPERATIONS or len(rendered) > MAX_CAS_RESULT_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_OPERATIONS)


@_backend_error_boundary("expression parsing")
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
    across the entire expression, including all matrix cells. Parenthesis,
    brace, and unary nesting are also bounded by ``MAX_CAS_NESTING_DEPTH`` so
    adversarial input cannot exhaust Python's call stack.
    ``unit_prefixes=True`` resolves the engineering prefixes ``k``, ``M``,
    ``G``, ``m``, ``u``/``µ``/``μ``, ``n`` and ``p`` to numeric constants.
    """
    if len(expression) > MAX_CAS_EXPRESSION_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_EXPRESSION_LENGTH)
    _validate_operation_limit(max_operations)
    budget = _OperationBudget(
        MAX_CAS_OPERATIONS if max_operations is None else max_operations
    )
    return _parse_with_budget(
        expression,
        style,
        names=names,
        assumptions=assumptions,
        unit_prefixes=unit_prefixes,
        budget=budget,
    )


def _check_symbolic_nesting(expression: str) -> None:
    """Reject excessive structural or unary nesting with an iterative scan.

    Shunting-yard token conversion is iterative, but matrix cells, LaTeX
    fragments, and bound-call arguments recursively re-enter ``parse_part``.
    Character and operation budgets alone therefore do not bound Python call
    depth. Double-quoted datetime payloads are skipped just as in the other
    CAS scanners; malformed delimiters are left for the normal parser errors.
    """
    depth = 0
    unary_run = 0
    index = 0
    while index < len(expression):
        character = expression[index]
        if character == '"':
            index += 1
            while index < len(expression) and expression[index] != '"':
                index += 2 if expression[index] == "\\" else 1
            index += 1
            unary_run = 0
            continue
        if character.isspace():
            index += 1
            continue
        if character in "([{":
            depth += 1
            if depth > MAX_CAS_NESTING_DEPTH:
                raise CalculatorError("cas_limit", limit=MAX_CAS_NESTING_DEPTH)
            unary_run = 0
        elif character in ")]}":
            depth = max(0, depth - 1)
            unary_run = 0
        elif character in "+-−–~√":
            unary_run += 1
            if unary_run > MAX_CAS_NESTING_DEPTH:
                raise CalculatorError("cas_limit", limit=MAX_CAS_NESTING_DEPTH)
        else:
            unary_run = 0
        index += 1


def _parse_with_budget(
    expression: str,
    style: NumberStyle | str,
    *,
    names: Mapping[str, Any] | None,
    assumptions: Mapping[str, Mapping[str, bool]] | None,
    unit_prefixes: bool,
    budget: _OperationBudget,
) -> Any:
    """Parse one expression against an already-created operation budget.

    All parts of a single evaluation — the two sides of an equation, a
    limit/series point beside its expression — must charge the *same* budget;
    otherwise ``1+2+3=1+2+3`` would pass ``max_operations=2`` by spending two
    operations per side. Callers create the budget once and pass it here.
    """
    if len(expression) > MAX_CAS_EXPRESSION_LENGTH:
        raise CalculatorError("cas_limit", limit=MAX_CAS_EXPRESSION_LENGTH)
    _check_symbolic_nesting(expression)
    normalized_style = coerce_style(style)

    def parse_part(source: str) -> Any:
        equations, source = _equation_call_arguments(
            source, normalized_style, names=names, parse_cell=parse_part
        )
        prepared, latex_values = _replace_latex_segments(
            source, names=names, parse_cell=parse_part, style=normalized_style
        )
        prepared, datetime_values = _replace_datetime_literals(prepared, names=names)
        bound_names = dict(names or {})
        bound_names.update(latex_values)
        bound_names.update(datetime_values)
        prepared, bounds = _replace_bound_calls(
            prepared,
            normalized_style,
            names=bound_names,
            assumptions=assumptions,
            parse_cell=parse_part,
        )
        matrix_names = dict(names or {})
        matrix_names.update(bounds)
        prepared, permutations = _replace_permutation_cycles(
            prepared, names=matrix_names
        )
        matrix_names.update(permutations)
        prepared, matrices = _replace_matrix_literals(
            prepared, normalized_style, names=matrix_names, parse_cell=parse_part
        )
        combined_names = dict(names or {})
        combined_names.update(datetime_values)
        combined_names.update(latex_values)
        combined_names.update(equations)
        combined_names.update(matrices)
        combined_names.update(bounds)
        combined_names.update(permutations)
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

    try:
        return parse_part(expression)
    except RecursionError:
        # Keep a defense-in-depth boundary even if a future preprocessor adds
        # recursion not measured by the structural scan above.
        raise CalculatorError("cas_limit", limit=MAX_CAS_NESTING_DEPTH) from None


def _equation_span(
    expression: str, *, allow_nested: bool = False
) -> tuple[int, int] | None:
    """Locate the ``=`` of an equation-like fragment.

    Returns ``(start, position)`` — always ``(0, position)`` — or ``None``
    when the fragment has no ``=`` to split at. ``=`` characters inside
    parentheses belong to a solver-call argument such as
    ``solve(x^2 - 4 = 0)``; they are reported as an error by default and
    accepted (and ignored) with ``allow_nested=True``, which is how the
    session tells ``solve(x = 1)`` apart from a malformed ``(x) = 1``.
    Several top-level ``=``, a comparison operator such as ``<=``, and an
    empty side always raise ``cas_invalid_equation``.
    """
    depth = 0
    position: int | None = None
    nested = 0
    for index, character in enumerate(expression):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "=":
            if (
                (index > 0 and expression[index - 1] in "=!<>")
                or (index + 1 < len(expression) and expression[index + 1] == "=")
                or (position is not None and depth == 0)
            ):
                raise CalculatorError("cas_invalid_equation", position=index)
            if depth:
                nested = index
            else:
                position = index
    if position is None:
        if nested and not allow_nested:
            raise CalculatorError("cas_invalid_equation", position=nested)
        return None
    if not expression[:position].strip() or not expression[position + 1 :].strip():
        raise CalculatorError("cas_invalid_equation", position=position)
    return 0, position


def _split_equation(
    expression: str, *, allow_nested: bool = False
) -> tuple[str, str] | None:
    """Split ``left = right`` at its top-level ``=`` (see :func:`_equation_span`)."""
    span = _equation_span(expression, allow_nested=allow_nested)
    if span is None:
        return None
    return expression[: span[1]].strip(), expression[span[1] + 1 :].strip()


def _valid_name(name: str) -> bool:
    return bool(
        name
        and name[0].isalpha()
        and all(character.isalnum() or character in "_\u0307" for character in name[1:])
    )


# Allow-listed functions whose arguments may name equations, so an ``=``
# inside ``solve(x^2 - 4 = 0)`` is equation syntax rather than a nested
# assignment (which the grammar reserves for whole expressions).
_EQUATION_FUNCTION_NAMES = frozenset({"solve", "solveset", "nonlinsolve", "nsolve"})
# ``name(`` at a word boundary: the head of a direct function call.
_FUNCTION_HEAD_RE = re.compile(r"\b([^\W\d]\w*)\s*\(")
# Number styles whose literal matrices separate cells with ';' (the ','
# character is the decimal mark in these).
_SEMICOLON_CELL_STYLES = frozenset(
    {
        NumberStyle.DECIMAL_COMMA,
        NumberStyle.GROUPED_POINT,
        NumberStyle.GROUPED_COMMA,
    }
)
# Number styles whose function-call arguments are separated with ','.
_COMMA_STYLES = frozenset(
    {
        NumberStyle.DECIMAL_POINT,
        NumberStyle.GROUPED_POINT,
    }
)


def _top_level_equals(source: str) -> int:
    """Index of the first ``=`` outside parentheses, or -1 when there is none."""
    depth = 0
    for index, character in enumerate(source):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "=" and depth == 0:
            return index
    return -1


def _equation_call_arguments(
    source: str,
    style: NumberStyle,
    *,
    names: Mapping[str, Any] | None,
    parse_cell: Callable[[str], Any],
) -> tuple[dict[str, Any], str]:
    """Rewrite ``=``-bearing arguments of solver calls into ``Eq(...)`` values.

    ``solve(x^2 - 4 = 0)`` is the natural way to write an equation, but the
    calculator grammar reserves ``=`` for whole-expression equations and
    assignments, so an ``=`` inside a call is rejected by the tokenizer. Every
    top-level argument of an allow-listed solver call that contains a top-level
    ``=`` is therefore parsed as ``Eq(left, right)`` and bound to a placeholder
    name, exactly like a matrix literal or a bound summation call.

    Returns the placeholder values and the rewritten expression; input without
    such a call is returned unchanged, with an empty placeholder mapping.
    """
    if "=" not in source:
        return {}, source
    # Placeholders must not collide with session variables, user symbols, or
    # text already in the source — the same rule _replace_matrix_literals uses.
    normalized_names = _normalise_names(names)
    lowered_source = source.casefold()
    index = 0
    replacements: dict[str, Any] = {}
    pieces: list[str] = []
    cursor = 0
    search = 0
    while True:
        match = _FUNCTION_HEAD_RE.search(source, search)
        if match is None:
            break
        open_index = match.end() - 1
        close_index = _matching_paren(source, open_index)
        search = match.end()
        name = match.group(1).casefold()
        if close_index is None or name not in _EQUATION_FUNCTION_NAMES:
            continue
        inner = source[open_index + 1 : close_index]
        separator = "," if style in _COMMA_STYLES else ";"
        rewritten: list[str] = []
        for start, end in _split_top_level_spans(inner, separator):
            argument = inner[start:end]
            position = _top_level_equals(argument)
            if position < 0:
                rewritten.append(argument)
                continue
            # ``Eq`` is written with the style's own argument separator, so a
            # decimal-comma session reads ``Eq(l; r)`` and keeps ',' decimal.
            left = argument[:position].strip()
            right = argument[position + 1 :].strip()
            if not left or not right:
                raise CalculatorError(
                    "cas_invalid_equation",
                    position=open_index + 1 + start + position,
                )
            placeholder = f"caseq_{index}"
            while placeholder in normalized_names or placeholder in lowered_source:
                index += 1
                placeholder = f"caseq_{index}"
            index += 1
            equation = parse_cell(f"Eq({left}{separator} {right})")
            replacements[placeholder] = equation
            normalized_names[placeholder] = equation
            rewritten.append(f" {placeholder} ")
        pieces.append(source[cursor : open_index + 1])
        pieces.append(separator.join(rewritten))
        cursor = close_index
        search = close_index
    if not replacements:
        return {}, source
    pieces.append(source[cursor:])
    return replacements, "".join(pieces)


# "f(a, b) := a^2 + b^2" style definitions: a name, a parenthesis parameter
# list, then ":=" and a non-empty body that does not itself start with "=".
_FUNCTION_DEFINITION = re.compile(r"^\s*([^\W\d]\w*)\s*\(([^()]*)\)\s*:=\s*(?!=)(.+)$")

# ``symbols(x y, real=True)`` calls intercepted by SymbolicSession.evaluate.
_SYMBOLS_CALL_RE = re.compile(r"^symbols\s*\((.*)\)\s*$", re.IGNORECASE | re.DOTALL)


def _find_variable(sympy: Any, expression: Any, name: str) -> Any:
    if not isinstance(name, str) or not _valid_name(name):
        raise CalculatorError("cas_invalid_name", name=str(name))
    normalized = _normalize_word(name)
    for symbol in getattr(expression, "free_symbols", set()):
        if _normalize_word(symbol.name) == normalized:
            return symbol
    return sympy.Symbol(normalized)


def _auto_simplify(sympy: Any, expression: Any, *, expand_products: bool = True) -> Any:
    """Canonicalise an expression, optionally keeping its factored shape.

    ``evaluate`` is the generic path every in-session expression takes, so it
    must not silently undo the shape an allow-listed function produced:
    with ``expand_products=False``, ``factor(x^2 - 1)`` stays
    ``(x - 1)*(x + 1)`` instead of being re-expanded, while polynomials that
    are not already a product (such as ``(x + 1)^2``) are still expanded as
    documented. Container results (solution lists, eigenvalue tuples) are
    simplified element-wise — ``simplify`` only accepts SymPy ``Basic``
    values and raises ``AttributeError`` on a list — while SymPy solution
    sets are kept verbatim so their documented rendering stays stable.
    """
    if getattr(expression, "is_Permutation", False):
        # simplify() would mangle Cycle objects into Dicts.
        return expression
    if isinstance(expression, (_datetime, _date, _timedelta)):
        # Dates/durations are already canonical Python values.
        return expression
    if isinstance(expression, str):
        # Display helpers (``to_binary``, ``bytes_to_hex``, ...) return text;
        # sympify would read "0b101" as the number 5 and lose the rendering.
        return expression
    set_type = getattr(sympy, "Set", None)
    if set_type is not None and isinstance(expression, set_type):
        # Solution sets are already complete descriptions; rewriting their
        # members (``2*n*pi + pi`` → ``pi*(2*n + 1)``) would change the
        # documented rendering without changing meaning.
        return expression
    if isinstance(expression, Mapping):
        return {
            _auto_simplify(sympy, key, expand_products=expand_products): (
                _auto_simplify(sympy, value, expand_products=expand_products)
            )
            for key, value in expression.items()
        }
    if isinstance(expression, list):
        return [
            _auto_simplify(sympy, item, expand_products=expand_products)
            for item in expression
        ]
    if isinstance(expression, (tuple, set, frozenset)):
        return type(expression)(
            _auto_simplify(sympy, item, expand_products=expand_products)
            for item in expression
        )
    try:
        if expression.is_polynomial():
            if expand_products or not isinstance(expression, sympy.Mul):
                return sympy.expand(expression)
            # A product of polynomials is already in its most useful form
            # (it may be a factorization); expanding would only lose it.
            return expression
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        return sympy.simplify(expression)
    except _expected_sympy_errors():
        # simplify() assumes a SymPy Basic; sturdier results such as matrices
        # are kept as they are rather than crashing the session.
        return expression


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
    if operation in {"factor", "solve", "analyze"} and isinstance(
        expression, sympy.Basic
    ):
        for power in expression.atoms(sympy.Pow):
            exponent = power.exp
            if exponent.is_Integer and (
                exponent > MAX_CAS_EXPANSION_POWER
                or exponent < -MAX_CAS_EXPANSION_POWER
            ):
                raise CalculatorError("cas_limit", limit=MAX_CAS_EXPANSION_POWER)
    if _expanded_term_estimate(sympy, expression) > MAX_CAS_RESULT_OPERATIONS:
        raise CalculatorError("cas_limit", limit=MAX_CAS_RESULT_OPERATIONS)


def _is_solver_call(source: str) -> bool:
    """True when ``source`` is exactly one allow-listed solver call.

    In-session ``solve(...)``/``nsolve(...)`` calls already solve during
    parsing, so the session must not split an ``=`` in their arguments into
    an assignment, nor hand the resulting list to the equation solver again.
    """
    text = source.strip()
    match = _FUNCTION_HEAD_RE.match(text)
    if match is None or match.group(1).casefold() not in _EQUATION_FUNCTION_NAMES:
        return False
    open_index = text.rindex("(", 0, match.end())
    return _matching_paren(text, open_index) == len(text) - 1


def _solve_expression(
    sympy: Any,
    expression: str,
    style: NumberStyle | str,
    *,
    variables: Sequence[str] | None,
    names: Mapping[str, Any] | None,
    assumptions: Mapping[str, Mapping[str, bool]] | None,
    budget: _OperationBudget,
    unit_prefixes: bool = False,
) -> Any:
    equality = _split_equation(expression, allow_nested=True)
    if equality is None:
        equation = _parse_with_budget(
            expression,
            style,
            names=names,
            assumptions=assumptions,
            unit_prefixes=unit_prefixes,
            budget=budget,
        )
    else:
        left, right = equality
        # Both sides charge the same budget: four additions in
        # ``1+2+3=1+2+3`` must not pass ``max_operations=2`` by spending a
        # fresh limit per side.
        left_expression = _parse_with_budget(
            left,
            style,
            names=names,
            assumptions=assumptions,
            unit_prefixes=unit_prefixes,
            budget=budget,
        )
        right_expression = _parse_with_budget(
            right,
            style,
            names=names,
            assumptions=assumptions,
            unit_prefixes=unit_prefixes,
            budget=budget,
        )
        try:
            equation = sympy.Eq(left_expression, right_expression)
        except _expected_sympy_errors():
            # A container (for example a solution list produced by a nested
            # solver call) is not a valid equation side.
            raise CalculatorError("cas_operation_error", operation="solve") from None
    if isinstance(equation, list):
        # An in-session solver call (``solve(...)``) already produced the
        # solutions while parsing; there is nothing left to solve. Run the
        # expansion guard on its parts so limits still apply.
        for item in equation:
            _guard_expansion(sympy, item, "solve")
        _check_result_size(sympy, equation)
        return equation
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
    except _expected_sympy_errors():
        raise CalculatorError("cas_operation_error", operation="solve") from None
    if len(solve_variables) == 1:
        # ``solve`` returns a finite sample for periodic families and can
        # disagree with the calculator's default (complex) domain; consult
        # the set solver for a complete description.
        result = _complete_solution_set(sympy, equation, solve_variables[0], result)
    _check_result_size(sympy, result)
    return result


def _complete_solution_set(
    sympy: Any, equation: Any, variable: Any, finite_result: Any
) -> Any:
    """Complete or correct a finite ``solve`` sample with ``solveset``.

    The default solution domain is the **complex numbers** — the domain
    ``sympy.solve``, in-session ``solve(...)`` and bare ``equation``
    spellings all share — so ``x^2 + 1 = 0`` reports ``[-i, i]`` and
    ``x^3 = 1`` keeps all three of its roots instead of the single real one
    a real-only pass would leave behind. On top of that, genuinely infinite
    solution families beat finite samples:

    1. ``solveset`` over the complexes: a ``FiniteSet`` is the complete
       finite answer and is rendered as a list; an empty set means the
       equation has no solution in the default domain at all.
    2. Otherwise the real-domain result is consulted: a finite real set
       (``2^x = 3`` → ``log(3)/log(2)``) stays a plain list rather than
       being replaced by the complex family, and a real family
       (``sin(x) = 0`` → ``2*n*pi``) is returned as-is.
    3. Whatever neither domain describes (a ``ConditionSet`` or a
       ``solveset`` failure) falls back to ``solve``'s finite sample:
       ``solveset`` is slower and less reliable, so it only overrides when
       it has something better to say.
    """
    free: Any = getattr(equation, "free_symbols", set())
    if len(free) != 1:
        return finite_result

    def solved(domain: Any) -> Any:
        try:
            return sympy.solveset(equation, variable, domain=domain)
        except _expected_sympy_errors():
            return None

    def is_empty(value: Any) -> bool:
        return value is not None and (
            value is sympy.S.EmptySet or bool(getattr(value, "is_empty", False))
        )

    def is_family(value: Any) -> bool:
        # A complete infinite description: an ImageSet, a Union of them,
        # Reals/Complexes, ... — anything that is neither finite, empty, nor
        # a conditional fallback.
        return (
            value is not None
            and not isinstance(value, (sympy.FiniteSet, sympy.ConditionSet))
            and not is_empty(value)
        )

    complex_set = solved(sympy.S.Complexes)
    if isinstance(complex_set, sympy.FiniteSet):
        # Complete finite answer over the default domain.
        return list(complex_set)
    if is_empty(complex_set):
        # No solutions in the default domain (``2 = 3``, ``sqrt(x) = -1``).
        return []

    real_set = solved(sympy.S.Reals)
    if isinstance(real_set, sympy.FiniteSet):
        # A finite real answer such as ``2^x = 3`` is what the user wants,
        # even when the complex pass describes a family instead.
        return list(real_set)
    if is_family(real_set):
        # Prefer the real family spelling (``{n*pi | n in Z}``) when both
        # domains agree on an infinite solution set.
        return real_set
    if is_family(complex_set):
        # No usable real description (``exp(x) = -1`` has no real root but
        # a complete complex family): the complex family stands.
        return complex_set
    # Condition sets, failures, or an empty real pass with an unusable
    # complex one: keep ``solve``'s sample (possibly []).
    return finite_result


def _cas_solve(sympy: Any, values: Sequence[Any]) -> Any:
    """In-session ``solve(...)`` with the equation solver's own semantics.

    Single-equation calls are completed through
    :func:`_complete_solution_set` so every spelling agrees:
    ``solve(x^2 + 1 = 0)`` reports ``[-i, i]`` and ``solve(sin(x) = 0)`` the
    whole ``n*pi`` family, exactly like the bare ``x^2 + 1 = 0`` and
    ``sin(x) = 0`` equations. Symbol lists, systems, and multi-symbol
    unknowns keep plain ``sympy.solve`` behavior.
    """
    if not values:
        # Bare ``solve()`` is rejected by the registry's arity check; this
        # guard covers direct callers of the solver.
        return []
    result = sympy.solve(*values)
    if any(isinstance(item, dict) for item in result):
        # dict-style system solutions are not equation solution lists.
        return result
    equation = values[0]
    if isinstance(equation, (list, tuple, dict)) or not isinstance(
        equation, sympy.Basic
    ):
        return result
    if len(values) == 1:
        free = sorted(
            getattr(equation, "free_symbols", set()), key=lambda symbol: symbol.name
        )
        if len(free) != 1:
            return result
        variable = free[0]
    elif len(values) == 2 and isinstance(values[1], sympy.Symbol):
        variable = values[1]
    else:
        return result
    return _complete_solution_set(sympy, equation, variable, result)


def _analyse(sympy: Any, expression: Any) -> dict[str, Any]:
    """Build the ``?`` analysis report (calcpy's ``info`` extended).

    Beyond the core simplified/expanded/factored views, the report adds —
    only when they differ or apply — prime factorization for integers,
    a Gaussian-integer factorization for polynomials, periodicity, partial
    fractions and trigonometric simplifications, ``doit()``, and a matrix
    branch (det/trace/inverse/charpoly/eigen/diagonalize-or-jordan, or
    rank/pinv, or norm for vectors). Every extra is best-effort: a failing
    or oversized candidate is simply omitted.
    """
    _guard_expansion(sympy, expression, "analyze")
    symbols = sorted(
        getattr(expression, "free_symbols", set()), key=lambda symbol: symbol.name
    )
    analysis: dict[str, Any] = {
        "expression": expression,
        "simplified": _auto_simplify(sympy, expression),
    }
    if isinstance(expression, str):
        # A display helper's text has no algebraic views: expand/factor/N
        # would sympify "0b101" into the number 5.
        analysis["variables"] = ()
        return analysis
    # Container results (solution lists, eigenvalue tuples) and values the
    # transforms cannot handle simply get no algebraic view of their own; the
    # ``simplified`` entry above always describes them.
    for key, transform in (("expanded", sympy.expand), ("factored", sympy.factor)):
        candidate = _best_effort(transform, expression)
        if candidate is not None:
            analysis[key] = candidate
    analysis["variables"] = tuple(symbols)
    with contextlib.suppress(*_expected_sympy_errors()):
        approximation = sympy.N(expression, 16)
        if approximation != expression:
            analysis["approximation"] = approximation
    if isinstance(expression, sympy.Integer):
        # Mirror calcpy's ``234?`` output: show the prime factorization.
        if abs(int(expression)).bit_length() <= MAX_CAS_FACTORINT_BITS:
            with contextlib.suppress(*_expected_sympy_errors()):
                analysis["factorint"] = sympy.factorint(int(expression))
    elif symbols:
        analysis["derivatives"] = {
            symbol.name: sympy.diff(expression, symbol) for symbol in symbols
        }
        analysis["integrals"] = {
            symbol.name: _integrate_with_fallback(sympy, expression, symbol)
            for symbol in symbols
        }
        if len(symbols) == 1:
            try:
                analysis["solutions"] = sympy.solve(expression, symbols[0])
            except _expected_sympy_errors():
                analysis["solutions"] = []
            try:
                with _suppress_pole_error(sympy):
                    analysis["series"] = sympy.series(expression, symbols[0], 0, 6)
            except _expected_sympy_errors():
                pass
            try:
                period = sympy.periodicity(expression, symbols[0])
                if period is not None:
                    analysis["periodicity"] = period
            except AttributeError:
                # Non-Basic values supplied by embedders may expose symbols
                # without supporting SymPy's substitution protocol.
                pass
            except _expected_sympy_errors():
                pass
        # Optional simplifications, reported only when they change anything
        # (calcpy's info job applies the same rule).
        try:
            if expression.is_polynomial():
                gaussian = sympy.factor(expression, gaussian=True)
                if gaussian != analysis["factored"]:
                    analysis["factored_gaussian"] = gaussian
        except _expected_sympy_errors():
            pass
        for key, candidate in (
            ("apart", _safe_call(sympy.apart, expression)),
            ("trigsimp", _safe_call(sympy.trigsimp, expression)),
            ("expand_trig", _safe_call(sympy.expand_trig, expression)),
        ):
            if candidate is not None and candidate != expression:
                analysis[key] = candidate
        try:
            doit_result = expression.doit()
            if doit_result != expression:
                analysis["doit"] = doit_result
        except _expected_sympy_errors():
            pass
    if isinstance(expression, sympy.MatrixBase):
        _analyse_matrix(sympy, expression, analysis)
    _check_result_size(sympy, analysis)
    return analysis


def _safe_call(function: Callable[..., Any], *arguments: Any) -> Any:
    """Call ``function`` and return None instead of raising (best-effort)."""
    try:
        return function(*arguments)
    except _expected_sympy_errors():
        return None


def _best_effort(transform: Callable[..., Any], value: Any) -> Any:
    """Apply ``transform`` (``None`` when it fails), preserving containers.

    ``sympy.expand``/``sympy.factor`` only accept a single ``Basic`` value, so
    the ``?`` report of a container result (a solution list from
    ``solve(...)``) is built item by item.
    """
    if isinstance(value, Mapping):
        items = {}
        for key, item in value.items():
            transformed_key = _best_effort(transform, key)
            transformed_item = _best_effort(transform, item)
            if transformed_key is None or transformed_item is None:
                return None
            items[transformed_key] = transformed_item
        return items
    if isinstance(value, (list, tuple, set, frozenset)):
        transformed = [_best_effort(transform, item) for item in value]
        if any(item is None for item in transformed):
            return None
        return type(value)(transformed)
    return _safe_call(transform, value)


class _suppress_pole_error:
    """Temporarily swallow ``PoleError`` raised by a series at the point."""

    def __init__(self, sympy: Any) -> None:
        self.sympy = sympy

    def __enter__(self) -> "_suppress_pole_error":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        pole_error = getattr(self.sympy, "PoleError", None)
        return (
            pole_error is not None
            and exc_type is not None
            and issubclass(exc_type, pole_error)
        )


def _analyse_matrix(sympy: Any, expression: Any, analysis: dict[str, Any]) -> None:
    """Add the matrix branch of the ``?`` report in place (det, eigen, ...)."""
    rows, cols = expression.rows, expression.cols
    if rows == cols:
        analysis["det"] = _safe_call(expression.det)
        analysis["trace"] = _safe_call(expression.trace)
        inverse = _safe_call(lambda: expression**-1)
        if inverse is not None:
            analysis["inverse"] = inverse
        # charpoly/eigen decompositions are bounded to small matrices so a
        # 32x32 symbolic matrix cannot make the analysis hang.
        if rows <= 12:
            charpoly = _safe_call(lambda: expression.charpoly().as_expr())
            if charpoly is not None:
                analysis["charpoly"] = charpoly
        if rows <= 10:
            eigenvects = _safe_call(expression.eigenvects)
            if eigenvects is not None:
                analysis["eigenvects"] = eigenvects
            diagonalized = _safe_call(expression.diagonalize)
            if diagonalized is not None:
                analysis["diagonalize"] = diagonalized
            else:
                jordan = _safe_call(expression.jordan_form)
                if jordan is not None:
                    analysis["jordan_form"] = jordan
    elif rows > 1 and cols > 1:
        analysis["rank"] = _safe_call(expression.rank)
        analysis["pinv"] = _safe_call(expression.pinv)
    else:
        norm = _safe_call(expression.norm)
        if norm is not None:
            analysis["norm"] = norm
            normalized = _safe_call(lambda: expression / norm) if norm != 0 else None
            if normalized is not None:
                analysis["normalized"] = normalized
    for key in ("det", "trace", "rank", "pinv", "norm"):
        if analysis.get(key) is None and key in analysis:
            del analysis[key]


@_backend_error_boundary("symbolic operation")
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
    # One budget for the whole operation: the expression, both equation
    # sides, and any limit/series point all draw from the same counter.
    budget = _OperationBudget(limit)
    if normalized_operation == "solve":
        return _solve_expression(
            sympy,
            expression,
            normalized_style,
            variables=variables,
            names=names,
            assumptions=assumptions,
            budget=budget,
            unit_prefixes=unit_prefixes,
        )
    parsed = _parse_with_budget(
        expression,
        normalized_style,
        names=names,
        assumptions=assumptions,
        unit_prefixes=unit_prefixes,
        budget=budget,
    )
    if normalized_operation == "analyze":
        return _analyse(sympy, parsed)
    if isinstance(
        parsed, (_datetime, _date, _timedelta)
    ) and normalized_operation not in {
        "evaluate",
        "simplify",
    }:
        raise CalculatorError("invalid_expression")
    _guard_expansion(sympy, parsed, normalized_operation)
    if normalized_operation in {"evaluate", "simplify"}:
        # ``evaluate`` shows an in-session call's own result, so it keeps the
        # factored shape ``factor(...)`` produced; ``--simplify`` keeps its
        # established fully expanded polynomial form.
        result = _auto_simplify(
            sympy, parsed, expand_products=normalized_operation != "evaluate"
        )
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
            result = _integrate_with_fallback(sympy, parsed, target)
        elif normalized_operation == "limit":
            if direction not in {"+", "-"}:
                raise CalculatorError("cas_invalid_direction")
            point_expression = (
                _parse_with_budget(
                    point,
                    normalized_style,
                    names=names,
                    assumptions=assumptions,
                    unit_prefixes=False,
                    budget=budget,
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
                _parse_with_budget(
                    point,
                    normalized_style,
                    names=names,
                    assumptions=assumptions,
                    unit_prefixes=False,
                    budget=budget,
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
        if isinstance(value, (_datetime, _date, _timedelta)):
            return _format_datetime_value(value)
        if getattr(value, "is_Permutation", False):
            # Cycle/Permutation objects satisfy the Mapping protocol but
            # render in cycle notation, e.g. "(0 1)(2 3)".
            return str(sympy.sstr(value))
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
        except _expected_sympy_errors():
            pass
    return exact


def symbolic_json_result(result: Any, *, precision: int = 15) -> dict[str, Any]:
    """Create JSON-safe output for symbolic values without losing exact text."""
    sympy = _sympy()

    def encode(value: Any) -> Any:
        if isinstance(value, (_datetime, _date, _timedelta)):
            return _format_datetime_value(value)
        if getattr(value, "is_Permutation", False):
            return sympy.sstr(value)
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
        except _expected_sympy_errors():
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
        if type(unit_prefixes) is not bool:
            raise CalculatorError(
                "calculator_input", parameter="unit_prefixes", expected="a boolean"
            )
        self.assumptions = _normalise_assumptions(assumptions)
        self._variables: dict[str, Any] = {}
        self._ans: Any = None
        self._history: list[Any] = []
        self.last_assignment: str | None = None
        # True when the last evaluate() returned a ``?`` report; the session
        # still recorded the underlying value (see ``evaluate``).
        self.last_query: bool = False
        self._unit_prefixes = unit_prefixes

    @property
    def variables(self) -> Mapping[str, Any]:
        """Read-only view of the symbolic values stored in this session."""
        return MappingProxyType(self._variables.copy())

    @property
    def ans(self) -> Any:
        """Most recent successful symbolic result, if any."""
        return self._ans

    @property
    def history(self) -> tuple[Any, ...]:
        """Successful results in order, capped at ``MAX_HISTORY_ENTRIES``.

        ``_1`` is the oldest retained result and ``_`` the newest; results
        older than the cap are dropped as new ones arrive.
        """
        return tuple(self._history)

    def save_to(self, path: Any) -> Any:
        """Persist variables, assumptions, ``ans``, and history as JSON.

        Values round-trip through the allow-listed encoding in
        :mod:`faridasadov_calculator.persistence` (no pickle, no eval);
        unsupported value types raise instead of being dropped.
        """
        from .persistence import save_session

        return save_session(self, path)

    def load_from(self, path: Any) -> None:
        """Restore a symbolic session previously written with :meth:`save_to`."""
        from .persistence import load_session

        load_session(self, path)

    def reset(self) -> None:
        """Clear symbolic variables and the previous result."""
        self._variables.clear()
        self._ans = None
        self._history.clear()
        self.last_assignment = None
        self.last_query = False

    def _scope(self) -> dict[str, Any]:
        scope = self._variables.copy()
        if self._ans is not None:
            scope["ans"] = self._ans
        for index, value in enumerate(self._history, start=1):
            scope[f"_{index}"] = value
        if self._history:
            scope["_"] = self._history[-1]
        return scope

    def _record(self, result: Any) -> None:
        """Record a successful result as ``ans`` and in the history.

        History is bounded to ``MAX_HISTORY_ENTRIES`` so it can never grow
        past the session-file collection limit: the oldest entry is dropped
        instead of making the eventual save fail.
        """
        self._ans = result
        self._history.append(result)
        if len(self._history) > MAX_HISTORY_ENTRIES:
            del self._history[: len(self._history) - MAX_HISTORY_ENTRIES]

    def delete(self, name: str) -> Any:
        """Remove a symbolic session variable (or ``ans``), returning its value."""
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
        if name in _CAS_RESERVED_NAMES:
            raise CalculatorError("cas_reserved_name", name=name)
        parameters: list[str] = []
        if parameters_raw.strip():
            for text in parameters_raw.split(","):
                text = text.strip()
                if not _valid_name(text):
                    raise CalculatorError("cas_invalid_name", name=text)
                parameter = _normalize_word(text)
                if parameter in _CAS_RESERVED_NAMES:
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
        self._record(function)
        self.last_assignment = name
        return function

    def _define_symbols(self, source: str) -> Any:
        """Handle ``symbols(x y, real=True)`` (calcpy-style, session-only).

        Names are space- or comma-separated identifiers; keyword arguments
        set SymPy assumptions (``real=True``, ``integer=False``, ...). The
        created symbols replace same-named free symbols in stored values,
        ``ans``, and history — calcpy's uniform-assumption behavior — and
        are stored as session variables so later expressions pick the new
        assumptions up. Bound ``Lambda`` parameters are left alone.
        """
        match = _SYMBOLS_CALL_RE.match(source.strip())
        if match is None:
            raise CalculatorError("cas_invalid_name", name=source.strip())
        separator = (
            ";"
            if self.style
            in (
                NumberStyle.DECIMAL_COMMA,
                NumberStyle.GROUPED_POINT,
                NumberStyle.GROUPED_COMMA,
            )
            else ","
        )
        names_list: list[str] = []
        properties: dict[str, bool] = {}
        for part in _split_top_level(match.group(1), separator):
            text = part.strip()
            if not text:
                continue
            if "=" in text:
                key, _, value = text.partition("=")
                property_name = _normalize_word(key.strip())
                flag = value.strip().casefold()
                if property_name not in _ALLOWED_ASSUMPTIONS or flag not in {
                    "true",
                    "false",
                }:
                    raise CalculatorError("cas_invalid_assumptions")
                properties[property_name] = flag == "true"
                continue
            for token in text.split():
                if not _valid_name(token):
                    raise CalculatorError("cas_invalid_name", name=token)
                normalized = _normalize_word(token)
                if normalized not in names_list:
                    names_list.append(normalized)
        if not names_list:
            raise CalculatorError("cas_invalid_name", name="")
        sympy = _sympy()
        assumption_map = {key: dict(value) for key, value in self.assumptions.items()}
        created: dict[str, Any] = {}
        for name in names_list:
            if name in _CAS_RESERVED_NAMES:
                raise CalculatorError("cas_reserved_name", name=name)
            merged = dict(assumption_map.get(name, {}))
            merged.update(properties)
            try:
                created[name] = sympy.Symbol(name, **merged)
            except (TypeError, ValueError):
                raise CalculatorError("cas_invalid_assumptions") from None
            assumption_map[name] = merged
        self.assumptions = assumption_map

        def replaced(value: Any) -> Any:
            if not isinstance(value, sympy.Basic):
                return value
            skip: set[str] = set()
            if isinstance(value, sympy.Lambda):
                skip = {symbol.name for symbol in value.variables}
            substitutions = {
                old: created[old.name]
                for old in value.free_symbols
                if old.name in created and old.name not in skip
            }
            return value.subs(substitutions) if substitutions else value

        for key in list(self._variables):
            self._variables[key] = replaced(self._variables[key])
        self._ans = replaced(self._ans)
        self._history = [replaced(value) for value in self._history]
        for name, symbol in created.items():
            self._variables[name] = symbol
        result: Any = (
            created[names_list[0]]
            if len(names_list) == 1
            else tuple(created[name] for name in names_list)
        )
        self._record(result)
        return result

    @_backend_error_boundary("session expression")
    def evaluate(
        self, expression: str, *, max_operations: int = MAX_CAS_OPERATIONS
    ) -> Any:
        """Evaluate a symbolic expression, assignment, equation, or ``?`` query.

        A trailing ``?`` changes only what is *returned*: the session
        records exactly what the input without ``?`` would record — the
        evaluated value for expressions, the assigned value for
        ``name = expr``, the solutions for equations — and returns an
        :func:`_analyse` report about that value instead. The report itself
        never enters ``ans`` or history, so ``ans + 1`` keeps working after
        ``42?`` in both numeric and CAS sessions, and ``last_query`` marks
        that the returned value is a report.
        """
        _check_length(expression)
        self.last_assignment = None
        self.last_query = False
        # Session statements: ``del name`` and ``who`` (see CalculatorSession).
        statement = expression.strip()
        words = statement.split()
        if (
            words
            and _normalize_word(words[0]) == "del"
            and len(words) == 2
            and (_valid_name(words[1]) or _normalize_word(words[1]) == "ans")
        ):
            return self.delete(words[1])
        if _normalize_word(statement) in {"who", "who_ls"}:
            listed = sorted(set(self._variables) - {"ans"})
            if self._ans is not None:
                listed.append("ans")
            return ", ".join(listed)
        query = expression.rstrip().endswith("?")
        source = expression.rstrip()[:-1].rstrip() if query else expression
        if not source.strip():
            raise CalculatorError("empty_expression")
        names = self._scope()
        if ":=" in source:
            return self._define_function(source, max_operations=max_operations)
        if _SYMBOLS_CALL_RE.match(source.strip()):
            return self._define_symbols(source)
        if source.strip().startswith("\\") and "$" not in source:
            # Bare LaTeX input (no $...$ delimiters): convert textually and
            # let the normal safe grammar parse the result.
            with contextlib.suppress(CalculatorError):
                source = _latex_to_expression(source.strip(), self.style)
        if query:
            # ``?`` never changes what the session records: an assignment
            # still assigns, an equation still solves, and a plain
            # expression records the same canonical value the non-query
            # path would — only the returned value becomes a report.
            equality = _split_equation(source, allow_nested=True)
            if equality is not None and equality[0].startswith("_"):
                # History names (_12) are read-only session references.
                raise CalculatorError(
                    "cas_reserved_name", name=_normalize_word(equality[0])
                )
            if equality is not None and _valid_name(equality[0]):
                name = _normalize_word(equality[0])
                if name in _CAS_RESERVED_NAMES:
                    raise CalculatorError("cas_reserved_name", name=name)
                value = parse_symbolic(
                    equality[1],
                    self.style,
                    names=names,
                    assumptions=self.assumptions,
                    max_operations=max_operations,
                    unit_prefixes=self._unit_prefixes,
                )
                self._variables[name] = value
                self._record(value)
                self.last_assignment = name
                self.last_query = True
                return _analyse(_sympy(), value)
            if equality is not None:
                solutions = symbolic_operation(
                    source,
                    "solve",
                    self.style,
                    names=names,
                    assumptions=self.assumptions,
                    max_operations=max_operations,
                    unit_prefixes=self._unit_prefixes,
                )
                self._record(solutions)
                self.last_query = True
                return _analyse(_sympy(), solutions)
            parsed = parse_symbolic(
                source,
                self.style,
                names=names,
                assumptions=self.assumptions,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
            report = _analyse(_sympy(), parsed)
            # Record the value the non-query ``evaluate`` path records
            # (its canonical, non-expanding form), not the report dict.
            self._record(_auto_simplify(_sympy(), parsed, expand_products=False))
            self.last_query = True
            return report
        elif _is_solver_call(source):
            # ``solve(x^2 - 4 = 0)``: the parser solves the equation argument
            # itself, so the session only has to guard and record the result.
            result = symbolic_operation(
                source,
                "evaluate",
                self.style,
                names=names,
                assumptions=self.assumptions,
                max_operations=max_operations,
                unit_prefixes=self._unit_prefixes,
            )
        else:
            equality = _split_equation(source, allow_nested=True)
            if equality is not None and equality[0].startswith("_"):
                # History names (_12) are read-only session references.
                raise CalculatorError(
                    "cas_reserved_name", name=_normalize_word(equality[0])
                )
            if equality is not None and _valid_name(equality[0]):
                name = _normalize_word(equality[0])
                if name in _CAS_RESERVED_NAMES:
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
                self._record(result)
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
        self._record(result)
        return result


# Public alias emphasizing that this is a safe expression evaluator, not Python eval.
evaluate_symbolic = symbolic_operation
