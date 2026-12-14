"""ADR-063 fix 2: search-critic-v5 is told the provider query contract (reference only).

The critic gets the contract statement (single source: research/provider_queries.py)
and the plan's searchable families. In code, a model MATERIAL issue that can only demand
what the contract forbids (Boolean/proximity operators, filters or limits, unsearchable
families) is recorded as ``contract_<id>`` WARNING with a log row. Every other issue,
every guard_/carried_/unsearchable_ issue and every unlisted MATERIAL count stands.
"""

import json

import pytest

from novelty_harness.research import critique as module
from novelty_harness.research.contract_demands import (
    CONTRACT_DEMAND_POLICY,
    contract_demand,
)
from novelty_harness.research.critique import (
    CRITIC_SCOPED_V4,
    CRITIC_SCOPED_V5,
    CRITIC_SCOPED_V5_VERSION,
    CRITIC_V3,
    CRITIC_V4,
    CRITIC_V4_VERSION,
    CRITIC_V5,
    CRITIC_V5_VERSION,
    SearchPlanCritic,
)
from novelty_harness.research.models import ResearchPlan, SearchPlanIssue, SearchPlanIssueCategory
from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT
from novelty_harness.research.scope_set_aside import RESERVED_ID
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import QueuedLLM, blocks, instruction
from tests.unit.research.test_critic_set_aside import issue, v2_plan

PLAIN = ("qry_m0_0", "qry_m0_1", "qry_m1_0")


def response(status="REVISE", issues=(), version=CRITIC_V5_VERSION, checked=None, unlisted=(0, 0)):
    return {
        "prompt_version": version,
        "status": status,
        "issues": list(issues),
        "unlisted_material_count": unlisted[0],
        "unlisted_warning_count": unlisted[1],
        "checked_categories": checked
        if checked is not None
        else [c.value for c in SearchPlanIssueCategory],
    }


def with_text(plan, query_id, text):
    intents = [
        q.model_copy(update={"text": text}) if q.query_id == query_id else q for q in plan.intents
    ]
    return ResearchPlan.model_validate({**plan.model_dump(), "intents": intents})


async def critique(*queued, version="search-critic-v5", plan=None):
    plan = plan or await v2_plan()
    fixture = make_fixture()
    default = response(version="search-critic-v5" if version.endswith("v5") else CRITIC_V4_VERSION)
    provider = QueuedLLM({"criticize_search": default}, {"criticize_search": list(queued)})
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version=version
    )
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, critic, provider


def model_issues(review):
    return {i.issue_id: i for i in review.issues if not i.issue_id.startswith("guard_")}


# --- prompts and request ---


def test_v5_prompt_is_v4_plus_the_contract_and_earlier_prompts_are_unchanged():
    assert (CRITIC_V5_VERSION, CRITIC_SCOPED_V5_VERSION) == (
        "search-critic-v5",
        "search-critic-changed-mcus-v5",
    )
    assert CRITIC_V5.startswith(CRITIC_V4) and CRITIC_V4.startswith(CRITIC_V3)
    assert PROVIDER_QUERY_CONTRACT.statement in CRITIC_V5
    assert CRITIC_SCOPED_V5 == CRITIC_V5 + CRITIC_SCOPED_V4.removeprefix(CRITIC_V4)
    flat = " ".join(CRITIC_V5.split())
    for needle in (
        "do not mark as MATERIAL",
        "Boolean",
        "filters",
        "absent from the applicability block",
        "searchable_families",
        "contract_",
        "OVERCONSTRAINT",
    ):
        assert needle in flat, needle
    for text in (module.CRITIC, CRITIC_V3, CRITIC_V4, module.CRITIC_SCOPED_V4):
        assert PROVIDER_QUERY_CONTRACT.statement not in text
        assert "contract_" not in text


async def test_v5_request_states_contract_and_searchable_families_v4_request_does_not():
    _, _, provider = await critique(response(status="PASS"))
    [request] = provider.requests
    assert instruction(request) == CRITIC_V5
    scope = json.loads(blocks(request)["search_scope"])
    assert scope == {
        "query_contract": "provider-query-contract-v1",
        "searchable_families": ["SCHOLARLY"],
    }
    _, _, provider = await critique(
        response(status="PASS", version=CRITIC_V4_VERSION), version="search-critic-v4"
    )
    [request] = provider.requests
    assert instruction(request) == CRITIC_V4 and "search_scope" not in blocks(request)


# --- the category x condition table ---

STANDS = "stands"


@pytest.mark.parametrize(
    ("filed", "text_change", "outcome"),
    [
        # BOOLEAN_OR_PROXIMITY: plain queries -> only a demand for operators.
        (
            issue(category="BOOLEAN_OR_PROXIMITY", query_ids=list(PLAIN)),
            None,
            "operators_or_proximity",
        ),
        (issue(category="BOOLEAN_OR_PROXIMITY"), None, "operators_or_proximity"),
        (
            issue(category="BOOLEAN_OR_PROXIMITY", mcu_id="mcu_status"),
            None,
            "operators_or_proximity",
        ),
        # ...but a cited query joins alternatives with "or" or groups with parentheses.
        (
            issue(category="BOOLEAN_OR_PROXIMITY", query_ids=list(PLAIN)),
            ("qry_m0_1", "thermal transducer or switching regulator"),
            STANDS,
        ),
        (
            issue(category="BOOLEAN_OR_PROXIMITY"),
            ("qry_m1_1", "(operating state) display annunciator"),
            STANDS,
        ),
        (
            issue(category="BOOLEAN_OR_PROXIMITY", mcu_id="mcu_status"),
            ("qry_m1_1", "operating state not display annunciator"),
            STANDS,
        ),
        # A query outside the cited scope does not keep it.
        (
            issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0"]),
            ("qry_m1_1", "operating state or display annunciator"),
            "operators_or_proximity",
        ),
        # LIMIT_OR_FILTER: no query has a filter -> only a demand for filters/limits.
        (issue(category="LIMIT_OR_FILTER", query_ids=list(PLAIN)), None, "filters_or_limits"),
        (issue(category="LIMIT_OR_FILTER"), None, "filters_or_limits"),
        # FAMILY_OMISSION naming no family and no query, every searchable branch queried.
        (issue(category="FAMILY_OMISSION"), None, "unsearchable_family"),
        (issue(category="FAMILY_OMISSION", mcu_id="mcu_control"), None, "unsearchable_family"),
        # FAMILY_OMISSION naming a searchable family, or citing a query, stands.
        (issue(category="FAMILY_OMISSION", evidence_family="SCHOLARLY"), None, STANDS),
        (issue(category="FAMILY_OMISSION", query_ids=["qry_m0_0"]), None, STANDS),
        # Fixable under the contract: always stands.
        (issue(category="SPELLING_OR_SYNTAX", query_ids=list(PLAIN)), None, STANDS),
        (issue(category="OVERCONSTRAINT", query_ids=list(PLAIN)), None, STANDS),
        (issue(category="TERMINOLOGY_GAP"), None, STANDS),
        (issue(category="QUERY_FAMILY_GAP"), None, STANDS),
    ],
)
async def test_category_condition_table(filed, text_change, outcome):
    plan = await v2_plan()
    if text_change is not None:
        plan = with_text(plan, *text_change)
    review, critic, provider = await critique(response(issues=[filed]), plan=plan)
    assert len(provider.requests) == 1
    issues = model_issues(review)
    if outcome == STANDS:
        assert issues["i1"].severity == "MATERIAL" and review.status == "REVISE"
        assert critic.set_asides == []
        return
    recorded = issues["contract_i1"]
    assert recorded.severity == "WARNING" and review.status == "PASS"
    # Everything but the ID and severity is recorded as filed.
    assert recorded.model_dump(exclude={"issue_id", "severity"}) == SearchPlanIssue.model_validate(
        filed
    ).model_dump(exclude={"issue_id", "severity"})
    [row] = critic.set_asides
    assert row.policy == CONTRACT_DEMAND_POLICY and row.reason == outcome
    assert (row.issue_id, row.recorded_issue_id) == ("i1", "contract_i1")
    assert row.query_contract == "provider-query-contract-v1"
    assert row.review_id == review.review_id and row.critic_prompt_version == CRITIC_V5_VERSION


async def test_family_omission_stands_when_a_searchable_branch_has_no_query():
    plan = await v2_plan()
    plan = ResearchPlan.model_validate(
        {
            **plan.model_dump(),
            "intents": [q for q in plan.intents if q.mcu_id != "mcu_status"],
            "omissions": [o for o in plan.omissions if o.mcu_id != "mcu_status"],
        }
    )
    filed = SearchPlanIssue.model_validate(issue(category="FAMILY_OMISSION"))
    assert contract_demand(plan, filed) is None
    unit = SearchPlanIssue.model_validate(issue(category="FAMILY_OMISSION", mcu_id="mcu_control"))
    assert contract_demand(plan, unit) == "unsearchable_family"


async def test_warning_info_and_reserved_issues_are_never_touched():
    plan = await v2_plan()
    for severity in ("WARNING", "INFO"):
        filed = SearchPlanIssue.model_validate(
            issue(category="BOOLEAN_OR_PROXIMITY", severity=severity)
        )
        assert contract_demand(plan, filed) is None
    for issue_id in ("guard_0", "carried_i1", "unsearchable_i1"):
        filed = SearchPlanIssue.model_validate(issue(issue_id=issue_id, category="LIMIT_OR_FILTER"))
        assert contract_demand(plan, filed) is None


async def test_a_v1_plan_sets_nothing_aside():
    plan = await v2_plan()
    v1 = ResearchPlan.model_validate(
        {
            **plan.model_dump(exclude={"searchable_families", "unsearchable_branches"}),
            "contract_kind": "research-plan-v1",
        }
    )
    filed = SearchPlanIssue.model_validate(issue(category="LIMIT_OR_FILTER"))
    assert contract_demand(v1, filed) is None


async def test_the_unsearchable_set_aside_runs_first_and_is_unchanged():
    patent = issue(category="FAMILY_OMISSION", evidence_family="PATENT")
    review, critic, _ = await critique(response(issues=[patent]))
    assert model_issues(review)["unsearchable_i1"].severity == "WARNING"
    [row] = critic.set_asides
    assert row.policy == "unsearchable-scope-set-aside-v1"


async def test_an_unlisted_material_count_keeps_the_review_blocking():
    filed = issue(category="LIMIT_OR_FILTER")
    review, critic, _ = await critique(response(issues=[filed], unlisted=(1, 0)))
    assert model_issues(review)["contract_i1"].severity == "WARNING"
    assert review.status == "REVISE" and review.unlisted_material_count == 1


async def test_v4_keeps_such_an_issue_material():
    filed = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=list(PLAIN))
    review, critic, _ = await critique(
        response(issues=[filed], version=CRITIC_V4_VERSION), version="search-critic-v4"
    )
    assert model_issues(review)["i1"].severity == "MATERIAL" and review.status == "REVISE"
    assert critic.set_asides == []


async def test_v5_reserves_the_contract_prefix_with_a_retry_note():
    bad = issue(issue_id="contract_x", category="TERMINOLOGY_GAP")
    good = issue(issue_id="x", category="TERMINOLOGY_GAP")
    review, _, provider = await critique(response(issues=[bad]), response(issues=[good]))
    assert len(provider.requests) == 2
    category, note = module.CRITIC_NOTES_V5[RESERVED_ID]
    assert category == "CRITIC_RESERVED_ID" and "contract_" in note
    assert note in instruction(provider.requests[1])
    assert "x" in model_issues(review)
    # v4 does not reserve it.
    review, _, provider = await critique(
        response(issues=[bad], version=CRITIC_V4_VERSION), version="search-critic-v4"
    )
    assert len(provider.requests) == 1 and "contract_x" in model_issues(review)


# --- retry guard: the decision itself is pinned ---


async def test_a_retry_cannot_shed_the_citation_that_keeps_an_issue_standing():
    plan = with_text(await v2_plan(), "qry_m0_1", "thermal transducer or switching regulator")
    first = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0", "qry_m0_1"])
    retry = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0"])
    with pytest.raises(reask.StepVerdictChanged):
        await critique(response(issues=[first], checked=[]), response(issues=[retry]), plan=plan)


async def test_a_retry_may_change_citations_when_the_decision_is_unchanged():
    plan = with_text(await v2_plan(), "qry_m0_1", "thermal transducer or switching regulator")
    first = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_0", "qry_m0_1"])
    retry = issue(category="BOOLEAN_OR_PROXIMITY", query_ids=["qry_m0_1"])
    review, _, provider = await critique(
        response(issues=[first], checked=[]), response(issues=[retry]), plan=plan
    )
    assert len(provider.requests) == 2 and model_issues(review)["i1"].severity == "MATERIAL"


async def test_a_retry_may_not_turn_a_standing_issue_into_a_demand_by_category_or_scope():
    first = issue(category="FAMILY_OMISSION", evidence_family="SCHOLARLY")
    retry = issue(category="FAMILY_OMISSION")
    with pytest.raises(reask.StepVerdictChanged):
        await critique(response(issues=[first], checked=[]), response(issues=[retry]))


async def test_unreadable_first_answer_forbids_a_retry_that_derives_pass_by_demotion():
    first = response(issues=[issue(category="LIMIT_OR_FILTER")], checked=[])
    del first["issues"]  # status readable, issues not: the first verdict is unknown
    retry = response(status="REVISE", issues=[issue(category="LIMIT_OR_FILTER")])
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, retry)


async def test_unreadable_first_answer_allows_a_retry_whose_material_issue_stands():
    first = response(issues=[issue(category="TERMINOLOGY_GAP")], checked=[])
    del first["issues"]
    review, _, provider = await critique(
        first, response(issues=[issue(category="TERMINOLOGY_GAP")])
    )
    assert len(provider.requests) == 2 and review.status == "REVISE"


async def test_scoped_v5_recritique_applies_the_same_rule():
    plan = await v2_plan()
    fixture = make_fixture()
    changed = with_text(plan, "qry_m1_1", "operating state display panel")
    prior = (
        await critique(response(issues=[issue(category="TERMINOLOGY_GAP", mcu_id="mcu_status")]))
    )[0]
    provider = QueuedLLM(
        {
            "criticize_search": response(
                version=CRITIC_SCOPED_V5_VERSION,
                issues=[issue(category="LIMIT_OR_FILTER", mcu_id="mcu_status")],
            )
        }
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v5"
    )
    review = await critic.review_changed(
        idea=fixture.idea,
        mcus=fixture.graph.mcus,
        applicability=changed.family_assessments,
        plan=changed,
        changed=("mcu_status",),
        prior_plan=plan,
        prior_review=prior,
    )
    assert instruction(provider.requests[0]) == CRITIC_SCOPED_V5
    assert "search_scope" in blocks(provider.requests[0])
    assert model_issues(review)["contract_i1"].severity == "WARNING"
    assert [r.reason for r in critic.set_asides] == ["filters_or_limits"]


async def test_v5_requires_a_research_plan_v2():
    plan = await v2_plan()
    v1 = ResearchPlan.model_validate(
        {
            **plan.model_dump(exclude={"searchable_families", "unsearchable_branches"}),
            "contract_kind": "research-plan-v1",
        }
    )
    with pytest.raises(ValueError, match="search-critic-v5 requires a research-plan-v2"):
        await critique(response(), plan=v1)


async def test_transport_cap_addendum_also_applies_to_v5():
    from tests.contract.test_deepseek_critic_v4 import CAP, system_message

    assert CAP in await system_message(CRITIC_V5)
