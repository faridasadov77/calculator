"""Opt-in binary64 complex arithmetic using the standard expression grammar."""

import cmath
import operator
from typing import Callable

from .errors import CalculatorError
from .evaluator import _parse_expression, _validate_operation_limit
from .functions import DEFAULT_MAX_OPERATIONS
from .number import NumberStyle

_BINARY: dict[str, Callable[[complex, complex], complex]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "*u": operator.mul,  # grouped implicit products with size/prefix constants
    "/": operator.truediv,
    "**": operator.pow,
}
_UNARY: dict[str, Callable[[complex], complex]] = {
    "u+": operator.pos,
    "u-": operator.neg,
    "sqrt": cmath.sqrt,
    "exp": cmath.exp,
    "ln": cmath.log,
    "log": cmath.log10,
    "sin": cmath.sin,
    "cos": cmath.cos,
    "tan": cmath.tan,
    "asin": cmath.asin,
    "acos": cmath.acos,
    "atan": cmath.atan,
    "abs": lambda z: complex(abs(z)),
}


def _apply_complex(token: str, stack: list[complex]) -> complex:
    try:
        if token in _BINARY:
            right = stack.pop()
            return _BINARY[token](stack.pop(), right)
        if token in _UNARY:
            return _UNARY[token](stack.pop())
    except ZeroDivisionError:
        raise CalculatorError("division_zero") from None
    except OverflowError:
        raise CalculatorError("overflow") from None
    except ValueError:
        raise CalculatorError("domain") from None
    raise CalculatorError("complex_unsupported", name=token.split("#", 1)[0])


def evaluate_complex(
    expression: str,
    style: NumberStyle | str = NumberStyle.DECIMAL_POINT,
    *,
    max_operations: int | None = DEFAULT_MAX_OPERATIONS,
    unit_prefixes: bool = False,
) -> complex:
    """Evaluate with imaginary unit ``i`` and principal branches (radians).

    Supports arithmetic and the unary functions listed above. Real-only
    functions, modulo, and the calculator's contextual percentage are not
    defined in this mode. The real and Decimal APIs are unchanged.

    ``unit_prefixes=True`` additionally enables the engineering prefixes
    ``k``, ``M``, ``G``, ``m``, ``u``/``µ``/``μ``, ``n`` and ``p`` (for
    example ``2k*i`` is 2000i); the size abbreviations ``KB``..``TB`` are
    always available.
    """
    _validate_operation_limit(max_operations)
    rpn = _parse_expression(
        expression,
        style,
        names={"i": 0},
        symbols=frozenset({"i"}),
        unit_prefixes=unit_prefixes,
    )
    stack: list[complex] = []
    operations = 0
    for token in rpn:
        if not isinstance(token, str):
            value = complex(float(token))
            if value == 0 and token != 0:
                raise CalculatorError("underflow")
        elif token == "i":
            value = 1j
        else:
            operations += 1
            if max_operations is not None and operations > max_operations:
                raise CalculatorError("resource_limit", limit=max_operations)
            value = _apply_complex(token, stack)
        if not cmath.isfinite(value):
            raise CalculatorError("overflow")
        # Normalize signed zero, in particular for real-axis branch cuts.
        stack.append(complex(value.real or 0.0, value.imag or 0.0))
    return stack[0]
