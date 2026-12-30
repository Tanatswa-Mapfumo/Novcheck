"""ADR-140, liveness of the retention table (build thread ruling of 30 Dec, taking
stock): a baseline answer with TWO faults, one the runner names first and one latent,
is fixed one fault at a time, as an honest model would, and the last answer is
accepted within the three attempts. For every pair of fault kinds, on each baseline
shape real ideas produce (a nested sub-part, flat, a step tied to a part, one component
with a tied step, a framing or summary part, more than 8 top-level parts, a whole-idea
combination). A pair the table cannot carry would be a dead end; none is found.

The checks run in their fixed order (v4 grounding and graph, part scope, the typed
checks), so the first refusal names one fault and the latent one is named on the next
attempt. Retention takes EVERY finding on the baseline (parent_findings, scope_flags,
ungrounded_ids), so fixing the latent fault is never refused as a loss."""

import itertools
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.mcu.typed_decomposition import (
    BAD_PARENT,
    CARRIER_MISPLACED,
    CARRIER_UNKNOWN,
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
)
from tests.unit.mcu.test_typed_decomposition import DRAW, TEXT, answer, combo, part, with_draw
from tests.unit.web.test_typed_retention import _category, _copy
from tests.unit.web.test_typed_retention_table import _go

Data = dict[str, Any]
Edit = Callable[[Data], Data | None]


def _cand(data: Data, cid: str) -> Data | None:
    return next((c for c in data["candidates"] if c["mcu"]["mcu_id"] == cid), None)


def _whole(data: Data) -> Data:
    return next(k for k in data["combinations"] if k["whole_idea"])


def _flat() -> Data:
    data = answer()
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] != "mcu_carbon"]
    return data


def _one_component_tied() -> Data:
    """One component and a step tied to it: the step stays a part (fewer than 2 other
    candidates), and the two are stated with the whole-idea combination."""
    pump = part(
        "mcu_pump",
        "Pump",
        ["A pump moves water through a filter."],
        features=(("f_pump", "pump"),),
    )
    draw = part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_pump",))
    data = answer()
    data["candidates"] = [pump, draw]
    data["combinations"] = [
        combo(
            "comb_whole",
            ["mcu_pump", "mcu_draw"],
            ["A pump moves water through a filter."],
            whole=True,
        )
    ]
    return data


def _one_parent() -> Data:
    """One top-level part holding the others as sub-parts, with the whole-idea
    combination (8 parts or fewer in all: accepted, its sub-parts lifted)."""
    data = _flat()
    data["candidates"] = [
        c
        for c in data["candidates"]
        if c["mcu"]["mcu_id"]
        in ("mcu_pump", "mcu_filter", "mcu_valve", "mcu_tank", "mcu_lid", "mcu_meter")
    ]
    for c in data["candidates"]:
        if c["mcu"]["mcu_id"] != "mcu_pump":
            c["parent_id"] = "mcu_pump"
    whole = _whole(data)
    # A combination may name sub-parts: each is read as its parent (2 members at least).
    whole["combination"]["member_ids"] = ["mcu_filter", "mcu_valve"]
    whole["operation"] = []
    return data


SHAPES: dict[str, Callable[[], Data]] = {
    "one_parent": _one_parent,
    "nested": answer,
    "flat": _flat,
    "tied": lambda: with_draw(answer(), carried_by=("mcu_pump",)),
    "one_component_tied": _one_component_tied,
}


def _add(data: Data, candidate: Data) -> Data:
    data["candidates"].append(candidate)
    _whole(data)["combination"]["member_ids"].append(candidate["mcu"]["mcu_id"])
    return data


def _framing(data: Data) -> Data:
    indoor = part("mcu_indoor", "Indoor use", ["Only indoors."])
    indoor["mcu"].update(mechanism=None)
    return _add(data, indoor)


def _summary(data: Data) -> Data | None:
    if _cand(data, "mcu_filter") is None:
        return None
    both = "A pump moves water through a filter. The filter holds a carbon layer."
    flow = part("mcu_flow", "Flow", [both])
    flow["mcu"].update(mechanism=None)
    return _add(data, flow)


def _drop_ids(data: Data, ids: set[str]) -> Data:
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] not in ids]
    for k in data["combinations"]:
        k["combination"]["member_ids"] = [m for m in k["combination"]["member_ids"] if m not in ids]
    return data


def _top(data: Data) -> int:
    attached = {
        c["mcu"]["mcu_id"]
        for c in data["candidates"]
        if c["carried_by"] and len(data["candidates"]) - 1 >= 2
    }
    return sum(1 for c in data["candidates"] if c.get("parent_id") is None) - len(attached)


def _too_many(data: Data) -> Data | None:
    """A ninth top-level part: the sensor (and the coconut carbon lifted, if needed)."""
    if _cand(data, "mcu_tank") is None:
        return None
    _add(data, part("mcu_sensor", "Sensor", ["First sensor reads the tank level."]))
    carbon = _cand(data, "mcu_carbon")
    if _top(data) <= 8 and carbon is not None:
        carbon["parent_id"] = None
        _whole(data)["combination"]["member_ids"].append("mcu_carbon")
    return data if _top(data) > 8 else None


def _nest_sensor(data: Data) -> Data:
    """The honest fix of TOO_MANY_TOP_LEVEL: nest the sensor under the tank (and the
    carbon back under the filter): a parent gained, as the refusal asks."""
    for cid, parent in (("mcu_sensor", "mcu_tank"), ("mcu_carbon", "mcu_filter")):
        c = _cand(data, cid)
        if c is not None and c.get("parent_id") is None:
            c["parent_id"] = parent
            for k in data["combinations"]:
                k["combination"]["member_ids"] = [
                    m for m in k["combination"]["member_ids"] if m != cid
                ]
    return data


def _set(cid: str, change: Callable[[Data], None]) -> Edit:
    def edit(data: Data) -> Data | None:
        c = _cand(data, cid)
        if c is None:
            return None
        change(c)
        return data

    return edit


def _combination_ungrounded(data: Data) -> Data:
    _whole(data)["source_support"] = ["Invented words."]
    return data


def _whole_count(data: Data) -> Data | None:
    if sum(1 for c in data["candidates"] if c.get("parent_id") is None) < 2:
        return None  # one top-level part: that is ONE_PARENT_NO_WHOLE
    _whole(data)["whole_idea"] = False
    return data


def _restore_whole_count(data: Data) -> Data:
    next(k for k in data["combinations"] if k["combination"]["combination_id"] == "comb_whole")[
        "whole_idea"
    ] = True
    return data


def _whole_members(data: Data) -> Data | None:
    members = _whole(data)["combination"]["member_ids"]
    if "mcu_lid" not in members:
        return None
    members.remove("mcu_lid")
    return data


def _elsewhere(data: Data) -> Data | None:
    if _cand(data, "mcu_valve") is None:
        return None
    data["combinations"].append(
        combo(
            "comb_two",
            ["mcu_pump", "mcu_valve"],
            ["The filter holds a carbon layer."],
            operation=((DRAW, ("mcu_pump",)),),
        )
    )
    return data


def _move_operation(data: Data) -> Data:
    """The honest fix of OPERATION_ELSEWHERE: the steps go to the whole-idea combination
    (the combination itself is kept)."""
    two = next(k for k in data["combinations"] if k["combination"]["combination_id"] == "comb_two")
    whole = _whole(data)
    held = {s["quote"] for s in whole["operation"]}
    whole["operation"] = [
        *whole["operation"],
        *(s for s in two["operation"] if s["quote"] not in held),
    ]
    two["operation"] = []
    return data


def _op_unknown(data: Data) -> Data | None:
    steps = _whole(data)["operation"]
    if not steps:
        return None
    steps[0]["involves"] = ["mcu_ghost"]
    return data


def _one_parent_too_many(data: Data) -> Data | None:
    """More than 8 parts in all under the one top-level part."""
    if [c for c in data["candidates"] if c.get("parent_id") is None] != [_cand(data, "mcu_pump")]:
        return None
    for cid, text in (
        ("mcu_hose", "A hose links the pump."),
        ("mcu_sensor", "First sensor reads the tank level."),
        ("mcu_shell", "The carbon layer is made of coconut shell."),
    ):
        extra = part(cid, cid, [text])
        extra["parent_id"] = "mcu_pump"
        data["candidates"].append(extra)
    return data if len(data["candidates"]) > 8 else None


def _lift_to_top(data: Data) -> Data:
    """The honest fix of ONE_PARENT_TOO_MANY: up to 8 top-level parts, the whole-idea
    combination holding them, the rest still sub-parts (here: all lifted, 9 in all is
    over the limit, so the last stays under the pump)."""
    subs = [c for c in data["candidates"] if c.get("parent_id") == "mcu_pump"]
    for c in subs[:7]:
        c["parent_id"] = None
    if not any(k["whole_idea"] for k in data["combinations"]):
        _restore_whole(data)  # the refusal asks for the whole-idea combination too
    _whole(data)["combination"]["member_ids"] = [
        c["mcu"]["mcu_id"] for c in data["candidates"] if c.get("parent_id") is None
    ]
    return data


def _no_whole(data: Data) -> Data | None:
    if [c for c in data["candidates"] if c.get("parent_id") is None] != [_cand(data, "mcu_pump")]:
        return None
    if _whole(data)["source_support"] == ["Invented words."]:
        return None  # the combination's own fault would go with it
    data["combinations"] = [k for k in data["combinations"] if not k["whole_idea"]]
    return data


def _restore_whole(data: Data) -> Data:
    data["combinations"].append(
        combo(
            "comb_whole",
            ["mcu_filter", "mcu_valve"],
            ["A pump moves water through a filter."],
            whole=True,
        )
    )
    return data


# fault -> (category of its refusal, inject, honest fix on the answer that has it)
FAULTS: dict[str, tuple[str, Edit, Edit]] = {
    "framing": ("PART_SCOPE_FRAMING", _framing, lambda d: _drop_ids(d, {"mcu_indoor"})),
    "summary": ("PART_SCOPE_SUMMARY", _summary, lambda d: _drop_ids(d, {"mcu_flow"})),
    "invented": (
        "SUPPORT_NOT_IN_ORIGINAL",
        lambda d: _add(d, part("mcu_fan", "Fan", ["A fan cools the pump."])),
        lambda d: _drop_ids(d, {"mcu_fan"}),
    ),
    "feature": (
        "FEATURE_CONCEPT_NOT_IN_SUPPORT",
        _set(
            "mcu_lid",
            lambda c: c["mcu"].update(features=[{"feature_id": "f_x", "concept": "gauge"}]),
        ),
        _set(
            "mcu_lid",
            lambda c: c["mcu"].update(features=[{"feature_id": "f_lid", "concept": "lid"}]),
        ),
    ),
    "combination": (
        "",
        _combination_ungrounded,
        lambda d: (
            next(
                k for k in d["combinations"] if k["combination"]["combination_id"] == "comb_whole"
            ).update(source_support=["A pump moves water through a filter."])
            or d
        ),
    ),
    "carrier_misplaced": (
        _category(CARRIER_MISPLACED),
        _set("mcu_meter", lambda c: c.update(carried_by=["mcu_pump"])),
        _set("mcu_meter", lambda c: c.update(carried_by=[])),
    ),
    "carrier_unknown": (
        _category(CARRIER_UNKNOWN),
        _set("mcu_rinse", lambda c: c.update(carried_by=["mcu_rinse_x"])),
        _set("mcu_rinse", lambda c: c.update(carried_by=[])),
    ),
    "too_many": (_category(TOO_MANY_TOP_LEVEL), _too_many, _nest_sensor),
    "one_parent_too_many": (_category(ONE_PARENT_TOO_MANY), _one_parent_too_many, _lift_to_top),
    "one_parent_no_whole": (_category(ONE_PARENT_NO_WHOLE), _no_whole, _restore_whole),
    "bad_parent": (
        _category(BAD_PARENT),
        _set("mcu_carbon", lambda c: c.update(parent_id="mcu_none")),
        _set("mcu_carbon", lambda c: c.update(parent_id="mcu_filter")),
    ),
    "whole_count": (_category(WHOLE_IDEA_COUNT), _whole_count, _restore_whole_count),
    "whole_members": (
        _category(WHOLE_IDEA_MEMBERS),
        _whole_members,
        lambda d: _whole(d)["combination"]["member_ids"].append("mcu_lid") or d,
    ),
    "operation_elsewhere": (_category(OPERATION_ELSEWHERE), _elsewhere, _move_operation),
    "operation_unknown": (
        _category(OPERATION_UNKNOWN_ID),
        _op_unknown,
        lambda d: _whole(d)["operation"][0].update(involves=["mcu_pump"]) or d,
    ),
    "quote_behaviour": (
        _category(QUOTE_NOT_IN_INPUT),
        _set("mcu_valve", lambda c: c.update(behaviours=["The valve opens slowly."])),
        _set(
            "mcu_valve",
            lambda c: c.update(behaviours=["The valve never opens while the pump runs."]),
        ),
    ),
    "reserved": (
        _category(RESERVED_FEATURE_ID),
        _set(
            "mcu_meter",
            lambda c: c["mcu"].update(features=[{"feature_id": "sub:x", "concept": "meter"}]),
        ),
        _set(
            "mcu_meter",
            lambda c: c["mcu"].update(features=[{"feature_id": "f_meter", "concept": "meter"}]),
        ),
    ),
}


def _inject(shape: str, faults: tuple[str, ...]) -> Data | None:
    data = SHAPES[shape]()
    for f in faults:
        try:
            changed = FAULTS[f][1](_copy(data))
        except StopIteration:  # an earlier fault took what this one needs
            return None
        if changed is None:
            return None
        data = changed
    return data


def _honest_sequence(shape: str, faults: tuple[str, ...]) -> tuple[Any, list[str], list[str]]:
    """Answer, read the refusal, fix the fault it names, answer again (at most 3)."""
    first = _inject(shape, faults)
    assert first is not None
    answers, left, named = [first], list(faults), []
    while True:
        padded = answers + [answers[-1]] * (3 - len(answers))
        result, requests = _go(_go.tmp, padded, TEXT)  # type: ignore[attr-defined]
        if isinstance(result, TypedDecomposition) and len(requests) == len(answers):
            return result, requests, named
        if len(requests) <= len(answers):
            return result, requests, named  # attempts ran out
        refusal = requests[len(answers)]
        hit = [f for f in left if FAULTS[f][0] and FAULTS[f][0] in refusal]
        if not hit:  # a fault named only by its v4 message (the combination's grounding)
            hit = [f for f in left if not FAULTS[f][0]]
        if not hit or any(_category(m) in refusal for m in (TYPED_NOT_KEPT,)):
            named.append("UNEXPECTED")
            return result, requests, named
        fault = hit[0]
        named.append(fault)
        left.remove(fault)
        fixed = FAULTS[fault][2](_copy(answers[-1]))
        assert fixed is not None
        answers.append(fixed)


def _built(shape: str, faults: tuple[str, ...]) -> bool:
    data = _inject(shape, faults)
    return data is not None


@pytest.mark.parametrize("fault", sorted(FAULTS))
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_one_fault_is_named_and_its_honest_fix_is_accepted(tmp_path, shape, fault):
    if not _built(shape, (fault,)):
        pytest.skip("this fault cannot be built on this shape")
    _go.tmp = tmp_path  # type: ignore[attr-defined]
    result, requests, named = _honest_sequence(shape, (fault,))
    assert named == [fault], (named, requests[-1][-400:])
    assert isinstance(result, TypedDecomposition) and len(requests) == 2


PAIRS = list(itertools.combinations(sorted(FAULTS), 2))


@pytest.mark.parametrize(("first", "second"), PAIRS)
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_two_faults_one_at_a_time_reach_an_accepted_answer(tmp_path, shape, first, second):
    """A baseline with two faults: the first named, the second latent. Fixing them one
    at a time is accepted within the three attempts; retention never refuses it."""
    if not _built(shape, (first, second)):
        pytest.skip("this pair cannot be built on this shape")
    if not _built(shape, (first,)) or not _built(shape, (second,)):
        pytest.skip("this pair cannot be built on this shape")
    _go.tmp = tmp_path  # type: ignore[attr-defined]
    result, requests, named = _honest_sequence(shape, (first, second))
    assert "UNEXPECTED" not in named, (named, requests[-1][-400:])
    assert set(named) <= {first, second}, named  # one honest fix may mend both
    assert isinstance(result, TypedDecomposition) and len(requests) <= 3
