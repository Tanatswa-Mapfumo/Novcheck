"""ADR-140, the refusal table (build thread ruling of 30 Dec, after the second narrow
confirmation): for every refusal kind, every protected loss, with a part-scope or
grounding naming of the candidate either in its own baseline (the first rejected
answer holding it) or only in a later answer. A loss the table does not allow is
refused; the honest answer is accepted. The table (ADR-140, RETENTION TABLE):

- No typed refusal and no other v4 refusal names a candidate: nothing may be lost.
  Each opens only the field it asks for (a parent under TOO_MANY_TOP_LEVEL and
  ONE_PARENT_TOO_MANY; dropping a tie under CARRIER_MISPLACED; the whole-idea
  combination under the whole-idea refusals).
- A part-scope naming in the candidate's own baseline: it may go, change id, kind,
  tie, parent and its quotes; its excerpt sentences and its questions stay held.
- A grounding naming of its own statement or quotes in its own baseline: it may go or
  change id; if it comes back its kind, tie and parent are held; its excerpt quotes,
  sentences and questions stay held.
- A naming only in a later answer excuses nothing the baseline held."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.mcu.part_scope import RETENTION_MESSAGE
from novelty_harness.mcu.typed_decomposition import (
    ONE_PARENT_TOO_MANY,
    TOO_MANY_TOP_LEVEL,
    TYPED_NOT_KEPT,
    TypedDecomposition,
    parent_findings,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_typed_decomposition import TEXT, answer, idea, part, typed
from tests.unit.web.test_semantic_recovery import SequentialProvider
from tests.unit.web.test_typed_decomposition_runner import TYPED_A_VERSION
from tests.unit.web.test_typed_retention import (
    CASES,
    EXTRA_QUOTE,
    _category,
    _copy,
    _drop,
    _enrich,
    _framing,
    _renamed,
    _summary,
)

Data = dict[str, Any]
LOST = (TYPED_NOT_KEPT, RETENTION_MESSAGE)


def _invented() -> Data:
    data = answer()
    data["candidates"].append(part("mcu_fan", "Fan", ["A fan cools the pump."]))
    data["combinations"][0]["combination"]["member_ids"].append("mcu_fan")
    return data


def _bad_feature() -> Data:
    data = answer()
    lid = next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == "mcu_lid")
    lid["mcu"]["features"] = [{"feature_id": "f_gauge", "concept": "gauge"}]
    return data


def _bad_combination() -> Data:
    data = answer()
    data["combinations"][0]["source_support"] = ["Invented words."]
    return data


# refusal kind -> (category in the re-ask, rejected answer, honest answer, input).
TABLE: dict[str, tuple[str, Callable[[], Data], Callable[[], Data], str]] = {
    **{k: (_category(r), bad, good, text) for k, (r, bad, good, text, _, _) in CASES.items()},
    "scope_framing": ("PART_SCOPE_FRAMING", lambda: _framing(False), answer, TEXT),
    "scope_summary": ("PART_SCOPE_SUMMARY", _summary, answer, TEXT),
    "v4_invented_part": ("SUPPORT_NOT_IN_ORIGINAL", _invented, answer, TEXT),
    "v4_feature": ("FEATURE_CONCEPT_NOT_IN_SUPPORT", _bad_feature, answer, TEXT),
    "v4_combination": ("", _bad_combination, answer, TEXT),
}
NESTING = {k for k, (r, *_rest) in CASES.items() if r in (TOO_MANY_TOP_LEVEL, ONE_PARENT_TOO_MANY)}
LOSSES = (
    "dropped",
    "renamed",
    "kind",
    "tie",
    "parent",
    "behaviour",
    "operation",
    "question",
    "unknown",
    "quote",
)


def _cand(data: Data, cid: str) -> Data:
    return next(c for c in data["candidates"] if c["mcu"]["mcu_id"] == cid)


def _ids(data: Data) -> set[str]:
    return {c["mcu"]["mcu_id"] for c in data["candidates"]}


def _target(data: Data, loss: str) -> str | None:
    """The candidate a loss falls on: an untied top-level step for a tie, else a
    top-level COMPONENT no operation names (the meter where there is one)."""
    named = {i for k in data["combinations"] for s in k["operation"] for i in s["involves"]}
    tops = [c for c in data["candidates"] if c.get("parent_id") is None]
    if loss == "tie":
        steps = [c for c in tops if c["kind"] == "METHOD_STEP" and not c["carried_by"]]
        return steps[0]["mcu"]["mcu_id"] if steps else None
    parts = [c for c in tops if c["kind"] == "COMPONENT" and c["mcu"]["mcu_id"] not in named]
    ids = [c["mcu"]["mcu_id"] for c in parts]
    return "mcu_meter" if "mcu_meter" in ids else (ids[-1] if ids else None)


def _damage(data: Data, loss: str, cid: str | None, text: str) -> Data | None:
    """The honest answer with one protected loss; None where it cannot be built."""
    data = _copy(data)
    if loss in ("dropped", "renamed", "kind", "tie", "parent") and cid not in _ids(data):
        return None
    assert cid is not None or loss not in ("dropped", "renamed", "kind", "tie", "parent")
    if loss == "dropped":
        return _drop(data, str(cid))
    if loss == "renamed":
        return _renamed(data, str(cid))
    if loss == "kind":
        _cand(data, str(cid))["kind"] = "METHOD_STEP"
    elif loss == "tie":
        carriers = [c["mcu"]["mcu_id"] for c in data["candidates"] if c["kind"] == "COMPONENT"]
        _cand(data, str(cid))["carried_by"] = carriers[:1]
    elif loss == "parent":
        parents = [
            c["mcu"]["mcu_id"]
            for c in data["candidates"]
            if c.get("parent_id") is None
            and c["mcu"]["mcu_id"] != cid
            and c["kind"] != "METHOD_STEP"
        ]
        if not parents:
            return None  # no other top-level part to nest under
        _cand(data, str(cid))["parent_id"] = parents[0]
        for k in data["combinations"]:
            k["combination"]["member_ids"] = [m for m in k["combination"]["member_ids"] if m != cid]
    elif loss == "behaviour":
        if not any(c["behaviours"] for c in data["candidates"]):
            return None
        for c in data["candidates"]:
            c["behaviours"] = []
    elif loss == "operation":
        if not any(k["operation"] for k in data["combinations"]):
            return None
        for k in data["combinations"]:
            k["operation"] = []
    elif loss == "question":
        data["candidates"][0]["unresolved_questions"] = []
    elif loss == "unknown":
        data["global_unknowns"] = []
    else:
        if text not in EXTRA_QUOTE:
            return None
        first = data["candidates"][0]
        first["source_support"] = [q for q in first["source_support"] if q != EXTRA_QUOTE[text]]
    return data


def _held_sentence(rejected: Data, loss: str, text: str) -> bool:
    """A behaviour or operation loss is a loss only of an excerpt (others may go)."""
    if loss == "behaviour":
        return any(b in text for c in rejected["candidates"] for b in c["behaviours"])
    if loss == "operation":
        return any(s["quote"] in text for k in rejected["combinations"] for s in k["operation"])
    return True


def _named(data: Data, cid: str, route: str) -> Data:
    """The answer with one candidate made to be named: by part scope (a framing
    statement and quote) or by grounding (an invented quote)."""
    data = _copy(data)
    c = _cand(data, cid)
    if route == "scope":
        c["mcu"].update(statement="Only indoors.", mechanism=None, features=[])
        c["source_support"] = ["Only indoors."]
    else:
        c["source_support"] = ["Invented words about it."]
    return data


async def _attempts(answers: list[Data], text: str) -> tuple[Any, list[str]]:
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(provider, recovery_dir=_attempts.tmp, step_guards=True)
    try:
        result: Any = await runner.run(
            SemanticTaskSpec("decompose_a", TYPED_A_VERSION, TypedDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea(text).model_dump_json())],
        )
    except IndexError as error:  # refused, and no answer left to give
        result = error
    except ValueError as error:
        result = error
    return result, [str(r["context"]) for r in provider.requests]


_attempts.tmp = None  # type: ignore[attr-defined]


def _go(tmp_path, answers: list[Data], text: str) -> tuple[Any, list[str]]:
    _attempts.tmp = tmp_path  # type: ignore[attr-defined]
    return asyncio.run(_attempts(answers, text))


def _refused_as_lost(
    tmp_path, damaged: Data, text: str, result: Any, requests: list[str], at: int
) -> bool:
    """Refused after the answer with the loss; by retention by name whenever that answer
    passes every other check on its own (else an earlier check refuses it first)."""
    alone, _ = _go(tmp_path / "alone", [damaged], text)
    if at < len(requests):
        named = any(_category(m) in requests[at] for m in LOST)
        return named or (not isinstance(alone, TypedDecomposition) and "category" in requests[at])
    if not isinstance(result, ValueError):
        return False
    return str(result) in LOST or not isinstance(alone, TypedDecomposition)


def _allowed(rejected: Data, loss: str) -> bool:
    """A parent may be gained only with a nesting finding on the baseline itself, whatever
    refused it first (more than 8 top-level parts, or one part holding more than 8)."""
    return loss == "parent" and parent_findings(typed(rejected))[0]


@pytest.mark.parametrize("loss", LOSSES)
@pytest.mark.parametrize("kind", sorted(TABLE))
def test_two_attempts_a_loss_after_each_refusal_kind(tmp_path, kind, loss):
    """Refusal, then a re-ask with one loss: refused unless the table allows it, and the
    honest answer after it is accepted."""
    category, bad, good, text = TABLE[kind]
    rejected, honest = _enrich(bad(), text), _enrich(good(), text)
    cid = _target(honest, loss)
    if loss in ("dropped", "renamed", "kind", "tie", "parent") and cid not in _ids(rejected):
        pytest.skip("the candidate is not in the baseline of this case")
    if not _held_sentence(rejected, loss, text):
        pytest.skip("the rejected answer has no such sentence from the input")
    damaged = _damage(honest, loss, cid, text)
    if damaged is None:
        pytest.skip("this loss cannot be built on this case")
    result, requests = _go(tmp_path, [rejected, damaged, honest], text)
    assert category in requests[1]
    if _allowed(rejected, loss):
        assert isinstance(result, TypedDecomposition) and len(requests) == 2
    else:
        assert _refused_as_lost(tmp_path, damaged, text, result, requests, 2)
        assert isinstance(result, TypedDecomposition) and len(requests) == 3


@pytest.mark.parametrize("route", ["scope", "grounding"])
@pytest.mark.parametrize("loss", LOSSES)
@pytest.mark.parametrize("kind", sorted(TABLE))
def test_three_attempts_a_later_naming_excuses_nothing(tmp_path, kind, loss, route):
    """Refusal, then an answer where the candidate is named (by part scope or by
    grounding), then a re-ask with the loss on it: a naming in a later answer excuses
    nothing its baseline held (the confirmation's M1a and M1b), so the loss is refused
    unless the table allows it for the first refusal."""
    category, bad, good, text = TABLE[kind]
    rejected, honest = _enrich(bad(), text), _enrich(good(), text)
    cid = _target(honest, loss)
    if cid is None or cid not in _ids(rejected):
        pytest.skip("the candidate is not in the baseline of this case")
    if route == "scope" and "Only indoors." not in text:
        pytest.skip("no framing sentence in this input to name it by")
    if not _held_sentence(rejected, loss, text):
        pytest.skip("the rejected answer has no such sentence from the input")
    damaged = _damage(honest, loss, cid, text)
    if damaged is None:
        pytest.skip("this loss cannot be built on this case")
    later = _named(honest, cid, route)
    result, requests = _go(tmp_path, [rejected, later, damaged], text)
    assert category in requests[1]
    assert len(requests) == 3
    if _allowed(rejected, loss):
        assert isinstance(result, TypedDecomposition)
    else:
        assert _refused_as_lost(tmp_path, damaged, text, result, requests, 3)


@pytest.mark.parametrize("route", ["scope", "grounding"])
@pytest.mark.parametrize("kind", sorted(TABLE))
def test_three_attempts_the_honest_answer_is_accepted(tmp_path, kind, route):
    category, bad, good, text = TABLE[kind]
    rejected, honest = _enrich(bad(), text), _enrich(good(), text)
    cid = _target(honest, "dropped")
    if cid is None or (route == "scope" and "Only indoors." not in text):
        pytest.skip("no candidate to name in this input")
    result, requests = _go(tmp_path, [rejected, _named(honest, cid, route), honest], text)
    assert category in requests[1]
    assert isinstance(result, TypedDecomposition) and len(requests) == 3


def _baseline_named(route: str, cid: str) -> tuple[Data, Data]:
    """The baseline names the candidate (route); it carries an excerpt behaviour and a
    question of its own. The honest answer moves both to the lid and the unknowns."""
    rejected = _named(answer(), cid, route)
    rejected["candidates"] = [
        {**c, "behaviours": ["A lid covers the tank."], "unresolved_questions": ["How fast?"]}
        if c["mcu"]["mcu_id"] == cid
        else c
        for c in rejected["candidates"]
    ]
    honest = answer()
    _cand(honest, "mcu_lid")["behaviours"] = ["A lid covers the tank."]
    honest["global_unknowns"] = ["How fast?"]
    return rejected, honest


# What a baseline naming lets the candidate lose (the table).
BASELINE_ALLOWED = {
    "scope": {"dropped", "renamed", "kind", "tie", "parent", "quote"},
    "grounding": {"dropped", "renamed", "quote"},  # its only baseline quote was invented
}


@pytest.mark.parametrize("loss", [*LOSSES, "own_behaviour", "own_question"])
@pytest.mark.parametrize("route", ["scope", "grounding"])
def test_two_attempts_a_naming_in_the_baseline(tmp_path, route, loss):
    cid = "mcu_rinse" if loss == "tie" else "mcu_meter"
    rejected, honest = _baseline_named(route, cid)
    if loss == "own_behaviour":
        damaged = _copy(honest)
        _cand(damaged, "mcu_lid")["behaviours"] = []
    elif loss == "own_question":
        damaged = {**_copy(honest), "global_unknowns": []}
    elif loss == "quote":
        # The candidate's own baseline quote: framing words (scope) or invented (grounding),
        # so nothing to hold; the honest answer restates it with the input's sentence.
        damaged = _drop(honest, cid)
    else:
        damaged = _damage(_enrich(honest, TEXT), loss, cid, TEXT)
        honest = _enrich(honest, TEXT)
        rejected = _enrich(rejected, TEXT)
        if damaged is None:
            pytest.skip("this loss cannot be built")
    result, requests = _go(tmp_path, [rejected, damaged, honest], TEXT)
    assert ("PART_SCOPE_FRAMING" if route == "scope" else "SUPPORT_NOT_IN_ORIGINAL") in requests[1]
    on_candidate = loss in ("dropped", "renamed", "kind", "tie", "parent", "quote")
    if on_candidate and loss in BASELINE_ALLOWED[route]:
        assert isinstance(result, TypedDecomposition) and len(requests) == 2
    else:
        assert _refused_as_lost(tmp_path, damaged, TEXT, result, requests, 2)
        assert isinstance(result, TypedDecomposition) and len(requests) == 3


def test_a_throwaway_part_in_a_later_answer_unlocks_no_nesting(tmp_path):
    """Third confirmation, minor 1: a nesting finding in a LATER answer (a throwaway
    ninth part) gives no candidate of the baseline a parent."""
    first = answer()
    first["combinations"][0]["whole_idea"] = False  # WHOLE_IDEA_COUNT, 8 top-level
    later = _copy(answer())
    later["candidates"].append(part("mcu_gauge", "Gauge", ["A meter shows the flow."]))
    later["combinations"][0]["combination"]["member_ids"].append("mcu_gauge")
    nested = answer()
    _cand(nested, "mcu_meter")["parent_id"] = "mcu_pump"
    nested["combinations"][0]["combination"]["member_ids"].remove("mcu_meter")
    result, requests = _go(tmp_path, [first, later, nested], TEXT)
    assert len(requests) == 3
    assert isinstance(result, ValueError) and str(result) in LOST


def test_a_parent_may_not_change_without_a_finding_on_the_baseline(tmp_path):
    """Third confirmation, minor 2: a sub-part moved to another parent is a parent
    change; WHOLE_IDEA_COUNT opens no parent."""
    first = answer()
    first["combinations"][0]["whole_idea"] = False
    moved = answer()
    _cand(moved, "mcu_carbon")["parent_id"] = "mcu_pump"
    result, requests = _go(tmp_path, [first, moved, answer()], TEXT)
    assert _category(TYPED_NOT_KEPT) in requests[2]
    assert isinstance(result, TypedDecomposition) and len(requests) == 3


def test_a_bad_parent_may_be_mended_to_another_parent(tmp_path):
    """BAD_PARENT on the baseline opens that candidate's parent: it may name a real
    top-level part instead."""
    first = answer()
    _cand(first, "mcu_carbon")["parent_id"] = "mcu_none"
    mended = answer()
    _cand(mended, "mcu_carbon")["parent_id"] = "mcu_pump"
    result, requests = _go(tmp_path, [first, mended], TEXT)
    assert isinstance(result, TypedDecomposition) and len(requests) == 2


def _loose_tied() -> Data:
    from tests.unit.mcu.test_typed_decomposition import with_draw

    data = with_draw(answer(), carried_by=("mcu_pump",))  # 8 top-level, the step attached
    _cand(data, "mcu_draw")["carried_by"] = ["mcu_ghost"]  # CARRIER_UNKNOWN
    return data


def test_a_detach_revealing_too_many_fails_closed(tmp_path):
    """A stated limit (option C, build thread ruling of 30 Dec): emptying the unknown
    tie detaches the step into a count of 8; the TOO_MANY_TOP_LEVEL it reveals cannot
    be met, since the baseline had no nesting finding. The step fails closed: refused,
    never accepted with a part nested."""
    from tests.unit.mcu.test_typed_decomposition import with_draw

    untied = with_draw(answer())  # the step a part of its own: 9 top-level
    nested = _copy(untied)
    _cand(nested, "mcu_lid")["parent_id"] = "mcu_tank"
    nested["combinations"][0]["combination"]["member_ids"].remove("mcu_lid")
    result, requests = _go(tmp_path, [_loose_tied(), untied, nested], TEXT)
    assert _category(TOO_MANY_TOP_LEVEL) in requests[2]
    assert isinstance(result, ValueError) and str(result) in LOST


def test_a_detach_not_made_opens_nothing(tmp_path):
    """Safety of the same rule: an answer that re-ties the step to a real component
    (no detach, still 8 top-level) may not nest a part on the strength of it."""
    retied = _loose_tied()
    _cand(retied, "mcu_draw")["carried_by"] = ["mcu_pump"]
    _cand(retied, "mcu_lid")["parent_id"] = "mcu_tank"
    retied["combinations"][0]["combination"]["member_ids"].remove("mcu_lid")
    result, requests = _go(tmp_path, [_loose_tied(), retied, retied], TEXT)
    assert _category(TYPED_NOT_KEPT) in requests[2]
    assert isinstance(result, ValueError) and str(result) in LOST


def test_round_five_a_lift_at_eight_opens_no_nesting(tmp_path):
    """The fifth confirmation's reproduction: a baseline of 7 real parts, a framing part
    and a sub-part with a bad parent; the next answer drops the framing part, lifts the
    sub-part (8 top-level: no nesting needed) and nests the lid under the tank. The lid
    may not stop being a target: refused. The honest repair (the lift alone) passes."""

    def without_meter(data: Data) -> Data:
        data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] != "mcu_meter"]
        members = data["combinations"][0]["combination"]["member_ids"]
        data["combinations"][0]["combination"]["member_ids"] = [
            m for m in members if m != "mcu_meter"
        ]
        return data

    first = without_meter(_framing(False))
    _cand(first, "mcu_carbon")["parent_id"] = "mcu_nowhere"
    lifted = without_meter(answer())
    _cand(lifted, "mcu_carbon")["parent_id"] = None
    lifted["combinations"][0]["combination"]["member_ids"].append("mcu_carbon")
    nested = _copy(lifted)
    _cand(nested, "mcu_lid")["parent_id"] = "mcu_tank"
    nested["combinations"][0]["combination"]["member_ids"].remove("mcu_lid")
    result, requests = _go(tmp_path, [first, nested, lifted], TEXT)
    assert _category(TYPED_NOT_KEPT) in requests[2]
    assert isinstance(result, TypedDecomposition) and len(requests) == 3
    assert _cand(lifted, "mcu_lid").get("parent_id") is None
