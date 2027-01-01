"""Local session persistence and configuration (offline, no pickle).

Session state is written as JSON with an explicit, allow-listed encoding
for every supported value type. Loading rebuilds values through the same
safe constructors — nothing is ever evaluated as Python code, and unknown
tags are rejected. This mirrors calcpy's variable autostore while staying
strictly local and eval-free.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import math
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from .errors import CalculatorError
from .functions import DISPLAY_FUNCTIONS, MAX_PERMUTATION_DEGREE, AngleUnit
from .number import NumberStyle, coerce_style, validate_precision
from .tokenizer import _is_valid_variable_name

SESSION_FORMAT = 1
MAX_SESSION_FILE_SIZE = 5 * 1024 * 1024
MAX_CONFIG_FILE_SIZE = 1024 * 1024
MAX_SESSION_JSON_DEPTH = 64
MAX_SESSION_COLLECTION_ITEMS = 10_000
MAX_SESSION_JSON_NODES = 100_000
MAX_SESSION_MATRIX_DIMENSION = 128
# History is one serialized collection, so a session keeps at most this many
# recent results in memory: without the cap a long-lived session grew its
# ``_history`` without bound and then failed to save at exit against the
# collection limit above (dropping the whole file instead of old entries).
MAX_HISTORY_ENTRIES = MAX_SESSION_COLLECTION_ITEMS
_MAX_SYMBOLIC_FLOAT_PRECISION = 16_384
_SESSION_NAME_RE = re.compile(r"^[^\W\d]\w*$", re.UNICODE)
# Rebuilding a value calls allow-listed SymPy constructors, which evaluate
# eagerly. The session-file size, node and collection caps bound bytes and
# shapes, not CPU or memory, so a crafted value could otherwise ask for
# ``factorial(1000000)`` and stall the loader before any evaluation starts.
# Reconstruction therefore enforces the same kind of arity, argument-size and
# expensive-argument limits the CAS parser applies.
_MAX_SYMBOLIC_ARGUMENT_ARITY = 4
_MAX_SYMBOLIC_INTEGER_ARGUMENT_BITS = 4_096
_MAX_SYMBOLIC_POWER_EXPONENT = 10_000
_SYMBOLIC_FUNCTION_ARGUMENT_LIMITS = {
    # Mirrors the CAS parser's factorial/gamma/combinatorial guards.
    "beta": 10_001,
    "factorial": 10_000,
    "fibonacci": 80_000,
    "gamma": 10_001,
    "zeta": 10_000,
}

_SYMBOLIC_ASSUMPTIONS = frozenset(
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

_SYMBOLIC_FUNCTIONS = frozenset(
    {
        "Abs",
        "acos",
        "acosh",
        "arg",
        "asin",
        "asinh",
        "atan",
        "atan2",
        "atanh",
        "beta",
        "ceiling",
        "conjugate",
        "cos",
        "cosh",
        "exp",
        "factorial",
        "fibonacci",
        "floor",
        "gamma",
        "im",
        "log",
        "re",
        "sign",
        "sin",
        "sinh",
        "tan",
        "tanh",
        "zeta",
    }
)

_ATOM_TEXT = {
    "Infinity": "oo",
    "NegativeInfinity": "-oo",
    "NaN": "nan",
    "Exp1": "E",
    "ImaginaryUnit": "I",
    "Pi": "pi",
    "ComplexInfinity": "zoo",
    "BooleanTrue": "true",
    "BooleanFalse": "false",
}

# Relational classes SymPy spells longhand (``Eq`` is an alias of
# ``Equality``); only these six are session-encodable.
_RELATIONAL_TYPES = {
    "Equality": "Eq",
    "Unequality": "Ne",
    "StrictLessThan": "Lt",
    "LessThan": "Le",
    "StrictGreaterThan": "Gt",
    "GreaterThan": "Ge",
}


def _unsupported() -> CalculatorError:
    return CalculatorError(
        "calculator_input",
        parameter="session file",
        expected="a supported session value",
    )


def _invalid_session(expected: str = "a valid session document") -> CalculatorError:
    return CalculatorError(
        "calculator_input", parameter="session file", expected=expected
    )


def _validate_json_tree(
    data: Any,
    *,
    parameter: str = "session file",
    allow_non_string_keys: bool = False,
) -> None:
    """Reject oversized or excessively nested decoded JSON without recursion.

    ``decode_symbolic_value`` also accepts in-memory payloads, where legacy
    symbol assumption maps may contain keys that the decoder intentionally
    filters. Files parsed from JSON keep the stricter string-key rule.
    """

    def invalid(expected: str) -> CalculatorError:
        return CalculatorError(
            "calculator_input", parameter=parameter, expected=expected
        )

    pending: list[tuple[Any, int]] = [(data, 1)]
    nodes = 0
    while pending:
        value, depth = pending.pop()
        nodes += 1
        if nodes > MAX_SESSION_JSON_NODES:
            raise invalid(f"at most {MAX_SESSION_JSON_NODES} JSON values")
        if depth > MAX_SESSION_JSON_DEPTH:
            raise invalid(f"JSON nested no deeper than {MAX_SESSION_JSON_DEPTH}")
        if isinstance(value, dict):
            if len(value) > MAX_SESSION_COLLECTION_ITEMS:
                raise invalid(
                    f"collections of at most {MAX_SESSION_COLLECTION_ITEMS} items"
                )
            for key, item in value.items():
                if not allow_non_string_keys and not isinstance(key, str):
                    raise invalid("string object keys")
                pending.append((item, depth + 1))
        elif isinstance(value, list):
            if len(value) > MAX_SESSION_COLLECTION_ITEMS:
                raise invalid(
                    f"collections of at most {MAX_SESSION_COLLECTION_ITEMS} items"
                )
            pending.extend((item, depth + 1) for item in value)
        elif value is None or type(value) in {str, bool, int, float}:
            if isinstance(value, float) and not math.isfinite(value):
                raise invalid("finite JSON numbers")
        else:
            raise invalid("JSON-compatible values")


def _parse_json_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"invalid JSON numeric constant: {value}")


def _read_json_file(path: Path, *, max_bytes: int, parameter: str) -> Any:
    """Read one bounded UTF-8 JSON document, rejecting deep and non-finite data."""
    try:
        with path.open("rb") as source:
            raw = source.read(max_bytes + 1)
    except (OSError, ValueError):
        raise CalculatorError(
            "calculator_input", parameter=parameter, expected="readable JSON"
        ) from None
    if len(raw) > max_bytes:
        raise CalculatorError(
            "calculator_input",
            parameter=parameter,
            expected=f"at most {max_bytes} bytes",
        )
    try:
        text = raw.decode("utf-8")
        data = json.loads(
            text, parse_float=_parse_json_float, parse_constant=_reject_json_constant
        )
        _validate_json_tree(data, parameter=parameter)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise CalculatorError(
            "calculator_input", parameter=parameter, expected="readable JSON"
        ) from None
    return data


def _validate_serialized_size(text: str, *, max_bytes: int, parameter: str) -> None:
    if len(text.encode("utf-8")) > max_bytes:
        raise CalculatorError(
            "calculator_input",
            parameter=parameter,
            expected=f"at most {max_bytes} bytes",
        )


def _atomic_write_text(target: Path, text: str) -> None:
    """Durably write text beside ``target`` and atomically replace it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary = output.name
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, target)
        temporary = None
        if os.name != "nt":
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        if temporary is not None:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary)


def _sympy() -> Any:
    import sympy

    return sympy


# ---------------------------------------------------------------------------
# Symbolic value encoding
# ---------------------------------------------------------------------------


def encode_symbolic_value(value: Any) -> Any:
    """Encode a SymPy (or date) value as JSON-safe data.

    Only allow-listed constructors are represented; anything else raises
    ``calculator_input`` instead of being silently dropped.
    """
    if isinstance(value, bool):
        return {"bool": value}
    if isinstance(value, int):
        return {"int": str(value)}
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise _unsupported()
        return {"decimal": str(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _unsupported()
        return {"float_num": repr(value)}
    if isinstance(value, str):
        return {"str": value}
    if isinstance(value, datetime):
        return {"datetime": value.isoformat()}
    if isinstance(value, timedelta):
        return {"timedelta": str(value.total_seconds())}
    if isinstance(value, list):
        return {"list": [encode_symbolic_value(item) for item in value]}
    if isinstance(value, tuple):
        return {"tuple": [encode_symbolic_value(item) for item in value]}
    if isinstance(value, (set, frozenset)):
        return {
            "set": [
                encode_symbolic_value(item)
                for item in sorted(value, key=lambda item: str(item))
            ]
        }
    if isinstance(value, dict):
        return {
            "dict": [
                [encode_symbolic_value(key), encode_symbolic_value(item)]
                for key, item in value.items()
            ]
        }
    sympy = _sympy()
    if getattr(value, "is_Permutation", False):
        return {"permutation": value.cyclic_form}
    if isinstance(value, sympy.Integer):
        return {"int": str(int(value))}
    if isinstance(value, sympy.Rational):
        return {"rational": [str(value.p), str(value.q)]}
    if isinstance(value, sympy.Float):
        return _encode_symbolic_float(value)
    if isinstance(value, sympy.Symbol):
        assumptions = {
            key: atom for key, atom in value.assumptions0.items() if atom is not None
        }
        return {"symbol": [value.name, assumptions]}
    if isinstance(value, sympy.MatrixBase):
        return {
            "matrix": [
                [encode_symbolic_value(value[row, col]) for col in range(value.cols)]
                for row in range(value.rows)
            ]
        }
    if isinstance(value, sympy.Lambda):
        return {
            "lambda": {
                "params": [symbol.name for symbol in value.variables],
                "body": encode_symbolic_value(value.expr),
            }
        }
    if isinstance(value, sympy.MatrixSymbol):
        return {"matrix_symbol": [value.name, int(value.rows), int(value.cols)]}
    if value is sympy.S.true or value is sympy.S.false:
        return {"atom": "true" if value is sympy.S.true else "false"}
    type_name = type(value).__name__
    if type_name in _RELATIONAL_TYPES:
        # ``Eq``/``Ne``/... are supported session results (``eq(x, 1)``) but
        # are not numbers, functions, or sets; encode them type-specifically
        # so a round-trip rebuilds the same relation. SymPy spells them
        # longhand (``Eq`` is an alias of ``Equality``), so the class name
        # selects the allow-listed tag.
        return {
            "relational": [
                type_name,
                encode_symbolic_value(value.lhs),
                encode_symbolic_value(value.rhs),
            ]
        }
    if isinstance(value, sympy.Set):
        # SymPy sets must keep their type: a session that stored
        # ``sin(x) = 0``'s ``Union(ImageSet(...), ...)`` has to reload the
        # same set, not a Python ``set`` of its parts.
        if value is sympy.S.EmptySet:
            return {"empty_set": None}
        if value is sympy.S.Integers:
            return {"integers": None}
        if value is sympy.S.Reals:
            return {"reals": None}
        if value is sympy.S.Complexes:
            return {"complexes": None}
        if isinstance(value, sympy.FiniteSet):
            return {
                "finite_set": [
                    encode_symbolic_value(item)
                    for item in sorted(value, key=lambda item: str(item))
                ]
            }
        if isinstance(value, sympy.Union):
            return {"union": [encode_symbolic_value(item) for item in value.args]}
        if isinstance(value, sympy.ImageSet):
            return {"image_set": [encode_symbolic_value(item) for item in value.args]}
        if isinstance(value, sympy.ConditionSet):
            return {
                "condition_set": [encode_symbolic_value(item) for item in value.args]
            }
        if isinstance(value, sympy.Interval):
            return {
                "interval": [
                    encode_symbolic_value(value.start),
                    encode_symbolic_value(value.end),
                    bool(value.left_open),
                    bool(value.right_open),
                ]
            }
        raise _unsupported()
    type_name = type(value).__name__
    if type_name in {"Add", "Mul", "Pow"}:
        return {
            "op": type_name,
            "args": [encode_symbolic_value(arg) for arg in value.args],
        }
    if isinstance(value, sympy.Function) and (
        type_name in _SYMBOLIC_FUNCTIONS or type_name in DISPLAY_FUNCTIONS
    ):
        return {
            "func": type_name,
            "args": [encode_symbolic_value(arg) for arg in value.args],
        }
    if isinstance(value, sympy.Basic) and value.is_number:
        return {"atom": _ATOM_TEXT.get(type_name, str(value))}
    raise _unsupported()


def _encode_symbolic_float(value: Any) -> dict[str, Any]:
    """Encode a ``Float`` so that reloading rebuilds the identical number.

    ``str(value)`` carries only the decimal preview, so reloading it at the
    stored precision can change the low bits: ``Float(1/3, 30)`` and
    ``Float("1.2345...", 100)`` both came back as different floats, and the
    legacy decoder read the stored bit count as a *digit* count. The exact
    ``_mpf_`` quadruple (sign, mantissa, exponent, bit count) plus the bit
    precision round-trips bit for bit, including zero.
    """
    mpf = getattr(value, "_mpf_", None)
    precision = getattr(value, "_prec", None)
    if (
        isinstance(mpf, tuple)
        and len(mpf) == 4
        and all(type(part) is int for part in mpf)
        and type(precision) is int
        and 2 <= precision <= _MAX_SYMBOLIC_FLOAT_PRECISION
    ):
        return {"float": [precision, *mpf]}
    # A float this codec cannot describe (or one past the supported bit
    # precision) fails the save instead of writing an unloadable file.
    raise _unsupported()


def _decode_symbolic_float_bits(payload: list[Any]) -> Any:
    """Rebuild a ``Float`` from a stored precision and ``_mpf_`` quadruple."""
    precision, sign, mantissa, exponent, bits = payload
    if (
        not 2 <= precision <= _MAX_SYMBOLIC_FLOAT_PRECISION
        or sign not in (0, 1)
        or mantissa < 0
        or bits < 0
        or bits > precision
        or (mantissa == 0) != (bits == 0)
        or (sign == 1 and mantissa == 0)
    ):
        raise _unsupported()
    sympy = _sympy()
    if mantissa == 0:
        # ``Float((0, 0, 0, 0))`` collapses to ``S.Zero``; a stored float zero
        # keeps its type and precision through the numeric constructor.
        return sympy.Float(0, precision=precision)
    # The fields are the raw MPF quadruple, so this rebuilds the exact value:
    # SymPy keeps an accepted tuple unchanged and rejects malformed ones.
    return sympy.Float((sign, mantissa, exponent, bits), precision=precision)


def decode_symbolic_value(data: Any) -> Any:
    """Rebuild a value written by :func:`encode_symbolic_value` safely."""
    _validate_json_tree(data, allow_non_string_keys=True)
    try:
        return _decode(data, {})
    except CalculatorError:
        raise
    except Exception:  # noqa: BLE001 - any failure means an unusable value
        # SymPy reports malformed arguments through many unrelated exception
        # types (``AttributeError`` from ``is_Number`` on a list, ``KeyError``
        # from internal caches, ``TypeError`` from a wrong arity, ...). A
        # stored value that cannot be rebuilt is a malformed input, never an
        # internal error, so every backend failure becomes one stable code.
        raise _unsupported() from None


def _checked_arguments(sympy: Any, name: str, args: list[Any]) -> None:
    """Reject argument shapes that would make reconstruction expensive or fatal.

    A decoded argument must be something SymPy can consume (a ``Basic`` or a
    plain Python scalar). Containers of a different kind are malformed input,
    not symbolic values, and callers must see a calculator error rather than
    whatever attribute error SymPy happens to raise for them.
    """
    if len(args) > _MAX_SYMBOLIC_ARGUMENT_ARITY:
        raise _unsupported()
    limit = _SYMBOLIC_FUNCTION_ARGUMENT_LIMITS.get(name)
    for argument in args:
        # The encoder only ever nests symbolic expressions and numbers inside
        # a function node, so anything that is not an ``Expr`` (a set, a
        # matrix, or a plain list from a hand-edited file) is malformed.
        if not isinstance(argument, sympy.Expr):
            raise _unsupported()
        if not getattr(argument, "is_Integer", False):
            continue
        value = int(argument)
        if abs(value).bit_length() > _MAX_SYMBOLIC_INTEGER_ARGUMENT_BITS:
            raise _unsupported()
        if limit is not None and value > limit:
            raise _unsupported()
    if name == "Pow" and len(args) >= 2:
        exponent = args[1]
        if getattr(exponent, "is_Integer", False) and (
            abs(int(exponent)) > _MAX_SYMBOLIC_POWER_EXPONENT
        ):
            raise _unsupported()


def _decode_integer_text(value: Any) -> int:
    if (
        not isinstance(value, str)
        or re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value) is None
    ):
        raise _unsupported()
    return int(value)


def _decode(data: Any, local_symbols: dict[str, Any]) -> Any:
    if not isinstance(data, dict):
        raise _unsupported()
    if "op" in data or "func" in data:
        if set(data) not in ({"op", "args"}, {"func", "args"}):
            raise _unsupported()
        encoded_args = data["args"]
        if not isinstance(encoded_args, list):
            raise _unsupported()
        args = [_decode(item, local_symbols) for item in encoded_args]
        sympy = _sympy()
        if "op" in data:
            if not isinstance(data["op"], str):
                raise _unsupported()
            constructors = {"Add": sympy.Add, "Mul": sympy.Mul, "Pow": sympy.Pow}
            constructor = constructors.get(data["op"])
            if constructor is None:
                raise _unsupported()
            if not args:
                raise _unsupported()
            _checked_arguments(sympy, data["op"], args)
            return constructor(*args)
        name = data["func"]
        if not isinstance(name, str):
            raise _unsupported()
        if name in DISPLAY_FUNCTIONS:
            # Bit-formatting helpers are unevaluated SymPy nodes with no
            # attribute of their own; only the allow-listed names exist.
            _checked_arguments(sympy, name, args)
            return sympy.Function(name)(*args)
        if name not in _SYMBOLIC_FUNCTIONS:
            raise _unsupported()
        _checked_arguments(sympy, name, args)
        return getattr(sympy, name)(*args)
    if len(data) != 1:
        raise _unsupported()
    ((tag, payload),) = data.items()
    if tag == "bool":
        if type(payload) is not bool:
            raise _unsupported()
        return payload
    if tag == "int":
        return _sympy().Integer(_decode_integer_text(payload))
    if tag == "decimal":
        if not isinstance(payload, str):
            raise _unsupported()
        decimal_value = Decimal(payload)
        if not decimal_value.is_finite():
            raise _unsupported()
        return decimal_value
    if tag == "float_num":
        if not isinstance(payload, str):
            raise _unsupported()
        float_value = float(payload)
        if not math.isfinite(float_value):
            raise _unsupported()
        return float_value
    if tag == "str":
        if not isinstance(payload, str):
            raise _unsupported()
        return payload
    if tag == "datetime":
        if not isinstance(payload, str):
            raise _unsupported()
        return datetime.fromisoformat(payload)
    if tag == "timedelta":
        if not isinstance(payload, str):
            raise _unsupported()
        seconds = float(payload)
        if not math.isfinite(seconds):
            raise _unsupported()
        return timedelta(seconds=seconds)
    if tag in {"list", "tuple", "set"}:
        if not isinstance(payload, list):
            raise _unsupported()
        values = [_decode(item, local_symbols) for item in payload]
        if tag == "list":
            return values
        if tag == "tuple":
            return tuple(values)
        return set(values)
    if tag == "dict":
        if not isinstance(payload, list):
            raise _unsupported()
        decoded_mapping = {}
        for pair in payload:
            if not isinstance(pair, list) or len(pair) != 2:
                raise _unsupported()
            key = _decode(pair[0], local_symbols)
            value = _decode(pair[1], local_symbols)
            decoded_mapping[key] = value
        return decoded_mapping
    if tag == "rational":
        if (
            not isinstance(payload, list)
            or len(payload) != 2
            or any(not isinstance(part, str) for part in payload)
        ):
            raise _unsupported()
        numerator, denominator = (_decode_integer_text(part) for part in payload)
        if denominator == 0:
            raise _unsupported()
        return _sympy().Rational(numerator, denominator)
    if tag == "float":
        if not isinstance(payload, list):
            raise _unsupported()
        if len(payload) == 5 and all(type(part) is int for part in payload):
            return _decode_symbolic_float_bits(payload)
        if (
            len(payload) != 2
            or not isinstance(payload[0], str)
            or isinstance(payload[1], bool)
            or not isinstance(payload[1], int)
            or not 2 <= payload[1] <= _MAX_SYMBOLIC_FLOAT_PRECISION
        ):
            raise _unsupported()
        # ``precision`` is a *bit* count here, matching what the encoder
        # stored; the positional argument would be read as decimal digits.
        value = _sympy().Float(payload[0], precision=payload[1])
        if value.is_finite is not True:
            raise _unsupported()
        return value
    if tag == "symbol":
        if (
            not isinstance(payload, list)
            or len(payload) != 2
            or not isinstance(payload[0], str)
            or not payload[0]
            or not isinstance(payload[1], dict)
        ):
            raise _unsupported()
        name, raw_assumptions = payload
        if name in local_symbols:
            return local_symbols[name]
        assumptions = {
            key: flag
            for key, flag in raw_assumptions.items()
            if isinstance(key, str) and type(flag) is bool
        }
        return _sympy().Symbol(name, **assumptions)
    if tag == "matrix":
        if not isinstance(payload, list) or len(payload) > MAX_SESSION_MATRIX_DIMENSION:
            raise _unsupported()
        if any(not isinstance(row, list) for row in payload):
            raise _unsupported()
        if any(len(row) > MAX_SESSION_MATRIX_DIMENSION for row in payload):
            raise _unsupported()
        if payload and any(len(row) != len(payload[0]) for row in payload):
            raise _unsupported()
        sympy = _sympy()
        rows = [[_decode(cell, local_symbols) for cell in row] for row in payload]
        return sympy.ImmutableMatrix(rows) if rows else sympy.ImmutableMatrix([])
    if tag == "lambda":
        if not isinstance(payload, dict) or set(payload) != {"params", "body"}:
            raise _unsupported()
        params = payload["params"]
        if (
            not isinstance(params, list)
            or len(params) > MAX_SESSION_COLLECTION_ITEMS
            or any(not isinstance(name, str) or not name for name in params)
            or len(set(params)) != len(params)
        ):
            raise _unsupported()
        sympy = _sympy()
        symbols = {name: sympy.Symbol(name) for name in params}
        body = _decode(payload["body"], symbols)
        return sympy.Lambda(tuple(symbols[name] for name in params), body)
    if tag == "matrix_symbol":
        if (
            not isinstance(payload, list)
            or len(payload) != 3
            or not isinstance(payload[0], str)
            or not payload[0]
            or any(
                isinstance(size, bool) or not isinstance(size, int)
                for size in payload[1:]
            )
            or any(
                not 1 <= size <= MAX_SESSION_MATRIX_DIMENSION for size in payload[1:]
            )
        ):
            raise _unsupported()
        name, rows, cols = payload
        return _sympy().MatrixSymbol(name, rows, cols)
    if tag == "permutation":
        if not isinstance(payload, list):
            raise _unsupported()
        permutation_type = importlib.import_module("sympy.combinatorics").Permutation
        permutation_result: Any | None = None
        for cycle in payload:
            if not isinstance(cycle, list) or any(
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 0
                or value >= MAX_PERMUTATION_DEGREE
                for value in cycle
            ):
                raise _unsupported()
            piece = permutation_type(*cycle)
            permutation_result = (
                piece if permutation_result is None else permutation_result * piece
            )
        return (
            permutation_result
            if permutation_result is not None
            else permutation_type(0)
        )
    if tag == "atom":
        if not isinstance(payload, str):
            raise _unsupported()
        sympy = _sympy()
        atoms = {
            "oo": sympy.oo,
            "-oo": sympy.S.NegativeInfinity,
            "nan": sympy.S.NaN,
            "zoo": sympy.S.ComplexInfinity,
            "E": sympy.E,
            "I": sympy.I,
            "pi": sympy.pi,
            "true": sympy.S.true,
            "false": sympy.S.false,
        }
        if payload not in atoms:
            raise _unsupported()
        return atoms[payload]
    if tag == "relational":
        if (
            not isinstance(payload, list)
            or len(payload) != 3
            or not isinstance(payload[0], str)
            or payload[0] not in _RELATIONAL_TYPES
        ):
            raise _unsupported()
        sympy = _sympy()
        left = _decode(payload[1], local_symbols)
        right = _decode(payload[2], local_symbols)
        return getattr(sympy, _RELATIONAL_TYPES[payload[0]])(left, right)
    if tag in {"empty_set", "integers", "reals", "complexes"}:
        if payload is not None:
            raise _unsupported()
        sympy = _sympy()
        singletons = {
            "empty_set": sympy.S.EmptySet,
            "integers": sympy.S.Integers,
            "reals": sympy.S.Reals,
            "complexes": sympy.S.Complexes,
        }
        return singletons[tag]
    if tag in {"finite_set", "union", "image_set", "condition_set"}:
        if not isinstance(payload, list):
            raise _unsupported()
        # The encoder never writes empty collections: an empty result is
        # always the ``empty_set`` singleton instead.
        if not payload or len(payload) > MAX_SESSION_COLLECTION_ITEMS:
            raise _unsupported()
        items = [_decode(item, local_symbols) for item in payload]
        sympy = _sympy()
        if tag == "finite_set":
            return sympy.FiniteSet(*items)
        if tag == "union":
            return sympy.Union(*items)
        if tag == "image_set":
            if len(items) < 2 or not isinstance(items[0], sympy.Lambda):
                raise _unsupported()
            # ``solveset`` binds its family parameter with a ``Dummy``
            # (printed ``_n``). The encoder stores only the name, so rebuild
            # the parameter as a Dummy: a plain Symbol sorts differently
            # inside products and would render the documented
            # ``{2*n*pi | n in Z}`` as ``{2*pi*n | n in Z}`` after a reload.
            lam = items[0]
            mapping = {
                var: sympy.Dummy(var.name, **var.assumptions0) for var in lam.variables
            }
            rebuilt = sympy.Lambda(
                tuple(mapping[var] for var in lam.variables),
                lam.expr.xreplace(mapping),
            )
            return sympy.ImageSet(rebuilt, *items[1:])
        if not isinstance(items[0], (sympy.Symbol, tuple)):
            raise _unsupported()
        return sympy.ConditionSet(*items)
    if tag == "interval":
        if (
            not isinstance(payload, list)
            or len(payload) != 4
            or type(payload[2]) is not bool
            or type(payload[3]) is not bool
        ):
            raise _unsupported()
        start = _decode(payload[0], local_symbols)
        end = _decode(payload[1], local_symbols)
        return _sympy().Interval(start, end, payload[2], payload[3])
    raise _unsupported()


# ---------------------------------------------------------------------------
# Session files
# ---------------------------------------------------------------------------


def _encode_numeric_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise _unsupported()
        return {"decimal": str(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _unsupported()
        return {"float_num": repr(value)}
    if isinstance(value, str):
        return {"str": value}
    raise _unsupported()


def session_to_data(session: Any) -> dict[str, Any]:
    """Serialize a CalculatorSession or SymbolicSession to JSON-safe data."""
    if hasattr(session, "assumptions"):  # SymbolicSession
        return {
            "format": SESSION_FORMAT,
            "kind": "symbolic",
            "style": session.style.value,
            "unit_prefixes": session._unit_prefixes,
            "assumptions": {
                name: dict(values) for name, values in session.assumptions.items()
            },
            "variables": {
                name: encode_symbolic_value(value)
                for name, value in session._variables.items()
            },
            "ans": (
                encode_symbolic_value(session._ans)
                if session._ans is not None
                else None
            ),
            "history": [encode_symbolic_value(value) for value in session._history],
        }
    return {
        "format": SESSION_FORMAT,
        "kind": "numeric",
        "style": session.style.value,
        "precision": session.precision,
        "angle_unit": session.angle_unit.value,
        "bit_width": session.bit_width,
        "unit_prefixes": session._unit_prefixes,
        "variables": {
            name: _encode_numeric_value(value)
            for name, value in session._variables.items()
        },
        "ans": (
            _encode_numeric_value(session._ans) if session._ans is not None else None
        ),
        "history": [_encode_numeric_value(value) for value in session._history],
    }


def save_session(session: Any, path: str | os.PathLike[str]) -> Path:
    """Atomically write session state to ``path`` as JSON."""
    target = Path(path)
    data = session_to_data(session)
    _validate_json_tree(data)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    _validate_serialized_size(
        text, max_bytes=MAX_SESSION_FILE_SIZE, parameter="session file"
    )
    _atomic_write_text(target, text)
    return target


def _validated_session_settings(
    session: Any, data: Mapping[str, Any], overrides: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Validate persisted settings and any explicit CLI setting overrides."""
    symbolic = hasattr(session, "assumptions")
    allowed = {"style", "unit_prefixes"}
    if not symbolic:
        allowed |= {"precision", "angle_unit", "bit_width"}
    settings: dict[str, Any] = {
        "style": session.style,
        "unit_prefixes": session._unit_prefixes,
    }
    if not symbolic:
        settings.update(
            precision=session.precision,
            angle_unit=session.angle_unit,
            bit_width=session.bit_width,
        )
    for key in allowed:
        if key in data:
            settings[key] = data[key]
    if overrides is not None:
        if not isinstance(overrides, Mapping) or any(
            key not in allowed for key in overrides
        ):
            raise _invalid_session("known session setting overrides")
        settings.update(overrides)

    raw_style = settings["style"]
    if not isinstance(raw_style, (str, NumberStyle)):
        raise _invalid_session("a valid number style")
    try:
        settings["style"] = coerce_style(raw_style)
    except CalculatorError:
        raise _invalid_session("a valid number style") from None
    if type(settings["unit_prefixes"]) is not bool:
        raise _invalid_session("a boolean unit_prefixes setting")
    if not symbolic:
        try:
            settings["precision"] = validate_precision(settings["precision"])
        except CalculatorError:
            raise _invalid_session("precision from 2 through 1000 or null") from None
        angle_unit = settings["angle_unit"]
        if not isinstance(angle_unit, (str, AngleUnit)):
            raise _invalid_session("angle_unit radians or degrees")
        try:
            settings["angle_unit"] = AngleUnit(angle_unit)
        except (TypeError, ValueError):
            raise _invalid_session("angle_unit radians or degrees") from None
        width = settings["bit_width"]
        if (
            isinstance(width, bool)
            or not isinstance(width, int)
            or not 1 <= width <= 64
        ):
            raise _invalid_session("bit_width from 1 through 64")
    return settings


def _is_valid_assumption_name(name: Any) -> bool:
    """Assumption keys may use CAS symbol names (including underscores)."""
    return isinstance(name, str) and _SESSION_NAME_RE.fullmatch(name) is not None


def _validated_mapping(
    data: Any,
    *,
    expected: str,
    name_validator: Callable[[Any], bool] = _is_valid_variable_name,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _invalid_session(expected)
    if any(not name_validator(name) for name in data):
        raise _invalid_session("valid non-reserved variable names")
    return data


def _validated_history(data: Any) -> list[Any]:
    if not isinstance(data, list):
        raise _invalid_session("a history array")
    if len(data) > MAX_SESSION_COLLECTION_ITEMS:
        raise _invalid_session(
            f"at most {MAX_SESSION_COLLECTION_ITEMS} history entries"
        )
    return data


def load_session_data(
    session: Any,
    data: dict[str, Any],
    *,
    settings_overrides: Mapping[str, Any] | None = None,
) -> None:
    """Restore state written by :func:`session_to_data`.

    Values, collection shapes, and settings are decoded into temporary state
    before the session is cleared, so malformed input is failure-atomic.
    ``settings_overrides`` is intended for explicit CLI settings that must
    take precedence over values stored in a session file.
    """
    if not isinstance(data, dict):
        raise _invalid_session("a JSON object")
    _validate_json_tree(data)
    if type(data.get("format")) is not int or data.get("format") != SESSION_FORMAT:
        raise _invalid_session("format 1")
    symbolic = hasattr(session, "assumptions")
    expected_kind = "symbolic" if symbolic else "numeric"
    allowed_fields = (
        {
            "format",
            "kind",
            "style",
            "unit_prefixes",
            "assumptions",
            "variables",
            "ans",
            "history",
        }
        if symbolic
        else {
            "format",
            "kind",
            "style",
            "precision",
            "angle_unit",
            "bit_width",
            "unit_prefixes",
            "variables",
            "ans",
            "history",
        }
    )
    if any(key not in allowed_fields for key in data):
        raise _invalid_session("known session fields")
    if data.get("kind") != expected_kind:
        raise _invalid_session(f"a {expected_kind} session")
    try:
        settings = _validated_session_settings(session, data, settings_overrides)
        raw_variables = _validated_mapping(
            data.get("variables", {}), expected="a variables object"
        )
        raw_history = _validated_history(data.get("history", []))
        if symbolic:
            raw_assumptions = _validated_mapping(
                data.get("assumptions", {}),
                expected="an assumptions object",
                name_validator=_is_valid_assumption_name,
            )
            assumptions: dict[str, dict[str, bool]] = {}
            for name, values in raw_assumptions.items():
                if not isinstance(values, dict) or any(
                    key not in _SYMBOLIC_ASSUMPTIONS or type(flag) is not bool
                    for key, flag in values.items()
                ):
                    raise _invalid_session("valid boolean symbol assumptions")
                assumptions[name] = dict(values)
            variables = {
                name: decode_symbolic_value(value)
                for name, value in raw_variables.items()
            }
            raw_ans = data.get("ans")
            ans = decode_symbolic_value(raw_ans) if raw_ans is not None else None
            history = [decode_symbolic_value(value) for value in raw_history]
        else:
            variables = {
                name: _decode_numeric_value(value)
                for name, value in raw_variables.items()
            }
            raw_ans = data.get("ans")
            ans = _decode_numeric_value(raw_ans) if raw_ans is not None else None
            history = [_decode_numeric_value(value) for value in raw_history]
    except CalculatorError:
        raise
    except (
        ArithmeticError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
    ):
        raise _invalid_session() from None

    session.reset()
    session.style = settings["style"]
    session._unit_prefixes = settings["unit_prefixes"]
    if symbolic:
        session.assumptions = assumptions
    else:
        session.precision = settings["precision"]
        session.angle_unit = settings["angle_unit"]
        session.set_bit_width(settings["bit_width"])
    session._variables = variables
    session._ans = ans
    session._history = history


def _decode_numeric_value(data: Any) -> Any:
    if not isinstance(data, dict) or len(data) != 1:
        raise _unsupported()
    ((tag, payload),) = data.items()
    try:
        if tag == "decimal":
            if not isinstance(payload, str):
                raise _unsupported()
            decimal_value = Decimal(payload)
            if not decimal_value.is_finite():
                raise _unsupported()
            return decimal_value
        if tag == "float_num":
            if not isinstance(payload, str):
                raise _unsupported()
            float_value = float(payload)
            if not math.isfinite(float_value):
                raise _unsupported()
            return float_value
        if tag == "str":
            if not isinstance(payload, str):
                raise _unsupported()
            return payload
    except (ArithmeticError, TypeError, ValueError):
        raise _unsupported() from None
    raise _unsupported()


def load_session(
    session: Any,
    path: str | os.PathLike[str],
    *,
    settings_overrides: Mapping[str, Any] | None = None,
) -> None:
    """Load session state from a bounded JSON file written by :func:`save_session`."""
    target = Path(path)
    data = _read_json_file(
        target, max_bytes=MAX_SESSION_FILE_SIZE, parameter="session file"
    )
    if not isinstance(data, dict):
        raise _invalid_session("a JSON object")
    load_session_data(session, data, settings_overrides=settings_overrides)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CalculatorConfig:
    """Persisted calculator defaults (style, precision, mode, language)."""

    style: str | None = None
    precision: int | None = None
    angle_unit: str = "radians"
    bit_width: int = 32
    unit_prefixes: bool = False
    cas: bool = False
    language: str | None = None
    bases: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def default_config_path() -> Path:
    """``$XDG_CONFIG_HOME/calculator/config.json`` (or ``~/.config/...``)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "calculator" / "config.json"


_CONFIG_FIELDS = frozenset(
    {
        "style",
        "precision",
        "angle_unit",
        "bit_width",
        "unit_prefixes",
        "cas",
        "language",
        "bases",
    }
)


def _config_from_data(data: Any) -> CalculatorConfig:
    """Validate a config object and retain unknown keys for forward compatibility."""
    if not isinstance(data, dict):
        raise CalculatorError(
            "calculator_input", parameter="config file", expected="a JSON object"
        )
    _validate_json_tree(data, parameter="config file")
    extra = {key: value for key, value in data.items() if key not in _CONFIG_FIELDS}

    style = data.get("style")
    if style is not None:
        if type(style) is not str:
            raise CalculatorError(
                "calculator_input",
                parameter="style",
                expected="a valid number style or null",
            )
        try:
            coerce_style(style)
        except CalculatorError:
            raise CalculatorError(
                "calculator_input",
                parameter="style",
                expected="a valid number style or null",
            ) from None

    precision = data.get("precision")
    if precision is not None and type(precision) is not int:
        raise CalculatorError(
            "calculator_input",
            parameter="precision",
            expected="an integer 2..1000 or null",
        )
    try:
        precision = validate_precision(precision)
    except CalculatorError:
        raise CalculatorError(
            "calculator_input",
            parameter="precision",
            expected="an integer 2..1000 or null",
        ) from None

    bit_width = data.get("bit_width", 32)
    if type(bit_width) is not int or not 1 <= bit_width <= 64:
        raise CalculatorError(
            "calculator_input", parameter="bit_width", expected="an integer 1..64"
        )
    angle_unit = data.get("angle_unit", "radians")
    if type(angle_unit) is not str or angle_unit not in {"radians", "degrees"}:
        raise CalculatorError(
            "calculator_input",
            parameter="angle_unit",
            expected="radians or degrees",
        )
    language = data.get("language")
    if language is not None and (
        type(language) is not str or language not in {"tr", "en"}
    ):
        raise CalculatorError(
            "calculator_input", parameter="language", expected="tr or en"
        )

    booleans: dict[str, bool] = {}
    for key in ("unit_prefixes", "cas", "bases"):
        flag = data.get(key, False)
        if type(flag) is not bool:
            raise CalculatorError(
                "calculator_input", parameter=key, expected="a JSON boolean"
            )
        booleans[key] = flag
    return CalculatorConfig(
        style=style,
        precision=precision,
        angle_unit=angle_unit,
        bit_width=bit_width,
        unit_prefixes=booleans["unit_prefixes"],
        cas=booleans["cas"],
        language=language,
        bases=booleans["bases"],
        extra=extra,
    )


def load_config(path: str | os.PathLike[str] | None = None) -> CalculatorConfig:
    """Load configuration from ``path`` (default path when omitted).

    A missing file yields defaults. Unknown keys are preserved in ``extra``
    for forward compatibility; incorrectly typed or invalid values raise
    ``calculator_input``.
    """
    target = Path(path) if path is not None else default_config_path()
    if not target.exists():
        return CalculatorConfig()
    data = _read_json_file(
        target, max_bytes=MAX_CONFIG_FILE_SIZE, parameter="config file"
    )
    return _config_from_data(data)


def save_config(
    config: CalculatorConfig, path: str | os.PathLike[str] | None = None
) -> Path:
    """Validate and atomically write ``config`` to the selected path."""
    if not isinstance(config, CalculatorConfig):
        raise CalculatorError(
            "calculator_input", parameter="config", expected="a CalculatorConfig"
        )
    if type(config.extra) is not dict or any(
        not isinstance(key, str) or key in _CONFIG_FIELDS for key in config.extra
    ):
        raise CalculatorError(
            "calculator_input",
            parameter="extra",
            expected="unknown string-keyed config fields",
        )
    data = {
        "style": config.style,
        "precision": config.precision,
        "angle_unit": config.angle_unit,
        "bit_width": config.bit_width,
        "unit_prefixes": config.unit_prefixes,
        "cas": config.cas,
        "language": config.language,
        "bases": config.bases,
        **config.extra,
    }
    validated = _config_from_data(data)
    serialized = {
        "style": validated.style,
        "precision": validated.precision,
        "angle_unit": validated.angle_unit,
        "bit_width": validated.bit_width,
        "unit_prefixes": validated.unit_prefixes,
        "cas": validated.cas,
        "language": validated.language,
        "bases": validated.bases,
        **validated.extra,
    }
    text = json.dumps(serialized, ensure_ascii=False, indent=1)
    _validate_serialized_size(
        text, max_bytes=MAX_CONFIG_FILE_SIZE, parameter="config file"
    )
    target = Path(path) if path is not None else default_config_path()
    _atomic_write_text(target, text)
    return target
