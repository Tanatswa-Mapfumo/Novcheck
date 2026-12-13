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


# --- independent review follow-ups (ADR-054 "Independent review") ---


def with_foreign_combination():
    fixture = make_fixture()
    foreign = fixture.graph.combinations[0].model_copy(
        update={"combination_id": "C2", "member_ids": ("mcu_status", "mcu_ghost")}
    )
    return (*fixture.graph.combinations, foreign)


class CombinationSmuggler(PerMCUPlanner):
    async def generate_structured(self, *, task, schema, context, config):
        result = await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        data = dict(result.data)
        if data["intents"][0]["mcu_id"] == "mcu_control":
            data["intents"] = [{**data["intents"][0], "combination_id": "C2"}, *data["intents"][1:]]
        return self.result(data)


async def test_batch_naming_a_combination_its_mcu_is_not_in_is_rejected():
    fixture = make_fixture()
    provider = CombinationSmuggler()
    with pytest.raises(ValueError, match="supplied combinations"):
        await SearchStrategist(SemanticRunner(provider), per_mcu_batches=True).build_plan(
            assessment_id="asm_research",
            as_of=date(2026, 9, 26),
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            combinations=with_foreign_combination(),
            applicability=applicability(),
        )
    control = json.loads(blocks(provider.requests[0][2])["combinations"])
    assert [c["combination_id"] for c in control] == ["C1"]


def excluded_status_rows():
    rows = []
    for row in applicability():
        if row.mcu_id == "mcu_status":
            row = row.model_copy(
                update={"applicability": "NOT_APPLICABLE", "exclusion_reason": "excluded"}
            )
        rows.append(row)
    return rows


async def test_mcu_with_only_excluded_branches_gets_no_call_or_revision():
    fixture = make_fixture()
    provider = PerMCUPlanner()
    plan = await SearchStrategist(SemanticRunner(provider), per_mcu_batches=True).build_plan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=excluded_status_rows(),
    )
    assert len(provider.requests) == 1
    assert {q.mcu_id for q in plan.intents} == {"mcu_control"}
    reviser = SliceReviser()
    await revise_slices(plan, review_for(plan, [issue("i1")]), reviser)
    assert len(reviser.requests) == 1
    piece = json.loads(blocks(reviser.requests[0][2])["plan"])
    assert piece["mcu_id"] == "mcu_control"


class DuplicateIdReviser(SliceReviser):
    async def generate_structured(self, *, task, schema, context, config):
        result = await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        data = dict(result.data)
        intents = list(data["intents"])
        intents[1] = {**intents[1], "query_id": "qry_x"}
        intents[2] = {**intents[2], "query_id": "qry_m1_x"}
        data["intents"] = intents
        return self.result(data)


async def test_duplicate_id_inside_a_revised_slice_fails_closed():
    plan, _ = await build_batched()
    with pytest.raises(ValueError, match="duplicate query IDs"):
        await revise_slices(
            plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), DuplicateIdReviser()
        )


class ForeignCombinationReviser(SliceReviser):
    async def generate_structured(self, *, task, schema, context, config):
        result = await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        data = dict(result.data)
        data["intents"] = [{**data["intents"][0], "combination_id": "C2"}, *data["intents"][1:]]
        return self.result(data)


async def test_slice_gets_only_its_combinations_and_cannot_name_others():
    fixture = make_fixture()
    combinations = with_foreign_combination()
    plan = await SearchStrategist(SemanticRunner(PerMCUPlanner()), per_mcu_batches=True).build_plan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        combinations=combinations,
        applicability=applicability(),
    )
    provider = ForeignCombinationReviser()
    with pytest.raises(ValueError, match="supplied combinations"):
        await SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True).revise(
            idea=fixture.idea,
            plan=plan,
            review=review_for(plan, [issue("i1", mcu_id="mcu_control")]),
            mcus=fixture.graph.mcus,
            combinations=combinations,
        )
    assert json.loads(blocks(provider.requests[0][2])["plan"])["combination_ids"] == ["C1"]


async def test_legacy_reviser_makes_exactly_one_whole_plan_call_when_flag_is_off():
    from novelty_harness.research.prompts import REVISER_VERSION
    from tests.unit.research.test_strategist import build

    fixture = make_fixture()
    plan, _ = await build()
    provider = RecordedLLM(
        {"revise_search": {**planning_response(), "prompt_version": REVISER_VERSION}}
    )
    await SearchPlanReviser(SemanticRunner(provider)).revise(
        idea=fixture.idea,
        plan=plan,
        review=review_for(plan, [issue("i1", mcu_id="mcu_status")]),
        mcus=fixture.graph.mcus,
    )
    assert len(provider.requests) == 1
    _, _, context, config = provider.requests[0]
    assert config.metadata["prompt_version"] == REVISER_VERSION
    whole = json.loads(blocks(context)["plan"])
    assert {q["mcu_id"] for q in whole["intents"]} == {"mcu_control", "mcu_status"}


def test_only_the_reference_profile_plans_per_mcu_and_budgets_each_planner_call():
    from novelty_harness.web.assessment import per_mcu_research_planning, phase3_known_tail

    assert per_mcu_research_planning("private-alpha-reference-batch-v1")
    assert not per_mcu_research_planning("legacy-v1")
    assert phase3_known_tail(3, per_mcu_planning=True) == (
        ("FAMILY", "phase3:family"),
        ("PLANNER", "phase3:plan:0"),
        ("PLANNER", "phase3:plan:1"),
        ("PLANNER", "phase3:plan:2"),
        ("SEARCH_CRITIC", "phase3:critic"),
    )
    assert phase3_known_tail(3, per_mcu_planning=False) == (
        ("FAMILY", "phase3:family"),
        ("PLANNER", "phase3:plan"),
        ("SEARCH_CRITIC", "phase3:critic"),
    )
