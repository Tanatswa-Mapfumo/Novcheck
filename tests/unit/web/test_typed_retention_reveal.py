"""ADR-140, the reveal test (build thread ruling of 30 Dec, last commit): a fix can
reveal a finding its baseline did not have (emptying a tie whose carrier is unknown
detaches a step into a count of 8; lifting a sub-part whose parent is bad does the
same). For every generated baseline, with shapes at the limits (8 top-level parts; one
part holding 7, the most it may), and for every fault, an honest model reads the
refusal, applies the GENERIC honest fix for that refusal (read from the refusal, not
from the fault that was injected), and answers again. Every finding a fix reveals must
then be resolvable with the baseline's permissions: the sequence is accepted within the
three attempts. A sequence the table lists as a limit (LIMITS) may end; anything not
listed fails the test.

What it cannot cover: a fix a model might choose that differs from the generic one
here, a shape the generator does not build, and three faults or more (the attempts
can run out; ADR-140 states it as a limit)."""

import re
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.mcu.part_scope import RETENTION_MESSAGE, scope_flags
from novelty_harness.mcu.typed_decomposition import (
    BAD_PARENT,
    CARRIER_MISPLACED,
    CARRIER_UNKNOWN,
    CARRIERS,
    ONE_PARENT_NO_WHOLE,
    ONE_PARENT_TOO_MANY,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    QUOTE_NOT_IN_INPUT,
    RESERVED_FEATURE_ID,
    TOO_MANY_TOP_LEVEL,
    TYPED_NOT_KEPT,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    TypedDecomposition,
    attached_steps,
    plain,
    ungrounded_ids,
)
from tests.unit.mcu.test_typed_decomposition import (
    TEXT,
    answer,
    combo,
    idea,
    part,
    typed,
    with_draw,
)
from tests.unit.web.test_typed_retention import _category, _copy
from tests.unit.web.test_typed_retention_liveness import (
    FAULTS,
    _flat,
    _one_component_tied,
    _one_parent,
)
from tests.unit.web.test_typed_retention_table import _go

Data = dict[str, Any]
SENTENCES = [s.strip() for s in re.split(r"(?<=\.)\s+", TEXT) if s.strip()]


def _ids(data: Data) -> list[str]:
    return [c["mcu"]["mcu_id"] for c in data["candidates"]]


def _cand(data: Data, cid: str) -> Data:
    return next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == cid)


def _attached(data: Data) -> set[str]:
    try:
        return {c.mcu.mcu_id for c in attached_steps(typed(data))}
    except ValueError:
        return set()


def _tops(data: Data) -> list[str]:
    attached = _attached(data)
    return [
        c["mcu"]["mcu_id"]
        for c in data["candidates"]
        if c.get("parent_id") is None and c["mcu"]["mcu_id"] not in attached
    ]


def _wholes(data: Data) -> list[Data]:
    return [k for k in data["combinations"] if k["whole_idea"]]


def _hold_tops(data: Data) -> Data:
    """The whole-idea combination holds every top-level part (or, with one, its
    sub-parts, each read as it); 2 members at least."""
    tops = _tops(data)
    members = tops
    if len(tops) == 1:
        members = [c["mcu"]["mcu_id"] for c in data["candidates"] if c.get("parent_id") == tops[0]]
    for k in _wholes(data):
        if len(members) >= 2:
            k["combination"]["member_ids"] = members
    return data


def _drop(data: Data, ids: set[str]) -> Data:
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] not in ids]
    for c in data["candidates"]:
        c["carried_by"] = [i for i in c["carried_by"] if i not in ids]
        if c.get("parent_id") in ids:
            c["parent_id"] = None
    for k in data["combinations"]:
        k["combination"]["member_ids"] = [m for m in k["combination"]["member_ids"] if m not in ids]
        for s in k["operation"]:
            s["involves"] = [i for i in s["involves"] if i not in ids] or [_tops(data)[0]]
    data["combinations"] = [
        k for k in data["combinations"] if len(k["combination"]["member_ids"]) >= 2
    ]
    return _hold_tops(data)


def _fix_scope(data: Data) -> Data:
    named = {f.mcu_id for f in scope_flags(plain(typed(data)), idea(TEXT))}
    return _drop(data, named)


def _fix_ungrounded(data: Data) -> Data:
    return _drop(data, set(ungrounded_ids(typed(data), TEXT)))


def _fix_features(data: Data) -> Data:
    for c in data["candidates"]:
        support = " ".join(c["source_support"]).casefold()
        c["mcu"]["features"] = [
            f for f in c["mcu"]["features"] if f["concept"].casefold() in support
        ]
        kept = {f["feature_id"] for f in c["mcu"]["features"]}
        c["mcu"]["relationships"] = [
            r for r in c["mcu"]["relationships"] if r["subject"] in kept and r["object"] in kept
        ]
    return data


def _fix_combination(data: Data) -> Data:
    for k in data["combinations"]:
        statement = k["combination"]["statement"]
        if any(q not in TEXT for q in k["source_support"]) or not any(
            statement in q for q in k["source_support"]
        ):
            k["source_support"] = [next((s for s in SENTENCES if statement in s), SENTENCES[0])]
            if statement not in k["source_support"][0]:
                k["combination"]["statement"] = k["source_support"][0]
        k["combination"]["relationships"] = []
    return data


def _fix_misplaced(data: Data) -> Data:
    for c in data["candidates"]:
        if c["kind"] != "METHOD_STEP" or c.get("parent_id") is not None:
            c["carried_by"] = []
    return _hold_tops(data)


def _fix_unknown(data: Data) -> Data:
    kinds = {c["mcu"]["mcu_id"]: c["kind"] for c in data["candidates"]}
    for c in data["candidates"]:
        c["carried_by"] = [i for i in c["carried_by"] if kinds.get(i) in CARRIERS]
    return _hold_tops(data)


def _fix_bad_parent(data: Data) -> Data:
    """Lift each sub-part whose parent is not a top-level part (the detach)."""
    tops = set(_tops(data))
    for c in data["candidates"]:
        if c.get("parent_id") is not None and c["parent_id"] not in tops:
            c["parent_id"] = None
    return _hold_tops(data)


def _fix_too_many(data: Data) -> Data:
    """Nest the fewest top-level COMPONENTs needed under the first one, choosing parts
    no operation step and no tie names and that hold no sub-parts."""
    tops = _tops(data)
    busy = {i for k in data["combinations"] for s in k["operation"] for i in s["involves"]}
    busy |= {i for c in data["candidates"] for i in c["carried_by"]}
    busy |= {c.get("parent_id") for c in data["candidates"]} - {None}
    comps = [t for t in tops if _cand(data, t)["kind"] == "COMPONENT"]
    host, movable = comps[0], [t for t in comps[1:] if t not in busy]
    for t in movable[::-1][: len(tops) - 8]:
        _cand(data, t)["parent_id"] = host
    return _hold_tops(data)


def _fix_one_parent_too_many(data: Data) -> Data:
    subs = [c for c in data["candidates"] if c.get("parent_id") is not None]
    for c in subs[:7]:
        c["parent_id"] = None
    if not _wholes(data):
        _add_whole(data)
    return _hold_tops(data)


def _add_whole(data: Data) -> Data:
    data["combinations"].append(combo("comb_whole_new", _ids(data)[:2], [SENTENCES[0]], whole=True))
    return _hold_tops(data)


def _fix_whole_count(data: Data) -> Data:
    wholes = _wholes(data)
    if not wholes:
        if data["combinations"]:
            data["combinations"][0]["whole_idea"] = True
        else:
            _add_whole(data)
    for k in _wholes(data)[1:]:
        k["whole_idea"] = False
    return _hold_tops(data)


def _fix_elsewhere(data: Data) -> Data:
    whole = _wholes(data)[0]
    held = {s["quote"] for s in whole["operation"]}
    for k in data["combinations"]:
        if not k["whole_idea"]:
            whole["operation"] += [s for s in k["operation"] if s["quote"] not in held]
            k["operation"] = []
    return data


def _fix_op_unknown(data: Data) -> Data:
    ids = set(_ids(data))
    for k in data["combinations"]:
        for s in k["operation"]:
            s["involves"] = [i for i in s["involves"] if i in ids] or [_tops(data)[0]]
    return data


def _fix_quotes(data: Data) -> Data:
    for c in data["candidates"]:
        c["behaviours"] = [b for b in c["behaviours"] if b in TEXT]
    for k in data["combinations"]:
        k["operation"] = [s for s in k["operation"] if s["quote"] in TEXT]
    return data


def _fix_reserved(data: Data) -> Data:
    reserved = ("behaviour:", "sub:", "step:", "field:", "assembly:")
    for c in data["candidates"]:
        renamed = {
            f["feature_id"]: "f_" + re.sub(r"\W", "_", f["feature_id"])
            for f in c["mcu"]["features"]
            if f["feature_id"].startswith(reserved)
        }
        for f in c["mcu"]["features"]:
            f["feature_id"] = renamed.get(f["feature_id"], f["feature_id"])
        for r in c["mcu"]["relationships"]:
            r["subject"] = renamed.get(r["subject"], r["subject"])
            r["object"] = renamed.get(r["object"], r["object"])
    return data


# refusal category -> the generic honest fix
FIXES: dict[str, Callable[[Data], Data]] = {
    "PART_SCOPE_FRAMING": _fix_scope,
    "PART_SCOPE_SUMMARY": _fix_scope,
    "SUPPORT_NOT_IN_ORIGINAL": _fix_ungrounded,
    "MATERIAL_MCU_NOT_IN_SUPPORT": _fix_ungrounded,
    "FEATURE_CONCEPT_NOT_IN_SUPPORT": _fix_features,
    "RELATION_NOT_IN_SUPPORT": _fix_features,
    "NATIVE_GROUNDING_REJECTED": _fix_combination,
    _category(CARRIER_MISPLACED): _fix_misplaced,
    _category(CARRIER_UNKNOWN): _fix_unknown,
    _category(BAD_PARENT): _fix_bad_parent,
    _category(TOO_MANY_TOP_LEVEL): _fix_too_many,
    _category(ONE_PARENT_TOO_MANY): _fix_one_parent_too_many,
    _category(ONE_PARENT_NO_WHOLE): _add_whole,
    _category(WHOLE_IDEA_COUNT): _fix_whole_count,
    _category(WHOLE_IDEA_MEMBERS): _hold_tops,
    _category(OPERATION_ELSEWHERE): _fix_elsewhere,
    _category(OPERATION_UNKNOWN_ID): _fix_op_unknown,
    _category(QUOTE_NOT_IN_INPUT): _fix_quotes,
    _category(RESERVED_FEATURE_ID): _fix_reserved,
}
LOST = {_category(TYPED_NOT_KEPT), _category(RETENTION_MESSAGE)}


def _eight_flat() -> Data:
    data = _flat()
    data["candidates"].append(part("mcu_sensor", "Sensor", ["First sensor reads the tank level."]))
    data["combinations"][0]["combination"]["member_ids"].append("mcu_sensor")
    return data


def _one_parent_full() -> Data:
    """One part holding 7 sub-parts: 8 in all, the most it may."""
    data = _one_parent()
    for cid, text in (
        ("mcu_hose", "A hose links the pump."),
        ("mcu_sensor", "First sensor reads the tank level."),
    ):
        extra = part(cid, cid, [text])
        extra["parent_id"] = "mcu_pump"
        data["candidates"].append(extra)
    return data


SHAPES: dict[str, Callable[[], Data]] = {
    "eight_top_nested": answer,
    "eight_top_flat": _eight_flat,
    "eight_top_tied": lambda: with_draw(answer(), carried_by=("mcu_pump",)),
    "one_parent_full": _one_parent_full,
    "one_component_tied": _one_component_tied,
}


def _loose_tie(data: Data) -> Data | None:
    steps = [c for c in data["candidates"] if c["kind"] == "METHOD_STEP" and c["carried_by"]]
    if not steps:
        return None
    steps[0]["carried_by"] = ["mcu_ghost"]
    return data


def _bad_parent_any(data: Data) -> Data | None:
    subs = [c for c in data["candidates"] if c.get("parent_id") is not None]
    if not subs:
        return None
    subs[-1]["parent_id"] = "mcu_none"
    return data


def _misplaced_on_part(data: Data) -> Data | None:
    comps = [c for c in data["candidates"] if c["kind"] == "COMPONENT"]
    if len(comps) < 2:
        return None
    comps[-1]["carried_by"] = [comps[0]["mcu"]["mcu_id"]]
    return data


INJECT: dict[str, Callable[[Data], Data | None]] = {
    **{k: v[1] for k, v in FAULTS.items()},
    "loose_tie": _loose_tie,
    "bad_parent_any": _bad_parent_any,
    "misplaced_on_part": _misplaced_on_part,
}

# (shape, fault) the table lists as a limit: a repair that detaches a candidate into a
# count of 8 reveals TOO_MANY_TOP_LEVEL, which the baseline's permissions cannot meet
# (no nesting finding on it). Each fails closed: refused, never accepted.
_DETACH = "a repair detaches a candidate into a count of 8 (ADR-140 limit 3)"
LIMITS: dict[tuple[str, str], str] = {
    ("eight_top_tied", "loose_tie"): _DETACH,
    ("eight_top_flat", "carrier_unknown"): _DETACH,
    ("eight_top_nested", "bad_parent"): _DETACH,
    ("eight_top_nested", "bad_parent_any"): _DETACH,
    ("eight_top_tied", "bad_parent"): _DETACH,
    ("eight_top_tied", "bad_parent_any"): _DETACH,
}


def _category_of(request: str) -> str | None:
    found = re.search(r"Native rejection category ([A-Z0-9_,\-]+)", request)
    return found.group(1) if found else None


def _sequence(tmp_path, first: Data) -> tuple[Any, list[str | None]]:
    answers, named = [first], []
    while True:
        padded = answers + [answers[-1]] * (3 - len(answers))
        result, requests = _go(tmp_path, padded, TEXT)
        if isinstance(result, TypedDecomposition) and len(requests) == len(answers):
            return result, named
        if len(requests) <= len(answers):
            return result, named  # attempts ran out
        category = _category_of(requests[len(answers)])
        named.append(category)
        if category is None or category in LOST or category not in FIXES:
            return result, named
        answers.append(FIXES[category](_copy(answers[-1])))


@pytest.mark.parametrize("fault", sorted(INJECT))
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_every_revealed_finding_is_resolvable(tmp_path, shape, fault):
    base = SHAPES[shape]()
    try:
        first = INJECT[fault](_copy(base))
    except (StopIteration, IndexError, KeyError):
        first = None
    if first is None or len(set(_ids(first))) != len(_ids(first)):
        pytest.skip("this fault cannot be built on this shape")
    result, named = _sequence(tmp_path, first)
    if (shape, fault) in LIMITS:  # listed: it must fail closed, never pass
        assert not isinstance(result, TypedDecomposition), (shape, fault, named)
        assert _category(TOO_MANY_TOP_LEVEL) in named, (shape, fault, named)
        return
    assert not LOST & set(n for n in named if n), (shape, fault, named)
    assert isinstance(result, TypedDecomposition), (shape, fault, named)


def test_the_generator_does_reveal_findings(tmp_path):
    """The reveal of the fourth confirmation: emptying a tie with an unknown carrier at
    8 top-level parts reveals TOO_MANY_TOP_LEVEL; a listed limit, it fails closed."""
    first = _loose_tie(SHAPES["eight_top_tied"]())
    assert first is not None
    result, named = _sequence(tmp_path, first)
    assert named[:2] == [_category(CARRIER_UNKNOWN), _category(TOO_MANY_TOP_LEVEL)]
    assert not isinstance(result, TypedDecomposition)


PAIRS = [(a, b) for i, a in enumerate(sorted(INJECT)) for b in sorted(INJECT)[i + 1 :]]


@pytest.mark.parametrize(("first_fault", "second_fault"), PAIRS)
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_two_faults_never_meet_a_retention_refusal(tmp_path, shape, first_fault, second_fault):
    """Two faults plus whatever their fixes reveal can use up the three attempts (a
    stated limit), but retention never refuses an honest fix on the way."""
    try:
        first = INJECT[first_fault](_copy(SHAPES[shape]()))
        first = INJECT[second_fault](_copy(first)) if first is not None else None
    except (StopIteration, IndexError, KeyError):
        first = None
    if first is None or len(set(_ids(first))) != len(_ids(first)):
        pytest.skip("this pair cannot be built on this shape")
    result, named = _sequence(tmp_path, first)
    assert not LOST & set(n for n in named if n), (shape, first_fault, second_fault, named)
