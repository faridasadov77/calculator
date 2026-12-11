"""Public calculator API and executable entry point."""

from ._version import __version__
from .cli import main, parse_style, run
from .complex_numbers import evaluate_complex
from .core import (
    CONSTANTS,
    FUNCTIONS,
    MAX_EXPRESSION_LENGTH,
    MAX_FACTORIAL,
    OPERATORS,
    AngleUnit,
    CalculatorSession,
    Token,
    TokenType,
    eval_rpn,
    evaluate_display,
    evaluate_expression,
    evaluate_for_display,
    to_rpn,
    tokenize,
)
from .errors import AmbiguousNumberError, CalculatorError
from .number import MAX_DECIMAL_PRECISION, NumberStyle, parse_number
from .symbolic import simplify_polynomial
from .units import convert_units

__all__ = [
    "AngleUnit",
    "AmbiguousNumberError",
    "CONSTANTS",
    "CalculatorError",
    "CalculatorSession",
    "FUNCTIONS",
    "MAX_DECIMAL_PRECISION",
    "MAX_EXPRESSION_LENGTH",
    "MAX_FACTORIAL",
    "NumberStyle",
    "OPERATORS",
    "Token",
    "TokenType",
    "__version__",
    "convert_units",
    "eval_rpn",
    "evaluate_complex",
    "evaluate_display",
    "evaluate_expression",
    "evaluate_for_display",
    "main",
    "parse_number",
    "parse_style",
    "run",
    "to_rpn",
    "simplify_polynomial",
    "tokenize",
]
