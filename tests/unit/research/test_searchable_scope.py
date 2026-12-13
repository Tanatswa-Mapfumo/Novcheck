"""ADR-058 part 2: plan only branches that have a wired search provider (reference only)."""

import asyncio
import json
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.providers.crossref import CrossrefProvider
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.providers.openalex import OpenAlexProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research import plan_reask
from novelty_harness.research.coverage import CoveragePolicy, CoverageState, evaluate_coverage
from novelty_harness.research.critique import SearchPlanCritic, deterministic_issues
from novelty_harness.research.models import (
    FamilyApplicability,
    ResearchPlan,
    searchable_scope,
)
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.prompts import (
    REVISER_SLICE_V2,
    REVISER_SLICE_V2_VERSION,
    STRATEGIST_BATCH,
    STRATEGIST_BATCH_V2,
    STRATEGIST_BATCH_V2_VERSION,
)
from novelty_harness.research.revision import SearchPlanReviser
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import QueuedLLM, instruction
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case
from tests.unit.research.test_critic_set_aside import issue, response
from tests.unit.research.test_per_mcu_planning import (
    PerMCUPlanner,
    applicability,
    blocks,
    build_batched,
)

report_case = _report_case
ir_case = _ir_case
SCHOLARLY = (EvidenceFamily.SCHOLARLY,)
UNSEARCHABLE = "intents and omissions may not target an unsearchable branch"


class SearchablePlanner(PerMCUPlanner):
    """Answers each batch with the fixture's rows for the supplied branches only."""

    async def generate_structured(self, *, task, schema, context, config):
        supplied = {
            (r["mcu_id"], r["evidence_family"])
            for r in json.loads(blocks(context)["applicability"])
        }
        result = await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        data = dict(result.data)
        for key in ("intents", "omissions"):
            data[key] = [i for i in data[key] if (i["mcu_id"], i["evidence_family"]) in supplied]
        return self.result(data)


def registry():
    runtime = HTTPRuntime(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: None)))
    registry = ProviderRegistry()
    for cls in (OpenAlexProvider, CrossrefProvider):
        provider = cls(runtime)
        registry.register(provider, provider.descriptor, compiler=provider.compiler)
    return registry


def searchable_of(registry):
    return tuple(f for f in EvidenceFamily if registry.providers_for(f))


async def build_v2(provider=None, searchable=SCHOLARLY, rows=None):
    fixture = make_fixture()
    provider = provider or SearchablePlanner(version=STRATEGIST_BATCH_V2_VERSION)
    plan = await SearchStrategist(SemanticRunner(provider), per_mcu_batches=True).build_plan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=rows or applicability(),
        searchable_families=searchable,
    )
    return plan, provider


def test_registry_derives_the_searchable_families():
    assert searchable_of(registry()) == SCHOLARLY


async def test_legacy_v1_plan_serializes_exactly_as_before():
    plan, _ = await build_batched()
    dumped = plan.model_dump(mode="json")
    assert plan.contract_kind == "research-plan-v1"
    assert "searchable_families" not in dumped and "unsearchable_branches" not in dumped
    assert set(dumped) == {
        "schema_version",
        "contract_kind",
        "assessment_id",
        "as_of",
        "mcu_ids",
        "combination_ids",
        "family_assessments",
        "intents",
        "omissions",
        "reviewed",
        "review_id",
        "review",
        "limitations",
    }
    assert plan.content_hash() == canonical_hash(
        {k: v for k, v in dumped.items() if k not in {"reviewed", "review_id", "review"}}
    )
    assert json.loads(plan.model_dump_json()) == dumped
    assert ResearchPlan.model_validate(dumped) == plan


async def test_v2_planner_sees_only_searchable_rows_and_records_the_rest():
    plan, provider = await build_v2()
    assert plan.contract_kind == "research-plan-v2"
    assert plan.searchable_families == SCHOLARLY
    assert len(plan.unsearchable_branches) == 2 * 8
    assert {b.evidence_family for b in plan.unsearchable_branches} == (
        set(EvidenceFamily) - set(SCHOLARLY)
    )
    assert {q.evidence_family for q in plan.intents} == set(SCHOLARLY)
    assert {o.evidence_family for o in plan.omissions} == set(SCHOLARLY)
    assert len(plan.family_assessments) == 2 * 9  # the full matrix is still bound
    for request in provider.requests:
        rows = json.loads(blocks(request[2])["applicability"])
        assert {r["evidence_family"] for r in rows} == {"SCHOLARLY"}
        assert request[3].metadata["prompt_version"] == STRATEGIST_BATCH_V2_VERSION
        assert instruction(request) == STRATEGIST_BATCH_V2
    assert STRATEGIST_BATCH_V2.startswith(STRATEGIST_BATCH)
    # The scope is bound into the plan hash.
    v1 = plan.model_dump(exclude={"searchable_families", "unsearchable_branches"})
    v1["contract_kind"] = "research-plan-v1"
    assert ResearchPlan.model_validate(v1).content_hash() != plan.content_hash()


async def test_excluded_branches_are_not_unsearchable_and_unit_without_searchable_is_skipped():
    rows = [
        a.model_copy(
            update={
                "applicability": FamilyApplicability.NOT_APPLICABLE,
                "exclusion_reason": "Not this ecosystem",
            }
        )
        if a.mcu_id == "mcu_status"
        and a.evidence_family in (EvidenceFamily.SCHOLARLY, EvidenceFamily.PATENT)
        else a
        for a in applicability()
    ]
    plan, provider = await build_v2(rows=rows)
    assert len(provider.requests) == 1  # mcu_status has nothing searchable
    assert not any(q.mcu_id == "mcu_status" for q in plan.intents)
    status = {b.evidence_family for b in plan.unsearchable_branches if b.mcu_id == "mcu_status"}
    assert EvidenceFamily.PATENT not in status and len(status) == 7


async def test_scope_cannot_be_chosen_or_used_for_queries():
    plan, _ = await build_v2()
    data = plan.model_dump()
    with pytest.raises(ValidationError, match="derived from the searchable families"):
        ResearchPlan.model_validate(
            {**data, "unsearchable_branches": data["unsearchable_branches"][1:]}
        )
    with pytest.raises(ValidationError, match="require research-plan-v2"):
        ResearchPlan.model_validate({**data, "contract_kind": "research-plan-v1"})
    patent = {**data["intents"][0], "query_id": "qry_patent", "evidence_family": "PATENT"}
    with pytest.raises(ValidationError, match=UNSEARCHABLE):
        ResearchPlan.model_validate({**data, "intents": [*data["intents"], patent]})
    omission = {**data["omissions"][0], "evidence_family": "PATENT"}
    with pytest.raises(ValidationError, match=UNSEARCHABLE):
        ResearchPlan.model_validate({**data, "omissions": [*data["omissions"], omission]})
    assert UNSEARCHABLE in plan_reask.PLAN_CHECK_NOTES
    assert searchable_scope(plan.family_assessments, SCHOLARLY)["unsearchable_branches"] == (
        plan.unsearchable_branches
    )


async def test_a_batch_planning_an_unsearchable_family_is_reasked_once():
    class PatentToo(SearchablePlanner):
        calls = 0

        async def generate_structured(self, *, task, schema, context, config):
            result = await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )
            PatentToo.calls += 1
            if PatentToo.calls == 1:
                data = dict(result.data)
                extra = {**data["intents"][0], "query_id": "qry_x", "evidence_family": "PATENT"}
                return self.result({**data, "intents": [*data["intents"], extra]})
            return result

    plan, provider = await build_v2(PatentToo(version=STRATEGIST_BATCH_V2_VERSION))
    category, note = plan_reask.PLAN_CHECK_NOTES[UNSEARCHABLE]
    assert category == "RESEARCH_UNSEARCHABLE_BRANCH"
    assert len(provider.requests) == 3 and note in instruction(provider.requests[1])
    assert plan.contract_kind == "research-plan-v2"


async def test_single_call_path_refuses_searchable_scope():
    fixture = make_fixture()
    with pytest.raises(ValueError, match="requires per-MCU batches"):
        await SearchStrategist(SemanticRunner(PerMCUPlanner())).build_plan(
            assessment_id="asm_research",
            as_of=date(2026, 9, 26),
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            combinations=fixture.graph.combinations,
            applicability=applicability(),
            searchable_families=SCHOLARLY,
        )


async def test_guard_skips_unsearchable_branches_and_v1_still_demands_them():
    plan, _ = await build_v2()
    fixture = make_fixture()
    args = (fixture.idea, fixture.graph.mcus, plan.family_assessments)
    assert deterministic_issues(plan, *args) == []
    v1 = plan.model_dump(exclude={"searchable_families", "unsearchable_branches"})
    v1["contract_kind"] = "research-plan-v1"
    legacy = deterministic_issues(ResearchPlan.model_validate(v1), *args)
    assert sum(i.explanation == "Search this plausible evidence branch" for i in legacy) == 16


async def test_critic_sees_only_searchable_rows_and_sets_aside_unsearchable_issues():
    plan, _ = await build_v2()
    fixture = make_fixture()
    provider = QueuedLLM(
        {"criticize_search": response()},
        {
            "criticize_search": [
                response(
                    issues=[
                        issue("p", evidence_family="PATENT"),
                        issue(
                            "b",
                            category="CONCEPT_COVERAGE",
                            mcu_id="mcu_control",
                            evidence_family="STANDARDS",
                        ),
                        # Unit scope (no family): 8 unsearchable branches and 1
                        # searchable one; it stands.
                        issue("u", mcu_id="mcu_status"),
                        issue("s", mcu_id="mcu_status", evidence_family="SCHOLARLY"),
                    ]
                )
            ]
        },
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v3"
    )
    review = await critic.review(
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        applicability=plan.family_assessments,
        plan=plan,
    )
    sent = blocks(provider.requests[0][2])
    assert {r["evidence_family"] for r in json.loads(sent["applicability"])} == {"SCHOLARLY"}
    shown = json.loads(sent["plan"])
    assert {r["evidence_family"] for r in shown["family_assessments"]} == {"SCHOLARLY"}
    assert "unsearchable_branches" not in shown and shown["searchable_families"] == ["SCHOLARLY"]
    recorded = {
        i.issue_id: i.severity for i in review.issues if not i.issue_id.startswith("guard_")
    }
    assert recorded == {
        "unsearchable_p": "WARNING",
        "unsearchable_b": "WARNING",
        "u": "MATERIAL",
        "s": "MATERIAL",
    }
    rows = {r.issue_id: r.unsearchable_branches for r in critic.set_asides}
    assert rows == {
        "p": ("mcu_control/PATENT", "mcu_status/PATENT"),
        "b": ("mcu_control/STANDARDS",),
    }
    assert review.status == "REVISE"


async def test_slice_reviser_v2_sees_only_searchable_rows_and_keeps_the_scope():
    from tests.unit.research.test_per_mcu_planning import issue as slice_issue
    from tests.unit.research.test_per_mcu_planning import review_for

    plan, _ = await build_v2()
    fixture = make_fixture()
    review = review_for(plan, [slice_issue("i1", mcu_id="mcu_control")])
    slice_ = {
        "prompt_version": REVISER_SLICE_V2_VERSION,
        "intents": [
            {**q.model_dump(mode="json"), "text": q.text + " revised"}
            for q in plan.intents
            if q.mcu_id == "mcu_control"
        ],
        "omissions": [
            o.model_dump(mode="json") for o in plan.omissions if o.mcu_id == "mcu_control"
        ],
    }
    provider = QueuedLLM({"revise_search": slice_})
    revised = await SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True).revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )
    [request] = provider.requests
    assert instruction(request) == REVISER_SLICE_V2
    assert request[3].metadata["prompt_version"] == REVISER_SLICE_V2_VERSION
    piece = json.loads(blocks(request[2])["plan"])
    assert {r["evidence_family"] for r in piece["family_assessments"]} == {"SCHOLARLY"}
    assert revised.unsearchable_branches == plan.unsearchable_branches
    assert revised.contract_kind == "research-plan-v2"


def test_unsearchable_branches_reach_coverage_gates_and_the_reader(tmp_path, report_case, ir_case):
    """End to end over the existing reporting path: no coverage or report change."""
    from novelty_harness.adjudication.gates import evaluate_gate_b
    from novelty_harness.adjudication.models import TargetRef
    from novelty_harness.reporting import reader
    from novelty_harness.reporting.bundle import basis_json
    from tests.unit.adjudication.test_gates import _reseal
    from tests.unit.adjudication.test_roles import build_packet

    providers = registry()
    plan, _ = asyncio.run(build_v2(searchable=searchable_of(providers)))
    names = {
        f: tuple(p.descriptor.name for p in providers.providers_for(f)) for f in EvidenceFamily
    }
    cells = evaluate_coverage(plan, CoveragePolicy.standard(), names)
    states = {(c.mcu_id, c.evidence_family): c.state for c in cells}
    assert {states[(b.mcu_id, b.evidence_family)] for b in plan.unsearchable_branches} == {
        CoverageState.BLOCKED_NO_PROVIDER
    }
    assert {s for (_, f), s in states.items() if f == EvidenceFamily.SCHOLARLY} == {
        CoverageState.PLANNED
    }

    packet = build_packet(tmp_path)
    changed = _reseal(packet, tmp_path, coverage_cells=tuple(cells))
    finding = evaluate_gate_b(changed, TargetRef(kind="MCU", id="mcu_control"))
    assert "provider_or_access_blocked" in finding.limiting_factors
    assert "STRONG_POSITIVE_COVERAGE" not in finding.permissions

    shape = compiled_shape(build_ir(report_case, ir_case), ir_case)
    # The coverage cells reach the report as COVERAGE_CELL uncertainty items, as
    # reporting/uncertainty.py projects them (state, canonical cell basis).
    template = shape.ir.uncertainty_summary[0]
    items = tuple(
        u for u in shape.ir.uncertainty_summary if u.upstream_kind != "COVERAGE_CELL"
    ) + tuple(
        template.model_copy(
            update={
                "uncertainty_id": f"coverage_cell_{index}",
                "upstream_kind": "COVERAGE_CELL",
                "state": c.state.value,
                "reason": basis_json(c),
            }
        )
        for index, c in enumerate(cells)
    )
    shown = shape.model_copy(
        update={"ir": shape.ir.model_copy(update={"uncertainty_summary": items})}
    )
    summary = reader.render_reader_report(shown).summary
    assert "No search provider for 8 kinds of source" in summary


def test_searchable_families_use_the_coverage_floor():
    """Review finding 4: Phase 3's searchable set and coverage's BLOCKED_NO_PROVIDER test
    come from one source, the floor's min_configured_providers."""
    from novelty_harness.research.coverage import CoverageFloor, searchable_families

    policy = CoveragePolicy.standard()
    providers = registry()
    assert searchable_families(providers, policy) == SCHOLARLY
    # Today every floor is 1; if one rises, the plan and coverage move together.
    assert {f.min_configured_providers for f in policy.by_family.values()} == {1}
    raised = policy.model_copy(
        update={
            "by_family": {
                **policy.by_family,
                EvidenceFamily.SCHOLARLY: CoverageFloor.model_validate(
                    {
                        **policy.by_family[EvidenceFamily.SCHOLARLY].model_dump(),
                        "min_configured_providers": 3,
                    }
                ),
            }
        }
    )
    assert searchable_families(providers, raised) == ()
    plan = asyncio.run(build_v2())[0]
    names = {
        f: tuple(p.descriptor.name for p in providers.providers_for(f)) for f in EvidenceFamily
    }
    for floor_policy in (policy, raised):
        searchable = set(searchable_families(providers, floor_policy))
        for cell in evaluate_coverage(plan, floor_policy, names):
            blocked = cell.state == CoverageState.BLOCKED_NO_PROVIDER
            assert blocked == (cell.evidence_family not in searchable)


async def test_prepare_writes_the_search_scope_policy(tmp_path):
    from novelty_harness.application.research import Phase3ResearchComponents
    from novelty_harness.research.models import SEARCH_SCOPE_POLICY
    from novelty_harness.research.screening import ScreeningExecutor
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from tests.fixtures.phase2 import RecordedLLM

    class Assessor:
        async def assess(self, *, idea, mcus):
            return applicability()

    fixture = make_fixture()
    runner = SemanticRunner(SearchablePlanner(version=STRATEGIST_BATCH_V2_VERSION))
    # A MATERIAL issue on an unsearchable family is set aside, so the plan passes.
    critic = QueuedLLM(
        {"criticize_search": response(status="PASS", issues=[issue(evidence_family="PATENT")])}
    )
    research = Phase3ResearchComponents(
        Assessor(),
        SearchStrategist(runner, per_mcu_batches=True),
        SearchPlanCritic(
            SemanticRunner(critic), reask=reask.StepReask(), critic_version="search-critic-v3"
        ),
        SearchPlanReviser(SemanticRunner(RecordedLLM({})), per_mcu_batches=True),
        ScreeningExecutor(registry(), CoveragePolicy.standard()),
        search_scope=SEARCH_SCOPE_POLICY,
    )
    prepared = await research.prepare(
        assessment_id="asm_research",
        idea=fixture.idea,
        graph=fixture.graph,
        writer=RunArtifactWriter(tmp_path),
    )
    [path] = tmp_path.rglob("search_scope.json")
    scope = json.loads(path.read_text())
    assert scope["policy"] == SEARCH_SCOPE_POLICY == "searchable-branches-v1"
    assert scope["plan_hash"] == prepared.plan.content_hash()
    assert scope["searchable_families"] == ["SCHOLARLY"]
    assert len(scope["unsearchable_branches"]) == 16
    [path] = tmp_path.rglob("critic_set_asides.jsonl")
    [row] = [json.loads(line) for line in path.read_text().splitlines()]
    assert row["policy"] == "unsearchable-scope-set-aside-v1"
    assert row["recorded_issue_id"] == "unsearchable_i1" and len(row["unsearchable_branches"]) == 2
    assert row["review_id"] == prepared.plan.review_id
