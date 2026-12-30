"""Score the typed decomposition batch (ADR-140) at 0 calls, from saved job folders.

The marks are fixed in docs/evaluation/ADR-140-marks.md, frozen with this script in one
commit before any sample exists. If a mark or this script changes after a sample is seen,
a second batch must confirm the change.

Each sample is a probe run (the kit's stop_after_decomposition path) of one idea, stopped
at the finish check. The script reads, per sample: finish-check-v1.json (targets as run,
refusals), run-settings.json (the rules named), model-results.jsonl (each reading's
accepted typed answer, replayed through ADR-140's reshape and fold and checked against
the saved folded reading), preparation/ (the saved readings, alignment, reconciliation,
version, construction and structural review, from which the part scope is derived again
at 0 calls under the rules the sample named) and part-scope-v1.json (the typed records).

Labels: two labellers map, blind, every item of every reading to a gold part, from the
sheet this script prints (``--sheet``). An item is a candidate as answered
(``A:<mcu id>``, sub-parts and attached steps included) or an operation
sentence of the whole-idea combination (``A:op:<n>``). Besides the gold ids, a labeller
may write STEP (an operating step), BEHAVIOUR (how a part acts or must not act), WHOLE
(a part that restates the whole idea) or "" (none of these). Blocking items on a
relay component target (listed on the sheet by number) are marked FOLDONLY when the only
difference behind them is the whole-idea combination's step or behaviour features
(FOLDONLY:DOUBLE when that difference is a word-for-word double of a sentence both
readings gave, ADR-140's stated limit), else "". Labels
file (one per labeller): ``{"samples": {"<sample>": {"idea": "relay"|"D02"|"D05"|"D07"|
"D10", "items": {"A:<key>": "<label>"}, "blocks": {"<n>": "FOLDONLY"|"FOLDONLY:DOUBLE"|""},
"ends": {"A"|"B": "LOSS: <what was lost>"|"DEADEND"}}}}`` (``ends`` only for a reading
whose decomposition ended on a retention refusal, mark 6b).
A mark
that needs labels passes only if it passes under BOTH files.

Prints ids, kinds, counts and labels only, never idea text or model text.

Usage: typed_batch_score.py JOB_DIR [JOB_DIR ...] --labels CLOUD.json --labels MAC.json
       typed_batch_score.py JOB_DIR [JOB_DIR ...] --sheet
"""

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope
from novelty_harness.domain.idea import ArtifactProvenance, CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.mcu.alignment import CONFIRMED_NOTE, DecompositionAlignment
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.overrides import MCUVersion
from novelty_harness.mcu.reference_critic import ReconciliationResultV2, StructuralReviewV2
from novelty_harness.mcu.reference_models import ReconciliationConstructionV1
from novelty_harness.mcu.typed_decomposition import (
    TYPED_A_VERSION,
    TYPED_B_VERSION,
    TYPED_NOT_KEPT,
    TypedDecomposition,
    attached_steps,
    fold_with_notes,
    shape_of,
)

RELAY = "relay"
GOLD: dict[str, tuple[str, ...]] = {
    # The whole idea is the whole-idea combination, never a gold part here.
    # The relay draft's five gold components, by neutral id; which is which is in the
    # private gold mapping, never committed (ADR-140-marks.md).
    RELAY: ("R1", "R2", "R3", "R4", "R5"),
    "D02": ("P1", "P2", "P3", "P4"),
    "D05": ("P1", "P2"),
    "D07": ("P1", "P2", "P3", "P4", "P5"),
    "D10": tuple(f"P{n}" for n in range(1, 12)),
}
D02_STEP = "P4"  # its novel step, carried by the channels (P3)
D05_PARTS = ("P1", "P2")
RESERVED = ("STEP", "BEHAVIOUR", "WHOLE")
BATCH = {RELAY: 5, "D02": 1, "D05": 1, "D07": 1, "D10": 1}
UNSETTLED = ("UNRESOLVED", "DISTINCT")
MARKS = (
    "1 relay: same gold parts are targets",
    "2 no gold part lost",
    "3 targets as run and refusals",
    "3b relay: no step or behaviour is a target",
    "4 relay: no wrong settled pair",
    "5 relay: stable target count",
    "6 at most 1 sample ends early",
    "7 D07: gold parts stand as top-level parts",
    "8 D02: novel step treated alike",
    "9 D05: no refusal, P1 and P2 top-level",
    "10 idea kinds differ in at most 1 sample",
    "11 relay: no blocked component target",
    "12 no part restates the whole idea",
    "6b early ends at decomposition: at most 1, no retention dead end",
)
COUNT_MARKS = frozenset({MARKS[2], MARKS[5], MARKS[6], MARKS[10], MARKS[13]})
# Early ends at decomposition, by cause (build thread, 30 Dec): the refusal that ended a
# reading's decomposition step, from recovery-attempts.jsonl. The two retention kinds are
# ADR-114's (v4 and v5) and ADR-140's typed one; the category is the runner's own.
RETENTION_KINDS = frozenset(
    {
        "PART_SCOPE_RETENTION",
        "TYPED_" + TYPED_NOT_KEPT.removeprefix("typed: ").upper().replace(" ", "_")[:48],
    }
)
DECOMPOSE = {"A": "decompose_a", "B": "decompose_b"}


class FailedSample(ValueError):
    """A sample that stopped before the finish check."""


@dataclass
class Reading:
    name: str  # "A" or "B"
    typed: bool
    idea_kind: str
    shape: str
    lifted: int
    whole_features: int  # features of the whole-idea combination as folded (0: none)
    status: dict[str, str]  # item key -> part, sub, attached, operation
    top_level: tuple[str, ...]  # folded parts (targets before reconciliation)
    attached: int
    fold_notes: int
    replay_matches: bool


@dataclass
class Sample:
    name: str
    targets: int
    refusals: tuple[str, ...]
    readings: dict[str, Reading]
    outputs: dict[str, tuple[str, ...]]  # item key -> output targets it resolved into
    settled: tuple[tuple[str, str], ...]
    pairs: tuple[tuple[str, str, str], ...]  # every alignment pair (A key, B key, relation)
    blocking: tuple[tuple[int, str, tuple[str, ...]], ...]  # (n, reach, target ids)
    set_aside: int
    # The Mac's review m3: every refused attempt, (task, attempt, refusal kind), from
    # recovery-attempts.jsonl, so a dead end on any typed refusal shows.
    attempts: tuple[tuple[str, int, str], ...] = ()
    # ADR-140's stated limit F5: fold features (step:, behaviour:, assembly:) on a
    # reconciled combination whose words another fold feature there already has.
    doubles: int = 0
    extra: dict[str, Any] = field(default_factory=lambda: {})


def _json(path: Path) -> dict[str, Any]:
    value: object = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not an object")
    return cast(dict[str, Any], value)


def _name(job: Path) -> str:
    job = job.absolute()
    return job.parent.name if job.name == "job" else job.name


def _cause(job: Path) -> str:
    failure = job / "worker-failure.json"
    if not failure.exists():
        return "no finish check and no failure record"
    try:
        record = _json(failure)
    except ValueError:
        return "unreadable failure record"
    kind = record.get("error_code") or record.get("error_type") or record.get("type")
    return f"stopped early ({kind})" if isinstance(kind, str) else "stopped early"


def _attempts(job: Path) -> tuple[tuple[str, int, str], ...]:
    """Every refused model attempt of the run, in order: its task, attempt number and
    refusal kind (the native category, else the error type)."""
    path = job / "recovery-attempts.jsonl"
    found: list[tuple[str, int, str]] = []
    for line in path.read_text().splitlines() if path.exists() else ():
        if line.strip():
            row = json.loads(line)
            kind = row.get("native_category") or row.get("error_type") or "?"
            found.append((str(row.get("task")), int(row.get("attempt") or 0), str(kind)))
    return tuple(found)


def early_ends(job: Path, cause: str) -> dict[str, str]:
    """For a sample that ended before the finish check: each reading whose decomposition
    step ended it, with the cause. A reading counts when it has no saved reading and its
    last refused attempt says no retry followed: "retention refusal (<kind>)", "typed
    refusal (<category>)" (a typed check still failed on the last answer), "attempts used
    up (<category>)" (any other refusal on the last attempt) or "stopped before the last
    attempt (<category>)" (an unreadable answer after its one retry, a changed verdict).
    A called reading whose last refused attempt was to be retried, or that has none,
    ended on no refusal (the worker's own cause: a provider failure, or retention failing
    closed when it could not read the answer). When neither reading was saved and no
    decomposition call shows at all, the sample is listed under "?" (the strict side: it
    may have ended before decomposition). Readings never called are not listed."""

    def rows_of(name: str) -> list[dict[str, Any]]:
        path = job / name
        lines = path.read_text().splitlines() if path.exists() else []
        return [json.loads(line) for line in lines if line.strip()]

    rows = rows_of("recovery-attempts.jsonl")
    called = {str(r.get("task")) for r in rows + rows_of("model-results.jsonl")}
    saved = {r for r in DECOMPOSE if (job / "preparation" / f"mcu_candidates_{r}.json").exists()}
    ends: dict[str, str] = {}
    for reading, task in DECOMPOSE.items():
        if reading in saved or task not in called:
            continue
        own = [r for r in rows if r.get("task") == task]
        if not own:
            ends[reading] = f"no final refusal ({cause})"
            continue
        last = own[-1]
        kind = str(last.get("native_category") or last.get("error_type") or "?")
        if last.get("will_retry"):
            ends[reading] = f"no final refusal ({cause})"
        elif kind in RETENTION_KINDS:
            ends[reading] = f"retention refusal ({kind})"
        elif kind.startswith("TYPED_"):
            ends[reading] = f"typed refusal ({kind})"
        elif int(last.get("attempt") or 0) >= int(last.get("max_attempts") or 0):
            ends[reading] = f"attempts used up ({kind})"
        else:
            ends[reading] = f"stopped before the last attempt ({kind})"
    if not saved and not called & set(DECOMPOSE.values()):
        ends["?"] = f"no decomposition call shows ({cause})"
    return ends


def _doubles(reconciliation: ReconciliationResultV2) -> int:
    """Word-for-word doubles among the fold features of each reconciled combination
    (the same sentence given by both readings stands twice: a stated limit)."""
    count = 0
    for combination in reconciliation.combinations:
        seen: set[str] = set()
        for f in combination.features:
            if not f.feature_id.startswith(("step:", "behaviour:", "assembly:")):
                continue
            words = " ".join(f.concept.casefold().split())
            count += words in seen
            seen.add(words)
    return count


def _answers(job: Path) -> dict[str, dict[str, Any]]:
    """The last accepted answer of each decomposition, as saved."""
    found: dict[str, dict[str, Any]] = {}
    path = job / "model-results.jsonl"
    for line in path.read_text().splitlines() if path.exists() else ():
        if line.strip():
            row = json.loads(line)
            if row.get("task") in ("decompose_a", "decompose_b"):
                found[row["task"]] = row["result"]["data"]
    return found


def _with_provenance(folded: MCUDecomposition, strategy: str, version: str) -> MCUDecomposition:
    from novelty_harness.mcu.decomposition import (
        _with_provenance as stamp,  # pyright: ignore[reportPrivateUsage]
    )

    return stamp(folded, strategy, version)


def _reading(name: str, data: dict[str, Any], saved: MCUDecomposition) -> Reading:
    if data.get("prompt_version") not in (TYPED_A_VERSION, TYPED_B_VERSION):
        # Not a typed answer (a v4 run): every candidate is a part as answered.
        ids = tuple(c.mcu.mcu_id for c in saved.candidates)
        return Reading(
            name,
            False,
            "",
            "NOT_TYPED",
            0,
            0,
            dict.fromkeys((f"{name}:{i}" for i in ids), "part"),
            ids,
            0,
            0,
            True,
        )
    answer = TypedDecomposition.model_validate(data)
    shape = shape_of(answer)
    folded, rows, notes = fold_with_notes(answer)
    status: dict[str, str] = {}
    steps = {c.mcu.mcu_id for c in attached_steps(answer)}
    top = {c.mcu.mcu_id for c in folded.candidates}
    for c in answer.candidates:
        cid = c.mcu.mcu_id
        status[f"{name}:{cid}"] = "attached" if cid in steps else "part" if cid in top else "sub"
    for k in answer.combinations:
        if k.whole_idea:
            for n, _ in enumerate(k.operation, 1):
                status[f"{name}:op:{n}"] = "operation"
    return Reading(
        name=name,
        typed=True,
        idea_kind=answer.idea_kind,
        shape=shape.kind,
        lifted=len(shape.lifted),
        whole_features=max(
            (
                len(k.combination.features)
                for k in folded.combinations
                if any(
                    r.kind == "WHOLE_IDEA" and r.item_id == k.combination.combination_id
                    for r in rows
                )
            ),
            default=0,
        ),
        status=status,
        top_level=tuple(c.mcu.mcu_id for c in folded.candidates),
        attached=sum(1 for r in rows if r.kind == "ATTACHED_STEP"),
        fold_notes=len(notes),
        # The saved reading carries the application's provenance (review of the delta F3).
        replay_matches=_with_provenance(folded, name.lower(), answer.prompt_version) == saved,
    )


def load(job: Path) -> Sample:
    if not (job / "finish-check-v1.json").exists():
        raise FailedSample(_cause(job))
    finish = _json(job / "finish-check-v1.json")
    targets = finish.get("targets")
    if not isinstance(targets, int):
        raise FailedSample("the finish check has no target count")
    prep = job / "preparation"
    answers = _answers(job)
    readings: dict[str, Reading] = {}
    for name, task in (("A", "decompose_a"), ("B", "decompose_b")):
        saved = MCUDecomposition.model_validate_json(
            (prep / f"mcu_candidates_{name}.json").read_text()
        )
        if task not in answers:
            raise FailedSample(f"no saved answer for {task}")
        readings[name] = _reading(name, answers[task], saved)
    reconciliation = ReconciliationResultV2.model_validate_json(
        (prep / "mcu_reconciliation.json").read_text()
    )
    strategy = {"INDEPENDENCE_FOCUSED": "A", "RELATIONSHIP_FOCUSED": "B"}
    outputs = {
        f"{strategy[r.strategy]}:{r.input_mcu_id}": tuple(r.output_mcu_ids)
        for r in reconciliation.resolutions
    }
    alignment = DecompositionAlignment.model_validate_json(
        (prep / "mcu_alignment.json").read_text()
    )
    pairs = tuple(
        (f"A:{p.left_mcu_id}", f"B:{p.right_mcu_id}", p.relation) for p in alignment.pairs
    )
    settled = tuple(
        sorted(
            (f"A:{p.left_mcu_id}", f"B:{p.right_mcu_id}")
            for p in alignment.pairs
            if p.relation == "EQUIVALENT"
            or (CONFIRMED_NOTE in p.structural_reasons and p.relation not in UNSETTLED)
        )
    )
    blocking = _blocking(job, prep, reconciliation)
    record = _json(job / "part-scope-v1.json") if (job / "part-scope-v1.json").exists() else {}
    set_aside = record.get("structural_set_asides")
    return Sample(
        name=_name(job),
        targets=targets,
        refusals=tuple(str(r) for r in finish.get("refusals") or ()),
        readings=readings,
        outputs=outputs,
        settled=settled,
        pairs=pairs,
        blocking=blocking,
        set_aside=len(set_aside) if isinstance(set_aside, list) else 0,
        attempts=_attempts(job),
        doubles=_doubles(reconciliation),
    )


def _blocking(
    job: Path, prep: Path, reconciliation: ReconciliationResultV2
) -> tuple[tuple[int, str, tuple[str, ...]], ...]:
    """The part scope derived again at 0 calls from the sample's own reconciliation,
    construction and review, under the rules it named. An item blocks a target when it
    reaches every target or names that target among its parts and is not a note (a note,
    a stated unknown and a general note withhold only a "new" verdict)."""
    idea = CanonicalIdeaRepresentation.model_validate_json(
        (prep / "canonical_idea_initial.json").read_text()
    )
    version = MCUVersion.model_validate_json((prep / "mcu_version.json").read_text())
    graph = MCUGraph(
        idea_id=idea.idea_id,
        mcus=version.mcus,
        combinations=version.combinations,
        unresolved_disagreements=reconciliation.unresolved_disagreements,
        provenance=ArtifactProvenance(kind="implemented", component="scorer", detail="replay"),
    )
    construction = prep / "mcu_reconciliation_construction_v1.json"
    review = prep / "mcu_structural_review_v2.json"
    settings = _json(job / "run-settings.json")
    scope = derive_disagreement_scope(
        graph,
        idea,
        reconciliation,
        version,
        global_mode="g0",
        construction=ReconciliationConstructionV1.model_validate_json(construction.read_text())
        if construction.exists()
        else None,
        review=StructuralReviewV2.model_validate_json(review.read_text())
        if review.exists()
        else None,
        rules=tuple(settings.get("verdict_rules") or ()),
    )
    every = tuple(m.mcu_id for m in graph.mcus)
    found: list[tuple[int, str, tuple[str, ...]]] = []
    for n, item in enumerate(scope.items, 1):
        if item.note or item.reach not in ("EVERY_TARGET", "PARTS"):
            continue
        found.append((n, item.reach, every if item.reach == "EVERY_TARGET" else item.part_ids))
    return tuple(found)


# ---------------------------------------------------------------- marks with labels


def _gold_items(sample: Sample, sheet: dict[str, Any], reading: str) -> dict[str, set[str]]:
    """Per label, the items of one reading that carry it."""
    found: dict[str, set[str]] = {}
    for key, label in (sheet.get("items") or {}).items():
        if label and key.startswith(f"{reading}:") and key in sample.readings[reading].status:
            found.setdefault(label, set()).add(key)
    return found


def _target_labels(sample: Sample, sheet: dict[str, Any]) -> dict[str, set[str]]:
    """Per output target, the labels of the items that resolved into it."""
    found: dict[str, set[str]] = {}
    for key, label in (sheet.get("items") or {}).items():
        for target in sample.outputs.get(key, ()):
            if label:
                found.setdefault(target, set()).add(label)
    return found


def label_marks(
    samples: list[Sample], failed: dict[str, str], labels: dict[str, Any]
) -> dict[str, tuple[bool, str]]:
    sheets: dict[str, dict[str, Any]] = labels.get("samples") or {}
    idea_of = {s.name: str((sheets.get(s.name) or {}).get("idea", "")) for s in samples}
    marks: dict[str, tuple[bool, str]] = {}
    relay = [s for s in samples if idea_of[s.name] == RELAY]
    relay_failed = [n for n in failed if (sheets.get(n) or {}).get("idea") == RELAY]

    def labelled(s: Sample) -> dict[str, Any]:
        return sheets.get(s.name) or {}

    # 1: same gold parts are targets in every complete relay sample.
    held = {
        s.name: frozenset(
            g for ls in _target_labels(s, labelled(s)).values() for g in ls if g in GOLD[RELAY]
        )
        for s in relay
    }
    same = bool(relay) and all(held.values()) and len(set(held.values())) == 1
    marks[MARKS[0]] = (same, f"gold on targets {sorted(map(sorted, set(held.values())))}")
    # 2: no gold part lost in either reading (part, sub-part, attached step, operation).
    lost: dict[str, list[str]] = {}
    for s in samples:
        gold = GOLD.get(idea_of[s.name], ())
        if not gold:
            lost[s.name] = ["idea not named in the labels"]
            continue
        for r in ("A", "B"):
            missing = [g for g in gold if g not in _gold_items(s, labelled(s), r)]
            if missing:
                lost[f"{s.name}:{r}"] = missing
    marks[MARKS[1]] = (not lost, f"lost {lost}" if lost else "none lost")
    # 3b: no STEP or BEHAVIOUR item is a target in a complete relay sample.
    bad = {
        s.name: sorted(
            k
            for k, v in (labelled(s).get("items") or {}).items()
            if v in ("STEP", "BEHAVIOUR") and s.outputs.get(k)
        )
        for s in relay
    }
    bad = {k: v for k, v in bad.items() if v}
    marks[MARKS[3]] = (not bad, f"targets {bad}" if bad else "none")
    # 4: no settled pair joins two different gold parts.
    wrong: dict[str, list[tuple[str, str]]] = {}
    for s in relay:
        items = labelled(s).get("items") or {}
        hits = [
            (x, y)
            for x, y in s.settled
            if items.get(x) in GOLD[RELAY] and items.get(y) in GOLD[RELAY] and items[x] != items[y]
        ]
        if hits:
            wrong[s.name] = hits
    marks[MARKS[4]] = (not wrong, f"wrong {wrong}" if wrong else "none")
    # 7: D07, every gold part a reading holds stands on a top-level part; 4+ parts each.
    d07 = [s for s in samples if idea_of[s.name] == "D07"]
    why7: list[str] = [f"{n} failed" for n in failed if (sheets.get(n) or {}).get("idea") == "D07"]
    for s in d07:
        for r in ("A", "B"):
            reading = s.readings[r]
            for g, keys in _gold_items(s, labelled(s), r).items():
                if g in GOLD["D07"] and not any(reading.status[k] == "part" for k in keys):
                    why7.append(f"{s.name}:{r} {g} not a top-level part")
            if len(reading.top_level) < 4:
                why7.append(f"{s.name}:{r} {len(reading.top_level)} top-level parts")
    marks[MARKS[7]] = (bool(d07) and not why7, "; ".join(why7) or "held")
    # 8: D02, the novel step is present in both readings and treated alike.
    d02 = [s for s in samples if idea_of[s.name] == "D02"]
    why8: list[str] = []
    treated: dict[str, str] = {}
    for s in d02:
        for r in ("A", "B"):
            keys = _gold_items(s, labelled(s), r).get(D02_STEP, set())
            if not keys:
                why8.append(f"{s.name}:{r} step absent")
                continue
            statuses = {s.readings[r].status[k] for k in keys}
            treated[r] = "part" if statuses & {"part", "sub"} else "attached"
    ok8 = bool(d02) and not why8 and len(set(treated.values())) == 1
    marks[MARKS[8]] = (ok8, "; ".join(why8) or f"treated {treated}")
    # 9: D05, no refusal, P1 and P2 on top-level parts in both readings.
    d05 = [s for s in samples if idea_of[s.name] == "D05"]
    why9: list[str] = []
    for s in d05:
        if s.refusals:
            why9.append(f"{s.name} refused {list(s.refusals)}")
        for r in ("A", "B"):
            items = _gold_items(s, labelled(s), r)
            for g in D05_PARTS:
                if not any(s.readings[r].status[k] == "part" for k in items.get(g, ())):
                    why9.append(f"{s.name}:{r} {g} not a top-level part")
    marks[MARKS[9]] = (bool(d05) and not why9, "; ".join(why9) or "held")
    # 11: blocked relay component targets; 0 in at least 4 of 5; no FOLDONLY block (one
    # that comes only from a difference in the combination's step or behaviour features).
    blocked: dict[str, int] = {}
    steponly: list[str] = []
    for s in relay:
        components = {
            t for t, ls in _target_labels(s, labelled(s)).items() if ls & set(GOLD[RELAY])
        }
        hit = {t for _, _, ids in s.blocking for t in ids if t in components}
        blocked[s.name] = len(hit)
        marks_on = labelled(s).get("blocks") or {}
        steponly += [
            f"{s.name}#{n}"
            for n, _, ids in s.blocking
            if str(marks_on.get(str(n), "")).startswith("FOLDONLY") and set(ids) & components
        ]
    clean = sum(1 for v in blocked.values() if v == 0)
    ok11 = clean >= 4 and not steponly  # a failed relay sample is a miss
    marks[MARKS[11]] = (
        ok11,
        f"blocked components per sample {blocked}, failed {relay_failed}"
        + (f", step-only blocks {steponly}" if steponly else ""),
    )
    # 12: no top-level part restates the whole idea.
    whole = [
        f"{s.name}:{k}"
        for s in samples
        for k, v in (labelled(s).get("items") or {}).items()
        if v == "WHOLE" and k in s.readings[k[0]].status and s.readings[k[0]].status[k] == "part"
    ]
    marks[MARKS[12]] = (not whole, f"restating parts {whole}" if whole else "none")
    return marks


# ------------------------------------------------------------- marks without labels


def count_marks(
    samples: list[Sample],
    failed: dict[str, str],
    idea_of: dict[str, str],
    ends: dict[str, dict[str, str]] | None = None,
    labels: list[dict[str, Any]] | None = None,
) -> dict[str, tuple[bool, str]]:
    marks: dict[str, tuple[bool, str]] = {}
    relay = [s for s in samples if idea_of.get(s.name) == RELAY]
    relay_failed = [n for n in failed if idea_of.get(n) == RELAY]
    n_relay = len(relay) + len(relay_failed)
    # 3: relay <=7 in 4 of 5, never above 8, no refusal in 4 of 5; D10 <=8, no refusal.
    low = sum(1 for s in relay if s.targets <= 7)
    unrefused = sum(1 for s in relay if not s.refusals)
    above = [s.name for s in relay if s.targets > 8]
    d10 = [s for s in samples if idea_of.get(s.name) == "D10"]
    d10_ok = bool(d10) and all(s.targets <= 8 and not s.refusals for s in d10)
    ok3 = n_relay == 5 and low >= 4 and not above and unrefused >= 4 and d10_ok
    marks[MARKS[2]] = (
        ok3,
        f"relay targets {[s.targets for s in relay]}, failed {len(relay_failed)}, "
        f"unrefused {unrefused}; D10 {[(s.targets, list(s.refusals)) for s in d10]}",
    )
    # 5: relay count equal in 4 of 5, the rest within 1; a failed sample is a miss.
    counts = [s.targets for s in relay]
    if counts:
        mode, times = Counter(counts).most_common(1)[0]
        ok5 = n_relay == 5 and times >= 4 and all(abs(c - mode) <= 1 for c in counts)
    else:
        mode, times, ok5 = 0, 0, False
    marks[MARKS[5]] = (ok5, f"relay counts {counts}, most common {mode} x{times}")
    # 6: at most 1 of the 9 samples ends early.
    total = len(samples) + len(failed)
    marks[MARKS[6]] = (
        total == 9 and len(failed) <= 1,
        f"{len(failed)} of {total} ended early {failed}" if failed else f"none of {total}",
    )
    # 6b (build thread, 30 Dec): at most 1 sample ends early at decomposition, and no
    # reading's decomposition ends on a retention refusal that is a DEAD END. Each
    # labeller marks such a reading LOSS:<what was lost> or DEADEND, blind; DEADEND in
    # either file, or no label, fails (the strict side). LOSS counts under mark 6 only.
    at_decomposition = {n: e for n, e in (ends or {}).items() if e}
    retention = [
        (n, r)
        for n, e in at_decomposition.items()
        for r, why in e.items()
        if why.startswith("retention refusal")
    ]
    dead: list[str] = []
    loss: list[str] = []
    for n, r in retention:
        said = [
            str((((f.get("samples") or {}).get(n) or {}).get("ends") or {}).get(r) or "")
            for f in labels or [{}]
        ]
        if all(x.startswith("LOSS") for x in said):
            loss.append(f"{n}:{r} {said}")
        else:
            dead.append(f"{n}:{r} {said}")
    by_cause = Counter(why for e in at_decomposition.values() for why in e.values())
    marks[MARKS[13]] = (
        len(at_decomposition) <= 1 and not dead,
        (
            f"{len(at_decomposition)} of {total} samples, by reading {at_decomposition}, "
            f"by cause {dict(by_cause)}; retention dead ends {dead or 'none'}; "
            f"retention losses (mark 6 only) {loss or 'none'}"
        )
        if at_decomposition
        else f"none of {total}",
    )
    # 10: idea kinds differ between the readings in at most 1 sample.
    differ = [
        s.name
        for s in samples
        if s.readings["A"].typed and s.readings["A"].idea_kind != s.readings["B"].idea_kind
    ]
    marks[MARKS[10]] = (len(differ) <= 1, f"differ in {differ}" if differ else "none differ")
    return marks


# ------------------------------------------------------------------------ output


def _report(samples: list[Sample], failed: dict[str, str], idea_of: dict[str, str]) -> None:
    print(
        "sample | idea | targets as run | refusals | shapes A/B | top-level A/B | "
        "lifted A/B | attached A/B | whole-idea features A/B | S2 set aside | replay"
    )
    for s in samples:
        a, b = s.readings["A"], s.readings["B"]
        print(
            f"{s.name} | {idea_of.get(s.name, '?')} | {s.targets} | {list(s.refusals)} | "
            f"{a.shape}/{b.shape} | {len(a.top_level)}/{len(b.top_level)} | "
            f"{a.lifted}/{b.lifted} | {a.attached}/{b.attached} | "
            f"{a.whole_features}/{b.whole_features} | {s.set_aside} | "
            + ("same" if a.replay_matches and b.replay_matches else "REPLAY DIFFERS")
        )
    for name, cause in failed.items():
        print(f"{name} | {idea_of.get(name, '?')} | FAILED SAMPLE: {cause}")
    for s in samples:
        print(f"refused attempts {s.name}: {list(s.attempts) or 'none'}")
        print(f"word-for-word fold feature doubles after reconciliation {s.name}: {s.doubles}")
    print(f"samples with more than 8 targets as run: {[s.name for s in samples if s.targets > 8]}")
    for s in samples:
        if idea_of.get(s.name) == "D10":
            subs = {r: sum(v == "sub" for v in x.status.values()) for r, x in s.readings.items()}
            parents = [
                (x, y, rel)
                for x, y, rel in s.pairs
                if x.split(":", 1)[1] in s.readings["A"].top_level
                and y.split(":", 1)[1] in s.readings["B"].top_level
            ]
            print(f"D10 {s.name}: sub-parts {subs}; parents' pairs {parents}")


def _reported_with_labels(samples: list[Sample], labels: dict[str, Any], tag: str) -> None:
    sheets: dict[str, dict[str, Any]] = labels.get("samples") or {}
    for s in samples:
        sheet = sheets.get(s.name) or {}
        if sheet.get("idea") != RELAY:
            continue
        for r in ("A", "B"):
            items = sheet.get("items") or {}
            steps = [
                k
                for k, st in s.readings[r].status.items()
                if items.get(k) == "STEP" or st in ("attached", "operation")
            ]
            if not steps:
                print(f"reported ({tag}) {s.name}:{r} leaves the operating steps out")
    for s in samples:
        marked = (sheets.get(s.name) or {}).get("blocks") or {}
        double = sorted(n for n, v in marked.items() if v == "FOLDONLY:DOUBLE")
        print(
            f"reported ({tag}) {s.name}: {s.doubles} doubles; blocks marked FOLDONLY because "
            f"of a double: {double or 'none'}"
        )


def _sheet(samples: list[Sample]) -> None:
    for s in samples:
        print(f"\nsheet {s.name}: settled pairs {list(s.settled)}")
        for r in ("A", "B"):
            for key, status in s.readings[r].status.items():
                outs = s.outputs.get(key, ())
                print(f"  {key}: {status}" + (f" -> targets {list(outs)}" if outs else ""))
        for n, reach, ids in s.blocking:
            print(f"  block {n}: {reach} on {list(ids)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("jobs", nargs="+", type=Path)
    parser.add_argument("--labels", type=Path, action="append", default=[])
    parser.add_argument("--sheet", action="store_true")
    args = parser.parse_args(argv)
    if len({_name(j) for j in args.jobs}) != len(args.jobs):
        parser.error("each sample folder needs its own name")
    samples: list[Sample] = []
    failed: dict[str, str] = {}
    ends: dict[str, dict[str, str]] = {}
    for job in args.jobs:
        try:
            samples.append(load(job))
        except FailedSample as error:
            failed[_name(job)] = str(error)
            ends[_name(job)] = early_ends(job, str(error))
            print(f"refused attempts {_name(job)} (failed): {list(_attempts(job)) or 'none'}")
            print(f"early end at decomposition {_name(job)}: {ends[_name(job)] or 'none'}")
    files = [cast(dict[str, Any], json.loads(p.read_text())) for p in args.labels]
    idea_of: dict[str, str] = {}
    for f in files:
        for name, sheet in (f.get("samples") or {}).items():
            idea_of.setdefault(name, str(sheet.get("idea", "")))
    if args.sheet:
        _sheet(samples)
        return 0
    if len(files) != 2:
        parser.error("give both labellers' files (--labels twice)")
    ideas = [f.get("samples", {}).get(n, {}).get("idea") for f in files for n in idea_of]
    if (
        len({(n, f.get("samples", {}).get(n, {}).get("idea")) for f in files for n in idea_of})
        != len(idea_of)
        or None in ideas
    ):
        parser.error("the two labels files must name the same idea for every sample")
    if Counter(idea_of.get(_name(j), "") for j in args.jobs) != Counter(BATCH):
        parser.error(f"the batch must be {dict(BATCH)} samples by idea")
    _report(samples, failed, idea_of)
    marks = count_marks(samples, failed, idea_of, ends, files)
    per_file = [label_marks(samples, failed, f) for f in files]
    for name in MARKS:
        if name in marks:
            ok, why = marks[name]
            print(f"mark {name}: {'PASS' if ok else 'FAIL'} ({why})")
            continue
        results = [m[name] for m in per_file]
        ok = all(r[0] for r in results)
        why = f"cloud: {results[0][1]}; mac: {results[1][1]}"
        print(f"mark {name}: {'PASS' if ok else 'FAIL'} ({why})")
        marks[name] = (ok, "")
    for tag, f in zip(("cloud", "mac"), files, strict=True):
        _reported_with_labels(samples, f, tag)
    return 0 if all(marks[name][0] for name in MARKS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
