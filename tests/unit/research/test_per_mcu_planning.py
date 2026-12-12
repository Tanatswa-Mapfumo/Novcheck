"""ADR-054: opt-in per-MCU research planning and slice revision.

One plan_research call per MCU keeps each call's accounting to that MCU's
plausible branches; the merged plan still passes the unchanged validate_strategy.
"""

import json
from datetime import date

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    ResearchPlan,
    SearchPlanIssue,
    SearchPlanReview,
)
from novelty_harness.research.planning import (
    SearchStrategist,
    planning_batches,
    validate_strategy,
)
from novelty_harness.research.prompts import (
    REVISER_SLICE,
    REVISER_SLICE_VERSION,
    STRATEGIST_BATCH,
    STRATEGIST_BATCH_VERSION,
    STRATEGIST_VERSION,
)
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.revision import SearchPlanReviser
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.fixtures.phase3 import applicability_response, planning_response


def applicability():
    return [
        EvidenceFamilyAssessment.model_validate(
            {k: v for k, v in a.items() if k not in {"exclusion_basis", "exclusion_support"}}
        )
        for a in applicability_response()["assessments"]
    ]


def blocks(context):
    return {b.label: b.text for b in context if not b.trusted_instruction}


class PerMCUPlanner(RecordedLLM):
    """Answers each batch with the fixture's rows for the supplied MCU only.

    Every batch numbers its own query IDs from zero, so batches collide unless the
    merge re-keys them.
    """

    def __init__(self, *, foreign: bool = False, version: str = STRATEGIST_BATCH_VERSION):
        super().__init__({})
        self.foreign, self.version = foreign, version

    async def generate_structured(self, *, task, schema, context, config):
        supplied = {r["mcu_id"] for r in json.loads(blocks(context)["applicability"])}
        data = planning_response()
        intents = [q for q in data["intents"] if q["mcu_id"] in supplied]
        for index, q in enumerate(intents):
            q["query_id"] = f"qry_{index}"
        omissions = [o for o in data["omissions"] if o["mcu_id"] in supplied]
        if self.foreign:
            omissions.append({**data["omissions"][0], "mcu_id": "mcu_elsewhere"})
        self.responses[task] = {
            "prompt_version": self.version,
            "intents": intents,
            "omissions": omissions,
        }
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def build_batched(provider=None):
    fixture = make_fixture()
    provider = provider or PerMCUPlanner()
    plan = await SearchStrategist(SemanticRunner(provider), per_mcu_batches=True).build_plan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=applicability(),
    )
    return plan, provider


async def test_batching_makes_one_call_per_mcu_with_only_that_mcus_branches():
    fixture = make_fixture()
    plan, provider = await build_batched()
    assert len(provider.requests) == len(fixture.graph.mcus) == 2
    for index, (mcu, (task, _, context, config)) in enumerate(
        zip(fixture.graph.mcus, provider.requests, strict=True)
    ):
        assert task == "plan_research"
        assert config.metadata["prompt_version"] == STRATEGIST_BATCH_VERSION
        assert any(b.trusted_instruction and STRATEGIST_BATCH in b.text for b in context)
        data = blocks(context)
        assert [m["mcu_id"] for m in json.loads(data["mcus"])] == [mcu.mcu_id]
        rows = json.loads(data["applicability"])
        assert {r["mcu_id"] for r in rows} == {mcu.mcu_id}
        assert len(rows) == len(EvidenceFamily)
        assert all(mcu.mcu_id in c["member_ids"] for c in json.loads(data["combinations"]))
        scope = json.loads(data["planning_scope"])
        assert scope == {"mcu_index": index, "mcu_id": mcu.mcu_id, "mcu_count": 2}
    assert isinstance(plan, ResearchPlan)


async def test_merged_plan_passes_validation_with_deterministic_unique_query_ids():
    fixture = make_fixture()
    plan, _ = await build_batched()
    validate_strategy(plan, fixture.idea, mcus=fixture.graph.mcus)
    assert len(plan.intents) == 162 and len(plan.omissions) == 36
    assert len({q.query_id for q in plan.intents}) == 162
    assert plan.intents[0].query_id == "qry_m0_0"
    assert all(
        q.query_id.startswith("qry_m0_")
        if q.mcu_id == "mcu_control"
        else q.query_id.startswith("qry_m1_")
        for q in plan.intents
    )
    # MCU order, then the model's order inside each batch.
    assert [q.mcu_id for q in plan.intents] == sorted(
        (q.mcu_id for q in plan.intents), key=["mcu_control", "mcu_status"].index
    )
    again, _ = await build_batched()
    assert again.content_hash() == plan.content_hash()


@pytest.mark.parametrize("defect", ["foreign_mcu", "stale_version"])
async def test_batch_output_outside_its_mcu_or_version_is_rejected(defect):
    provider = (
        PerMCUPlanner(foreign=True)
        if defect == "foreign_mcu"
        else PerMCUPlanner(version=STRATEGIST_VERSION)
    )
    with pytest.raises(ValueError):
        await build_batched(provider)


async def test_single_call_path_unchanged_when_batching_is_off():
    fixture = make_fixture()
    provider = RecordedLLM({"plan_research": planning_response()})
    plan = await SearchStrategist(SemanticRunner(provider)).build_plan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=applicability(),
    )
    assert len(provider.requests) == 1
    _, _, context, config = provider.requests[0]
    assert config.metadata["prompt_version"] == STRATEGIST_VERSION
    assert [b.label for b in context] == [
        "system_instruction",
        "idea",
        "mcus",
        "combinations",
        "applicability",
    ]
    assert plan.intents[0].query_id == "qry_0"


def test_run_04_shape_needs_at_most_99_accounting_entries_per_call():
    fixture = make_fixture()
    base = fixture.graph.mcus[0]
    mcus = [base.model_copy(update={"mcu_id": f"mcu_run04_{i}"}) for i in range(5)]
    rows = [
        EvidenceFamilyAssessment(
            mcu_id=m.mcu_id,
            evidence_family=family,
            applicability="APPLICABLE",
            rationale="plausible",
        )
        for m in mcus
        for family in EvidenceFamily
    ]
    assert len(rows) * len(QueryFamily) == 495
    batches = planning_batches(mcus, (), rows)
    assert len(batches) == 5
    for batch in batches:
        assert len(batch.applicability) * len(QueryFamily) <= 99


def review_for(plan, issues):
    return SearchPlanReview(
        review_id="review_slice",
        plan_hash=plan.content_hash(),
        status="REVISE",
        issues=tuple(issues),
        critic_prompt_version="search-critic-v1",
    )


def issue(issue_id, **scope):
    return SearchPlanIssue(
        issue_id=issue_id,
        category="TERMINOLOGY_GAP",
        severity="MATERIAL",
        explanation="Add a missing synonym",
        required_correction="Add a synonym query",
        **scope,
    )


class SliceReviser(RecordedLLM):
    """Returns the supplied slice with one changed text and one new unprefixed ID."""

    def __init__(self, *, foreign: bool = False):
        super().__init__({})
        self.foreign = foreign

    async def generate_structured(self, *, task, schema, context, config):
        piece = json.loads(blocks(context)["plan"])
        intents = piece["intents"]
        intents[1] = {**intents[1], "query_id": "qry_fresh", "text": intents[1]["text"] + " new"}
        omissions = piece["omissions"]
        if self.foreign:
            omissions.append({**omissions[0], "mcu_id": "mcu_elsewhere"})
        self.responses[task] = {
            "prompt_version": REVISER_SLICE_VERSION,
            "intents": intents,
            "omissions": omissions,
        }
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def revise_slices(plan, review, provider):
    fixture = make_fixture()
    return await SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True).revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )


async def test_reviser_replaces_only_the_affected_mcu_slice():
    fixture = make_fixture()
    plan, _ = await build_batched()
    provider = SliceReviser()
    revised = await revise_slices(
        plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider
    )
    assert len(provider.requests) == 1
    task, _, context, config = provider.requests[0]
    assert task == "revise_search"
    assert config.metadata["prompt_version"] == REVISER_SLICE_VERSION
    assert any(b.trusted_instruction and REVISER_SLICE in b.text for b in context)
    data = blocks(context)
    piece = json.loads(data["plan"])
    assert {q["mcu_id"] for q in piece["intents"]} == {"mcu_status"}
    assert {r["mcu_id"] for r in piece["family_assessments"]} == {"mcu_status"}
    assert [i["issue_id"] for i in json.loads(data["review"])["issues"]] == ["i1"]
    assert [m["mcu_id"] for m in json.loads(data["mcus"])] == ["mcu_status"]
    control = [q for q in plan.intents if q.mcu_id == "mcu_control"]
    assert [q for q in revised.intents if q.mcu_id == "mcu_control"] == control
    status = [q for q in revised.intents if q.mcu_id == "mcu_status"]
    assert status[1].query_id == "qry_m1_fresh" and status[1].text.endswith(" new")
    assert status[0] == next(q for q in plan.intents if q.mcu_id == "mcu_status")
    assert not revised.reviewed
    validate_strategy(revised, fixture.idea, mcus=fixture.graph.mcus)


async def test_issue_query_ids_select_their_slice_and_unscoped_issues_revise_all():
    plan, _ = await build_batched()
    control_query = next(q for q in plan.intents if q.mcu_id == "mcu_control").query_id
    provider = SliceReviser()
    await revise_slices(plan, review_for(plan, [issue("i1", query_ids=(control_query,))]), provider)
    assert len(provider.requests) == 1
    piece = json.loads(blocks(provider.requests[0][2])["plan"])
    assert {q["mcu_id"] for q in piece["intents"]} == {"mcu_control"}
    provider = SliceReviser()
    await revise_slices(plan, review_for(plan, [issue("i1")]), provider)
    assert len(provider.requests) == 2


async def test_slice_output_for_another_mcu_is_rejected():
    plan, _ = await build_batched()
    with pytest.raises(ValueError):
        await revise_slices(
            plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), SliceReviser(foreign=True)
        )
