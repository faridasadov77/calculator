"""Gate a mutmut run: fail when a mutant in a gated path did not die.

``mutmut run`` exits 0 even when mutants survive, so a nightly inventory
step can only report. This filter makes a targeted subset enforceable: it
reads ``mutmut results --all true`` (lines of the form::

    faridasadov_calculator.evaluator.x__mutmut_3: survived

), keeps the mutants whose dotted name matches one of the whitespace-
separated ``--globs`` patterns (fnmatch, applied to mutmut's dotted mutant
names), and exits non-zero unless every matched mutant was killed or
otherwise caught (``timeout`` and ``caught by type check`` count as caught,
matching mutmut's own scoring).

The curated critical paths contain pre-existing survivors — equivalent
mutants no test can kill — listed one-per-line in ``--baseline``
(``scripts/mutation_gate_baseline.txt``). A matched mutant named in the
baseline is accepted, so the gate fails only on survivors that are *new*
there; adding a baseline line is an explicit, reviewed acknowledgement.
Baseline entries that match the globs but whose mutants were since killed
or renumbered are reported as stale but do not fail the run; entries
outside the globs are simply out of scope. A glob that matches nothing
also fails: an empty gate would silently pass on a typo or before any run
happened.

``--advisory`` reports the same failures but exits zero: it is for
modules that should get nightly mutation visibility (the ungated
``cas``/``tokenizer``/``functions`` paths) before they are strict enough
to join ``MUTATION_GATE_GLOBS``. Only the no-match guard still fails
advisory runs, so a typo'd glob or a run that never happened stays loud.
"""

from __future__ import annotations

import argparse
import fnmatch
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

# Statuses that mean the mutation was detected. ``timeout`` and
# ``caught by type check`` count as kills in mutmut's own badge scoring;
# ``skipped`` is an explicit mutmut skip, not a survivor.
PASSING_STATUSES = frozenset({"killed", "timeout", "caught by type check", "skipped"})

# Statuses a baseline entry may come from: mutants that did not die and
# cannot simply be waited out. ``not checked`` is deliberately excluded so
# a partial run can never bless mutants that were never exercised.
BASELINE_STATUSES = frozenset(
    {"survived", "segfault", "no tests", "suspicious", "check was interrupted by user"}
)


def split_results_line(line: str) -> tuple[str, str] | None:
    """Parse one ``mutmut results`` line into ``(mutant name, status)``."""
    name, separator, status = line.strip().rpartition(": ")
    if not separator or not name or not status:
        return None
    return name, status


def load_baseline(path: Path) -> set[str]:
    """Read accepted mutant names from ``path`` (``#`` comments allowed)."""
    if not path.is_file():
        return set()
    names: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            names.add(stripped)
    return names


def gate(
    lines: Iterable[str], globs: Sequence[str], baseline: frozenset[str] | set[str]
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[str]]:
    """Return ``(failures, matched, stale_baseline)`` for results and globs."""
    matched: list[tuple[str, str]] = []
    for line in lines:
        parsed = split_results_line(line)
        if parsed is None:
            continue
        name, status = parsed
        if any(fnmatch.fnmatch(name, pattern) for pattern in globs):
            matched.append(parsed)
    failures = [
        (name, status)
        for name, status in matched
        if status not in PASSING_STATUSES
        and not (status in BASELINE_STATUSES and name in baseline)
    ]
    seen = {name for name, _status in matched}
    # Stale means "the baseline expects this mutant (it matches the globs)
    # but the run never produced it" — entries outside the globs belong to
    # a different gate and are not this run's business.
    stale = sorted(
        name
        for name in baseline
        if name not in seen and any(fnmatch.fnmatch(name, pattern) for pattern in globs)
    )
    return failures, matched, stale


BASELINE_HEADER = """\
# Mutants accepted by the mutation gate (scripts/mutation_gate.py).
#
# Every entry is a mutant in MUTATION_GATE_GLOBS that survived the last
# full `make mutation` run (or crashed the worker) and is deliberately
# tolerated: most are equivalent mutants - translated help text, argparse
# metavar strings, defensive fallbacks arithmetic cannot reach. A mutant
# NOT listed here that was not killed fails the gate, so adding a line is
# an explicit acknowledgement, reviewed like code.
#
# Regenerate only after a full `make mutation` run (a partial run would
# drop entries whose mutants were not re-checked; `make mutation-baseline`
# refuses to write in that case):
#   make mutation-baseline PYTHON=.venv/bin/python
"""


def write_baseline(
    lines: Iterable[str], globs: Sequence[str], path: Path
) -> tuple[int, int]:
    """Rewrite the baseline file from result lines; return (written, unchecked).

    Only mutants that did not die (:data:`BASELINE_STATUSES`) and match a
    glob are written. When any gated mutant was never checked the baseline
    is left untouched and the unchecked count is returned, so a partial run
    cannot silently drop accepted entries.
    """
    written: set[str] = set()
    unchecked = 0
    for line in lines:
        parsed = split_results_line(line)
        if parsed is None:
            continue
        name, status = parsed
        if not any(fnmatch.fnmatch(name, pattern) for pattern in globs):
            continue
        if status == "not checked":
            unchecked += 1
        elif status in BASELINE_STATUSES:
            written.add(name)
    if unchecked:
        return 0, unchecked
    path.write_text(
        BASELINE_HEADER + "\n".join(sorted(written)) + "\n", encoding="utf-8"
    )
    return len(written), 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--globs",
        required=True,
        help="whitespace-separated fnmatch globs over mutmut mutant names",
    )
    parser.add_argument(
        "--baseline",
        default="scripts/mutation_gate_baseline.txt",
        help="file of accepted mutant names (%(default)s)",
    )
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="rewrite the baseline from stdin instead of gating",
    )
    parser.add_argument(
        "--advisory",
        action="store_true",
        help="report survivors without failing (visibility for ungated modules)",
    )
    arguments = parser.parse_args(argv)
    globs = arguments.globs.split()
    baseline_path = Path(arguments.baseline)
    if arguments.write_baseline:
        written, unchecked = write_baseline(sys.stdin, globs, baseline_path)
        if unchecked:
            print(
                f"mutation baseline: {unchecked} gated mutants were not checked; "
                "run a full `make mutation` before refreshing (baseline not written)",
                file=sys.stderr,
            )
            return 1
        print(f"mutation baseline: wrote {written} entries to {baseline_path}")
        return 0
    baseline = load_baseline(baseline_path)
    failures, matched, stale = gate(sys.stdin, globs, baseline)

    if not matched:
        print(
            "mutation gate: no mutants matched "
            f"{', '.join(globs)} — run `make mutation` first",
            file=sys.stderr,
        )
        return 1
    for name, status in failures:
        print(f"mutation gate: {name}: {status}", file=sys.stderr)
    if failures:
        accepted = sum(
            1
            for name, status in matched
            if status not in PASSING_STATUSES and name in baseline
        )
        scope = "advisory mutants" if arguments.advisory else "gated mutants"
        print(
            f"mutation gate: {len(failures)} of {len(matched)} {scope} "
            f"were not killed ({accepted} accepted by the baseline)",
            file=sys.stderr,
        )
        if arguments.advisory:
            print(
                "mutation gate: advisory mode — survivors reported, not failing",
                file=sys.stderr,
            )
            return 0
        return 1
    print(
        f"mutation gate: all {len(matched)} gated mutants were killed or "
        f"accepted by the baseline ({len(stale)} stale baseline entries)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
