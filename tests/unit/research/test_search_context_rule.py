"""ADR-066: queries keep the idea's context (reference profile only).

New versions: planner ``search-strategist-mcu-batch-v4`` (v3 + the context rule),
critic ``search-critic-v6`` / ``search-critic-changed-mcus-v6`` (v5 + the rule: required
context terms are not OVERCONSTRAINT; a query without context is a recall/terminology
problem), reviser ``search-reviser-mcu-slice-v4`` and ``search-reviser-plan-wide-v2``
(v3 / v1 + the rule). Every earlier prompt, the provider query contract, the v5
contract-demand set-aside and its retry guard are unchanged; v6 uses them as they are.
The offline diagnostic ``idea-context-terms-v1`` records, never rejects.
"""

import hashlib
import json

import pytest

from novelty_harness.research import critique as critique_module
from novelty_harness.research import prompts
from novelty_harness.research.context_terms import (
    CONTEXT_DIAGNOSTIC_PATH,
    CONTEXT_DIAGNOSTIC_POLICY,
    context_diagnostic,
    idea_context_terms,
)
from novelty_harness.research.critique import (
    CRITIC_SCOPED_V5,
    CRITIC_SCOPED_V6,
    CRITIC_SCOPED_V6_VERSION,
    CRITIC_V5,
    CRITIC_V6,
    CRITIC_V6_VERSION,
    SearchPlanCritic,
)
from novelty_harness.research.models import ResearchPlan
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT
from novelty_harness.research.revision import (
    SearchPlanReviser,
    affected_mcus,
    review_and_revise,
    routes_revision,
)
from novelty_harness.research.scope_set_aside import RESERVED_ID
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import QueuedLLM, TruncatingLLM, blocks, instruction
from tests.unit.research.test_critic_set_aside import issue, v2_plan
from tests.unit.research.test_critic_v5_contract import PLAIN, model_issues, with_text
from tests.unit.research.test_critic_v5_contract import response as v5_response
from tests.unit.research.test_per_mcu_planning import applicability
from tests.unit.research.test_plan_wide_revision import (
    answer,
    critic_answer,
    eight_units,
    every_query,
    review_for,
    unit_of,
)
from tests.unit.research.test_plan_wide_revision import issue as pw_issue
from tests.unit.research.test_provider_query_contract import (
    AS_OF,
    CONSTRAINT,
    CONTRACT_MESSAGE,
    SYNTAX,
    BreakingPlanner,
    ContractReviser,
    boolean,
    calls_for,
    log,
    material,
)
from tests.unit.research.test_searchable_scope import SCHOLARLY, SearchablePlanner

RULE = prompts.CONTEXT_RULE


# --- 1. prompt texts ---


def flat(text):
    return " ".join(text.split())


def test_versions_and_compositions():
    assert prompts.STRATEGIST_BATCH_V4_VERSION == "search-strategist-mcu-batch-v4"
    assert prompts.REVISER_SLICE_V4_VERSION == "search-reviser-mcu-slice-v4"
    assert prompts.REVISER_PLAN_WIDE_V2_VERSION == "search-reviser-plan-wide-v2"
    assert (CRITIC_V6_VERSION, CRITIC_SCOPED_V6_VERSION) == (
        "search-critic-v6",
        "search-critic-changed-mcus-v6",
    )
    # Each new prompt is its predecessor plus an appended rule; nothing else changes.
    assert prompts.STRATEGIST_BATCH_V4 == prompts.STRATEGIST_BATCH_V3 + RULE
    assert prompts.REVISER_SLICE_V4 == prompts.REVISER_SLICE_V3 + prompts.REVISER_CONTEXT_RULE
    assert prompts.REVISER_PLAN_WIDE_V2 == prompts.REVISER_PLAN_WIDE + prompts.REVISER_CONTEXT_RULE
    assert prompts.REVISER_CONTEXT_RULE.startswith(RULE)
    assert CRITIC_V6.startswith(CRITIC_V5)
    assert CRITIC_SCOPED_V6 == CRITIC_V6 + CRITIC_SCOPED_V5.removeprefix(CRITIC_V5)


def test_the_same_rule_sentence_reaches_planner_reviser_and_critic():
    sentence = flat(RULE).removeprefix("Idea context rule. ")
    for text in (
        prompts.STRATEGIST_BATCH_V4,
        prompts.REVISER_SLICE_V4,
        prompts.REVISER_PLAN_WIDE_V2,
        CRITIC_V6,
        CRITIC_SCOPED_V6,
    ):
        assert sentence in flat(text)
    rule = flat(RULE)
    for needle in (
        "Every query must carry the idea's context",
        "at least one term that ties it to the idea as a whole",
        "domain or setting",
        "relationship to another MCU",
        "provider query contract",
        "filters stay empty",
    ):
        assert needle in rule, needle
    reviser = flat(prompts.REVISER_CONTEXT_RULE)
    assert "Keep the context terms" in reviser
    critic = flat(CRITIC_V6.removeprefix(CRITIC_V5))
    for needle in ("not OVERCONSTRAINT", "TERMINOLOGY_GAP", "lacks"):
        assert needle in critic, needle


def test_earlier_prompts_are_byte_identical():
    pinned = {
        (prompts, "STRATEGIST_BATCH_V3"): (
            "06ab7c7118681a6dd838ba8fb74a12d1c24234cd3e0bee60b66f36c076c08074"
        ),
        (prompts, "REVISER_SLICE_V3"): (
            "1e8cba9f9c352f964b834357e30809640123190bae456807a35d1cdcfe842682"
        ),
        (prompts, "REVISER_PLAN_WIDE"): (
            "03c746e5cf1f7dc63d7c8b25479a389ce86e4b307975f1d16495dd05dccdc9e8"
        ),
        (critique_module, "CRITIC_V5"): (
            "e28e158b121020d6f426773ca2f0ef9bbc881791838e8c821b1b968017cc1fe6"
        ),
        (critique_module, "CRITIC_SCOPED_V5"): (
            "fdd8e05410b4f0f58d3a41846267a5d357e4d9bba236ff091f66face1902d7d4"
        ),
    }
    for (module, name), digest in pinned.items():
        assert hashlib.sha256(getattr(module, name).encode()).hexdigest() == digest, name
    for text in (
        prompts.STRATEGIST_BATCH_V3,
        prompts.REVISER_SLICE_V3,
        prompts.REVISER_PLAN_WIDE,
        CRITIC_V5,
        CRITIC_SCOPED_V5,
    ):
        assert "Idea context rule" not in text


# --- 2. the planner: v4 by flag, contract still enforced ---


async def plan_v4(provider, *, context_rule=True):
    fixture = make_fixture()
    strategist = SearchStrategist(
        SemanticRunner(provider),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        context_rule=context_rule,
    )
    plan = await strategist.build_plan(
        assessment_id="asm_research",
        as_of=AS_OF,
        idea=fixture.idea.model_copy(update={"constraints": (CONSTRAINT,)}),
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=applicability(),
        searchable_families=SCHOLARLY,
    )
    return plan, strategist


async def test_v4_planner_sends_the_rule():
    provider = SearchablePlanner(version=prompts.STRATEGIST_BATCH_V4_VERSION)
    _, strategist = await plan_v4(provider)
    assert provider.requests
    for request in provider.requests:
        assert instruction(request) == prompts.STRATEGIST_BATCH_V4
        assert request[3].metadata["prompt_version"] == prompts.STRATEGIST_BATCH_V4_VERSION
    assert strategist.recoveries == []


async def test_without_the_flag_the_v3_planner_request_is_unchanged():
    provider = SearchablePlanner(version=prompts.STRATEGIST_BATCH_V3_VERSION)
    await plan_v4(provider, context_rule=False)
    assert all(instruction(r) == prompts.STRATEGIST_BATCH_V3 for r in provider.requests)


async def test_a_v3_answer_is_refused_by_the_v4_schema():
    provider = SearchablePlanner(version=prompts.STRATEGIST_BATCH_V3_VERSION)
    with pytest.raises(Exception, match="invalid structured semantic output"):
        await plan_v4(provider)


async def test_the_provider_contract_is_still_enforced_on_v4_output():
    provider = BreakingPlanner("mcu_control", boolean, version=prompts.STRATEGIST_BATCH_V4_VERSION)
    plan, strategist = await plan_v4(provider)
    first, retry = calls_for(provider, "mcu_control")
    assert instruction(first) == prompts.STRATEGIST_BATCH_V4
    assert instruction(retry).startswith(prompts.STRATEGIST_BATCH_V4)
    assert log(strategist) == [("plan_research", "mcu_control", 1, SYNTAX, True)]
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in plan.intents)
    twice = BreakingPlanner(
        "mcu_control", boolean, boolean, version=prompts.STRATEGIST_BATCH_V4_VERSION
    )
    with pytest.raises(ValueError, match=CONTRACT_MESSAGE):
        await plan_v4(twice)


def test_the_rule_requires_the_contract():
    with pytest.raises(ValueError, match="context rule requires the provider query contract"):
        SearchStrategist(
            SemanticRunner(SearchablePlanner()), per_mcu_batches=True, context_rule=True
        )
    with pytest.raises(ValueError, match="context rule requires the provider query contract"):
        SearchPlanReviser(
            SemanticRunner(SearchablePlanner()), per_mcu_batches=True, context_rule=True
        )


# --- 3. the reviser: slice v4 and plan-wide v2 ---


async def test_v4_slice_reviser_sends_the_rule_and_keeps_the_contract_check():
    from tests.unit.research.test_provider_query_contract import clean_plan
    from tests.unit.research.test_provider_query_contract import review_for as slice_review

    plan = await clean_plan()
    review = slice_review(plan, [material("TERMINOLOGY_GAP")])
    provider = ContractReviser("boolean", "change", version=prompts.REVISER_SLICE_V4_VERSION)
    fixture = make_fixture()
    reviser = SearchPlanReviser(
        SemanticRunner(provider),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        context_rule=True,
    )
    revised = await reviser.revise(
        idea=fixture.idea.model_copy(update={"constraints": (CONSTRAINT,)}),
        plan=plan,
        review=review,
        mcus=fixture.graph.mcus,
    )
    first, retry = provider.requests
    assert instruction(first) == prompts.REVISER_SLICE_V4
    assert first[3].metadata["prompt_version"] == prompts.REVISER_SLICE_V4_VERSION
    assert instruction(retry).startswith(prompts.REVISER_SLICE_V4)
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in revised.intents)


def versioned(mode="change"):
    def mutate(data):
        data["prompt_version"] = (
            prompts.REVISER_PLAN_WIDE_V2_VERSION
            if "slices" in data
            else prompts.REVISER_SLICE_V4_VERSION
        )

    return answer(mode, mutate=mutate)


async def test_v2_plan_wide_reviser_sends_the_rule():
    plan = await v2_plan()
    review = review_for(plan, [pw_issue(query_ids=every_query(plan))], version=CRITIC_V6_VERSION)
    provider = TruncatingLLM({"revise_search": versioned()}, {})
    reviser = SearchPlanReviser(
        SemanticRunner(provider),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        plan_wide=True,
        context_rule=True,
    )
    fixture = make_fixture()
    await reviser.revise(idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus)
    [request] = provider.requests
    assert unit_of(request) == "plan_wide"
    assert instruction(request) == prompts.REVISER_PLAN_WIDE_V2
    assert request[3].metadata["prompt_version"] == prompts.REVISER_PLAN_WIDE_V2_VERSION


# --- 4. the critic: v6 = v5 mechanisms + the rule ---


def response(status="REVISE", issues=(), version=CRITIC_V6_VERSION, **kwargs):
    return v5_response(status=status, issues=issues, version=version, **kwargs)


async def critique(*queued, plan=None):
    plan = plan or await v2_plan()
    fixture = make_fixture()
    provider = QueuedLLM({"criticize_search": response()}, {"criticize_search": list(queued)})
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v6"
    )
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, critic, provider


async def test_v6_request_states_the_rule_contract_and_searchable_families():
    review, _, provider = await critique(response(status="PASS"))
    [request] = provider.requests
    assert instruction(request) == CRITIC_V6
    assert request[3].metadata["prompt_version"] == CRITIC_V6_VERSION
    assert json.loads(blocks(request)["search_scope"]) == {
        "query_contract": "provider-query-contract-v1",
        "searchable_families": ["SCHOLARLY"],
    }
    assert review.critic_prompt_version == CRITIC_V6_VERSION


@pytest.mark.parametrize(
    ("filed", "set_aside"),
    [
        # The v5 contract-demand set-aside works unchanged under v6...
        (issue(category="BOOLEAN_OR_PROXIMITY", query_ids=list(PLAIN)), True),
        # ...and is not loosened: an OVERCONSTRAINT issue (e.g. "remove the context term")
        # is never set aside in code; the rule against it is prompt guidance only.
        (issue(category="OVERCONSTRAINT", query_ids=list(PLAIN)), False),
        (issue(category="OVERCONSTRAINT"), False),
        (issue(category="TERMINOLOGY_GAP", query_ids=["qry_m0_1"]), False),
        (issue(category="LIMIT_OR_FILTER"), False),
    ],
)
async def test_v6_set_aside_is_exactly_v5s(filed, set_aside):
    review, critic, _ = await critique(response(issues=[filed]))
    recorded = model_issues(review)
    if set_aside:
        assert recorded["contract_i1"].severity == "WARNING"
        [row] = critic.set_asides
        assert row.critic_prompt_version == CRITIC_V6_VERSION
        assert row.policy == "provider-contract-demand-set-aside-v1"
    else:
        assert recorded["i1"].severity == "MATERIAL" and critic.set_asides == []


async def test_v6_reserves_the_contract_prefix_with_the_v5_note():
    first = response(issues=[issue(issue_id="contract_x", category="TERMINOLOGY_GAP")])
    retry = response(issues=[issue(issue_id="x", category="TERMINOLOGY_GAP")])
    _, _, provider = await critique(first, retry)
    assert len(provider.requests) == 2
    assert critique_module.CRITIC_NOTES_V5[RESERVED_ID][1] in instruction(provider.requests[1])


async def test_v6_retry_guard_pins_the_set_aside_decision():
    plan = with_text(await v2_plan(), "qry_m0_1", "thermal transducer or switching regulator")
    first = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0", "qry_m0_1"])
    retry = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0"])
    with pytest.raises(reask.StepVerdictChanged):
        await critique(response(issues=[first], checked=[]), response(issues=[retry]), plan=plan)


async def test_scoped_v6_recritique():
    plan = await v2_plan()
    fixture = make_fixture()
    changed = with_text(plan, "qry_m1_1", "operating state display panel")
    prior = review_for(plan, [], version=CRITIC_V6_VERSION)
    provider = QueuedLLM(
        {"criticize_search": response(status="PASS", version=CRITIC_SCOPED_V6_VERSION)}
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v6"
    )
    review = await critic.review_changed(
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        applicability=plan.family_assessments,
        plan=changed,
        changed=["mcu_status"],
        prior_plan=plan,
        prior_review=prior,
    )
    [request] = provider.requests
    assert instruction(request) == CRITIC_SCOPED_V6
    assert "search_scope" in blocks(request)
    assert review.critic_prompt_version == CRITIC_SCOPED_V6_VERSION


async def test_v6_requires_a_research_plan_v2():
    plan = await v2_plan()
    v1 = ResearchPlan.model_validate(
        {
            **plan.model_dump(exclude={"searchable_families", "unsearchable_branches"}),
            "contract_kind": "research-plan-v1",
        }
    )
    with pytest.raises(ValueError, match="search-critic-v6 requires a research-plan-v2"):
        await critique(response(), plan=v1)


async def test_transport_cap_addendum_also_applies_to_v6():
    from tests.contract.test_deepseek_critic_v4 import CAP, system_message

    assert CAP in await system_message(CRITIC_V6)


async def test_a_v6_contract_warning_routes_nothing():
    plan = await v2_plan()
    warning = pw_issue("contract_i9", severity="WARNING", category="BOOLEAN_OR_PROXIMITY")
    for version in (CRITIC_V6_VERSION, CRITIC_SCOPED_V6_VERSION):
        review = review_for(plan, [pw_issue("s1", mcu_id="mcu_status"), warning], version=version)
        assert not routes_revision(review, warning)
        assert affected_mcus(plan, review) == ("mcu_status",)


# --- 5. run 10/11 review-loop shapes still run end to end under v6 / v4 / v2 ---


async def test_review_loop_shapes_run_under_the_new_versions():
    """Run 10's round shapes, including run 11's MATERIAL OVERCONSTRAINT on 'indoor'
    (a context term): under v6 the code still records it as filed (prompt-only rule),
    and the plan-wide v2 / slice v4 revisions run within the same call counts."""
    plan, mcus = eight_units()
    fixture = make_fixture()
    critic_llm = TruncatingLLM(
        {"criticize_search": critic_answer(CRITIC_V6_VERSION, "round2")},
        {
            "criticize_search": [
                critic_answer(CRITIC_V6_VERSION, "round1"),
                critic_answer(CRITIC_V6_VERSION, "round2"),
                critic_answer(CRITIC_V6_VERSION, "round2"),
            ]
        },
    )
    critic = SearchPlanCritic(
        SemanticRunner(critic_llm), reask=reask.StepReask(), critic_version="search-critic-v6"
    )
    reviser_llm = TruncatingLLM({"revise_search": versioned()}, {})
    reviser = SearchPlanReviser(
        SemanticRunner(reviser_llm),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        plan_wide=True,
        context_rule=True,
    )
    final, reviews = await review_and_revise(
        plan=plan, idea=fixture.idea, mcus=mcus, critic=critic, reviser=reviser, max_revisions=2
    )
    assert len(critic_llm.requests) == 3 and len(reviser_llm.requests) == 2
    assert {r[3].metadata["prompt_version"] for r in reviser_llm.requests} == {
        prompts.REVISER_PLAN_WIDE_V2_VERSION
    }
    assert {r.critic_prompt_version for r in reviews} == {CRITIC_V6_VERSION}
    second = {i.issue_id: i.severity for i in reviews[1].issues}
    assert second["mat_indoor"] == "MATERIAL"
    assert reviews[-1].status == "BLOCKED" and not final.reviewed


# --- 6. the offline diagnostic: recorded, never a rejection ---


def test_idea_context_terms_exclude_the_units_own_words():
    fixture = make_fixture()
    terms = idea_context_terms(fixture.idea, fixture.graph.mcus, fixture.graph.combinations)
    control, status = terms["mcu_control"], terms["mcu_status"]
    assert {"sensor", "relay"}.isdisjoint(control)  # mcu_control's own words
    assert "status" in control and "engineering" in control
    assert "relay" in status and "status" not in status


async def test_diagnostic_flags_queries_without_an_idea_context_term():
    plan = await v2_plan()
    fixture = make_fixture()
    row = context_diagnostic(
        plan, fixture.idea, fixture.graph.mcus, fixture.graph.combinations, stage="strategist"
    )
    assert row.policy == CONTEXT_DIAGNOSTIC_POLICY == "idea-context-terms-v1"
    assert row.plan_hash == plan.content_hash()
    assert row.query_count == len(plan.intents)
    missing = set(row.missing_query_ids)
    # "temperature transducer relay status indicator" names the other unit's status.
    assert "qry_m0_8" not in missing and "qry_m0_1" in missing
    # mcu_status queries naming the relay carry context; plain display ones do not.
    assert "qry_m1_1" in missing
    assert row.with_context_count == row.query_count - len(missing)
    contextual = with_text(plan, "qry_m0_1", "thermal transducer switching regulator status")
    again = context_diagnostic(
        contextual, fixture.idea, fixture.graph.mcus, fixture.graph.combinations, stage="final"
    )
    assert "qry_m0_1" not in again.missing_query_ids


async def test_prepare_records_the_diagnostic_only_with_the_rule(tmp_path):
    from novelty_harness.application.research import Phase3ResearchComponents
    from novelty_harness.research.coverage import CoveragePolicy
    from novelty_harness.research.models import SEARCH_SCOPE_POLICY
    from novelty_harness.research.screening import ScreeningExecutor
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from tests.fixtures.phase2 import RecordedLLM
    from tests.unit.research.test_searchable_scope import registry

    class Assessor:
        async def assess(self, *, idea, mcus):
            return applicability()

    fixture = make_fixture()
    for rule in (True, False):
        out = tmp_path / str(rule)
        version = (
            prompts.STRATEGIST_BATCH_V4_VERSION if rule else prompts.STRATEGIST_BATCH_V3_VERSION
        )
        critic_version = "search-critic-v6" if rule else "search-critic-v5"
        critic = QueuedLLM({"criticize_search": response(status="PASS", version=critic_version)})
        research = Phase3ResearchComponents(
            Assessor(),
            SearchStrategist(
                SemanticRunner(SearchablePlanner(version=version)),
                per_mcu_batches=True,
                query_contract=PROVIDER_QUERY_CONTRACT,
                context_rule=rule,
            ),
            SearchPlanCritic(
                SemanticRunner(critic), reask=reask.StepReask(), critic_version=critic_version
            ),
            SearchPlanReviser(
                SemanticRunner(RecordedLLM({})),
                per_mcu_batches=True,
                query_contract=PROVIDER_QUERY_CONTRACT,
                plan_wide=True,
                context_rule=rule,
            ),
            ScreeningExecutor(registry(), CoveragePolicy.standard()),
            search_scope=SEARCH_SCOPE_POLICY,
        )
        prepared = await research.prepare(
            assessment_id="asm_research",
            idea=fixture.idea,
            graph=fixture.graph,
            writer=RunArtifactWriter(out),
        )
        found = list(out.rglob(CONTEXT_DIAGNOSTIC_PATH.rsplit("/", 1)[1]))
        if not rule:
            assert found == []
            continue
        [path] = found
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert [r["stage"] for r in rows] == ["strategist", "final"]
        assert rows[-1]["plan_hash"] == prepared.plan.content_hash()
        assert prepared.plan.reviewed  # recorded, not a rejection
        assert rows[0]["missing_query_ids"]
