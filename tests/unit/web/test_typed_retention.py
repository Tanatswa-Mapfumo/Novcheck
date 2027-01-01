"""ADR-140, the Mac's five points as ruled on 30 Dec: after every rejected v5 answer the
next keeps every candidate (ADR-114), every behaviour and operation sentence, every
candidate quote, every open question and global unknown, and no candidate becomes a
METHOD_STEP or gains carried_by or (unless nesting was asked for) a parent_id. For EACH
typed refusal kind, a re-ask answer that loses any of these is refused by name, and an
honest re-ask answer is accepted (no refusal is a dead end). The loss cases fail when
retention does not run after a typed re-ask."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.mcu.part_scope import RETENTION_MESSAGE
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
from novelty_harness.web.semantic import _SCOPE_NOTES, _TYPED_NOTES
from tests.unit.mcu.test_typed_decomposition import (
    DRAW,
    TEXT,
    WRAP_TEXT,
    _wrapped,
    answer,
    combo,
    with_draw,
)
from tests.unit.web.test_typed_decomposition_runner import PROBE_TEXT, _probe, run

Data = dict[str, Any]


def _copy(data: Data) -> Data:
    return json.loads(json.dumps(data))


def _changed(change: Callable[[Data], Any]) -> Data:
    data = answer()
    change(data)
    return data


def _too_many() -> Data:
    data = answer()
    carbon = next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == "mcu_carbon")
    carbon["parent_id"] = None
    data["combinations"][0]["combination"]["member_ids"].append("mcu_carbon")
    return data


def _elsewhere(operation: bool) -> Data:
    data = answer()
    data["combinations"].append(
        combo(
            "comb_two",
            ["mcu_pump", "mcu_valve"],
            ["The filter holds a carbon layer."],
            operation=((DRAW, ("mcu_pump",)),) if operation else (),
        )
    )
    return data


def _wrapped_whole() -> Data:
    data = _wrapped()
    data["combinations"] = [
        combo(
            "comb_w", ["mcu_pump", "mcu_filter"], ["The purifier cleans water at home."], whole=True
        )
    ]
    return data


# (refusal, rejected answer, honest re-ask answer, input, a part to drop, a COMPONENT)
CASES: dict[str, tuple[str, Callable[[], Data], Callable[[], Data], str, str, str]] = {
    "bad_parent": (
        BAD_PARENT,
        lambda: _changed(lambda d: d["candidates"][2].update(parent_id="mcu_none")),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "whole_count": (
        WHOLE_IDEA_COUNT,
        lambda: _changed(lambda d: d["combinations"][0].update(whole_idea=False)),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "whole_members": (
        WHOLE_IDEA_MEMBERS,
        lambda: _changed(
            lambda d: d["combinations"][0]["combination"]["member_ids"].remove("mcu_rinse")
        ),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "operation_elsewhere": (
        OPERATION_ELSEWHERE,
        lambda: _elsewhere(True),
        lambda: _elsewhere(False),
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "operation_unknown": (
        OPERATION_UNKNOWN_ID,
        lambda: _changed(
            lambda d: d["combinations"][0]["operation"][0].update(involves=["mcu_ghost"])
        ),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "quote_behaviour": (
        QUOTE_NOT_IN_INPUT,
        lambda: _changed(
            lambda d: d["candidates"][3].update(behaviours=["The valve is always open."])
        ),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "quote_operation": (
        QUOTE_NOT_IN_INPUT,
        lambda: _changed(lambda d: d["combinations"][0]["operation"][0].update(quote="Step 9.")),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "reserved": (
        RESERVED_FEATURE_ID,
        lambda: _changed(
            lambda d: d["candidates"][3]["mcu"]["features"].append(
                {"feature_id": "behaviour:1", "concept": "valve"}
            )
        ),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "carrier_misplaced": (
        CARRIER_MISPLACED,
        lambda: _changed(lambda d: d["candidates"][3].update(carried_by=["mcu_pump"])),
        answer,
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "carrier_unknown": (
        CARRIER_UNKNOWN,
        lambda: with_draw(answer(), carried_by=("mcu_ghost",)),
        lambda: with_draw(answer(), carried_by=("mcu_pump",)),
        TEXT,
        "mcu_meter",
        "mcu_meter",
    ),
    "too_many": (TOO_MANY_TOP_LEVEL, _too_many, answer, TEXT, "mcu_meter", "mcu_meter"),
    "one_parent_no_whole": (
        ONE_PARENT_NO_WHOLE,
        _wrapped,
        _wrapped_whole,
        WRAP_TEXT,
        "mcu_draw",
        "mcu_filter",
    ),
    "one_parent_too_many": (
        ONE_PARENT_TOO_MANY,
        lambda: _probe(0),
        lambda: _probe(6),
        PROBE_TEXT,
        "mcu_light",
        "mcu_light",
    ),
}


# A sentence of the input that is no other candidate's quote.
EXTRA_QUOTE = {
    TEXT: "The valve never opens while the pump runs.",
    WRAP_TEXT: "The purifier never runs dry.",
}


def _enrich(data: Data, text: str) -> Data:
    """Every case also carries an open question, a global unknown and (where the input
    has one to spare) an extra quote on its first candidate."""
    data = _copy(data)
    data["global_unknowns"] = ["How big is the tank?"]
    first = data["candidates"][0]
    first["unresolved_questions"] = [*first["unresolved_questions"], "How fast?"]
    if text in EXTRA_QUOTE and EXTRA_QUOTE[text] not in first["source_support"]:
        first["source_support"] = [*first["source_support"], EXTRA_QUOTE[text]]
    return data


def _renamed(data: Data, old: str) -> Data:
    """The same answer with one candidate under a new id (every reference follows)."""
    return json.loads(json.dumps(data).replace(f'"{old}"', f'"{old}_2"'))


def _drop(data: Data, gone: str) -> Data:
    data = _copy(data)
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] != gone]
    for k in data["combinations"]:
        k["combination"]["member_ids"] = [m for m in k["combination"]["member_ids"] if m != gone]
    return data


def _sentences(data: Data, text: str) -> tuple[bool, bool]:
    behaviours = any(b in text for c in data["candidates"] for b in c["behaviours"])
    operations = any(s["quote"] in text for k in data["combinations"] for s in k["operation"])
    return behaviours, operations


def _category(message: str) -> str:
    notes = _SCOPE_NOTES if message == RETENTION_MESSAGE else _TYPED_NOTES
    return notes[message][0]


async def _run(tmp_path, answers: list[Data], text: str):
    return await run(tmp_path, answers, text=text)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(CASES))
async def test_an_honest_re_ask_is_accepted(tmp_path, case):
    refusal, bad, honest, text, _, _ = CASES[case]
    result, requests, _ = await _run(
        tmp_path, [_enrich(bad(), text), _enrich(honest(), text)], text
    )
    assert isinstance(result, TypedDecomposition) and len(requests) == 2
    assert _category(refusal) in str(requests[1]["context"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damage",
    [
        "part",
        "id",
        "behaviour",
        "operation",
        "quote",
        "question",
        "unknown",
        "kind",
        "tie",
        "parent",
    ],
)
@pytest.mark.parametrize("case", sorted(CASES))
async def test_a_re_ask_that_loses_something_is_refused_by_name(tmp_path, case, damage):
    refusal, bad, honest, text, gone, component = CASES[case]
    rejected = _enrich(bad(), text)
    good = _enrich(honest(), text)
    damaged = _copy(good)
    behaviours, operations = _sentences(rejected, text)
    expect = TYPED_NOT_KEPT
    target = next(c for c in damaged["candidates"] if c["mcu"]["mcu_id"] == component)
    if damage == "part":
        damaged, expect = _drop(damaged, gone), RETENTION_MESSAGE
    elif damage == "id":
        damaged = _renamed(damaged, component)
    elif damage == "behaviour":
        if not behaviours:
            pytest.skip("the rejected answer has no behaviour sentence from the input")
        for c in damaged["candidates"]:
            c["behaviours"] = []
    elif damage == "operation":
        if not operations:
            pytest.skip("the rejected answer has no operation sentence from the input")
        for k in damaged["combinations"]:
            k["operation"] = []
    elif damage == "quote":
        if text not in EXTRA_QUOTE:
            pytest.skip("no extra quote in this input")
        first = damaged["candidates"][0]
        first["source_support"] = [q for q in first["source_support"] if q != EXTRA_QUOTE[text]]
    elif damage == "question":
        damaged["candidates"][0]["unresolved_questions"] = []
    elif damage == "unknown":
        damaged["global_unknowns"] = []
    elif damage == "kind":
        target["kind"] = "METHOD_STEP"  # untied: v4 and the typed checks still pass
    elif damage == "tie":
        rinse = [c for c in damaged["candidates"] if c["mcu"]["mcu_id"] == "mcu_rinse"]
        if not rinse:
            pytest.skip("no untied step in this case")
        rinse[0]["carried_by"] = ["mcu_pump"]
    else:
        if refusal in (TOO_MANY_TOP_LEVEL, ONE_PARENT_TOO_MANY):
            pytest.skip("this refusal asks for nesting: a parent_id may be gained")
        if text != TEXT:
            pytest.skip("no free top-level part to nest in this input")
        meter = next(c for c in damaged["candidates"] if c["mcu"]["mcu_id"] == "mcu_meter")
        meter["parent_id"] = "mcu_pump"
        for k in damaged["combinations"]:
            k["combination"]["member_ids"] = [
                m for m in k["combination"]["member_ids"] if m != "mcu_meter"
            ]
    result, requests, _ = await _run(tmp_path, [rejected, damaged, good], text)
    assert _category(refusal) in str(requests[1]["context"])
    assert _category(expect) in str(requests[2]["context"])
    assert isinstance(result, TypedDecomposition) and len(requests) == 3


@pytest.mark.asyncio
async def test_a_grounding_refusal_of_an_invented_part_is_no_dead_end(tmp_path):
    """The ruling's question (any dead end?): an invented candidate is refused by v4's
    grounding; its behaviour sentence (an excerpt), its question and its invented quote
    are on it. The honest re-ask drops the invented part, puts the behaviour on a real
    part and the question in the global unknowns, and is accepted. ADR-114's candidate
    retention is not taken after a grounding refusal (as in v4), and the invented quote
    is not an excerpt, so it may go."""
    from tests.unit.mcu.test_typed_decomposition import part

    first = answer()
    fan = part(
        "mcu_fan",
        "Fan",
        ["A fan cools the pump."],
        behaviours=("The valve never opens while the pump runs.",),
    )
    fan["unresolved_questions"] = ["How fast?"]
    first["candidates"].append(fan)
    first["combinations"][0]["combination"]["member_ids"].append("mcu_fan")
    honest = answer()
    honest["global_unknowns"] = ["How fast?"]
    valve = next(c for c in honest["candidates"] if c["mcu"]["mcu_id"] == "mcu_valve")
    valve["behaviours"] = [*valve["behaviours"], "The valve never opens while the pump runs."]
    result, requests, _ = await _run(tmp_path, [first, honest], TEXT)
    assert "GROUNDING" in str(requests[1]["context"]).upper()
    assert isinstance(result, TypedDecomposition) and len(requests) == 2


@pytest.mark.asyncio
async def test_a_renamed_and_reworded_step_cannot_gain_a_tie(tmp_path):
    """Confirmation F1: the draw step, refused with the rest under TOO_MANY_TOP_LEVEL,
    came back under a new id, reworded, tied to the pump, and was accepted. Identity is
    the id (build thread ruling, 30 Dec): its id is missing, so it is refused by name."""

    def untied(statement: str, cid: str = "mcu_draw") -> Data:
        data = with_draw(answer())
        draw = next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == "mcu_draw")
        draw["mcu"]["statement"] = draw["mcu"]["mechanism"] = statement
        return _renamed(data, "mcu_draw") if cid != "mcu_draw" else data

    first = untied("the pump draws water from the tank.")
    tied = untied(DRAW, "mcu_draw_2")
    step = next(c for c in tied["candidates"] if c["mcu"]["mcu_id"] == "mcu_draw_2")
    step["carried_by"] = ["mcu_pump"]
    nested = untied("the pump draws water from the tank.")
    meter = next(c for c in nested["candidates"] if c["mcu"]["mcu_id"] == "mcu_meter")
    meter["parent_id"] = "mcu_pump"
    nested["combinations"][0]["combination"]["member_ids"].remove("mcu_meter")
    result, requests, _ = await _run(tmp_path, [first, tied, nested], TEXT)
    assert _category(TOO_MANY_TOP_LEVEL) in str(requests[1]["context"])
    assert _category(TYPED_NOT_KEPT) in str(requests[2]["context"])
    assert isinstance(result, TypedDecomposition) and len(requests) == 3


@pytest.mark.asyncio
async def test_after_a_grounding_refusal_a_real_part_keeps_its_id(tmp_path):
    """Confirmation F1 (b): after a grounding refusal of an invented part, the meter came
    back renamed, reworded and as a tied step. The invented part may go (its own
    grounding fails: the refusal names it); the meter may not change its id."""
    from tests.unit.mcu.test_typed_decomposition import part

    first = answer()
    first["candidates"].append(part("mcu_fan", "Fan", ["A fan cools the pump."]))
    first["combinations"][0]["combination"]["member_ids"].append("mcu_fan")
    renamed = _renamed(answer(), "mcu_meter")
    result, requests, _ = await _run(tmp_path, [first, renamed, answer()], TEXT)
    assert "GROUNDING" in str(requests[1]["context"]).upper()
    assert _category(TYPED_NOT_KEPT) in str(requests[2]["context"])
    assert isinstance(result, TypedDecomposition) and len(requests) == 3


def _framing(also_cited: bool) -> Data:
    data = answer()
    indoor = {
        **_copy(data["candidates"][0]),
        "mcu": {
            **_copy(data["candidates"][0]["mcu"]),
            "mcu_id": "mcu_indoor",
            "label": "Indoor use",
            "statement": "Only indoors.",
            "mechanism": None,
            "features": [],
        },
        "source_support": ["Only indoors."],
    }
    data["candidates"].append(indoor)
    data["combinations"][0]["combination"]["member_ids"].append("mcu_indoor")
    if also_cited:
        _also_cite(data)
    return data


def _also_cite(data: Data) -> None:
    lid = next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == "mcu_lid")
    lid["source_support"] = [*lid["source_support"], "Only indoors."]


@pytest.mark.asyncio
@pytest.mark.parametrize("also_cited", [False, True])
async def test_a_named_framing_part_honestly_removed_is_accepted(tmp_path, also_cited):
    """Build thread ruling F2: a part a part-scope refusal named may go with its quote
    (a framing sentence supports no real part), whether or not a real part cites it."""
    honest = answer()
    if also_cited:
        _also_cite(honest)
    result, requests, _ = await _run(tmp_path, [_framing(also_cited), honest], TEXT)
    assert "Native rejection category PART_SCOPE_FRAMING" in str(requests[1]["context"])
    assert isinstance(result, TypedDecomposition) and len(requests) == 2
    assert "mcu_indoor" not in {c.mcu.mcu_id for c in result.candidates}


def _summary() -> Data:
    data = answer()
    valve = next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == "mcu_valve")
    valve["behaviours"] = []
    both = ["A pump moves water through a filter. The filter holds a carbon layer."]
    data["candidates"].append(
        {
            **_copy(data["candidates"][0]),
            "mcu": {
                **_copy(data["candidates"][0]["mcu"]),
                "mcu_id": "mcu_flow",
                "label": "Flow control",
                "statement": both[0],
                "mechanism": None,
                "features": [],
            },
            "source_support": both,
            "behaviours": ["The valve never opens while the pump runs."],
        }
    )
    data["combinations"][0]["combination"]["member_ids"].append("mcu_flow")
    return data


@pytest.mark.asyncio
async def test_a_named_summary_part_may_go_but_not_its_behaviour_sentence(tmp_path):
    """Build thread ruling F2: a summary part a part-scope refusal named may go, but its
    behaviour sentence (often the only copy of how the parts act on each other) must
    stand on another candidate or as an operation sentence."""
    lost = answer()
    valve = next(c for c in lost["candidates"] if c["mcu"]["mcu_id"] == "mcu_valve")
    valve["behaviours"] = []
    result, requests, _ = await _run(tmp_path, [_summary(), lost, answer()], TEXT)
    assert "Native rejection category PART_SCOPE_SUMMARY" in str(requests[1]["context"])
    assert _category(TYPED_NOT_KEPT) in str(requests[2]["context"])
    assert isinstance(result, TypedDecomposition) and len(requests) == 3
    assert "mcu_flow" not in {c.mcu.mcu_id for c in result.candidates}
