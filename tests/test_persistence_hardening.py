"""Bounds, schema, and failure-atomicity tests for JSON persistence."""

import importlib
import io
import json
import os
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sympy

from faridasadov_calculator import (
    CalculatorError,
    CalculatorSession,
    SymbolicSession,
    load_config,
    persistence,
    run,
    save_config,
)
from faridasadov_calculator.persistence import (
    _MAX_SYMBOLIC_FLOAT_PRECISION as _MAX_SYMBOLIC_FLOAT_PRECISION,
)
from faridasadov_calculator.persistence import _atomic_write_text as _atomic_write_text
from faridasadov_calculator.persistence import (
    _decode_numeric_value as _decode_numeric_value,
)
from faridasadov_calculator.persistence import (
    _encode_numeric_value as _encode_numeric_value,
)
from faridasadov_calculator.persistence import (
    _validate_json_tree as _validate_json_tree,
)
from faridasadov_calculator.persistence import (
    _validate_serialized_size as _validate_serialized_size,
)
from faridasadov_calculator.persistence import _validated_history as _validated_history
from faridasadov_calculator.persistence import _validated_mapping as _validated_mapping

Permutation = importlib.import_module("sympy.combinatorics").Permutation


def test_json_tree_limits_cover_nodes_shapes_and_non_finite_numbers() -> None:
    with pytest.raises(CalculatorError):
        _validate_json_tree({"x": [0] * (persistence.MAX_SESSION_COLLECTION_ITEMS + 1)})
    with pytest.raises(CalculatorError):
        _validate_json_tree(
            {
                str(index): None
                for index in range(persistence.MAX_SESSION_COLLECTION_ITEMS + 1)
            }
        )
    with pytest.raises(CalculatorError):
        _validate_json_tree({"nested": {1: "not a JSON key"}})
    _validate_json_tree(
        {"nested": {1: "allowed in legacy symbolic payloads"}},
        allow_non_string_keys=True,
    )
    with pytest.raises(CalculatorError):
        _validate_json_tree(float("nan"))
    with pytest.raises(CalculatorError):
        _validate_json_tree(object())

    many_nodes = {
        f"group-{index}": [0] * (persistence.MAX_SESSION_COLLECTION_ITEMS - 1)
        for index in range(11)
    }
    with pytest.raises(CalculatorError):
        _validate_json_tree(many_nodes)


def test_json_file_reader_rejects_non_finite_float_constants_and_size(
    tmp_path: Path,
) -> None:
    finite_float = tmp_path / "finite-float.json"
    finite_float.write_text('{"future_value": 1.25}', encoding="utf-8")
    assert load_config(finite_float).extra == {"future_value": 1.25}

    non_finite_float = tmp_path / "non-finite-float.json"
    non_finite_float.write_text("1e9999", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_config(non_finite_float)

    non_finite_constant = tmp_path / "non-finite-constant.json"
    non_finite_constant.write_text("NaN", encoding="utf-8")
    with pytest.raises(CalculatorError):
        load_config(non_finite_constant)

    with pytest.raises(CalculatorError):
        _validate_serialized_size("12345", max_bytes=4, parameter="test document")


def test_atomic_writer_handles_windows_path_without_directory_fsync(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "windows-mode.json"
    monkeypatch.setattr(os, "name", "nt")
    _atomic_write_text(target, "{}")
    assert target.read_text(encoding="utf-8") == "{}"


def test_atomic_writer_fsyncs_directory_in_posix_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "posix-mode.json"
    real_open, real_close, real_fsync = os.open, os.close, os.fsync
    directory_fd = -1
    events: list[str] = []

    def open_wrapper(path: Any, *args: Any, **kwargs: Any) -> int:
        if os.fspath(path) == os.fspath(target.parent):
            events.append("open-directory")
            return directory_fd
        return real_open(path, *args, **kwargs)

    def fsync_wrapper(fd: int) -> None:
        if fd == directory_fd:
            events.append("fsync-directory")
        else:
            real_fsync(fd)

    def close_wrapper(fd: int) -> None:
        if fd == directory_fd:
            events.append("close-directory")
        else:
            real_close(fd)

    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(os, "open", open_wrapper)
    monkeypatch.setattr(os, "fsync", fsync_wrapper)
    monkeypatch.setattr(os, "close", close_wrapper)

    _atomic_write_text(target, "{}")

    assert target.read_text(encoding="utf-8") == "{}"
    assert events == ["open-directory", "fsync-directory", "close-directory"]


def test_symbolic_values_round_trip_every_supported_constructor() -> None:
    x = sympy.Symbol("x", real=True)
    values: list[Any] = [
        False,
        12,
        Decimal("1.25"),
        2.5,
        "text",
        datetime(2026, 1, 15, 12, 30),
        timedelta(days=2, seconds=3),
        [1, "two"],
        (1, "two"),
        {sympy.Integer(1), sympy.Integer(2)},
        {"key": sympy.Integer(3)},
        Permutation(0, 1, 2),
        sympy.Integer(7),
        sympy.Rational(2, 3),
        sympy.Float("1.25", 100),
        x,
        sympy.ImmutableMatrix([[x, 1], [2, 3]]),
        sympy.Lambda(x, x**2),
        sympy.MatrixSymbol("M", 2, 3),
        sympy.FiniteSet(1, 2),
        sympy.Add(x, 1, evaluate=False),
        sympy.Mul(x, 2, evaluate=False),
        sympy.Pow(x, 2, evaluate=False),
        sympy.sin(x),
        sympy.oo,
        -sympy.oo,
        sympy.nan,
        sympy.E,
        sympy.I,
        sympy.pi,
        sympy.zoo,
    ]
    for value in values:
        encoded = persistence.encode_symbolic_value(value)
        persistence.decode_symbolic_value(encoded)
    for invalid_value in (Decimal("NaN"), float("inf")):
        with pytest.raises(CalculatorError):
            persistence.encode_symbolic_value(invalid_value)

    assert (
        persistence.decode_symbolic_value(persistence.encode_symbolic_value(sympy.I))
        == sympy.I
    )
    assert (
        persistence.decode_symbolic_value(persistence.encode_symbolic_value(sympy.zoo))
        == sympy.zoo
    )


def test_symbolic_decoder_rejects_malformed_allowlisted_payloads() -> None:
    malformed: list[Any] = [
        {"op": "Add"},
        {"op": "Add", "args": "not a list"},
        {"op": 1, "args": []},
        {"op": "Unknown", "args": []},
        {"func": "Unknown", "args": []},
        {"bool": 1},
        {"int": "01"},
        {"decimal": 1},
        {"decimal": "Infinity"},
        {"float_num": 1},
        {"float_num": "inf"},
        {"str": 1},
        {"datetime": 1},
        {"timedelta": 1},
        {"timedelta": "inf"},
        {"list": 1},
        {"dict": 1},
        {"dict": [[{"int": "1"}]]},
        {"rational": ["1", 2]},
        {"rational": ["bad", "1"]},
        {"rational": ["1", "0"]},
        {"float": ["NaN", 53]},
        {"float": [1, 53]},
        {"float": ["1", True]},
        {"float": ["1", 1]},
        {"float": ["1", _MAX_SYMBOLIC_FLOAT_PRECISION + 1]},
        {"symbol": 1},
        {"symbol": ["", {}]},
        {"symbol": ["x", 1]},
        {"matrix": 1},
        {"matrix": [1]},
        {"matrix": [[{"int": "1"}] * (persistence.MAX_SESSION_MATRIX_DIMENSION + 1)]},
        {"matrix": [[{"int": "1"}], [{"int": "1"}, {"int": "2"}]]},
        {"lambda": 1},
        {"lambda": {"params": ["x", "x"], "body": {"symbol": ["x", {}]}}},
        {"lambda": {"params": [""], "body": {"int": "1"}}},
        {"matrix_symbol": 1},
        {"matrix_symbol": ["", 1, 1]},
        {"matrix_symbol": ["M", True, 1]},
        {"matrix_symbol": ["M", 0, 1]},
        {"permutation": 1},
        {"permutation": [["x"]]},
        {"permutation": [[True]]},
        {"permutation": [[-1]]},
        {"atom": 1},
        {"atom": "not-an-atom"},
        {"unknown": "tag"},
    ]
    for payload in malformed:
        with pytest.raises(CalculatorError):
            persistence.decode_symbolic_value(payload)

    decoded = persistence.decode_symbolic_value(
        {"symbol": ["x", {1: True, "real": True, "positive": 1}]}
    )
    assert decoded == sympy.Symbol("x", real=True)
    assert persistence.decode_symbolic_value({"matrix": []}) == sympy.ImmutableMatrix(
        []
    )
    assert persistence.decode_symbolic_value(
        {"permutation": [[0, 1], [2, 3]]}
    ) == Permutation(0, 1) * Permutation(2, 3)


def test_numeric_value_encoder_and_decoder_reject_invalid_values() -> None:
    for value in (Decimal("NaN"), float("inf"), 1, None):
        with pytest.raises(CalculatorError):
            _encode_numeric_value(value)
    for payload in (
        None,
        {},
        {"decimal": 1},
        {"decimal": "NaN"},
        {"float_num": 1},
        {"float_num": "inf"},
        {"str": 1},
        {"unknown": "tag"},
    ):
        with pytest.raises(CalculatorError):
            _decode_numeric_value(payload)


def test_session_settings_shapes_and_symbol_assumptions_are_validated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    numeric = CalculatorSession()
    numeric.evaluate("keep = 7")
    numeric_data = persistence.session_to_data(numeric)
    invalid_settings = (
        {"style": 1},
        {"style": "not-a-style"},
        {"unit_prefixes": 1},
        {"precision": True},
        {"precision": 1},
        {"angle_unit": 1},
        {"angle_unit": "turns"},
        {"bit_width": True},
        {"bit_width": 65},
    )
    for update in invalid_settings:
        malformed = dict(numeric_data)
        malformed.update(update)
        with pytest.raises(CalculatorError):
            persistence.load_session_data(numeric, malformed)
        assert numeric.variables["keep"] == 7.0

    missing_setting = dict(numeric_data)
    del missing_setting["precision"]
    persistence.load_session_data(numeric, missing_setting)

    with pytest.raises(CalculatorError):
        persistence.load_session_data(
            numeric, numeric_data, settings_overrides={"unknown": True}
        )
    with pytest.raises(CalculatorError):
        persistence.load_session_data(
            numeric,
            numeric_data,
            settings_overrides=["style"],  # type: ignore[arg-type]
        )
    with pytest.raises(CalculatorError):
        persistence.load_session_data(numeric, [])  # type: ignore[arg-type]

    with pytest.raises(CalculatorError):
        _validated_mapping([], expected="a mapping")
    with pytest.raises(CalculatorError):
        _validated_mapping({"": 1}, expected="a mapping")
    # Crafted session files cannot inject reserved or ungrammatical names.
    for bad_name in ("ans", "_", "_1", "pi", "sin", "x_y", "1x", "x y"):
        with pytest.raises(CalculatorError):
            _validated_mapping({bad_name: 1}, expected="a variables object")
        malformed_variables = dict(numeric_data)
        malformed_variables["variables"] = {bad_name: {"float_num": "3.0"}}
        with pytest.raises(CalculatorError):
            persistence.load_session_data(CalculatorSession(), malformed_variables)
    # Ordinary identifiers such as x2y remain loadable; only invalid or
    # reserved keys are rejected, and ans is never overwritten by a variable.
    valid_variables = dict(numeric_data)
    valid_variables["variables"] = {"x2y": {"float_num": "3.0"}}
    restored = CalculatorSession()
    persistence.load_session_data(restored, valid_variables)
    assert restored.variables == {"x2y": 3.0}
    assert restored.ans == 7.0
    assert restored.evaluate("x2y") == 3.0
    crafted = dict(numeric_data)
    crafted["variables"] = {
        "ans": {"float_num": "1.5"},
        "_": {"float_num": "9.0"},
        "x2y": {"float_num": "3.0"},
        "pi": {"float_num": "99.0"},
    }
    with pytest.raises(CalculatorError):
        persistence.load_session_data(CalculatorSession(), crafted)
    with pytest.raises(CalculatorError):
        _validated_history({})
    with pytest.raises(CalculatorError):
        _validated_history([None] * (persistence.MAX_SESSION_COLLECTION_ITEMS + 1))

    symbolic = SymbolicSession()
    symbolic_data = persistence.session_to_data(symbolic)
    for assumptions in (
        {"not a name": {"real": True}},
        {"x": {"unknown": True}},
        {"x": {"real": 1}},
    ):
        malformed_symbolic = dict(symbolic_data)
        malformed_symbolic["assumptions"] = assumptions
        with pytest.raises(CalculatorError):
            persistence.load_session_data(symbolic, malformed_symbolic)

    def decode_failure(_value: Any) -> Any:
        raise ValueError("decoder failed unexpectedly")

    malformed_numeric = dict(numeric_data)
    malformed_numeric["variables"] = {"keep": {"float_num": "7"}}
    monkeypatch.setattr(
        "faridasadov_calculator.persistence._decode_numeric_value", decode_failure
    )
    with pytest.raises(CalculatorError) as wrapped:
        persistence.load_session_data(numeric, malformed_numeric)
    assert wrapped.value.code == "calculator_input"
    assert numeric.variables["keep"] == 7.0


def test_save_config_rejects_non_config_objects() -> None:
    with pytest.raises(CalculatorError) as caught:
        save_config(object(), "unused.json")  # type: ignore[arg-type]
    assert caught.value.details["parameter"] == "config"


def test_cli_session_settings_restore_configured_values_and_unknown_config_data(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "unknown-config.json"
    config_path.write_text('{"future_option": {"enabled": true}}', encoding="utf-8")
    loaded = load_config(config_path)
    assert loaded.extra == {"future_option": {"enabled": True}}
    save_config(loaded, tmp_path / "round-trip-config.json")
    assert load_config(tmp_path / "round-trip-config.json") == loaded


def test_symbolic_floats_round_trip_bit_for_bit() -> None:
    """A stored ``Float`` must reload as the identical number.

    The encoder used to write ``str(value)`` next to the bit precision, which
    dropped the low bits (``Float(1/3, 30)`` came back as a different float)
    and the decoder read the bit count as a *digit* count (``Float("0.0", 336)``
    came back at 1119 bits). The exact ``_mpf_`` quadruple is stored instead.
    """
    values = [
        sympy.Float("1.25", 100),
        sympy.Float(1 / 3, 30),
        sympy.Float("1.23456789012345678901234567890123456789", 100),
        sympy.Float("1e-300", 50),
        sympy.Float("0", 100),
        sympy.Float(-2.5, 20),
        sympy.Float("-1e300", 7),
    ]
    for value in values:
        encoded = persistence.encode_symbolic_value(value)
        assert len(encoded["float"]) == 5
        decoded = persistence.decode_symbolic_value(encoded)
        assert decoded == value
        assert getattr(decoded, "_mpf_", None) == getattr(value, "_mpf_", None)
        assert decoded._prec == value._prec


def test_legacy_float_pairs_decode_with_the_stored_bit_precision() -> None:
    # Files written before the exact encoding stored a *bit* count, so the
    # decoder must pass it as ``precision=`` (a digit count positionally).
    decoded = persistence.decode_symbolic_value({"float": ["1.25", 30]})
    assert decoded == sympy.Float("1.25", precision=30)
    assert decoded._prec == 30
    # The same text at 30 *digits* would be a different float.
    assert decoded != sympy.Float("1.25", 30)


def test_symbolic_float_bits_payload_is_validated() -> None:
    for payload in (
        {"float": [53]},
        {"float": [53, 0, 5, -2]},
        {"float": [53, 0, 5, -2, 3, 1]},
        {"float": [1, 0, 1, 0, 1]},
        {"float": [True, 0, 1, 0, 1]},
        {"float": [53, 2, 5, -2, 3]},
        {"float": [53, -1, 5, -2, 3]},
        {"float": [53, 0, -5, -2, 3]},
        {"float": [53, 0, 5, -2, -3]},
        {"float": [53, 0, 5, -2, 60]},
        {"float": [53, 0, 0, 0, 3]},
        {"float": [53, 1, 0, 0, 0]},
        {"float": [_MAX_SYMBOLIC_FLOAT_PRECISION + 1, 0, 5, -2, 3]},
        {"float": "1.25"},
        {"func": 1, "args": []},
    ):
        with pytest.raises(CalculatorError):
            persistence.decode_symbolic_value(payload)


def test_a_float_past_the_supported_precision_fails_the_save() -> None:
    # Writing a value the decoder rejects would leave an unloadable session
    # file, so the save reports it instead.
    with pytest.raises(CalculatorError):
        persistence.encode_symbolic_value(sympy.Float("1", 5000))


def test_history_is_capped_so_a_full_session_still_saves(tmp_path: Path) -> None:
    """A history at the collection cap must save and reload, not fail.

    History used to grow without bound, so a session with more than
    ``MAX_SESSION_COLLECTION_ITEMS`` results failed ``save_session`` at exit
    and the CLI lost the whole file. The session now drops its oldest
    entries at the cap instead.
    """
    numeric = CalculatorSession()
    numeric._history = [1.0] * persistence.MAX_HISTORY_ENTRIES
    numeric_path = persistence.save_session(numeric, tmp_path / "numeric.json")
    restored = CalculatorSession()
    persistence.load_session(restored, numeric_path)
    assert len(restored.history) == persistence.MAX_HISTORY_ENTRIES

    symbolic = SymbolicSession()
    symbolic._history = [sympy.Integer(3)] * persistence.MAX_HISTORY_ENTRIES
    symbolic_path = persistence.save_session(symbolic, tmp_path / "symbolic.json")
    restored_symbolic = SymbolicSession()
    persistence.load_session(restored_symbolic, symbolic_path)
    assert len(restored_symbolic.history) == persistence.MAX_HISTORY_ENTRIES


def test_history_drops_only_the_oldest_entry_past_the_cap() -> None:
    """Exactly at the cap nothing is dropped; one past it the oldest goes."""
    numeric = CalculatorSession()
    numeric._history = [
        float(index) for index in range(persistence.MAX_HISTORY_ENTRIES - 1)
    ]
    numeric._commit(1.0)
    assert len(numeric.history) == persistence.MAX_HISTORY_ENTRIES
    assert numeric.history[0] == 0.0
    numeric._commit(2.0)
    assert len(numeric.history) == persistence.MAX_HISTORY_ENTRIES
    assert numeric.history[0] == 1.0
    assert numeric.history[-1] == 2.0

    symbolic = SymbolicSession()
    symbolic._history = list(range(persistence.MAX_HISTORY_ENTRIES - 1))
    symbolic._record(sympy.Integer(-1))
    assert len(symbolic.history) == persistence.MAX_HISTORY_ENTRIES
    assert symbolic.history[0] == 0
    symbolic._record(sympy.Integer(-2))
    assert len(symbolic.history) == persistence.MAX_HISTORY_ENTRIES
    assert symbolic.history[0] == 1
    assert symbolic.history[-1] == sympy.Integer(-2)


def test_a_failed_save_names_the_limit_it_hit(tmp_path: Path) -> None:
    """The save diagnostic must state the real limit, not a generic line."""
    session = CalculatorSession()
    # A display string is a legitimate history value; this one blows the
    # 5 MiB file cap on its own.
    session._history = ["x" * persistence.MAX_SESSION_FILE_SIZE]
    target = tmp_path / "too-big.json"
    with pytest.raises(CalculatorError) as caught:
        persistence.save_session(session, target)
    english = caught.value.localized("en")
    assert "'session file' is not valid for this calculation" in english
    assert f"at most {persistence.MAX_SESSION_FILE_SIZE} bytes" in english
    assert f"at most {persistence.MAX_SESSION_FILE_SIZE} bytes" in str(caught.value)
    assert not target.exists()


def test_cli_batch_over_the_history_cap_still_saves_on_exit(tmp_path: Path) -> None:
    """End-to-end: a batch longer than the cap exits 0 with a session file.

    This is the original failure — 10,005 successful lines grew history past
    the 10,000-item collection limit, so the save at exit failed with
    ``could not save session file`` and exit code 1, writing no file at all.
    """
    source = tmp_path / "expressions.txt"
    source.write_text("\n".join("2" for _ in range(10_005)) + "\n", encoding="utf-8")
    session_file = tmp_path / "session.json"
    stdout, stderr = io.StringIO(), io.StringIO()
    status = run(
        ["--language", "en", "--session-file", str(session_file), str(source)],
        stdin=io.StringIO(),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0, stderr.getvalue()
    assert stderr.getvalue() == ""
    data = json.loads(session_file.read_text(encoding="utf-8"))
    assert len(data["history"]) == persistence.MAX_HISTORY_ENTRIES


def test_a_cas_session_file_round_trips_text_and_bit_formatting_values(
    tmp_path: Path,
) -> None:
    """Values the CAS itself stored must load again.

    A display helper's text is a legitimate session value, and an unevaluated
    ``to_signed(x, 8)`` node is one now too; before, a symbolic session could
    write both and then reject its own file.
    """
    session = SymbolicSession()
    session.evaluate("bits = to_signed(x, 8)")
    session.evaluate("b = to_binary(5)")
    path = tmp_path / "cas.json"
    persistence.save_session(session, path)
    restored = SymbolicSession()
    persistence.load_session(restored, path)
    assert restored.variables["b"] == "0b101"
    assert str(restored.variables["bits"]) == "to_signed(x, 8)"
    # Text is not algebra: a later reference sees a symbol, like the numeric
    # session's solver does with a stored string.
    assert restored.evaluate("b + 1") == sympy.Symbol("b") + 1


def test_decoder_rejects_malformed_symbolic_argument_shapes() -> None:
    """A container where a function argument belongs is malformed input.

    ``decode_symbolic_value({"func": "sin", "args": [{"list": ...}]})`` used to
    raise ``AttributeError: 'list' object has no attribute 'is_Number'`` from
    inside SymPy, because the decoder only caught a subset of backend errors.
    Every unusable value must instead report ``calculator_input``.
    """
    malformed: list[Any] = [
        {"func": "sin", "args": [{"list": [{"int": "1"}]}]},
        {"func": "sin", "args": [{"dict": [[{"int": "1"}, {"int": "2"}]]}]},
        {"func": "sin", "args": [{"tuple": []}]},
        {"func": "atan2", "args": [{"int": "1"}, {"set": [{"int": "2"}]}]},
        {"func": "sin", "args": []},
        {"func": "sin", "args": [{"int": "1"}] * 5},
        {"func": "sin", "args": [{"bool": True}]},
        # A set is a ``Basic`` but not an ``Expr``: it has no argument slot.
        {
            "func": "sin",
            "args": [{"interval": [{"int": "1"}, {"int": "2"}, True, False]}],
        },
        {"func": "sin", "args": [{"str": "x"}]},
        {"func": "sin", "args": [{"float_num": "1.5"}]},
        {"op": "Add", "args": []},
        {"op": "Add", "args": [{"list": []}]},
        {"op": "Pow", "args": [{"int": "2"}]},
        {"op": "Pow", "args": [{"symbol": ["x", {}]}, {"list": []}]},
    ]
    for payload in malformed:
        with pytest.raises(CalculatorError) as caught:
            persistence.decode_symbolic_value(payload)
        assert caught.value.code == "calculator_input"
        assert caught.value.details["parameter"] == "session file"


def test_decoder_bounds_work_before_calling_sympy() -> None:
    """File-size limits bound bytes, not CPU, so constructors are bounded too.

    A crafted value equivalent to ``factorial(1000000)`` ran for more than five
    seconds inside ``decode_symbolic_value``; the same class of value now fails
    immediately instead of becoming a denial-of-service vector.
    """
    expensive: list[Any] = [
        {"func": "factorial", "args": [{"int": "1000000"}]},
        {"func": "gamma", "args": [{"int": "1000000"}]},
        {"func": "fibonacci", "args": [{"int": "1000000"}]},
        {"op": "Pow", "args": [{"int": "2"}, {"int": "10000000"}]},
        {"func": "sin", "args": [{"int": "1" + "0" * 2000}]},
    ]
    for payload in expensive:
        started = time.monotonic()
        with pytest.raises(CalculatorError):
            persistence.decode_symbolic_value(payload)
        assert time.monotonic() - started < 1.0


def test_decoder_still_round_trips_supported_function_values() -> None:
    """The new argument checks must not narrow what the encoder writes."""
    values = [
        sympy.sin(sympy.Symbol("x")),
        sympy.atan2(sympy.Integer(1), sympy.Integer(2)),
        sympy.log(sympy.Symbol("x"), sympy.Integer(2)),
        sympy.factorial(20),
        sympy.fibonacci(30),
        sympy.sqrt(2),
        sympy.Function("to_binary")(sympy.Integer(5)),
    ]
    for value in values:
        assert (
            persistence.decode_symbolic_value(persistence.encode_symbolic_value(value))
            == value
        )


def test_cli_rejects_malformed_symbolic_session_without_overwriting(
    tmp_path: Path,
) -> None:
    """A bad value warns and is kept on disk instead of crashing the CLI."""
    session = SymbolicSession()
    session.evaluate("keep = 3")
    document = persistence.session_to_data(session)
    document["variables"]["x"] = {
        "func": "sin",
        "args": [{"list": [{"int": "1"}]}],
    }
    path = tmp_path / "session.json"
    original = json.dumps(document)
    path.write_text(original, encoding="utf-8")
    stdout, stderr = io.StringIO(), io.StringIO()
    status = run(
        ["--language", "en", "--cas", "--session-file", str(path), "-e", "keep + 1"],
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0
    assert "Warning: could not load session file" in stderr.getvalue()
    assert "Traceback" not in stderr.getvalue()
    # The rejected file leaves no partial state behind: ``keep`` stays a free
    # symbol instead of becoming a variable with a half-decoded value.
    assert stdout.getvalue().startswith("Result: ")
    assert path.read_text(encoding="utf-8") == original


def test_session_file_settings_take_precedence_over_config_values(
    tmp_path: Path,
) -> None:
    """Pin the documented order: flag, then session file, then config.

    The CLI only forwards *explicit* flags to ``load_session_data``, so a stored
    session setting beats a ``--config`` value, while an explicit flag beats
    both. This order was undocumented and untested.
    """
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"precision": 40, "style": "comma", "unit_prefixes": True}),
        encoding="utf-8",
    )
    session = CalculatorSession(precision=20, style="point")
    session_path = session.save_to(tmp_path / "session.json")

    def evaluate(arguments: list[str]) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        status = run(["--language", "en", *arguments], stdout=stdout, stderr=stderr)
        return status, stdout.getvalue().strip(), stderr.getvalue().strip()

    third_with_40_digits = "0.3333333333333333333333333333333333333333"
    # Config alone reaches the evaluator.
    assert evaluate(["--config", str(config_path), "-e", "1/3"])[1] == (
        "Result: " + third_with_40_digits
    )
    # The stored session precision (20 digits) wins over the config value.
    status, rendered, _ = evaluate(
        ["--config", str(config_path), "--session-file", str(session_path), "-e", "1/3"]
    )
    assert status == 0
    assert rendered == "Result: 0.33333333333333333333"
    # The stored point style wins over the config's comma style.
    assert (
        evaluate(
            [
                "--config",
                str(config_path),
                "--session-file",
                str(session_path),
                "-e",
                "1.5",
            ]
        )[1]
        == "Result: 1.5"
    )
    # An explicit flag beats both.
    assert (
        evaluate(
            [
                "--config",
                str(config_path),
                "--session-file",
                str(session_path),
                "--precision",
                "30",
                "-e",
                "1/3",
            ]
        )[1]
        == "Result: 0.333333333333333333333333333333"
    )
