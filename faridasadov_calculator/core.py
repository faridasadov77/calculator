"""Expression tokenization, parsing and evaluation.

This module is kept as a backward-compatible facade. The implementation lives in
:mod:`faridasadov_calculator.tokenizer`, :mod:`faridasadov_calculator.evaluator`,
and :mod:`faridasadov_calculator.functions`.
"""

import math as math
import operator as operator
import sys as sys
import unicodedata as unicodedata
from contextvars import ContextVar as ContextVar
from dataclasses import (
    dataclass as dataclass,
)
from dataclasses import (
    field as field,
)
from decimal import (
    ROUND_CEILING as ROUND_CEILING,
)
from decimal import (
    ROUND_DOWN as ROUND_DOWN,
)
from decimal import (
    ROUND_FLOOR as ROUND_FLOOR,
)
from decimal import (
    ROUND_HALF_EVEN as ROUND_HALF_EVEN,
)
from decimal import (
    Context as Context,
)
from decimal import (
    Decimal as Decimal,
)
from decimal import (
    DivisionByZero as DecimalDivisionByZero,
)
from decimal import (
    InvalidOperation as InvalidOperation,
)
from decimal import (
    Overflow as DecimalOverflow,
)
from decimal import (
    Underflow as DecimalUnderflow,
)
from decimal import (
    localcontext as localcontext,
)
from enum import Enum as Enum
from functools import lru_cache as lru_cache
from types import MappingProxyType as MappingProxyType
from typing import (
    Callable as Callable,
)
from typing import (
    Mapping as Mapping,
)
from typing import (
    NoReturn as NoReturn,
)
from typing import (
    cast as cast,
)

from .errors import (
    AmbiguousNumberError as AmbiguousNumberError,
)
from .errors import (
    CalculatorError as CalculatorError,
)
from .evaluator import (
    _PRECEDENCE as _PRECEDENCE,
)
from .evaluator import (
    CalculatorSession as CalculatorSession,
)
from .evaluator import (
    _eval_display_rpn as _eval_display_rpn,
)
from .evaluator import (
    _eval_rpn as _eval_rpn,
)
from .evaluator import (
    _parse_expression as _parse_expression,
)
from .evaluator import describe_number as describe_number
from .evaluator import (
    eval_rpn as eval_rpn,
)
from .evaluator import evaluate_display as evaluate_display
from .evaluator import (
    evaluate_expression as evaluate_expression,
)
from .evaluator import (
    evaluate_for_display as evaluate_for_display,
)
from .evaluator import format_integer_bases as format_integer_bases
from .evaluator import (
    to_rpn as to_rpn,
)
from .functions import (
    _ACTIVE_DECIMAL_CONTEXT as _ACTIVE_DECIMAL_CONTEXT,
)
from .functions import (
    _CONSTANTS as _CONSTANTS,
)
from .functions import (
    _FUNCTION_ARITIES as _FUNCTION_ARITIES,
)
from .functions import (
    _FUNCTIONS as _FUNCTIONS,
)
from .functions import (
    _INVERSE_TRIG_NAMES as _INVERSE_TRIG_NAMES,
)
from .functions import (
    _MATH_CBRT as _MATH_CBRT,
)
from .functions import (
    _MIN_NORMAL as _MIN_NORMAL,
)
from .functions import (
    _OPERATORS as _OPERATORS,
)
from .functions import (
    _TRIG_NAMES as _TRIG_NAMES,
)
from .functions import (
    CONSTANTS as CONSTANTS,
)
from .functions import (
    FUNCTIONS as FUNCTIONS,
)
from .functions import (
    MAX_EXACT_TRIG_MULTIPLE as MAX_EXACT_TRIG_MULTIPLE,
)
from .functions import (
    MAX_FACTORIAL as MAX_FACTORIAL,
)
from .functions import (
    OPERATORS as OPERATORS,
)
from .functions import (
    AngleUnit as AngleUnit,
)
from .functions import (
    _abs as _abs,
)
from .functions import (
    _acos as _acos,
)
from .functions import (
    _add as _add,
)
from .functions import (
    _apply_function as _apply_function,
)
from .functions import (
    _asin as _asin,
)
from .functions import (
    _atan as _atan,
)
from .functions import (
    _atan2 as _atan2,
)
from .functions import (
    _bitwise_and as _bitwise_and,
)
from .functions import (
    _bitwise_not as _bitwise_not,
)
from .functions import (
    _bitwise_or as _bitwise_or,
)
from .functions import (
    _bytes_to_hex as _bytes_to_hex,
)
from .functions import (
    _cbrt as _cbrt,
)
from .functions import (
    _ceil as _ceil,
)
from .functions import (
    _check_angle as _check_angle,
)
from .functions import (
    _check_decimal_result as _check_decimal_result,
)
from .functions import (
    _check_function_arity as _check_function_arity,
)
from .functions import (
    _check_power as _check_power,
)
from .functions import (
    _checked as _checked,
)
from .functions import (
    _coerce_angle_unit as _coerce_angle_unit,
)
from .functions import (
    _constant_value as _constant_value,
)
from .functions import (
    _context_for_precision as _context_for_precision,
)
from .functions import (
    _cos as _cos,
)
from .functions import (
    _decimal_atan as _decimal_atan,
)
from .functions import (
    _decimal_context as _decimal_context,
)
from .functions import (
    _decimal_e as _decimal_e,
)
from .functions import (
    _decimal_pi as _decimal_pi,
)
from .functions import (
    _decimal_trig_pair as _decimal_trig_pair,
)
from .functions import (
    _degrees_to_radians as _degrees_to_radians,
)
from .functions import (
    _display_trig as _display_trig,
)
from .functions import (
    _divide as _divide,
)
from .functions import (
    _exp as _exp,
)
from .functions import (
    _factorial as _factorial,
)
from .functions import (
    _floor as _floor,
)
from .functions import (
    _function_token as _function_token,
)
from .functions import (
    _hypot as _hypot,
)
from .functions import (
    _int_division as _int_division,
)
from .functions import (
    _is_normal_float as _is_normal_float,
)
from .functions import (
    _left_shift as _left_shift,
)
from .functions import (
    _ln as _ln,
)
from .functions import (
    _log as _log,
)
from .functions import (
    _log2 as _log2,
)
from .functions import (
    _log_base as _log_base,
)
from .functions import (
    _max as _max,
)
from .functions import (
    _mean as _mean,
)
from .functions import (
    _median as _median,
)
from .functions import (
    _min as _min,
)
from .functions import (
    _modulo as _modulo,
)
from .functions import (
    _multiply as _multiply,
)
from .functions import (
    _named_value as _named_value,
)
from .functions import (
    _ncr as _ncr,
)
from .functions import (
    _npr as _npr,
)
from .functions import (
    _number_token_value as _number_token_value,
)
from .functions import (
    _popcount as _popcount,
)
from .functions import (
    _radians_to_degrees as _radians_to_degrees,
)
from .functions import (
    _raise_domain_error as _raise_domain_error,
)
from .functions import (
    _raise_ln_negative as _raise_ln_negative,
)
from .functions import (
    _raise_log_negative as _raise_log_negative,
)
from .functions import (
    _raise_sqrt_negative as _raise_sqrt_negative,
)
from .functions import (
    _right_shift as _right_shift,
)
from .functions import (
    _round as _round,
)
from .functions import (
    _sin as _sin,
)
from .functions import (
    _sqrt as _sqrt,
)
from .functions import (
    _stdev as _stdev,
)
from .functions import (
    _sub as _sub,
)
from .functions import (
    _tan as _tan,
)
from .functions import (
    _to_binary as _to_binary,
)
from .functions import (
    _to_decimal as _to_decimal,
)
from .functions import (
    _to_hex as _to_hex,
)
from .functions import (
    _to_int as _to_int,
)
from .functions import (
    _to_octal as _to_octal,
)
from .functions import (
    _to_signed as _to_signed,
)
from .functions import (
    _trailing_zeros as _trailing_zeros,
)
from .functions import (
    _trunc as _trunc,
)
from .functions import (
    _twos_complement as _twos_complement,
)
from .functions import (
    _variance as _variance,
)
from .functions import (
    _xor as _xor,
)
from .number import (
    DECIMAL_CONTEXT as DECIMAL_CONTEXT,
)
from .number import (
    MAX_DECIMAL_PRECISION as MAX_DECIMAL_PRECISION,
)
from .number import (
    NAN_INF_RE as NAN_INF_RE,
)
from .number import (
    NumberStyle as NumberStyle,
)
from .number import (
    _normalize_decimal_digits as _normalize_decimal_digits,
)
from .number import (
    check_literal_style as check_literal_style,
)
from .number import (
    coerce_style as coerce_style,
)
from .number import (
    parse_number as parse_number,
)
from .number import (
    validate_precision as validate_precision,
)
from .tokenizer import (
    _OPERATOR_ALIASES as _OPERATOR_ALIASES,
)
from .tokenizer import (
    MAX_EXPRESSION_LENGTH as MAX_EXPRESSION_LENGTH,
)
from .tokenizer import (
    Token as Token,
)
from .tokenizer import (
    TokenType as TokenType,
)
from .tokenizer import (
    _check_length as _check_length,
)
from .tokenizer import (
    _normalize_word as _normalize_word,
)
from .tokenizer import (
    _relocate as _relocate,
)
from .tokenizer import (
    _validate_tokens as _validate_tokens,
)
from .tokenizer import (
    insert_implicit_multiplication as insert_implicit_multiplication,
)
from .tokenizer import (
    tokenize as tokenize,
)

__all__ = [
    "AmbiguousNumberError",
    "AngleUnit",
    "CONSTANTS",
    "CalculatorError",
    "CalculatorSession",
    "Callable",
    "Context",
    "ContextVar",
    "DECIMAL_CONTEXT",
    "Decimal",
    "DecimalDivisionByZero",
    "DecimalOverflow",
    "DecimalUnderflow",
    "Enum",
    "FUNCTIONS",
    "InvalidOperation",
    "MAX_DECIMAL_PRECISION",
    "MAX_EXACT_TRIG_MULTIPLE",
    "MAX_EXPRESSION_LENGTH",
    "MAX_FACTORIAL",
    "Mapping",
    "MappingProxyType",
    "NAN_INF_RE",
    "NoReturn",
    "NumberStyle",
    "OPERATORS",
    "ROUND_CEILING",
    "ROUND_DOWN",
    "ROUND_FLOOR",
    "ROUND_HALF_EVEN",
    "Token",
    "TokenType",
    "cast",
    "check_literal_style",
    "coerce_style",
    "dataclass",
    "eval_rpn",
    "evaluate_display",
    "format_integer_bases",
    "describe_number",
    "evaluate_expression",
    "evaluate_for_display",
    "field",
    "insert_implicit_multiplication",
    "localcontext",
    "lru_cache",
    "math",
    "operator",
    "parse_number",
    "sys",
    "to_rpn",
    "tokenize",
    "unicodedata",
    "validate_precision",
]

# Re-export any remaining names (including incidental imports) for completeness.
from . import evaluator as _evaluator
from . import functions as _functions
from . import tokenizer as _tokenizer

for _module in (_functions, _tokenizer, _evaluator):
    for _name, _value in vars(_module).items():
        if _name.startswith("__"):
            continue
        globals().setdefault(_name, _value)

del _evaluator, _functions, _module, _name, _tokenizer, _value
