"""Batch-mode input loops for the calculator command-line interface."""

import sys
from typing import TextIO

from ..cas import MAX_CAS_OPERATIONS, SymbolicSession
from ..core import AngleUnit, CalculatorSession, format_integer_bases
from ..errors import CalculatorError
from ..number import NumberStyle
from ._shared import (
    _format_result,
    _format_symbolic_cli,
    _is_integral_result,
    _json_error,
    _json_success,
    _json_symbolic_success,
    _print_diagnostic,
    _read_bounded_line,
    _safe_print,
)


def _run_batch(
    source: TextIO,
    number_style: NumberStyle,
    language: str = "tr",
    raw: bool = False,
    *,
    json_output: bool = False,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = None,
    cas: bool = False,
    latex: bool = False,
    unit_prefixes: bool = False,
    session: CalculatorSession | SymbolicSession | None = None,
    bases: bool = False,
    bit_width: int | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> bool:
    """Read expressions from ``source`` one per line and print each result.

    Results go to stdout; a ``ValueError`` on one line is reported to stderr
    with its 1-based line number (and a caret when available) while processing
    continues with the next line. Blank lines within the limit are skipped; lines
    keep leading and trailing whitespace so the expression length limit means
    the same thing as in ``-e`` and the Python API. The supplied session keeps
    variables and ``ans`` across batch lines; failed lines do not update them.
    JSON mode writes one structured record per evaluated line to stdout.
    Returns ``True`` if every evaluated line succeeded, else ``False``.
    """
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    had_error = False
    active_session = session
    if active_session is None:
        if cas:
            active_session = SymbolicSession(number_style, unit_prefixes=unit_prefixes)
        else:
            active_session = CalculatorSession(
                number_style,
                precision=precision,
                angle_unit=angle_unit,
                unit_prefixes=unit_prefixes,
            )
    line_number = 0
    while True:
        line_number += 1
        try:
            expr = _read_bounded_line(source)
        except CalculatorError as error:
            if json_output:
                _safe_print(_json_error(error, language, line=line_number), file=stdout)
            else:
                _print_diagnostic(error, language, stderr, line=line_number)
            had_error = True
            continue
        if expr is None:
            break
        if not expr.strip():
            continue
        try:
            if isinstance(active_session, SymbolicSession):
                result = active_session.evaluate(
                    expr,
                    max_operations=MAX_CAS_OPERATIONS
                    if max_operations is None
                    else max_operations,
                )
            else:
                if max_operations is None:
                    result = active_session.evaluate(expr, raw=raw)
                else:
                    result = active_session.evaluate(
                        expr, raw=raw, max_operations=max_operations
                    )
        except ValueError as error:
            if json_output:
                _safe_print(_json_error(error, language, line=line_number), file=stdout)
            else:
                _print_diagnostic(error, language, stderr, expr=expr, line=line_number)
            had_error = True
            continue
        if isinstance(active_session, SymbolicSession):
            if json_output:
                _safe_print(
                    _json_symbolic_success(
                        result,
                        precision=precision,
                        assignment=active_session.last_assignment,
                        line=line_number,
                        latex=latex,
                    ),
                    file=stdout,
                )
            elif active_session.last_assignment is not None and not (
                active_session.last_query
            ):
                _safe_print(
                    f"{active_session.last_assignment} = "
                    f"{_format_symbolic_cli(result, precision=precision, latex=latex)}",
                    file=stdout,
                )
            else:
                _safe_print(
                    f"{'Result' if language == 'en' else 'Sonuç'}: "
                    f"{_format_symbolic_cli(result, precision=precision, latex=latex)}",
                    file=stdout,
                )
        elif json_output:
            _safe_print(
                _json_success(
                    result, assignment=active_session.last_assignment, line=line_number
                ),
                file=stdout,
            )
        elif active_session.last_assignment is not None and not (
            active_session.last_query
        ):
            _safe_print(
                f"{active_session.last_assignment} = {_format_result(result)}",
                file=stdout,
            )
        elif bases and _is_integral_result(result):
            try:
                rendered = format_integer_bases(result, bit_width=bit_width)
            except ValueError as error:
                _print_diagnostic(error, language, stderr, expr=expr, line=line_number)
                had_error = True
            else:
                _safe_print(
                    f"{'Result' if language == 'en' else 'Sonuç'}: {rendered}",
                    file=stdout,
                )
        else:
            _safe_print(
                f"{'Result' if language == 'en' else 'Sonuç'}: {_format_result(result)}",
                file=stdout,
            )
    return not had_error


def _run_batch_file(
    path: str,
    number_style: NumberStyle,
    language: str = "tr",
    raw: bool = False,
    *,
    json_output: bool = False,
    precision: int | None = None,
    angle_unit: AngleUnit | str = AngleUnit.RADIANS,
    max_operations: int | None = None,
    cas: bool = False,
    latex: bool = False,
    unit_prefixes: bool = False,
    session: CalculatorSession | SymbolicSession | None = None,
    bases: bool = False,
    bit_width: int | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> bool:
    """Run batch mode on a UTF-8 file, tolerating a BOM and bad bytes.

    ``utf-8-sig`` strips a leading byte-order mark, which editors on some
    platforms write by default. Undecodable bytes are replaced with
    surrogate escapes instead of aborting the whole file: the evaluator
    rejects the character and the diagnostic carries its line number, so
    every other line still produces a result. Only an I/O failure (missing
    file, directory, read error) propagates as ``OSError``.
    """
    with open(path, encoding="utf-8-sig", errors="surrogateescape") as source:
        return _run_batch(
            source,
            number_style,
            language,
            raw,
            json_output=json_output,
            precision=precision,
            angle_unit=angle_unit,
            max_operations=max_operations,
            cas=cas,
            latex=latex,
            unit_prefixes=unit_prefixes,
            session=session,
            bases=bases,
            bit_width=bit_width,
            stdout=stdout,
            stderr=stderr,
        )
