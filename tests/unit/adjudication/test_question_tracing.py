"""ADR-124 (Proposed): under scoped-v1 a candidate's own question reaches only the
graph part that candidate became, traced through the run's own bound construction and
review; anything that cannot be traced still blocks every target."""

import pytest

from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.overrides import create_mcu_version
from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase1 import FIXED_TIME
from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs
from tests.unit.mcu.test_reference_understanding import ReferenceLLM, merged_fixture_plan

Q = "Which kind of switching element is meant?"


def _with_question(decomposition: MCUDecomposition, mcu_id: str, text: str) -> MCUDecomposition:
    data = decomposition.model_dump(mode="json")
    for candidate in data["candidates"]:
        if candidate["mcu"]["mcu_id"] == mcu_id:
            candidate["unresolved_questions"] = [*candidate["unresolved_questions"], text]
    return MCUDecomposition.model_validate(data)


def _unknown(decomposition: MCUDecomposition, text: str) -> MCUDecomposition:
    data = decomposition.model_dump(mode="json")
    data["global_unknowns"] = [*data["global_unknowns"], text]
    return MCUDecomposition.model_validate(data)


async def _run(
    *,
    left_q=(),
    right_q=(),
    left_unknown=None,
    review_item=None,
    stated=(),
    plan=None,
    test_fail=None,
):
    idea, left, right = reference_inputs()
    if stated:
        idea = idea.model_copy(update={"unknowns": tuple(stated)})
    for mcu_id, text in left_q:
        left = _with_question(left, mcu_id, text)
    for mcu_id, text in right_q:
        right = _with_question(right, mcu_id, text)
    if left_unknown:
        left = _unknown(left, left_unknown)

    def change(data):
        if review_item:
            data["unresolved_disagreements"] = [review_item]
        if test_fail:
            data["structural_tests"][0].update(
                passed=False,
                severity="MATERIAL",
                explanation=test_fail,
                mcu_ids=data["structural_tests"][0]["mcu_ids"][:1],
            )

    artifacts = {}
    alignment = await align_decompositions(left, right)
    reconciliation = await reconcile_reference_decompositions(
        idea,
        left,
        right,
        alignment,
        runner=SemanticRunner(
            ReferenceLLM(review_change=change, plan_factory=plan or merged_fixture_plan)
        ),
        on_artifact=lambda name, value: artifacts.__setitem__(name, value),
    )
    return idea, reconciliation, artifacts


def _graph(idea, reconciliation):
    version = create_mcu_version(
        mcus=reconciliation.mcus,
        combinations=reconciliation.combinations,
        source_reconciliation_hash=canonical_hash(reconciliation),
        created_at=FIXED_TIME,
        created_by="test",
    )
    graph = MCUGraph(
        idea_id=idea.idea_id,
        mcus=version.mcus,
        combinations=version.combinations,
        unresolved_disagreements=reconciliation.unresolved_disagreements,
        provenance={"kind": "implemented", "component": "test", "detail": "test"},
    )
    return graph, version


def _reach(idea, reconciliation, artifacts, *, bound=True):
    graph, version = _graph(idea, reconciliation)
    scope = derive_disagreement_scope(
        graph,
        idea,
        reconciliation,
        version,
        construction=artifacts["mcu_reconciliation_construction_v1.json"] if bound else None,
        review=artifacts["mcu_structural_review_v2.json"] if bound else None,
    )
    return {i.text: (i.reach, i.part_ids) for i in scope.items}, graph


def _part_of(reconciliation, strategy, mcu_id):
    (ids,) = [
        r.output_mcu_ids
        for r in reconciliation.resolutions
        if (r.strategy, r.input_mcu_id) == (strategy, mcu_id)
    ]
    return ids


async def test_a_question_reaches_only_its_candidates_part() -> None:
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)])
    reach, graph = _reach(idea, rec, artifacts)
    part = _part_of(rec, "INDEPENDENCE_FOCUSED", "mcu_timer")
    assert len(part) == 1 and len(graph.mcus) > 1
    assert reach[Q] == ("PARTS", part)


async def test_the_same_question_on_two_candidates_reaches_both_parts() -> None:
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)], right_q=[("mcu_control", Q)])
    reach, _ = _reach(idea, rec, artifacts)
    expected = tuple(
        sorted(
            {
                *_part_of(rec, "INDEPENDENCE_FOCUSED", "mcu_timer"),
                *_part_of(rec, "RELATIONSHIP_FOCUSED", "mcu_control"),
            }
        )
    )
    assert reach[Q] == ("PARTS", expected)


async def test_without_the_bound_construction_and_review_it_blocks_every_target() -> None:
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)])
    assert _reach(idea, rec, artifacts, bound=False)[0][Q] == ("EVERY_TARGET", ())
    other_idea, other, other_artifacts = await _run(left_q=[("mcu_control", "Another?")])
    forged = {
        **artifacts,
        "mcu_structural_review_v2.json": other_artifacts[
            "mcu_structural_review_v2.json"
        ].model_copy(update={"unresolved_disagreements": ("x",)}),
    }
    assert _reach(idea, rec, forged)[0][Q] == ("EVERY_TARGET", ())


def _plan_with_item(inventory):
    return {**merged_fixture_plan(inventory), "unresolved_disagreements": [Q]}


@pytest.mark.parametrize("source", ["review", "unknown", "plan"])
async def test_a_question_that_is_also_another_item_blocks_every_target(source) -> None:
    idea, rec, artifacts = await _run(
        left_q=[("mcu_timer", Q)],
        plan=_plan_with_item if source == "plan" else None,
        review_item=Q if source == "review" else None,
        left_unknown=Q if source == "unknown" else None,
    )
    assert _reach(idea, rec, artifacts)[0][Q] == ("EVERY_TARGET", ())


async def test_resolutions_other_than_the_constructions_are_not_traced() -> None:
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)])
    outputs = tuple(sorted(m.mcu_id for m in rec.mcus))
    split = tuple(
        r.model_copy(update={"output_mcu_ids": outputs})
        if (r.strategy, r.input_mcu_id) == ("INDEPENDENCE_FOCUSED", "mcu_timer")
        else r
        for r in rec.resolutions
    )
    rec = rec.model_copy(update={"resolutions": split})
    assert _reach(idea, rec, artifacts)[0][Q] == ("EVERY_TARGET", ())


async def test_a_question_also_reaches_the_parts_its_aligned_partners_became() -> None:
    # Review F1: each reading's timer becomes its own part; the question on one reading's
    # timer must also hold back the part the other reading's timer became.
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)], plan=identity_reference_plan)
    own = _part_of(rec, "INDEPENDENCE_FOCUSED", "mcu_timer")
    partner = _part_of(rec, "RELATIONSHIP_FOCUSED", "mcu_timer")
    assert own != partner
    assert any(
        (p.left_mcu_id, p.right_mcu_id) == ("mcu_timer", "mcu_timer") and p.relation != "DISTINCT"
        for p in rec.alignment.pairs
    )
    assert _reach(idea, rec, artifacts)[0][Q] == ("PARTS", tuple(sorted((*own, *partner))))


async def test_a_question_equal_to_a_failed_test_adds_its_own_part() -> None:
    # Review F2: the question's own part is held back too, not only the test's.
    idea, rec, artifacts = await _run(plan=identity_reference_plan, test_fail="Placeholder.")
    (failed,) = [t for t in rec.structural_tests if t.passed is not True]
    text = f"{failed.test_name}: {failed.explanation}"
    idea, rec, artifacts = await _run(
        left_q=[("mcu_timer", text)], plan=identity_reference_plan, test_fail="Placeholder."
    )
    reach = _reach(idea, rec, artifacts)[0][text]
    (failed,) = [t for t in rec.structural_tests if t.passed is not True]
    assert f"{failed.test_name}: {failed.explanation}" == text
    assert reach[0] == "PARTS"
    assert set(_part_of(rec, "INDEPENDENCE_FOCUSED", "mcu_timer")) <= set(reach[1])
    assert set(failed.mcu_ids) <= set(reach[1])


async def test_a_stated_unknown_stays_as_it_was() -> None:
    idea, rec, artifacts = await _run(left_q=[("mcu_timer", Q)], stated=[Q])
    assert _reach(idea, rec, artifacts)[0][Q] == ("STATED_UNKNOWN", ())
