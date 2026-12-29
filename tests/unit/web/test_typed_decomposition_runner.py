"""ADR-140: the runner checks a typed answer as v4 plus the typed checks, and re-asks
a typed fault by name; v4 requests keep their bytes."""

import json

import pytest

from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.typed_decomposition import TYPED_A_VERSION, TypedDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_typed_decomposition import BASE, answer, idea, part, with_draw
from tests.unit.web.test_semantic_recovery import SequentialProvider


def trusted(request) -> str:
    return "\n".join(b.text for b in request["context"] if b.trusted_instruction)


async def run(tmp_path, answers, *, model=TypedDecomposition, version=TYPED_A_VERSION):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_a", version, model),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    return result, provider.requests, runner


@pytest.mark.asyncio
async def test_a_good_typed_answer_is_accepted_first_time(tmp_path):
    result, requests, runner = await run(tmp_path, [answer()])
    assert isinstance(result, TypedDecomposition) and len(requests) == 1
    contract = trusted(requests[0])
    assert "prompt_version=decomposition-a-v5" in contract
    assert "carried_by" in contract  # the typed notes are stated
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert "decompose_a" in record["decompositions"]


@pytest.mark.asyncio
async def test_a_typed_fault_is_re_asked_by_name_and_then_accepted(tmp_path):
    bad = with_draw(answer(), carried_by=("mcu_ghost",))
    good = with_draw(answer(), carried_by=("mcu_pump",))
    result, requests, _ = await run(tmp_path, [bad, good])
    assert isinstance(result, TypedDecomposition) and len(requests) == 2
    retry = trusted(requests[1])
    assert "Native rejection category TYPED_A_CARRIED_BY_ID_IS_NOT_A_LISTED_COMPONENT" in retry
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_a_v4_fault_in_a_typed_answer_is_re_asked_as_v4(tmp_path):
    bad = answer()
    bad["candidates"][0]["source_support"] = ["a sentence that is not in the input"]
    result, requests, _ = await run(tmp_path, [bad, answer()])
    assert isinstance(result, TypedDecomposition) and len(requests) == 2
    assert "TYPED_" not in trusted(requests[1]).split("Native rejection category")[1][:40]


@pytest.mark.asyncio
async def test_a_v4_request_carries_no_typed_text(tmp_path):
    from tests.unit.web.test_part_scope_reask import answer as v4_answer
    from tests.unit.web.test_part_scope_reask import idea as v4_idea

    provider = SequentialProvider([v4_answer("decomposition-a-v4", trimmed=True)])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await runner.run(
        SemanticTaskSpec("decompose_a", "decomposition-a-v4", MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=v4_idea().model_dump_json())],
    )
    contract = trusted(provider.requests[0])
    assert "TYPED" not in contract and "carried_by" not in contract


@pytest.mark.asyncio
async def test_the_decomposer_asks_v5_and_returns_the_folded_reading(tmp_path):
    from novelty_harness.mcu.decomposition import ReferenceIndependenceFocusedDecomposer

    provider = SequentialProvider([answer()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    reading = ReferenceIndependenceFocusedDecomposer(runner, part_scope=True, typed=True)
    folded = await reading.decompose_result(idea())
    assert isinstance(folded, MCUDecomposition) and len(provider.requests) == 1
    assert "prompt_version: decomposition-a-v5" in trusted(provider.requests[0])
    assert [c.mcu.mcu_id for c in folded.candidates] == BASE
    assert all(c.mcu.provenance.component == "decompose_a" for c in folded.candidates)
    assert reading.typed_answer is not None and len(reading.typed_rows) == 10


@pytest.mark.asyncio
async def test_without_typed_the_decomposer_asks_v4(tmp_path):
    from novelty_harness.mcu.decomposition import ReferenceIndependenceFocusedDecomposer
    from tests.unit.web.test_part_scope_reask import answer as v4_answer
    from tests.unit.web.test_part_scope_reask import idea as v4_idea

    provider = SequentialProvider([v4_answer("decomposition-a-v4", trimmed=True)])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    reading = ReferenceIndependenceFocusedDecomposer(runner, part_scope=True)
    await reading.decompose_result(v4_idea())
    assert "decomposition-a-v4" in trusted(provider.requests[0])
    assert reading.typed_answer is None


def test_the_pipeline_refuses_the_typed_answer_without_the_structural_scope():
    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="typed decomposition needs the structural scope"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            on_typed_decomposition=lambda task, record: None,
        )


def test_the_report_reads_the_split_and_the_reader_says_what_was_carried():
    from novelty_harness.mcu.typed_decomposition import fold, typed_record
    from novelty_harness.reporting.background_notice import BackgroundNotice, _typed_split
    from novelty_harness.reporting.reader import _typed_split_lines
    from tests.unit.mcu.test_typed_decomposition import typed

    model = typed(answer())
    _, rows = fold(model)
    a = typed_record(model, rows)
    b = dict(a, idea_kind="METHOD")
    record = json.loads(json.dumps({"typed_decompositions": {"decompose_a": a, "decompose_b": b}}))
    split = _typed_split(record)
    assert [(r, k) for r, k, _ in split] == [("A", "DEVICE"), ("B", "METHOD")]
    text = "\n".join(_typed_split_lines(BackgroundNotice(items=(), typed_split=split)))
    assert "different kinds of idea (reading A: device, reading B: method)" in text
    assert "mcu\\_carbon (content or material): a sub-part of mcu\\_filter, depth 2." in text
    assert "mcu\\_valve (component): 1 behaviour(s) kept as features a source has to show." in text
    assert "comb\\_whole (your idea as a whole): 1 operating step(s) attached" in text
    assert "combinations across two parents were not judged" in text
    assert _typed_split_lines(None) == []
    broken = json.loads(json.dumps(record))
    broken["typed_decompositions"]["decompose_a"]["rows"][0]["depth"] = 3
    with pytest.raises(ValueError):
        _typed_split(broken)
    with pytest.raises(ValueError):
        _typed_split({"typed_decompositions": {"decompose_a": a}})  # one reading only
    unreadable = _typed_split_lines(
        BackgroundNotice(items=(), typed_split=(), typed_split_unreadable=True)
    )
    assert unreadable[-1] == "- The record of how the idea was split could not be read."


@pytest.mark.asyncio
async def test_a_scope_re_ask_then_a_tied_step_passes_retention_as_v4(tmp_path):
    """Review rounds 1 to 3 (M3, MAT-2, MAT-A): no typed re-ask asks a part to move, so
    retention reads the answer as v4 does and a tied step is still a candidate there."""
    first = with_draw(answer())
    indoor = part("mcu_indoor", "Indoor use", ["Only indoors."])
    indoor["mcu"]["mechanism"] = None  # framing only: ADR-114 names it
    first["candidates"].append(indoor)
    first["combinations"][0]["combination"]["member_ids"].append("mcu_indoor")
    later = with_draw(answer(), carried_by=("mcu_pump",))
    result, requests, _ = await run(tmp_path, [first, later])
    assert len(requests) == 2
    assert "Native rejection category PART_SCOPE_FRAMING" in str(requests[1]["context"])
    assert isinstance(result, TypedDecomposition)


def test_m7_a_depth_that_is_not_an_integer_is_unreadable():
    from novelty_harness.mcu.typed_decomposition import fold, typed_record
    from novelty_harness.reporting.background_notice import _typed_split
    from tests.unit.mcu.test_typed_decomposition import typed

    model = typed(answer())
    record = typed_record(model, fold(model)[1])
    for bad in (True, 1.0):
        rows = json.loads(json.dumps(record))
        rows["rows"][0]["depth"] = bad
        with pytest.raises(ValueError):
            _typed_split({"typed_decompositions": {"decompose_a": rows, "decompose_b": record}})


def test_m6_carried_list_leaves_operating_steps_to_the_split_section(tmp_path):
    from novelty_harness.domain.mcu import MCUGraph
    from novelty_harness.mcu.typed_decomposition import fold
    from novelty_harness.reporting.background_notice import _carried
    from tests.unit.mcu.test_typed_decomposition import typed

    folded, _ = fold(typed(answer()))
    graph = MCUGraph(
        idea_id="idea_x",
        mcus=tuple(c.mcu for c in folded.candidates),
        combinations=tuple(k.combination for k in folded.combinations),
        provenance=folded.candidates[0].mcu.provenance,
    )
    assert graph.combinations[0].features  # step:A:1 is there
    (tmp_path / "mcu_graph.json").write_text(graph.model_dump_json())
    assert _carried(tmp_path) == ()  # shown with the split, not as unreadable


def test_c2_the_reader_lists_where_each_attached_step_went():
    from novelty_harness.mcu.typed_decomposition import fold, typed_record
    from novelty_harness.reporting.background_notice import BackgroundNotice, _typed_split
    from novelty_harness.reporting.reader import _typed_split_lines
    from tests.unit.mcu.test_typed_decomposition import typed

    model = typed(with_draw(answer(), carried_by=("mcu_pump",)))
    record = typed_record(model, fold(model)[1])
    split = _typed_split({"typed_decompositions": {"decompose_a": record, "decompose_b": record}})
    text = "\n".join(_typed_split_lines(BackgroundNotice(items=(), typed_split=split)))
    assert (
        "mcu\\_draw (a step this reading tied to the components that carry it): attached to "
        "comb\\_whole, not judged as a part of its own" in text
    )


def test_the_reader_says_when_a_hierarchy_was_lifted_or_a_wrapper_converted():
    """Lift review m2: the reader says a sub-part was lifted, and that a wrapper was read
    as the idea as a whole."""
    from novelty_harness.mcu.typed_decomposition import fold, typed_record
    from novelty_harness.reporting.background_notice import BackgroundNotice, _typed_split
    from novelty_harness.reporting.reader import _typed_split_lines
    from tests.unit.mcu.test_typed_decomposition import _with_subs, _wrapped, typed

    lifted = typed(_with_subs(("mcu_lid", "mcu_meter", "mcu_tank", "mcu_hose")))
    wrapped = typed(_wrapped())
    a = typed_record(lifted, fold(lifted)[1])
    b = typed_record(wrapped, fold(wrapped)[1])
    record = json.loads(json.dumps({"typed_decompositions": {"decompose_a": a, "decompose_b": b}}))
    text = "\n".join(
        _typed_split_lines(BackgroundNotice(items=(), typed_split=_typed_split(record)))
    )
    assert "mcu\\_carbon (content or material): given as a sub-part of mcu\\_filter; judged" in text
    assert "mcu\\_purifier: this reading gave your whole idea as one part holding" in text
    assert "comb\\_whole\\_mcu\\_purifier" in text
