"""Score a sampling batch (0 calls): is the same idea split the same way every time?

Reads the saved job folders of N probe runs (the kit's stop_after_decomposition path,
run on main e49170a with the eight merged rules), each stopped at the finish check.
For every sample it prints two rows:

- AS RUN: the finish check's own count, as the sample ran (context; no pass mark).
- REPLAY: the same saved answers replayed at 0 calls with typed parts (ADR-130), the
  settled-partner guard (ADR-132) and the ranking cap (ADR-134) at 8 targets, reusing
  the sample's own alignment answer once (as a run would: the call is not asked
  again after the cap, and pairs between core parts stay as they were). Its core set
  is what a run under those rules would judge in full; everything beyond the cut is an
  element.

The ranking order (ADR-134, ``novelty_harness.mcu.ranked_core``) and these pass marks
are fixed here, before any sample is paid for. If either changes after the samples are
seen, a second small batch must confirm the change. All six marks are on the REPLAY:

1. Same true parts core: every sample has the same set of gold labels among its core
   parts.
2. None demoted: in every sample, every gold label found among its parts as decomposed
   is core. A gold part set aside earlier (structural scope, typed parts) also counts
   as demoted here, which is the strict reading.
3. At most ``MAX_TARGETS`` core targets in every sample. This is the replay's upper
   bound (settled pairs, unpaired parts, both readings' combinations), which the cap
   holds by construction; the mark checks the replay itself, not the reconciliation.
4. No wrong pair: no pair the replay treats as settled (equivalent, or confirmed by
   the call and not open), between core parts, joins two different gold labels.
5. Stable count: the core count is the same in at least ``SAME_AT_LEAST[N]`` of the N
   samples (4 of 5; 2 of 3) and within ``WITHIN`` in the others.
6. Few refusals (ADR-134 step 2, added before any sample exists): a run whose cap would
   cut a tie between an element and a core part (any alignment pair, a shared quote, or
   an open pair with either side beyond the cut) is refused at the finish check. No
   such refusal in at least ``SAME_AT_LEAST[N]`` of the N samples (4 of 5; 2 of 3).
   Marks 1 to 5 still score such a sample's capped replay, so the order is judged on
   every sample.

A sample whose replay stops (the cap would leave a reading with no parts, ADR-134 rule
8) is a FAILED sample too. The replay uses a maximum of 8, the batch's setting.
A sample that stopped before the finish check for any other reason is a FAILED sample:
it fails every mark and is reported with the kind of error that stopped it (the error's
type only, never its text). N must be 3 or 5, as the card offers.

SECONDARY ANALYSIS (fixed in writing before any sample was seen; it changes nothing in
the pipeline, in marks 1 to 6 or in the exit code): the same replay under a "pull-in"
order. Combinations; settled pairs not step-like; then the open partners (UNRESOLVED
or DISTINCT) of parts already core, in the order of their core partner; then unpaired
members not step-like; step-like parts; the rest. The refusal test is the same. It is
printed after the primary marks as "secondary" rows and "secondary mark" lines.

Marks 1, 2 and 4 need the labels file (``--labels``): JSON of
``{"<sample>": {"A:<part id>": "<gold label>", "B:<part id>": ..., ...}, ...}``, every
part of both readings as decomposed, filled by the two labellers from the sheet this
script prints (``--sheet``); a part that is not a true component gets an empty label.
Without it only marks 3 and 5 are scored and the others are reported as "needs labels".
Prints ids, labels and counts only, never idea text.

Usage: split_stability.py JOB_DIR [JOB_DIR ...] [--labels FILE] [--sheet]
"""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from unittest import mock

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu import ranked_core
from novelty_harness.mcu.alignment import (
    ALIGNMENT_V3_VERSION,
    CONFIRMED_NOTE,
    AlignmentProposal,
    align_decompositions,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.ranked_core import (
    UNSETTLED,
    apply_ranked_core,
    cut_ties,
    restrict_alignment,
    upper_bound,
)
from novelty_harness.mcu.structural_scope import apply_structural_scope
from novelty_harness.mcu.typed_parts import apply_typed_parts
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec

SAME_AT_LEAST = {5: 4, 3: 2}  # samples that must share the most common core count
WITHIN = 1
MAX_TARGETS = 8
MARKS = (
    "1 same true parts core",
    "2 none demoted",
    "3 at most 8 core",
    "4 no wrong pair",
    "5 stable count",
    "6 few refusals",
)
LABEL_MARKS = (MARKS[0], MARKS[1], MARKS[3])


@dataclass(frozen=True)
class Sample:
    name: str
    as_run_targets: int  # the finish check's count as the sample ran
    before_cap: int  # replay: upper bound with typed parts and the guard, before the cap
    core: int  # replay: upper bound after the cap
    core_parts: frozenset[str]  # "A:<id>" / "B:<id>" kept as core parts
    all_parts: frozenset[str]  # every part of both readings as decomposed
    settled: tuple[tuple[str, str], ...]  # replay, after the cap ("A:<id>", "B:<id>")
    elements: int
    typed: int
    labels: dict[str, str]  # "A:<id>" -> the part's label, for the sheet
    refused: tuple[tuple[str, str, str], ...] = ()  # ties the cap would cut


def _json(path: Path) -> dict[str, Any]:
    value: object = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not an object")
    return cast(dict[str, Any], value)


def _name(job: Path) -> str:
    job = job.absolute()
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


class _SavedAnswer:
    """Replays the sample's own alignment answer for the pairs the replay lists."""

    def __init__(self, mappings: list[dict[str, Any]]) -> None:
        self.mappings = mappings

    async def run(
        self, spec: SemanticTaskSpec[Any], instruction: str, blocks: list[ContextBlock]
    ) -> AlignmentProposal:
        listed = {(d["left_mcu_id"], d["right_mcu_id"]) for d in json.loads(blocks[0].text)}
        return AlignmentProposal.model_validate(
            {
                "prompt_version": ALIGNMENT_V3_VERSION,
                "mappings": [
                    m for m in self.mappings if (m["left_mcu_id"], m["right_mcu_id"]) in listed
                ],
            }
        )


def _saved_mappings(job: Path) -> list[dict[str, Any]]:
    path = job / "model-results.jsonl"
    found: list[dict[str, Any]] = []
    if path.exists():
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("task") == "align_mcus":
                found = list(row["result"]["data"]["mappings"])
    return found


async def _align(a: MCUDecomposition, b: MCUDecomposition, runner: _SavedAnswer) -> Any:
    return await align_decompositions(
        a,
        b,
        runner=runner,  # pyright: ignore[reportArgumentType]
        rule="call-confirmed-v2",
        links_to_combination=True,
        separate_settled=True,
    )


def pull_in_units(left: MCUDecomposition, right: MCUDecomposition, aligned: Any) -> list[Any]:
    """The secondary order: the primary one, with the open partners of the settled pairs'
    parts moved up right after the settled pairs, in the order of their core partner."""
    units = _PRIMARY_RANK_UNITS(left, right, aligned)
    head = [u for u in units if u.tier in ("combination", "pair")]
    placed = {id(u) for u in head}
    single: dict[Any, Any] = {
        u.members[0]: u for u in units if not u.combination and len(u.members) == 1
    }
    pulled: list[Any] = []
    for u in head:
        if u.combination:
            continue
        for reading, mid in u.members:
            partners = sorted(
                (
                    ("B", p.right_mcu_id) if reading == "A" else ("A", p.left_mcu_id)
                    for p in aligned.pairs
                    if p.relation in UNSETTLED
                    and (p.left_mcu_id if reading == "A" else p.right_mcu_id) == mid
                ),
                key=lambda m: units.index(single[m]) if m in single else len(units),
            )
            for partner in partners:
                unit = single.get(partner)
                if unit is not None and id(unit) not in placed:
                    placed.add(id(unit))
                    pulled.append(unit)
    return [*head, *pulled, *(u for u in units if id(u) not in placed)]


_PRIMARY_RANK_UNITS = ranked_core.rank_units


def load(job: Path, secondary: bool = False) -> Sample:
    if secondary:
        with mock.patch.object(ranked_core, "rank_units", pull_in_units):
            return load(job)
    if not (job / "finish-check-v1.json").exists():
        raise FailedSample(_cause(job))
    prep = job / "preparation"
    finish = _json(job / "finish-check-v1.json")
    targets = finish.get("targets")
    if not isinstance(targets, int):
        raise FailedSample("the finish check has no target count")
    raw_a = MCUDecomposition.model_validate_json((prep / "mcu_candidates_A.json").read_text())
    raw_b = MCUDecomposition.model_validate_json((prep / "mcu_candidates_B.json").read_text())
    idea = CanonicalIdeaRepresentation.model_validate_json(
        (prep / "canonical_idea_initial.json").read_text()
    )
    # As the eight merged rules ran it (structural-scope-v2, set-aside-features-v1) ...
    a, b, _ = apply_structural_scope(raw_a, raw_b, keep_shared_steps=True, carry_features=True)
    # ... plus the new rules, replayed.
    a, b, typed = apply_typed_parts(a, b, idea)
    runner = _SavedAnswer(_saved_mappings(job))
    aligned = asyncio.run(_align(a, b, runner))
    before = upper_bound(a, b, aligned)
    try:
        a2, b2, rows = apply_ranked_core(a, b, aligned, MAX_TARGETS)
    except ValueError as error:  # rule 8: the cap would leave a reading with no parts
        raise FailedSample(f"replay stopped ({error})") from error
    aligned2 = restrict_alignment(aligned, a2, b2) if rows else aligned
    labels = {
        f"{r}:{c.mcu.mcu_id}": c.mcu.label
        for r, d in (("A", raw_a), ("B", raw_b))
        for c in d.candidates
    }
    return Sample(
        name=_name(job),
        as_run_targets=targets,
        before_cap=before,
        core=upper_bound(a2, b2, aligned2),
        core_parts=frozenset(
            {f"A:{c.mcu.mcu_id}" for c in a2.candidates}
            | {f"B:{c.mcu.mcu_id}" for c in b2.candidates}
        ),
        all_parts=frozenset(labels),
        settled=tuple(
            sorted(
                (f"A:{p.left_mcu_id}", f"B:{p.right_mcu_id}")
                for p in aligned2.pairs
                if p.relation == "EQUIVALENT"
                or (CONFIRMED_NOTE in p.structural_reasons and p.relation not in UNSETTLED)
            )
        ),
        elements=len(rows),
        typed=len(typed),
        labels=labels,
        refused=cut_ties(aligned, (a, b), (a2, b2)),
    )


def count_marks(samples: list[Sample], n: int) -> dict[str, tuple[bool, str]]:
    counts = [s.core for s in samples]
    if len(samples) < n:
        short = f"only {len(samples)} of {n} samples reached the finish check"
        return {MARKS[2]: (False, short), MARKS[4]: (False, short), MARKS[5]: (False, short)}
    mode, times = Counter(counts).most_common(1)[0]
    stable = times >= SAME_AT_LEAST[n] and all(abs(c - mode) <= WITHIN for c in counts)
    refused = [s.name for s in samples if s.refused]
    return {
        MARKS[2]: (all(c <= MAX_TARGETS for c in counts), f"core counts {counts}"),
        MARKS[4]: (stable, f"core counts {counts}, most common {mode} x{times}"),
        MARKS[5]: (
            n - len(refused) >= SAME_AT_LEAST[n],
            f"refused {refused}" if refused else "none refused",
        ),
    }


def label_marks(
    samples: list[Sample], labels: dict[str, dict[str, str]]
) -> dict[str, tuple[bool, str]]:
    """Marks 1, 2 and 4 from the labellers' agreed sheet."""
    core: dict[str, set[str]] = {}
    lost: dict[str, list[str]] = {}
    wrong: dict[str, list[tuple[str, str]]] = {}
    for s in samples:
        sheet = labels.get(s.name, {})
        gold = {v for k, v in sheet.items() if v and k in s.all_parts}
        core[s.name] = {v for k, v in sheet.items() if v and k in s.core_parts}
        if gold - core[s.name]:
            lost[s.name] = sorted(gold - core[s.name])
        bad = [
            (x, y) for x, y in s.settled if sheet.get(x) and sheet.get(y) and sheet[x] != sheet[y]
        ]
        if bad:
            wrong[s.name] = bad
    seen: set[str] = set()
    for got in core.values():
        seen |= got
    same = bool(seen) and len({frozenset(v) for v in core.values()}) == 1
    return {
        MARKS[0]: (same, f"{len(seen)} gold labels core across samples"),
        MARKS[1]: (not lost, f"demoted {lost}" if lost else "none demoted"),
        MARKS[3]: (not wrong, f"wrong {wrong}" if wrong else "none"),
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
        "sample | as run | replay before cap | replay core | elements | typed | settled | refused"
    )
    for s in samples:
        print(
            f"{s.name} | {s.as_run_targets} | {s.before_cap} | {s.core} | {s.elements} | "
            f"{s.typed} | {len(s.settled)} | "
            + (f"refused: the cap would cut a tie {list(s.refused)}" if s.refused else "no")
        )
    for name, cause in failed.items():
        print(f"{name} | FAILED SAMPLE: {cause}")
    marks = count_marks(samples, n)
    if failed:
        for name in LABEL_MARKS:
            marks[name] = (False, f"{len(failed)} failed sample(s)")
    elif args.labels:
        marks |= label_marks(samples, json.loads(args.labels.read_text()))
    else:
        for name in LABEL_MARKS:
            marks[name] = (False, "needs labels")
    for name in MARKS:
        ok, why = marks[name]
        print(f"mark {name}: {'PASS' if ok else 'FAIL'} ({why})")
    _secondary(args, n)
    if args.sheet:
        for s in samples:
            print(f"\nsheet {s.name}: replay settled pairs {list(s.settled)}")
            for key, label in sorted(s.labels.items()):
                print(f"  {key}: {label}{'' if key in s.core_parts else '  [element]'}")
    return 0 if all(ok for ok, _ in marks.values()) else 1


def _secondary(args: argparse.Namespace, n: int) -> None:
    """The secondary analysis: printed only, never part of the exit code."""
    print("\nSECONDARY (pull-in order; analysis only)")
    samples: list[Sample] = []
    failed: list[str] = []
    for job in args.jobs:
        try:
            samples.append(load(job, secondary=True))
        except FailedSample as error:
            failed.append(_name(job))
            print(f"secondary {_name(job)} | FAILED SAMPLE: {error}")
    for s in samples:
        print(
            f"secondary {s.name} | core {s.core} | elements {s.elements} | "
            + (f"refused: the cap would cut a tie {list(s.refused)}" if s.refused else "no")
        )
    marks = count_marks(samples, n)
    if failed:
        for name in LABEL_MARKS:
            marks[name] = (False, f"{len(failed)} failed sample(s)")
    elif args.labels:
        sheet = json.loads(args.labels.read_text())
        marks |= label_marks(samples, sheet)
        for s in samples:
            gold = {k: v for k, v in sheet.get(s.name, {}).items() if v and k in s.all_parts}
            core = sorted({v for k, v in gold.items() if k in s.core_parts})
            lost = sorted(set(gold.values()) - set(core))
            print(f"secondary {s.name} | gold core {core} | demoted {lost}")
    else:
        for name in LABEL_MARKS:
            marks[name] = (False, "needs labels")
    for name in MARKS:
        ok, why = marks[name]
        print(f"secondary mark {name}: {'PASS' if ok else 'FAIL'} ({why})")


if __name__ == "__main__":
    raise SystemExit(main())
