"""ADR-115: the reader's list of candidates the part-scope check treated as background.

ADR-114 sets aside a decomposition candidate that only restates the idea's framing (its
problem, a claim, a figure, a limit, the setting, the users or an unknown it states):
it is kept as context and not searched. Tanatswa accepted that risk on the condition
that the report lists each one (card of 27 Dec 2026 21:48:30 UTC), so a working step
misread as background shows up. Report text only: built from the job's own
``part-scope-v1.json`` and the run's grounded idea record, it changes no verdict, gate,
score or request.

A run made without the part-scope check (no record, no ``part_scope`` entry in
``finish-check-v1.json`` and no ``decomposition_scope`` in ``run-settings.json``) gets
no notice, and then no report byte changes. Anything else that does not add up is shown
to the reader as unreadable, never as a shorter list or as "none".
"""

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

PART_SCOPE_RECORD = "part-scope-v1.json"
FINISH_CHECK_RECORD = "finish-check-v1.json"
RUN_SETTINGS_RECORD = "run-settings.json"
PART_SCOPE = "part-scope-v1"
PART_SCOPE_V2 = "part-scope-v2"  # ADR-118: part-scope-v1 plus mutual-best alignment
PART_SCOPE_V3 = "part-scope-v3"  # ADR-119: v2 plus steps and whole configuration
STRUCTURAL_KEY = "structural_set_asides"
REPAIRS_KEY = "typed_repairs"  # ADR-146; the same names as the runner's and the rules'
REPAIR_RULES = frozenset(
    {"repair-uniform-span-v1", "repair-endpoint-concept-v1", "repair-combination-endpoint-v1"}
)
# A repaired item's JSON path: a part's or a combination's quote, or a link's endpoint.
REPAIR_PATH = re.compile(
    r"candidates\[\d+\]\.(source_support|behaviours)\[\d+\]"
    r"|candidates\[\d+\]\.mcu\.relationships\[\d+\]\.(subject|object)"
    r"|combinations\[\d+\]\.source_support\[\d+\]"
    r"|combinations\[\d+\]\.operation\[\d+\]\.quote"
    r"|combinations\[\d+\]\.combination\.relationships\[\d+\]\.(subject|object)"
)
UNREADABLE_RULES = "(unreadable)"  # ADR-125 onward: a malformed verdict_rules value
DISAGREEMENT_SCOPE_RECORD = "disagreement_scope.json"  # ADR-121, in the assessment folder
SCOPED_V1 = "scoped-v1"
SET_ASIDE_FEATURES = "set-aside-features-v1"  # ADR-128; the same name as the scope's
TYPED_PARTS = "typed-parts-v1"  # ADR-130; the same name as the scope's
TYPED_KEY = "typed_attributes"
TYPED_DECOMPOSITION = "typed-decomposition-v1"  # ADR-140; the same name as the scope's
TYPED_DECOMPOSITION_KEY = "typed_decompositions"
TYPED_DECOMPOSITION_KINDS = frozenset(
    {
        "COMPONENT",
        "FUNCTION",
        "METHOD_STEP",
        "CONTENT",
        "SERVICE_ELEMENT",
        "WHOLE_IDEA",
        "COMBINATION",
        "ATTACHED_STEP",
    }
)
# ADR-140: what the fold puts on a combination (steps, behaviours, merged statements and
# links), listed in the reader's split section, never as carried features.
_TYPED_SPLIT = ("step:", "behaviour:", "assembly:")
IDEA_KINDS = frozenset({"DEVICE", "METHOD", "SOFTWARE", "MATERIAL", "BUSINESS", "MIXED"})
TYPED_KINDS = ("constraint", "benefit", "context")
STRUCTURAL_RULES = frozenset({"step", "whole-configuration"})
STRUCTURAL_KINDS = frozenset({"candidate", "combination"})
ALIGNMENT_RECORD = "mcu_alignment.json"
MUTUAL_BEST_NOTE = "Paired as each other's only best match by excerpts and feature concepts"
CONFIRMED_NOTE = (  # ADR-120 (part-scope-v3)
    "Paired by the alignment call one to one, among each part's best matches by "
    "excerpts and feature concepts"
)
SEPARATE_RELATION = "SEPARATE_PARTS_SHARED_TEXT"
WORDING_PREFIX = "Worded differently ("
# ADR-120 amendment (call-confirmed-v2): a pair settled through a corroborated tie-break.
TIE_WORD_PREFIX = "Settled by a tie-break: tied with another match; the name word(s) "
# ADR-129 (link-differences-to-combination-v1): a settled pair whose links differ.
LINK_PREFIXES = (
    "Linked differently (checked on the combinations holding this part): ",
    "Links worded differently (same linked concepts, overlapping quotes): ",
)
SET_ASIDE = "set_aside_as_background"
OUTCOMES = frozenset(
    {"kept_with_mechanism", "kept", SET_ASIDE, "stated_as_combination", "left_out"}
)

_READINGS = {"decompose_a": "A", "decompose_b": "B"}

# Every CIR framing path ADR-114 can match, and what the reader is told it restates.
# Any other path is malformed (Mac review of ADR-115, m4).
_FRAMING = (
    (re.compile(r"problem\.statement"), "the problem"),
    (re.compile(r"problem\.target_users_or_context"), "who it is for"),
    (re.compile(r"problem\.significance_claims\[(\d+)\]"), "a claim about why it matters"),
    (re.compile(r"context\.application_setting"), "the setting"),
    (re.compile(r"claimed_advantages\[(\d+)\]\.statement"), "a claimed advantage"),
    (re.compile(r"constraints\[(\d+)\]"), "a limit"),
    (re.compile(r"user_supplied_evidence\[(\d+)\]"), "a figure or evidence you gave"),
    (re.compile(r"unknowns\[(\d+)\]"), "an open question you stated"),
)
_STEP = re.compile(r"([a-z_]+)(?:\[(\d+)\])?")


@dataclass(frozen=True)
class BackgroundItem:
    reading: str  # "A" or "B": which of the two independent readings named it
    answer: int  # which answer of that reading named it (1 = the first answer)
    position: int  # 1-based position in that answer
    kinds: tuple[str, ...]
    texts: tuple[str, ...]  # the idea record's own text at each matched path


@dataclass(frozen=True)
class BackgroundNotice:
    items: tuple[BackgroundItem, ...]
    unreadable: bool = False
    # ADR-118 (part-scope-v2 only): parts the two readings paired by mutual best match
    # but worded differently: (A's part id, B's part id, the pair's relation, the fixed
    # notes with both wordings). None for every other run, so no report byte changes
    # there; an empty tuple is a part-scope-v2 run with no such part.
    wording: tuple[tuple[str, str, str, tuple[str, ...]], ...] | None = None
    wording_unreadable: bool = False
    # ADR-119 (part-scope-v3 only): each step or whole-configuration item set aside
    # before alignment, as recorded (reading, rule, kind, id, label, holding reading,
    # holding combination). None for every other run.
    structural: tuple[tuple[str, str, str, str, str, str, str], ...] | None = None
    structural_unreadable: bool = False
    # ADR-121 (scoped-v1 runs only): every open question of the case graph and how far
    # it reached: (text, reach, ids). None for every other run, so no report byte
    # changes there.
    disagreements: tuple[tuple[str, str, tuple[str, ...]], ...] | None = None
    disagreements_unreadable: bool = False
    # ADR-125 onward: the research verdict rules the run's settings name (scoped-v1 runs
    # only). Empty for every other run, so no report byte changes there.
    verdict_rules: tuple[str, ...] = ()
    # ADR-128 (research rule set-aside-features-v1 only): per combination of the case
    # graph that holds carried features, (combination id, label, ((source, concept),
    # ...)) where source is "reading:candidate". None for every other run.
    carried: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] | None = None
    carried_unreadable: bool = False
    # ADR-130 (research rule typed-parts-v1 only): each constraint, benefit or context
    # kept as an attribute: (reading, kind, id, label, CIR path, attached to, carried
    # onto). None for every other run.
    typed: tuple[tuple[str, str, str, str, str, tuple[str, ...], tuple[str, ...]], ...] | None = (
        None
    )
    typed_unreadable: bool = False
    # ADR-140 (research rule typed-decomposition-v1 only): per reading, (reading, idea
    # kind, rows) with rows (item id, kind, depth, parent, behaviours, steps). None for
    # every other run.
    typed_split: (
        tuple[tuple[str, str, tuple[tuple[str, str, int, str, int, int], ...]], ...] | None
    ) = None
    typed_split_unreadable: bool = False
    # ADR-146 (the Mac's read W, F3): each 0-call repair of a typed answer, as recorded
    # under typed_repairs: (reading, attempt, rule, JSON path). None when no repair was
    # made (the key is written only then), so no report byte changes there.
    repairs: tuple[tuple[str, int, str, str], ...] | None = None
    repairs_unreadable: bool = False


class _Unreadable(ValueError):
    pass


def _object(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _list(value: object) -> list[object] | None:
    return cast(list[object], value) if isinstance(value, list) else None


def _count(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _Unreadable("not a count")
    return value


def _norm(text: str) -> str:
    return " ".join(text.split())


def _resolve(idea: dict[str, object], path: str) -> tuple[str, str | None]:
    """(reader kind, text) for one CIR framing path; text None when it does not resolve.
    A path that is not a framing path is malformed."""
    kind = next((k for pattern, k in _FRAMING if pattern.fullmatch(path)), None)
    if kind is None:
        raise _Unreadable("not a framing path")
    value: object = idea
    for step in path.split("."):
        match = _STEP.fullmatch(step)
        if match is None:
            raise _Unreadable("not a framing path")
        mapping = _object(value)
        value = None if mapping is None else mapping.get(match.group(1))
        if match.group(2) is not None:
            index, items = int(match.group(2)), _list(value)
            value = items[index] if items is not None and index < len(items) else None
    if not isinstance(value, str) or not value.strip():
        return kind, None
    if path.startswith("unknowns["):  # ADR-114 counts only unknowns quoted from the input
        original = idea.get("original_input")
        if not isinstance(original, str) or _norm(value) not in _norm(original):
            raise _Unreadable("unknown not in the input")
    return kind, value


def _binding(idea: dict[str, object]) -> dict[str, str]:
    idea_id, original = idea.get("idea_id"), idea.get("original_input")
    if not isinstance(idea_id, str) or not isinstance(original, str):
        raise _Unreadable("idea record without id or input")
    return {
        "idea_id": idea_id,
        "original_input_sha256": hashlib.sha256(original.encode()).hexdigest(),
    }


def _items(record: object, idea: object) -> tuple[list[BackgroundItem], dict[str, int]]:
    """The set-aside items and the set-aside count per decomposition."""
    top, cir = _object(record), _object(idea)
    if top is None or cir is None or top.get("contract_kind") != PART_SCOPE:
        raise _Unreadable("not a part-scope-v1 record")
    decompositions, ideas = _object(top.get("decompositions")), _object(top.get("ideas"))
    if decompositions is None or ideas is None or top.get("stopped") != []:
        raise _Unreadable("no decompositions, no binding, or a stopped task")
    bound = _binding(cir)
    if set(decompositions) != set(_READINGS):  # both readings, each bound (review m-a)
        raise _Unreadable("a reading is missing")
    items: list[BackgroundItem] = []
    counts: dict[str, int] = {}
    for task, value in sorted(decompositions.items()):
        entries = _list(value)
        if task not in _READINGS or entries is None or ideas.get(task) != bound:
            raise _Unreadable("unknown decomposition, or a record of another idea")
        counts[task] = 0
        for entry in entries:
            row = _object(entry) or {}
            outcome, matched = row.get("outcome"), _list(row.get("matched"))
            position, answer = _count(row.get("first_position")), _count(row.get("named_proposal"))
            if outcome not in OUTCOMES or matched is None or answer < 1:
                raise _Unreadable("malformed row")
            if outcome != SET_ASIDE:
                continue
            paths = [p for p in matched if isinstance(p, str)]
            if row.get("rule") != "framing" or not paths or len(paths) != len(matched):
                raise _Unreadable("malformed row")
            resolved = [_resolve(cir, p) for p in paths]
            counts[task] += 1
            items.append(
                BackgroundItem(
                    reading=_READINGS[task],
                    answer=answer,
                    position=position + 1,
                    kinds=tuple(dict.fromkeys(k for k, _ in resolved)),
                    texts=tuple(dict.fromkeys(t for _, t in resolved if t is not None)),
                )
            )
    items.sort(key=lambda i: (i.reading, i.answer, i.position))
    return items, counts


def build_background_notice(record: object, idea: object) -> BackgroundNotice:
    """Every candidate whose recorded outcome is ``set_aside_as_background``, in reading,
    answer and position order. A record that cannot be read, or one bound to another
    idea, yields ``unreadable`` (shown to the reader), never a silent omission."""
    try:
        items, _ = _items(record, idea)
    except (_Unreadable, TypeError):
        return BackgroundNotice(items=(), unreadable=True)
    return BackgroundNotice(items=tuple(items))


def _read(path: Path) -> object:
    """JSON from a regular file of the job folder; a link is refused."""
    if path.is_symlink() or not path.is_file():
        raise _Unreadable("not a regular file")
    return json.loads(path.read_text())


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def load_background_notice(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    """The notice for one job folder, or None for a run made without the part-scope
    check. Never raises: anything that cannot be read or does not agree is shown as
    unreadable."""
    try:
        notice = _load(job_dir, asm_dir)
    except Exception:  # report text only: shown to the reader, never a failed job
        notice = BackgroundNotice(items=(), unreadable=True)  # the repairs still listed
    if notice is None:
        return None
    path = job_dir / PART_SCOPE_RECORD
    if not _exists(path):
        return notice
    try:  # an unreadable record is already shown by the lists above
        record = _object(_read(path))
    except Exception:
        return notice
    if record is None or REPAIRS_KEY not in record:
        return notice  # ADR-146: the key is written only when a repair was made
    try:  # its own list
        return replace(notice, repairs=_repairs(record[REPAIRS_KEY]))
    except Exception:
        return replace(notice, repairs=(), repairs_unreadable=True)


def _repairs(value: object) -> tuple[tuple[str, int, str, str], ...]:
    """ADR-146: every recorded repair, per reading in order; anything else unreadable."""
    tasks = _object(value)
    if tasks is None or not tasks:
        raise _Unreadable("repair record malformed")
    found: list[tuple[str, int, str, str]] = []
    for task in sorted(tasks):
        rows = _list(tasks[task])
        if task not in _READINGS or not rows:
            raise _Unreadable("repair record malformed")
        for value_row in rows:
            row = _object(value_row)
            attempt = row.get("attempt") if row is not None else None
            rule = row.get("rule") if row is not None else None
            path = row.get("path") if row is not None else None
            if (
                not isinstance(attempt, int)
                or isinstance(attempt, bool)
                or attempt < 1
                or rule not in REPAIR_RULES
                or not isinstance(path, str)
                or not REPAIR_PATH.fullmatch(path)
            ):
                raise _Unreadable("repair row malformed")
            found.append((_READINGS[task], attempt, cast(str, rule), path))
    return tuple(found)


def _load(job_dir: Path, asm_dir: Path) -> BackgroundNotice | None:
    record_path = job_dir / PART_SCOPE_RECORD
    finish_path = job_dir / FINISH_CHECK_RECORD
    settings_path = job_dir / RUN_SETTINGS_RECORD
    finish = _object(_read(finish_path)) if _exists(finish_path) else {}
    settings = _object(_read(settings_path)) if _exists(settings_path) else {}
    if finish is None or settings is None:
        raise _Unreadable("finish check or run settings not an object")
    scope = settings.get("decomposition_scope")
    if not _exists(record_path) and "part_scope" not in finish and scope in (None, "original"):
        return None  # older runs, and decomposition_scope "original" (named or not)
    # From here the run claims the part-scope check: every piece must be there and agree.
    if scope not in (PART_SCOPE, PART_SCOPE_V2, PART_SCOPE_V3):
        raise _Unreadable("run settings do not name the part-scope check")
    if scope != PART_SCOPE_V3:  # unchanged for part-scope-v1 and v2 (review R3)
        notice = BackgroundNotice(items=_background(finish, record_path, asm_dir))
    else:
        try:  # ADR-115's list; its failure never hides the list below (review M1)
            notice = BackgroundNotice(items=_background(finish, record_path, asm_dir))
        except Exception:
            notice = BackgroundNotice(items=(), unreadable=True)
    if scope == PART_SCOPE:
        return notice
    try:  # its own list: an unreadable alignment record never hides another list
        notice = replace(notice, wording=_wording(asm_dir))
    except Exception:
        notice = replace(notice, wording=(), wording_unreadable=True)
    if scope != PART_SCOPE_V3:
        return notice
    try:  # its own list too
        notice = replace(notice, structural=_structural(_read(record_path)))
    except Exception:
        notice = replace(notice, structural=(), structural_unreadable=True)
    rule = settings.get("disagreement_scope")
    if rule in (None, "every-target"):
        return notice
    if rule != SCOPED_V1:
        return replace(notice, disagreements=(), disagreements_unreadable=True)
    if "verdict_rules" in settings:  # ADR-125 onward: never omitted silently
        named = settings["verdict_rules"]
        rules = (
            tuple(str(r) for r in cast(list[object], named))
            if isinstance(named, list)
            and named
            and all(isinstance(r, str) for r in cast(list[object], named))
            else (UNREADABLE_RULES,)
        )
        notice = replace(notice, verdict_rules=rules)
    if SET_ASIDE_FEATURES in notice.verdict_rules:
        try:  # ADR-128: its own list
            notice = replace(notice, carried=_carried(asm_dir))
        except Exception:
            notice = replace(notice, carried=(), carried_unreadable=True)
    if TYPED_DECOMPOSITION in notice.verdict_rules:
        try:  # ADR-140: its own list
            notice = replace(notice, typed_split=_typed_split(_read(record_path)))
        except Exception:
            notice = replace(notice, typed_split=(), typed_split_unreadable=True)
    if TYPED_PARTS in notice.verdict_rules:
        try:  # ADR-130: its own list
            notice = replace(notice, typed=_typed(_read(record_path)))
        except Exception:
            notice = replace(notice, typed=(), typed_unreadable=True)
    try:  # ADR-121: its own list; the rule is named even when the list is unreadable
        return replace(notice, disagreements=_disagreements(asm_dir))
    except Exception:
        return replace(notice, disagreements=(), disagreements_unreadable=True)


def _carried(asm_dir: Path) -> tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...]:
    from novelty_harness.domain.mcu import MCUGraph

    graph = MCUGraph.model_validate_json((asm_dir / "mcu_graph.json").read_text(encoding="utf-8"))
    rows: list[tuple[str, str, tuple[tuple[str, str], ...]]] = []
    for combination in graph.combinations:
        if not combination.features:
            continue
        features: list[tuple[str, str]] = []
        if all(f.feature_id.startswith(_TYPED_SPLIT) for f in combination.features):
            continue  # ADR-140: steps, behaviours and assemblies, listed with the split
        for feature in combination.features:
            if feature.feature_id.startswith("typed:"):
                continue  # ADR-130: listed with the typed attributes
            if feature.feature_id.startswith(_TYPED_SPLIT):
                continue  # ADR-140: listed with how the idea was split
            parts = feature.feature_id.split(":")
            if len(parts) < 4 or parts[0] != "carried":
                raise _Unreadable("a combination feature that was not carried")
            features.append((f"{parts[1]}:{parts[2]}", feature.concept))
        rows.append((combination.combination_id, combination.label, tuple(features)))
    return tuple(rows)


def _disagreements(asm_dir: Path) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    from novelty_harness.adjudication.disagreement_scope import (
        STATED_UNKNOWN_LIMITS_V2,
        DisagreementScope,
        check_scope_binding,
    )
    from novelty_harness.domain.idea import CanonicalIdeaRepresentation
    from novelty_harness.domain.mcu import MCUGraph

    scope = DisagreementScope.model_validate_json(
        (asm_dir / DISAGREEMENT_SCOPE_RECORD).read_text(encoding="utf-8")
    )
    graph = MCUGraph.model_validate_json((asm_dir / "mcu_graph.json").read_text(encoding="utf-8"))
    idea = CanonicalIdeaRepresentation.model_validate_json(
        (asm_dir / "canonical_idea.json").read_text(encoding="utf-8")
    )
    if scope.global_mode != "g0":
        raise _Unreadable("a live run's scope blocks global items")
    check_scope_binding(scope, graph, idea.unknowns)
    v2 = STATED_UNKNOWN_LIMITS_V2 in scope.rules
    listed = tuple(
        (
            item.text,
            # ADR-126: a note scoped to parts also withholds new verdicts everywhere.
            "PARTS_NOTE" if item.note and item.reach == "PARTS" else item.reach,
            item.part_ids or item.combination_ids,
        )
        for item in scope.items
        if not (v2 and item.reach == "STATED_UNKNOWN")
    )
    if not v2:
        return listed
    # ADR-127 v2 (review): one row for every stated unknown, read as Gate A reads it,
    # whether or not the unknown also came back as a disagreement.
    return (*listed, *(_stated_v2(text, graph) for text in dict.fromkeys(idea.unknowns)))


def _stated_v2(text: str, graph: object) -> tuple[str, str, tuple[str, ...]]:
    """ADR-127 v2: a stated unknown names the parts whose new verdict it withheld, or
    says it is tied to no part and withheld nothing."""
    from novelty_harness.adjudication.disagreement_scope import parts_overlapped_v2
    from novelty_harness.domain.mcu import MCUGraph

    if not isinstance(graph, MCUGraph):
        raise _Unreadable("graph unreadable")
    found = parts_overlapped_v2(text, graph)
    return (text, "STATED_UNKNOWN_PARTS", found) if found else (text, "GENERAL_UNKNOWN", ())


def _background(
    finish: dict[str, object], record_path: Path, asm_dir: Path
) -> tuple[BackgroundItem, ...]:
    counted = _object(finish.get("part_scope"))
    if counted is None:
        raise _Unreadable("finish check has no part-scope counts")
    items, counts = _items(_read(record_path), _read(asm_dir / "canonical_idea.json"))
    if set(counted) != set(_READINGS):
        raise _Unreadable("a reading is not counted")
    for task in set(counts) | set(counted):
        entry = _object(counted.get(task))
        if entry is None or task not in counts:
            raise _Unreadable("counted decompositions differ")
        if _count(entry.get(SET_ASIDE, 0)) != counts[task]:
            raise _Unreadable("set-aside counts differ")
    return tuple(items)


def _structural(record: object) -> tuple[tuple[str, str, str, str, str, str, str], ...]:
    """ADR-119: every step or whole-configuration item set aside, as recorded."""
    root = _object(record)
    rows = _list(root.get(STRUCTURAL_KEY)) if root is not None else None
    if rows is None:
        raise _Unreadable("no structural set-aside list")
    keys = ("reading", "rule", "kind", "item_id", "label", "held_by_reading")
    found: list[tuple[str, str, str, str, str, str, str]] = []
    for value in rows:
        row = _object(value)
        if row is None:
            raise _Unreadable("structural row malformed")
        fields = [row.get(k) for k in (*keys, "held_by_combination")]
        if (
            not all(isinstance(f, str) and f for f in fields)
            or row.get("reading") not in ("A", "B")
            or row.get("held_by_reading") not in ("A", "B")
            or row.get("rule") not in STRUCTURAL_RULES
            or row.get("kind") not in STRUCTURAL_KINDS
        ):
            raise _Unreadable("structural row malformed")
        found.append(cast(tuple[str, str, str, str, str, str, str], tuple(fields)))
    return tuple(found)


def _typed(
    record: object,
) -> tuple[tuple[str, str, str, str, str, tuple[str, ...], tuple[str, ...]], ...]:
    """ADR-130: every constraint, benefit or context kept as an attribute, as recorded."""
    root = _object(record)
    rows = _list(root.get(TYPED_KEY)) if root is not None else None
    if rows is None:
        raise _Unreadable("no typed attribute list")
    found: list[tuple[str, str, str, str, str, tuple[str, ...], tuple[str, ...]]] = []
    for value in rows:
        row = _object(value)
        if row is None:
            raise _Unreadable("typed row malformed")
        texts = [row.get(k) for k in ("reading", "kind", "item_id", "label", "framing_field")]
        attached, carried = _list(row.get("attached_to")), _list(row.get("carried_onto"))
        if (
            not all(isinstance(t, str) and t for t in texts)
            or row.get("reading") not in ("A", "B")
            or row.get("kind") not in TYPED_KINDS
            or not attached
            or carried is None
            or not all(isinstance(x, str) and x for x in (*attached, *carried))
        ):
            raise _Unreadable("typed row malformed")
        found.append(
            (
                *cast(tuple[str, str, str, str, str], tuple(texts)),
                tuple(cast(list[str], attached)),
                tuple(cast(list[str], carried)),
            )
        )
    return tuple(found)


def _typed_split(
    record: object,
) -> tuple[tuple[str, str, tuple[tuple[str, str, int, str, int, int], ...]], ...]:
    """ADR-140: each reading's idea kind and what the fold did, as recorded. Both
    readings must be there."""
    root = _object(record)
    readings = _object(root.get(TYPED_DECOMPOSITION_KEY)) if root is not None else None
    if readings is None or set(readings) != set(_READINGS):
        raise _Unreadable("no typed decomposition record for both readings")
    found: list[tuple[str, str, tuple[tuple[str, str, int, str, int, int], ...]]] = []
    for task in sorted(readings):
        entry = _object(readings[task])
        rows = _list(entry.get("rows")) if entry is not None else None
        if entry is None or rows is None or entry.get("idea_kind") not in IDEA_KINDS:
            raise _Unreadable("typed decomposition entry malformed")
        parsed: list[tuple[str, str, int, str, int, int]] = []
        for value in rows:
            row = _object(value)
            if row is None:
                raise _Unreadable("typed decomposition row malformed")
            item, kind, parent = row.get("item_id"), row.get("kind"), row.get("parent")
            depth = row.get("depth")
            if (
                not isinstance(item, str)
                or not item
                or kind not in TYPED_DECOMPOSITION_KINDS
                or not isinstance(parent, str)
                or type(depth) is not int
                or depth not in (1, 2)
                or (depth == 2 and not parent)
            ):
                raise _Unreadable("typed decomposition row malformed")
            parsed.append(
                (
                    item,
                    cast(str, kind),
                    cast(int, depth),
                    parent,
                    _count(row.get("behaviours")),
                    _count(row.get("steps")),
                )
            )
        found.append((_READINGS[task], cast(str, entry["idea_kind"]), tuple(parsed)))
    return tuple(found)


def _wording(asm_dir: Path) -> tuple[tuple[str, str, str, tuple[str, ...]], ...]:
    """ADR-118: every mutual-best pair whose free text the two readings worded apart."""
    alignment = _object(_read(asm_dir / ALIGNMENT_RECORD))
    pairs = _list(alignment.get("pairs")) if alignment is not None else None
    if pairs is None:
        raise _Unreadable("alignment record has no pairs")
    found: list[tuple[str, str, str, tuple[str, ...]]] = []
    for value in pairs:
        pair = _object(value)
        reasons = _list(pair.get("structural_reasons")) if pair is not None else None
        notes = _list(pair.get("relationship_differences")) if pair is not None else None
        if pair is None or reasons is None or notes is None:
            raise _Unreadable("alignment pair malformed")
        separate = pair.get("relation") == SEPARATE_RELATION  # ADR-120: shown, not counted
        if not separate and MUTUAL_BEST_NOTE not in reasons and CONFIRMED_NOTE not in reasons:
            continue
        left, right = pair.get("left_mcu_id"), pair.get("right_mcu_id")
        relation = pair.get("relation")
        if not all(isinstance(v, str) for v in (left, right, relation)):
            raise _Unreadable("alignment pair ids malformed")
        if separate:
            found.append((cast(str, left), cast(str, right), SEPARATE_RELATION, ()))
            continue
        worded = tuple(
            n
            for n in notes
            if isinstance(n, str)
            and n.startswith((WORDING_PREFIX, TIE_WORD_PREFIX, *LINK_PREFIXES))
        )
        if worded:
            found.append((cast(str, left), cast(str, right), cast(str, relation), worded))
    return tuple(found)
