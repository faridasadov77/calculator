"""Public calculator API and executable entry point."""

from calculator_cli import main, parse_style
from calculator_core import (
    FUNCTIONS,
    OPERATORS,
    Token,
    TokenType,
    eval_rpn,
    evaluate_expression,
    to_rpn,
    tokenize,
)
from calculator_core import (
    _validate_tokens as _validate_tokens,
)
from calculator_locale import AmbiguousNumberError, NumberStyle, parse_number

__all__ = [
    "AmbiguousNumberError",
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

if __name__ == "__main__":
    main()
