"""Score a split-only batch (0 calls): is the same idea split the same way every time?

Reads the saved job folders of N probe runs (the kit's stop_after_decomposition path),
each stopped at the finish check, and prints one row per sample plus the pass marks,
which are fixed here, before any sample is paid for:

1. Components: every sample has the same set of gold components (the labellers' sheet).
2. Count: the reconciled core target count (the finish check's) is the same in at least
   ``SAME_AT_LEAST[N]`` of the N samples (4 of 5; 2 of 3), within ``WITHIN`` in the
   others, and at most ``MAX_TARGETS`` in every sample.
3. No gold part lost: every gold component appears in every sample.
4. Wrong pairs: no settled pair joins two parts with different gold labels.

A sample that stopped before the finish check for any other reason is a FAILED sample:
it fails every mark and is reported with the kind of error that stopped it (the error's
type only, never its text). N must be 3 or 5, as the card offers.

Marks 1, 3 and 4 need the labels file (``--labels``): JSON of
``{"<sample folder name>": {"<part id>": "<gold label>", ...}, ...}`` filled by the two
labellers from the sheet this script prints (``--sheet``). Without it only mark 2 is
scored and the others are reported as "needs labels". Prints ids, labels and counts
only, never idea text.

Usage: split_stability.py JOB_DIR [JOB_DIR ...] [--labels FILE] [--sheet]
"""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from novelty_harness.mcu.alignment import CONFIRMED_NOTE

SAME_AT_LEAST = {5: 4, 3: 2}  # samples that must share the most common count
WITHIN = 1
MAX_TARGETS = 8
PAIR_ITEMS = {"UNRESOLVED", "DISTINCT"}


@dataclass(frozen=True)
class Sample:
    name: str
    targets: int
    parts: int
    combinations: int
    reading_a: int
    reading_b: int
    settled: tuple[tuple[str, str], ...]
    pair_items: int
    elements: int
    typed: int
    labels: dict[str, str]  # part id (after the rules) -> its label, for the sheet


def _json(path: Path) -> dict[str, Any]:
    value: object = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not an object")
    return cast(dict[str, Any], value)


def _rows(value: object) -> list[dict[str, Any]]:
    return [cast(dict[str, Any], v) for v in cast(list[object], value or []) if isinstance(v, dict)]


def _name(job: Path) -> str:
    job = job.resolve()
    return job.parent.name if job.name == "job" else job.name


class FailedSample(ValueError):
    """A sample that stopped before the finish check."""


def _cause(job: Path) -> str:
    failure = job / "worker-failure.json"
    if not failure.exists():
        return "no finish check and no failure record"
    try:
        record = _json(failure)
    except ValueError:
        return "unreadable failure record"
    kind = record.get("error_type") or record.get("type") or record.get("category")
    return f"stopped early ({kind})" if isinstance(kind, str) else "stopped early"


def load(job: Path) -> Sample:
    if not (job / "finish-check-v1.json").exists():
        raise FailedSample(_cause(job))
    prep = job / "preparation"
    finish = _json(job / "finish-check-v1.json")
    alignment = _json(prep / "mcu_alignment.json")
    reconciliation = _json(prep / "mcu_reconciliation.json")
    scope = _json(job / "part-scope-v1.json") if (job / "part-scope-v1.json").exists() else {}
    pairs = _rows(alignment.get("pairs"))
    # Settled as the pairing rule settles: an exact match, or a pair the call confirmed.
    settled = tuple(
        sorted(
            (str(p["left_mcu_id"]), str(p["right_mcu_id"]))
            for p in pairs
            if p.get("relation") == "EQUIVALENT"
            or (
                CONFIRMED_NOTE in cast(list[str], p.get("structural_reasons") or [])
                and p.get("relation") not in PAIR_ITEMS
            )
        )
    )
    left = {str(p["left_mcu_id"]) for p in pairs}
    right = {str(p["right_mcu_id"]) for p in pairs}
    left |= {str(x) for x in cast(list[object], alignment.get("unmatched_left") or [])}
    right |= {str(x) for x in cast(list[object], alignment.get("unmatched_right") or [])}
    targets, parts = finish.get("targets"), finish.get("parts")
    if not isinstance(targets, int) or not isinstance(parts, int):
        raise FailedSample("the finish check has no target count")
    return Sample(
        name=_name(job),
        targets=targets,
        parts=parts,
        combinations=len(_rows(reconciliation.get("combinations"))),
        reading_a=len(left),
        reading_b=len(right),
        settled=settled,
        pair_items=sum(1 for p in pairs if p.get("relation") in PAIR_ITEMS),
        elements=len(_rows(scope.get("core_elements"))),
        typed=len(_rows(scope.get("typed_attributes"))),
        labels={
            str(c["mcu"]["mcu_id"]): str(c["mcu"]["label"])
            for name in ("mcu_candidates_A.json", "mcu_candidates_B.json")
            for c in _rows(_json(prep / name).get("candidates"))
            if str(c["mcu"]["mcu_id"]) in left | right
        },
    )


def count_mark(samples: list[Sample], n: int) -> tuple[bool, str]:
    counts = [s.targets for s in samples]
    if len(samples) < n:
        return False, f"only {len(samples)} of {n} samples reached the finish check"
    mode, times = Counter(counts).most_common(1)[0]
    ok = (
        times >= SAME_AT_LEAST[n]
        and all(abs(c - mode) <= WITHIN for c in counts)
        and all(c <= MAX_TARGETS for c in counts)
    )
    return ok, f"counts {counts}, most common {mode} x{times}"


def label_marks(
    samples: list[Sample], labels: dict[str, dict[str, str]]
) -> dict[str, tuple[bool, str]]:
    """Marks 1, 3 and 4 from the labellers' sheet (labels per sample, by part id; the
    alignment's ids are the readings' ids, so pairs are labelled through both)."""
    per: dict[str, set[str]] = {
        s.name: {v for k, v in labels.get(s.name, {}).items() if v and k in s.labels}
        for s in samples
    }
    gold: set[str] = set()
    for got in per.values():
        gold |= got
    same = len({frozenset(v) for v in per.values()}) == 1
    lost = {name: sorted(gold - got) for name, got in per.items() if gold - got}
    wrong = {
        s.name: [
            (a, b)
            for a, b in s.settled
            if labels.get(s.name, {}).get(a)
            and labels.get(s.name, {}).get(b)
            and labels[s.name][a] != labels[s.name][b]
        ]
        for s in samples
    }
    wrong = {k: v for k, v in wrong.items() if v}
    return {
        "1 same components": (same and bool(gold), f"{len(gold)} gold labels seen"),
        "3 no gold part lost": (not lost, f"lost {lost}" if lost else "none lost"),
        "4 no wrong pair": (not wrong, f"wrong {wrong}" if wrong else "none"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("jobs", nargs="+", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--sheet", action="store_true")
    args = parser.parse_args(argv)
    n = len(args.jobs)
    if n not in SAME_AT_LEAST:
        parser.error("give 3 or 5 sample folders, as the card offers")
    if len({_name(j) for j in args.jobs}) != n:
        parser.error("each sample folder needs its own name")
    samples: list[Sample] = []
    failed: dict[str, str] = {}
    for job in args.jobs:
        try:
            samples.append(load(job))
        except FailedSample as error:
            failed[_name(job)] = str(error)
    print(
        "sample | targets | parts | combinations | A | B | settled | pair items | elements | typed"
    )
    for s in samples:
        print(
            f"{s.name} | {s.targets} | {s.parts} | {s.combinations} | {s.reading_a} | "
            f"{s.reading_b} | {len(s.settled)} | {s.pair_items} | {s.elements} | {s.typed}"
        )
    for name, cause in failed.items():
        print(f"{name} | FAILED SAMPLE: {cause}")
    marks = {"2 count": count_mark(samples, n)}
    if failed:
        for name in ("1 same components", "3 no gold part lost", "4 no wrong pair"):
            marks[name] = (False, f"{len(failed)} failed sample(s)")
    elif args.labels:
        marks |= label_marks(samples, json.loads(args.labels.read_text()))
    else:
        for name in ("1 same components", "3 no gold part lost", "4 no wrong pair"):
            marks[name] = (False, "needs labels")
    for name, (ok, why) in sorted(marks.items()):
        print(f"mark {name}: {'PASS' if ok else 'FAIL'} ({why})")
    if args.sheet:
        for s in samples:
            print(f"\nsheet {s.name}: settled pairs {list(s.settled)}")
            for mcu_id, label in sorted(s.labels.items()):
                print(f"  {mcu_id}: {label}")
    return 0 if all(ok for ok, _ in marks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
