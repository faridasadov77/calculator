"""Public calculator API and executable entry point."""

from .cli import main, parse_style
from .core import (
    CONSTANTS,
    FUNCTIONS,
    OPERATORS,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    to_rpn,
    tokenize,
)
from .errors import AmbiguousNumberError, CalculatorError
from .number import NumberStyle, parse_number

__version__ = "0.2.0"

__all__ = [
    "AmbiguousNumberError",
    "CONSTANTS",
    "CalculatorError",
    "FUNCTIONS",
    "NumberStyle",
    "OPERATORS",
    "Token",
    "TokenType",
    "eval_rpn",
    "evaluate_expression",
    "main",
    "parse_number",
    "parse_style",
    "to_rpn",
    "tokenize",
]
