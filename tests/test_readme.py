"""Tests that execute the documentation in README.md.

The README's markdown tables are parsed and run against the real
implementation, so an example that drifts from the code — in either
direction — fails here. Prose claims that have no table are pinned by hand
below, each with a pointer to the sentence it locks down.
"""

import json
import shlex
from decimal import Decimal
from pathlib import Path

import pytest

from faridasadov_calculator import (
    AmbiguousNumberError,
    NumberStyle,
    evaluate_expression,
    main,
    run,
)

_README = Path(__file__).resolve().parents[1] / "README.md"


def _is_separator_row(row: list[str]) -> bool:
    """A markdown separator row is made of cells like '---'."""
    return all(cell and set(cell) == {"-"} for cell in row)


def _readme_tables() -> list[tuple[list[str], list[list[str]]]]:
    """Return every markdown table in README.md as (header, data rows)."""
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = _README.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            i += 1
            continue
        block: list[list[str]] = []
        while i < len(lines):
            stripped = lines[i].strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                break
            block.append([cell.strip() for cell in stripped.strip("|").split("|")])
            i += 1
        header, *rows = block
        tables.append((header, [row for row in rows if not _is_separator_row(row)]))
    return tables


def _table(header: list[str]) -> list[list[str]]:
    """Return the data rows of the README table with exactly this header."""
    for found, rows in _readme_tables():
        if found == header:
            return rows
    raise AssertionError(f"README.md has no table with header {header!r}")


def _code(cell: str) -> str:
    """Strip the markdown backticks around a table cell's code span."""
    assert cell.startswith("`") and cell.endswith("`"), f"not a code span: {cell!r}"
    return cell[1:-1]


# ---------------------------------------------------------------------------
# "Supported syntax" table: every example must yield its documented result.
# ---------------------------------------------------------------------------

_SYNTAX_CASES = [
    (_code(example), float(_code(result)))
    for _feature, example, result in _table(["Feature", "Example", "Result"])
]


@pytest.mark.parametrize(("example", "expected"), _SYNTAX_CASES)
def test_supported_syntax_example_matches_its_documented_result(
    example: str, expected: float
) -> None:
    assert evaluate_expression(example) == pytest.approx(expected)


# ---------------------------------------------------------------------------
# "Number formats and locale" matrix: every cell of the literal columns.
# ---------------------------------------------------------------------------

_MATRIX_HEADER = [
    "`--number-style`",
    "`.`",
    "`,`",
    "`1,000`",
    "`1.000`",
    "`1.000e2`",
    "`12.345`",
]


def _matrix_style(label: str) -> NumberStyle:
    for member in NumberStyle:
        if member.value in label:
            return member
    raise AssertionError(f"unknown --number-style row {label!r}")


def _matrix_cases() -> tuple[
    list[tuple[NumberStyle, str, float]],
    list[tuple[NumberStyle, str, type[ValueError]]],
]:
    """Split the matrix into value cells and error cells.

    'error: ambiguous' names AmbiguousNumberError; a plain 'error' cell
    is a different ValueError. Separator columns are exercised separately.
    """
    values: list[tuple[NumberStyle, str, float]] = []
    errors: list[tuple[NumberStyle, str, type[ValueError]]] = []
    for row in _table(_MATRIX_HEADER):
        label, _dot, _comma, *cells = row
        style = _matrix_style(label)
        for column, cell in zip(_MATRIX_HEADER[3:], cells):
            literal = _code(column)
            if cell.startswith("`"):
                values.append((style, literal, float(_code(cell))))
            elif cell == "error: ambiguous":
                errors.append((style, literal, AmbiguousNumberError))
            elif cell.endswith("error"):
                errors.append((style, literal, ValueError))
            else:
                raise AssertionError(f"unparseable matrix cell {cell!r}")
    return values, errors


_MATRIX_VALUES, _MATRIX_ERRORS = _matrix_cases()


@pytest.mark.parametrize(("style", "literal", "expected"), _MATRIX_VALUES)
def test_number_format_matrix_value_cells(
    style: NumberStyle, literal: str, expected: float
) -> None:
    assert evaluate_expression(literal, style) == pytest.approx(expected)


@pytest.mark.parametrize(("style", "literal", "error"), _MATRIX_ERRORS)
def test_number_format_matrix_error_cells(
    style: NumberStyle, literal: str, error: type[ValueError]
) -> None:
    with pytest.raises(error) as excinfo:
        evaluate_expression(literal, style)
    if error is ValueError:
        # A plain 'error' cell is not the ambiguous-literal error, which the
        # table spells out as 'error: ambiguous'.
        assert not isinstance(excinfo.value, AmbiguousNumberError)


# ---------------------------------------------------------------------------
# "Test layout" table: must list exactly the test files in the repository.
# ---------------------------------------------------------------------------


def test_test_layout_table_lists_every_test_file() -> None:
    paths = [_code(file_cell) for file_cell, _covers in _table(["File", "Covers"])]
    assert all(path.startswith("tests/") for path in paths)
    documented = {Path(path).name for path in paths}
    present = {path.name for path in (_README.parent / "tests").glob("test_*.py")}
    assert documented == present


# ---------------------------------------------------------------------------
# "number_type" JSON table: every example must produce its documented shape.
# ---------------------------------------------------------------------------

_JSON_TYPE_HEADER = ["`number_type`", "`result` is", "Example"]


def _json_example_argv(example: str) -> list[str]:
    """Turn one table example cell into ``run`` argv that emits its record."""
    if example.startswith("-"):
        argv = shlex.split(example)
    else:
        expression, separator, flags = example.partition(" --")
        argv = ["-e", expression]
        if separator:
            argv.extend(shlex.split(separator + flags))
    if "--json" not in argv:
        argv.insert(0, "--json")
    return argv


def _json_shape_matches(kind: str, result: object) -> bool:
    """Check ``result`` against the shape the table's prose column claims."""
    if kind in {"float", "decimal"}:
        return isinstance(result, (int, float)) and not isinstance(result, bool)
    if kind == "string":
        return isinstance(result, str)
    if kind == "symbolic":
        # A CAS string, or the solution-list array of strings.
        return isinstance(result, (str, list))
    if kind == "report":
        return isinstance(result, dict)
    if kind == "complex":
        return isinstance(result, dict) and {"real", "imag"} <= result.keys()
    raise AssertionError(f"unknown number_type row {kind!r}")


@pytest.mark.parametrize("row", _table(_JSON_TYPE_HEADER))
def test_json_number_type_table_examples_match_documented_shapes(
    row: list[str],
) -> None:
    from io import StringIO

    kind = _code(row[0]).strip('"')
    example = _code(row[2])
    stdout, stderr = StringIO(), StringIO()
    status = run(
        _json_example_argv(example),
        stdin=StringIO(),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0 and stderr.getvalue() == "", example
    record = json.loads(stdout.getvalue())
    assert record["ok"] is True
    assert record["number_type"] == kind, example
    assert _json_shape_matches(kind, record["result"]), example


def test_symbolic_solution_list_is_a_json_array_of_strings() -> None:
    """The table's ``--solve -e 'x^2=4'`` example really is ``["-2","2"]``."""
    from io import StringIO

    stdout, stderr = StringIO(), StringIO()
    status = run(
        ["--json", "--solve", "-e", "x^2=4"],
        stdin=StringIO(),
        stdout=stdout,
        stderr=stderr,
    )
    assert status == 0 and stderr.getvalue() == ""
    record = json.loads(stdout.getvalue())
    assert record == {
        "ok": True,
        "result": ["-2", "2"],
        "number_type": "symbolic",
    }


def test_query_report_record_is_tagged_report_in_both_modes() -> None:
    """Trailing ``?`` records carry ``number_type: "report"`` everywhere."""
    from io import StringIO

    def record(*arguments: str) -> dict[str, object]:
        stdout, stderr = StringIO(), StringIO()
        status = run(
            ["--json", *arguments],
            stdin=StringIO(),
            stdout=stdout,
            stderr=stderr,
        )
        assert status == 0 and stderr.getvalue() == ""
        parsed: dict[str, object] = json.loads(stdout.getvalue())
        return parsed

    numeric = record("-e", "42?")
    assert numeric["number_type"] == "report"
    assert isinstance(numeric["result"], dict)
    symbolic = record("--cas", "-e", "42?")
    assert symbolic["number_type"] == "report"
    assert isinstance(symbolic["result"], dict)


# ---------------------------------------------------------------------------
# Prose claims without a table, keyed to the sentence they lock down.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "style", [NumberStyle.AUTO, NumberStyle.DECIMAL_POINT, NumberStyle.DECIMAL_COMMA]
)
@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        ("0.125", 0.125),
        ("0,125", 0.125),
        ("0.000", 0.0),
        ("2,5", 2.5),
        ("1234.5", 1234.5),
        ("0,5000", 0.5),
    ],
)
def test_non_group_literals_keep_their_decimal_meaning(
    style: NumberStyle, literal: str, expected: float
) -> None:
    forbidden = (style == NumberStyle.DECIMAL_POINT and "," in literal) or (
        style == NumberStyle.DECIMAL_COMMA and "." in literal
    )
    if forbidden:
        with pytest.raises(ValueError):
            evaluate_expression(literal, style)
    else:
        assert evaluate_expression(literal, style) == expected


@pytest.mark.parametrize("row", _table(_MATRIX_HEADER))
def test_number_format_matrix_separator_columns(row: list[str]) -> None:
    style = _matrix_style(row[0])
    for separator, description in zip((".", ","), row[1:3]):
        for fraction in ("5", "50", "5000"):
            literal = f"2{separator}{fraction}"
            if description == "decimal":
                assert evaluate_expression(literal, style) == float(
                    literal.replace(",", ".")
                )
            elif description == "rejected":
                with pytest.raises(ValueError):
                    evaluate_expression(literal, style)
            else:
                raise AssertionError(f"unparseable separator cell {description!r}")


def test_tiny_results_are_preserved_without_changing_normal_float_behavior() -> None:
    assert evaluate_expression("1e-300 * 1e-300") == Decimal("1e-600")
    assert evaluate_expression("0 * 1e-300") == 0.0
    assert evaluate_expression("0.1 + 0.2") == 0.30000000000000004


@pytest.mark.parametrize(("src", "expected"), [("+5", 5), ("5 + +3", 8)])
def test_unary_plus_is_supported(src: str, expected: float) -> None:
    assert evaluate_expression(src) == expected


def test_cli_displays_trig_roots_as_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    expressions = iter(("sin(pi)", "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main([])
    assert "Sonuç: 0\n" in capsys.readouterr().out


def test_cli_result_round_trips(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI results retain enough precision to round-trip."""
    expressions = iter(("1 / 3", "q"))
    monkeypatch.setattr(
        "faridasadov_calculator.cli._read_interactive", lambda _: next(expressions)
    )
    main([])
    assert "Sonuç: 0.3333333333333333\n" in capsys.readouterr().out


def test_documented_cas_solver_and_factor_examples() -> None:
    """The CAS solver/factor sentences stay true to the implementation.

    Pins the README paragraph: solver calls accept an equation argument with
    or without ``= 0``, multi-value results print as their own value, and an
    in-session ``factor(...)`` keeps its factored shape while plain factored
    input is still expanded.
    """
    from io import StringIO

    from faridasadov_calculator import run

    def cli(*arguments: str) -> str:
        stdout, stderr = StringIO(), StringIO()
        status = run(
            ["--language", "en", "--cas", *arguments],
            stdin=StringIO(),
            stdout=stdout,
            stderr=stderr,
        )
        assert status == 0 and stderr.getvalue() == ""
        return stdout.getvalue().strip()

    assert cli("-e", "factor(x^2 - 1)") == "Result: (x - 1)*(x + 1)"
    assert cli("-e", "solve(x^2 - 4 = 0)") == "Result: [-2, 2]"
    assert cli("-e", "solve(x^2 - 4)") == "Result: [-2, 2]"
    assert cli("-e", "(x + 1)^2") == "Result: x^2 + 2*x + 1"
