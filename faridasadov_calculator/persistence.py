"""Local session persistence and configuration (offline, no pickle).

Session state is written as JSON with an explicit, allow-listed encoding
for every supported value type. Loading rebuilds values through the same
safe constructors — nothing is ever evaluated as Python code, and unknown
tags are rejected. This mirrors calcpy's variable autostore while staying
strictly local and eval-free.
"""

from __future__ import annotations

import importlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .errors import CalculatorError
from .number import validate_precision

SESSION_FORMAT = 1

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
    "Pi": "pi",
}


def _unsupported() -> CalculatorError:
    return CalculatorError(
        "calculator_input",
        parameter="value",
        expected="a supported session value",
    )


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
        return {"decimal": str(value)}
    if isinstance(value, float):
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
        return {"float": [str(value), int(getattr(value, "_prec", 53))]}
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
    if isinstance(value, sympy.Set):
        return {"set": [encode_symbolic_value(item) for item in value.args]}
    type_name = type(value).__name__
    if type_name in {"Add", "Mul", "Pow"}:
        return {
            "op": type_name,
            "args": [encode_symbolic_value(arg) for arg in value.args],
        }
    if isinstance(value, sympy.Function) and type_name in _SYMBOLIC_FUNCTIONS:
        return {
            "func": type_name,
            "args": [encode_symbolic_value(arg) for arg in value.args],
        }
    if isinstance(value, sympy.Basic) and value.is_number:
        return {"atom": _ATOM_TEXT.get(type_name, str(value))}
    raise _unsupported()


def decode_symbolic_value(data: Any) -> Any:
    """Rebuild a value written by :func:`encode_symbolic_value` safely."""
    return _decode(data, {})


def _decode(data: Any, local_symbols: dict[str, Any]) -> Any:
    if not isinstance(data, dict):
        raise _unsupported()
    if "op" in data or "func" in data:
        if set(data) != {"op", "args"} and set(data) != {"func", "args"}:
            raise _unsupported()
        args = [_decode(item, local_symbols) for item in data["args"]]
        sympy = _sympy()
        if "op" in data:
            constructors = {
                "Add": sympy.Add,
                "Mul": sympy.Mul,
                "Pow": sympy.Pow,
            }
            constructor = constructors.get(str(data["op"]))
            if constructor is None:
                raise _unsupported()
            return constructor(*args)
        name = str(data["func"])
        if name not in _SYMBOLIC_FUNCTIONS:
            raise _unsupported()
        return getattr(sympy, name)(*args)
    if len(data) != 1:
        raise _unsupported()
    ((tag, payload),) = data.items()
    if tag == "bool":
        return bool(payload)
    if tag == "int":
        return _sympy().Integer(int(payload))
    if tag == "decimal":
        return Decimal(str(payload))
    if tag == "float_num":
        return float(payload)
    if tag == "str":
        return str(payload)
    if tag == "datetime":
        return datetime.fromisoformat(str(payload))
    if tag == "timedelta":
        return timedelta(seconds=float(payload))
    if tag == "list":
        return [_decode(item, local_symbols) for item in payload]
    if tag == "tuple":
        return tuple(_decode(item, local_symbols) for item in payload)
    if tag == "set":
        return {_decode(item, local_symbols) for item in payload}
    if tag == "dict":
        return {
            _decode(key, local_symbols): _decode(item, local_symbols)
            for key, item in payload
        }
    if tag == "rational":
        return _sympy().Rational(int(payload[0]), int(payload[1]))
    if tag == "float":
        return _sympy().Float(str(payload[0]), int(payload[1]))
    if tag == "symbol":
        name, assumptions = payload
        if name in local_symbols:
            return local_symbols[name]
        clean = {
            key: bool(flag)
            for key, flag in dict(assumptions).items()
            if isinstance(key, str)
        }
        return _sympy().Symbol(str(name), **clean)
    if tag == "matrix":
        sympy = _sympy()
        rows = [[_decode(cell, local_symbols) for cell in row] for row in payload]
        return sympy.ImmutableMatrix(rows) if rows else sympy.ImmutableMatrix([])
    if tag == "lambda":
        sympy = _sympy()
        params = [str(name) for name in payload["params"]]
        symbols = {name: sympy.Symbol(name) for name in params}
        body = _decode(payload["body"], symbols)
        return sympy.Lambda(tuple(symbols[name] for name in params), body)
    if tag == "matrix_symbol":
        name, rows, cols = payload
        return _sympy().MatrixSymbol(str(name), int(rows), int(cols))
    if tag == "permutation":
        permutation_type = importlib.import_module("sympy.combinatorics").Permutation
        try:
            result = None
            for cycle in payload:
                piece = permutation_type(*[int(value) for value in cycle])
                result = piece if result is None else result * piece
        except (TypeError, ValueError):
            raise _unsupported() from None
        return result if result is not None else permutation_type(0)
    if tag == "atom":
        sympy = _sympy()
        atoms = {
            "oo": sympy.oo,
            "-oo": sympy.S.NegativeInfinity,
            "nan": sympy.S.NaN,
            "E": sympy.E,
            "pi": sympy.pi,
        }
        if payload not in atoms:
            raise _unsupported()
        return atoms[payload]
    raise _unsupported()


# ---------------------------------------------------------------------------
# Session files
# ---------------------------------------------------------------------------


def _encode_numeric_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, float):
        return {"float_num": repr(value)}
    return {"str": str(value)}


def session_to_data(session: Any) -> dict[str, Any]:
    """Serialize a CalculatorSession or SymbolicSession to JSON-safe data."""
    if hasattr(session, "assumptions"):  # SymbolicSession
        return {
            "format": SESSION_FORMAT,
            "kind": "symbolic",
            "style": session.style.value,
            "unit_prefixes": bool(session._unit_prefixes),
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
        "unit_prefixes": bool(session._unit_prefixes),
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
    """Write session state to ``path`` as JSON. Returns the written path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(session_to_data(session), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return target


def load_session_data(session: Any, data: dict[str, Any]) -> None:
    """Restore session state previously written by :func:`session_to_data`.

    Loading is failure-atomic: every encoded value is decoded and validated
    into temporary state first, and the session is only cleared once the
    whole file has decoded successfully. A corrupt or unsupported file
    therefore leaves the caller's existing variables, answer, and history
    untouched.
    """
    if data.get("format") != SESSION_FORMAT:
        raise CalculatorError(
            "calculator_input", parameter="session file", expected="format 1"
        )
    symbolic = hasattr(session, "assumptions")
    expected_kind = "symbolic" if symbolic else "numeric"
    if data.get("kind") != expected_kind:
        raise CalculatorError(
            "calculator_input",
            parameter="session file",
            expected=f"a {expected_kind} session",
        )
    if symbolic:
        assumptions = {
            str(name): {str(k): bool(v) for k, v in dict(values).items()}
            for name, values in dict(data.get("assumptions") or {}).items()
        }
        variables = {
            str(name): decode_symbolic_value(value)
            for name, value in dict(data.get("variables") or {}).items()
        }
        ans = (
            decode_symbolic_value(data["ans"]) if data.get("ans") is not None else None
        )
        history = [decode_symbolic_value(value) for value in data.get("history") or []]
        session.reset()
        session.assumptions = assumptions
        session._variables = variables
        session._ans = ans
        session._history = history
        return
    variables = {
        str(name): _decode_numeric_value(value)
        for name, value in dict(data.get("variables") or {}).items()
    }
    ans = _decode_numeric_value(data["ans"]) if data.get("ans") is not None else None
    history = [_decode_numeric_value(value) for value in data.get("history") or []]
    session.reset()
    session._variables = variables
    session._ans = ans
    session._history = history


def _decode_numeric_value(data: Any) -> Any:
    if not isinstance(data, dict) or len(data) != 1:
        raise _unsupported()
    ((tag, payload),) = data.items()
    if tag == "decimal":
        return Decimal(str(payload))
    if tag == "float_num":
        return float(payload)
    if tag == "str":
        return str(payload)
    raise _unsupported()


def load_session(session: Any, path: str | os.PathLike[str]) -> None:
    """Load session state from a JSON file written by :func:`save_session`."""
    target = Path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CalculatorError(
            "calculator_input", parameter="session file", expected="readable JSON"
        ) from None
    if not isinstance(data, dict):
        raise CalculatorError(
            "calculator_input", parameter="session file", expected="a JSON object"
        )
    load_session_data(session, data)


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


def load_config(path: str | os.PathLike[str] | None = None) -> CalculatorConfig:
    """Load configuration from ``path`` (default path when omitted).

    A missing file yields defaults. Unknown keys are preserved in
    ``extra`` for forward compatibility; wrong types raise
    ``calculator_input``.
    """
    target = Path(path) if path is not None else default_config_path()
    if not target.exists():
        return CalculatorConfig()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CalculatorError(
            "calculator_input", parameter="config file", expected="readable JSON"
        ) from None
    if not isinstance(data, dict):
        raise CalculatorError(
            "calculator_input", parameter="config file", expected="a JSON object"
        )
    known = {
        "style",
        "precision",
        "angle_unit",
        "bit_width",
        "unit_prefixes",
        "cas",
        "language",
        "bases",
    }
    extra = {key: value for key, value in data.items() if key not in known}
    precision = data.get("precision")
    if precision is not None:
        precision = validate_precision(precision)
    bit_width = data.get("bit_width", 32)
    if (
        isinstance(bit_width, bool)
        or not isinstance(bit_width, int)
        or not 1 <= bit_width <= 64
    ):
        raise CalculatorError(
            "calculator_input", parameter="bit_width", expected="an integer 1..64"
        )
    angle_unit = str(data.get("angle_unit", "radians"))
    if angle_unit not in {"radians", "degrees"}:
        raise CalculatorError(
            "calculator_input",
            parameter="angle_unit",
            expected="radians or degrees",
        )
    language = data.get("language")
    if language is not None and language not in {"tr", "en"}:
        raise CalculatorError(
            "calculator_input", parameter="language", expected="tr or en"
        )
    return CalculatorConfig(
        style=data.get("style"),
        precision=precision,
        angle_unit=angle_unit,
        bit_width=bit_width,
        unit_prefixes=bool(data.get("unit_prefixes", False)),
        cas=bool(data.get("cas", False)),
        language=language,
        bases=bool(data.get("bases", False)),
        extra=extra,
    )


def save_config(
    config: CalculatorConfig, path: str | os.PathLike[str] | None = None
) -> Path:
    """Write ``config`` as JSON to ``path`` (default config path)."""
    target = Path(path) if path is not None else default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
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
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return target
