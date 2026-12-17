"""Tests for the targeted mutation gate (scripts/mutation_gate.py).

The gate turns the advisory nightly mutmut inventory into a hard check for
curated critical paths: it parses ``mutmut results --all true`` output and
fails when a mutant in ``MUTATION_GATE_GLOBS`` was not killed and is not
named in the accepted-survivors baseline — or when the globs match nothing,
so a typo or a missing run cannot pass silently. The baseline itself is a
ratchet: refreshing it refuses partial runs so unvetted mutants can never
be blessed by accident.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from scripts.mutation_gate import (
    BASELINE_HEADER,
    gate,
    load_baseline,
    main,
    split_results_line,
    write_baseline,
)

_GLOB = "faridasadov_calculator.evaluator.*"


def test_split_results_line_parses_mutmut_output() -> None:
    line = "    faridasadov_calculator.evaluator._commit__mutmut_3: survived"
    assert split_results_line(line) == (
        "faridasadov_calculator.evaluator._commit__mutmut_3",
        "survived",
    )
    # Lines that are not "name: status" records are ignored, not crashes.
    assert split_results_line("") is None
    assert split_results_line("Running mutation testing") is None
    assert split_results_line("    : survived") is None


def test_gate_keeps_only_matching_mutants_and_fails_non_kills() -> None:
    lines = [
        "    faridasadov_calculator.evaluator.foo__mutmut_1: killed",
        "    faridasadov_calculator.evaluator.bar__mutmut_2: survived",
        "    faridasadov_calculator.cas.baz__mutmut_3: survived",
        "    faridasadov_calculator.persistence.qux__mutmut_4: no tests",
    ]
    failures, matched, stale = gate(lines, [_GLOB], set())
    assert matched == [
        ("faridasadov_calculator.evaluator.foo__mutmut_1", "killed"),
        ("faridasadov_calculator.evaluator.bar__mutmut_2", "survived"),
    ]
    assert failures == [("faridasadov_calculator.evaluator.bar__mutmut_2", "survived")]
    assert stale == []


def test_gate_accepts_baseline_survivors_and_reports_stale_entries() -> None:
    lines = ["    faridasadov_calculator.evaluator.foo__mutmut_1: survived"]
    baseline = {
        "faridasadov_calculator.evaluator.foo__mutmut_1",
        "faridasadov_calculator.evaluator.gone__mutmut_9",
        # Belongs to a different gate's globs: not this run's staleness.
        "faridasadov_calculator.cas.other__mutmut_7",
    }
    failures, matched, stale = gate(lines, [_GLOB], baseline)
    assert matched and not failures
    # The renumbered-away entry is stale information, not a failure.
    assert stale == ["faridasadov_calculator.evaluator.gone__mutmut_9"]


def test_load_baseline_ignores_comments_blanks_and_missing_files(
    tmp_path: Path,
) -> None:
    assert load_baseline(tmp_path / "absent.txt") == set()
    baseline_file = tmp_path / "baseline.txt"
    baseline_file.write_text(
        "# comment\n\nfaridasadov_calculator.evaluator.a__mutmut_1\n",
        encoding="utf-8",
    )
    assert load_baseline(baseline_file) == {
        "faridasadov_calculator.evaluator.a__mutmut_1"
    }


@pytest.mark.parametrize(
    "status",
    ["killed", "timeout", "caught by type check", "skipped"],
)
def test_gate_accepts_statuses_that_mean_the_mutation_was_caught(
    status: str,
) -> None:
    failures, matched, _stale = gate(
        [f"    x.y.z__mutmut_1: {status}"], ["x.y.*"], set()
    )
    assert matched and not failures


@pytest.mark.parametrize(
    "status",
    ["survived", "no tests", "not checked", "suspicious", "segfault"],
)
def test_gate_rejects_statuses_that_mean_the_mutation_slipped_through(
    status: str,
) -> None:
    failures, _matched, _stale = gate(
        [f"    x.y.z__mutmut_1: {status}"], ["x.y.*"], set()
    )
    assert failures == [("x.y.z__mutmut_1", status)]


def test_main_returns_one_when_a_gated_mutant_survived(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("    faridasadov_calculator.evaluator.foo__mutmut_1: survived\n"),
    )
    assert main(["--globs", _GLOB, "--baseline", "scripts/does-not-exist.txt"]) == 1
    stderr = capsys.readouterr().err
    assert "faridasadov_calculator.evaluator.foo__mutmut_1: survived" in stderr
    assert "1 of 1 gated mutants" in stderr


def test_main_passes_when_every_gated_mutant_was_killed_or_accepted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    baseline = tmp_path / "baseline.txt"
    baseline.write_text(
        "faridasadov_calculator.evaluator.bar__mutmut_2\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            "    faridasadov_calculator.evaluator.foo__mutmut_1: killed\n"
            "    faridasadov_calculator.evaluator.bar__mutmut_2: survived\n"
            "    faridasadov_calculator.cas.qux__mutmut_3: survived\n"
        ),
    )
    assert main(["--globs", _GLOB, "--baseline", str(baseline)]) == 0
    assert "all 2 gated mutants were killed" in capsys.readouterr().out


def test_main_fails_when_the_globs_match_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # An empty gate must not pass silently: it means a typo or a run that
    # never happened, not a clean result.
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("    faridasadov_calculator.cas.x__mutmut_1: killed\n"),
    )
    assert main(["--globs", _GLOB]) == 1
    assert "no mutants matched" in capsys.readouterr().err


def test_main_advisory_reports_survivors_without_failing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--advisory`` is the visibility mode for ungated modules.

    Survivors are listed for the nightly summary but exit zero; the
    no-match guard still fails so a typo'd glob cannot pass quietly.
    """
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("    faridasadov_calculator.cas.foo__mutmut_1: survived\n"),
    )
    advisory_glob = "faridasadov_calculator.cas.*"
    assert main(["--globs", advisory_glob, "--advisory"]) == 0
    stderr = capsys.readouterr().err
    assert "faridasadov_calculator.cas.foo__mutmut_1: survived" in stderr
    assert "1 of 1 advisory mutants" in stderr
    assert "advisory mode" in stderr

    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("    faridasadov_calculator.cas.x__mutmut_1: killed\n"),
    )
    assert main(["--globs", _GLOB, "--advisory"]) == 1
    assert "no mutants matched" in capsys.readouterr().err


def test_gate_tolerates_blank_and_header_lines() -> None:
    failures, matched, stale = gate(
        ["", "\n", "Mutant results", "--------------", "    a.b__mutmut_1: killed"],
        ["a.*"],
        set(),
    )
    assert not failures and not stale
    assert matched == [("a.b__mutmut_1", "killed")]


def test_write_baseline_keeps_only_newly_accepted_gated_survivors(
    tmp_path: Path,
) -> None:
    lines = [
        "    x.y.a__mutmut_1: survived",
        "    x.y.b__mutmut_2: killed",
        "    x.y.c__mutmut_3: timeout",
        "    x.y.f__mutmut_6: segfault",
        "    other.e__mutmut_5: survived",
    ]
    baseline = tmp_path / "baseline.txt"
    written, unchecked = write_baseline(lines, ["x.y.*"], baseline)
    # Killed/timeout need no entry; the survivor outside the globs is out
    # of scope; segfaults (crashing workers) are accepted like survivors.
    assert (written, unchecked) == (2, 0)
    assert baseline.read_text(encoding="utf-8") == (
        BASELINE_HEADER + "x.y.a__mutmut_1\nx.y.f__mutmut_6\n"
    )


def test_write_baseline_refuses_partial_runs_without_touching_the_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    baseline = tmp_path / "baseline.txt"
    baseline.write_text("old\n", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            "    x.y.a__mutmut_1: survived\n    x.y.b__mutmut_2: not checked\n"
        ),
    )
    assert (
        main(["--globs", "x.y.*", "--baseline", str(baseline), "--write-baseline"]) == 1
    )
    assert "not checked" in capsys.readouterr().err
    # The refusal leaves the previous baseline untouched.
    assert baseline.read_text(encoding="utf-8") == "old\n"


def test_gate_does_not_accept_unchecked_baseline_mutants() -> None:
    name = "x.y.a__mutmut_1"
    failures, matched, _ = gate([f"{name}: not checked"], ["x.y.*"], {name})
    assert failures == [(name, "not checked")]
    assert matched == failures
