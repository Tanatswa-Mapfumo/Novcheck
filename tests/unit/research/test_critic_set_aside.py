"""ADR-058: critic v3 design rules and the unsearchable-scope set-aside."""

import json

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research import critique as module
from novelty_harness.research.critique import (
    CRITIC,
    CRITIC_SCOPED,
    CRITIC_SCOPED_V3,
    CRITIC_SCOPED_V3_VERSION,
    CRITIC_SCOPED_VERSION,
    CRITIC_V3,
    CRITIC_V3_VERSION,
    CRITIC_VERSION,
    SearchPlanCritic,
)
from novelty_harness.research.models import FamilyApplicability, SearchPlanIssueCategory
from novelty_harness.research.scope_set_aside import RESERVED_ID, set_aside
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import QueuedLLM, blocks, instruction


def response(status="REVISE", issues=(), version=CRITIC_V3_VERSION, checked=None):
    return {
        "prompt_version": version,
        "status": status,
        "issues": list(issues),
        "checked_categories": checked
        if checked is not None
        else [c.value for c in SearchPlanIssueCategory],
    }


def issue(issue_id="i1", category="FAMILY_OMISSION", severity="MATERIAL", **scope):
    return {
        "issue_id": issue_id,
        "category": category,
        "severity": severity,
        "explanation": "Something is missing",
        "required_correction": "Add it",
        **scope,
    }


async def v2_plan(rows=None):
    # Deferred: test_searchable_scope imports this module's helpers.
    from tests.unit.research.test_searchable_scope import build_v2

    plan, _ = await build_v2(rows=rows)
    return plan  # SCHOLARLY searchable; the other 8 families unsearchable on both MCUs


async def critique(*queued, version="search-critic-v3", reask_on=True, plan=None):
    if plan is None:
        plan = await v2_plan()
    fixture = make_fixture()
    provider = QueuedLLM({"criticize_search": response()}, {"criticize_search": list(queued)})
    critic = SearchPlanCritic(
        SemanticRunner(provider),
        reask=reask.StepReask() if reask_on else None,
        critic_version=version,
    )
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, critic, provider


def model_issues(review):
    return {i.issue_id: i for i in review.issues if not i.issue_id.startswith("guard_")}


def test_v3_prompts_add_both_design_rules_and_keep_v2():
    assert (CRITIC_VERSION, CRITIC_SCOPED_VERSION) == (
        "search-critic-v2",
        "search-critic-changed-mcus-v2",
    )
    assert (CRITIC_V3_VERSION, CRITIC_SCOPED_V3_VERSION) == (
        "search-critic-v3",
        "search-critic-changed-mcus-v3",
    )
    assert CRITIC_V3.startswith(CRITIC) and CRITIC_SCOPED.startswith(CRITIC)
    assert CRITIC_SCOPED_V3 == CRITIC_V3 + CRITIC_SCOPED.removeprefix(CRITIC)
    flat = " ".join(CRITIC_V3.split())
    assert "DIRECT_CANONICAL queries keep the user's own wording by design" in flat
    assert "Do not raise a MATERIAL issue because a DIRECT_CANONICAL query uses" in flat
    assert "that is an input limitation, not a plan defect" in flat
    assert "if every stated reading is searched, do not raise a MATERIAL issue" in flat
    assert "must not start with guard_, carried_ or unsearchable_" in flat
    assert "absence_claim" not in flat and "reading_terms" not in flat


async def test_v2_default_is_unchanged_and_sets_nothing_aside():
    patent = issue(mcu_id="mcu_control", evidence_family="PATENT")
    review, critic, provider = await critique(
        response(issues=[patent], version=CRITIC_VERSION), version="search-critic-v2"
    )
    assert instruction(provider.requests[0]) == CRITIC
    assert provider.requests[0][3].metadata["prompt_version"] == CRITIC_VERSION
    assert review.status == "REVISE" and review.critic_prompt_version == CRITIC_VERSION
    assert model_issues(review)["i1"].severity == "MATERIAL"
    assert critic.set_asides == []


@pytest.mark.parametrize("category", [c.value for c in SearchPlanIssueCategory])
@pytest.mark.parametrize(
    ("scope", "branches"),
    [
        ({"mcu_id": "mcu_control", "evidence_family": "PATENT"}, ("mcu_control/PATENT",)),
        ({"evidence_family": "PATENT"}, ("mcu_control/PATENT", "mcu_status/PATENT")),
    ],
)
async def test_a_wholly_unsearchable_scope_is_set_aside_for_any_category(category, scope, branches):
    filed = issue(category=category, **scope)
    review, critic, provider = await critique(response(status="PASS", issues=[filed]))
    assert len(provider.requests) == 1 and review.status == "PASS"
    recorded = model_issues(review)["unsearchable_i1"]
    assert recorded.severity == "WARNING"
    # Everything but the ID and severity is recorded exactly as filed.
    assert recorded.model_dump(mode="json", exclude={"issue_id", "severity", "schema_version"}) == {
        "query_ids": [],
        "mcu_id": None,
        "evidence_family": None,
        **{k: v for k, v in filed.items() if k not in ("issue_id", "severity")},
    }
    [row] = critic.set_asides
    assert row.policy == "unsearchable-scope-set-aside-v1"
    assert (row.issue_id, row.recorded_issue_id, row.category.value) == (
        "i1",
        "unsearchable_i1",
        category,
    )
    assert row.unsearchable_branches == branches and row.review_id == review.review_id


@pytest.mark.parametrize(
    "scope",
    [
        # No evidence_family: a unit whose branches mix searchable and unsearchable ones.
        {"mcu_id": "mcu_control"},
        {},
        # A searchable branch or family.
        {"mcu_id": "mcu_control", "evidence_family": "SCHOLARLY"},
        {"evidence_family": "SCHOLARLY"},
    ],
)
async def test_an_issue_with_any_searchable_branch_or_no_family_stands(scope):
    review, critic, _ = await critique(response(issues=[issue(**scope)]))
    assert model_issues(review)["i1"].severity == "MATERIAL" and review.status == "REVISE"
    assert critic.set_asides == []


async def test_an_excluded_branch_or_empty_scope_stands():
    rows = [
        a.model_copy(
            update={
                "applicability": FamilyApplicability.NOT_APPLICABLE,
                "exclusion_reason": "Not this ecosystem",
            }
        )
        if a.evidence_family == EvidenceFamily.PATENT
        else a
        for a in (await v2_plan()).family_assessments
    ]
    plan = await v2_plan(rows=rows)
    review, critic, _ = await critique(
        response(
            issues=[
                issue("b", mcu_id="mcu_control", evidence_family="PATENT"),
                issue("f", evidence_family="PATENT"),  # no plausible branch: empty scope
            ]
        ),
        plan=plan,
    )
    assert {k: i.severity for k, i in model_issues(review).items()} == {
        "b": "MATERIAL",
        "f": "MATERIAL",
    }
    assert critic.set_asides == []


async def test_an_unknown_mcu_stands():
    plan = await v2_plan()
    unknown = model_issues_from(
        set_aside(
            plan,
            [_plain(issue(mcu_id="mcu_unknown", evidence_family="PATENT"))],
            review_round=0,
            version=CRITIC_V3_VERSION,
        )
    )
    assert unknown == ("i1", "MATERIAL")
    # The critic itself never gets that far: an unknown MCU is re-asked.
    with pytest.raises(ValueError, match="critic issue has unknown references"):
        await critique(
            response(issues=[issue(mcu_id="mcu_unknown", evidence_family="PATENT")]),
            reask_on=False,
        )


def _plain(data):
    from novelty_harness.research.models import SearchPlanIssue

    return SearchPlanIssue.model_validate(data)


def model_issues_from(result):
    (recorded,), log = result
    assert log == ()
    return recorded.issue_id, recorded.severity


async def test_warning_and_info_issues_are_never_set_aside():
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    review, critic, _ = await critique(
        response(
            status="PASS",
            issues=[issue("w", severity="WARNING", **scope), issue("n", severity="INFO", **scope)],
        )
    )
    assert critic.set_asides == [] and review.status == "PASS"
    assert set(model_issues(review)) == {"w", "n"}


async def test_guard_issues_are_never_touched():
    plan = await v2_plan()
    plan = plan.model_validate(
        {
            **plan.model_dump(),
            "intents": [q for q in plan.intents if q.mcu_id != "mcu_control"],
        }
    )
    review, critic, _ = await critique(response(status="REVISE"), plan=plan)
    guards = [i for i in review.issues if i.issue_id.startswith("guard_")]
    assert guards and all(i.severity == "MATERIAL" for i in guards)
    assert critic.set_asides == [] and review.status == "REVISE"


@pytest.mark.parametrize("bad_id", ["unsearchable_x", "guard_0", "carried_y"])
async def test_reserved_ids_get_one_fixed_note(bad_id):
    bad = issue(bad_id, category="CONCEPT_COVERAGE", mcu_id="mcu_control")
    good = {**bad, "issue_id": "i1"}
    review, _, provider = await critique(response(issues=[bad]), response(issues=[good]))
    assert len(provider.requests) == 2 and review.status == "REVISE"
    category, note = module.CRITIC_NOTES[RESERVED_ID]
    assert category == "CRITIC_RESERVED_ID"
    assert note in instruction(provider.requests[1]) and RESERVED_ID not in instruction(
        provider.requests[1]
    )
    assert instruction(provider.requests[1]).startswith(CRITIC_V3)
    assert json.loads(blocks(provider.requests[1])[reask.STEP_REJECTED_LABEL])["issues"]


def short(data):
    data["checked_categories"] = data["checked_categories"][:-1]
    return data


@pytest.mark.parametrize(
    ("first", "retry"),
    [
        # Would set a standing issue aside: a searchable branch moved to an unsearchable one.
        (
            issue(mcu_id="mcu_control", evidence_family="SCHOLARLY"),
            issue(mcu_id="mcu_control", evidence_family="PATENT"),
        ),
        # Would set aside an issue with no family by adding one.
        (issue(mcu_id="mcu_control"), issue(mcu_id="mcu_control", evidence_family="PATENT")),
        # Would make a set-aside issue stand: the family or the MCU changes.
        (
            issue(mcu_id="mcu_control", evidence_family="PATENT"),
            issue(mcu_id="mcu_control", evidence_family="SCHOLARLY"),
        ),
        (
            issue(evidence_family="PATENT"),
            issue(mcu_id="mcu_control", evidence_family="PATENT"),
        ),
        # Would set aside by lowering severity is pinned too.
        (
            issue(mcu_id="mcu_control", evidence_family="PATENT"),
            issue(mcu_id="mcu_control", evidence_family="PATENT", severity="WARNING"),
        ),
    ],
)
async def test_a_retry_cannot_change_the_pinned_scope(first, retry):
    with pytest.raises(ValueError, match=reask.STEP_VERDICT_CHANGED):
        await critique(short(response(issues=[first])), response(issues=[retry]))


async def test_a_retry_may_change_ids_and_text_with_the_same_outcome():
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    retry = response(
        issues=[{**issue("renamed", **scope), "explanation": "Patents are not searched"}]
    )
    review, critic, provider = await critique(short(response(issues=[issue(**scope)])), retry)
    assert len(provider.requests) == 2
    [row] = critic.set_asides  # only the accepted answer is logged
    assert row.recorded_issue_id == "unsearchable_renamed" and review.status == "PASS"


async def test_scoped_recritique_uses_v3_and_never_touches_carried_issues():
    plan = await v2_plan()
    fixture = make_fixture()
    provider = QueuedLLM(
        {"criticize_search": response()},
        {
            "criticize_search": [
                response(issues=[issue("c1", category="TERMINOLOGY_GAP", mcu_id="mcu_status")]),
                response(
                    issues=[issue("c2", mcu_id="mcu_control", evidence_family="PATENT")],
                    version=CRITIC_SCOPED_V3_VERSION,
                ),
            ]
        },
    )
    critic = SearchPlanCritic(
        SemanticRunner(provider), reask=reask.StepReask(), critic_version="search-critic-v3"
    )
    common = {"idea": fixture.idea, "mcus": fixture.graph.mcus}
    first = await critic.review(**common, applicability=plan.family_assessments, plan=plan)
    second = await critic.review_changed(
        **common,
        applicability=plan.family_assessments,
        plan=plan,
        changed=["mcu_control"],
        prior_plan=plan,
        prior_review=first,
    )
    assert instruction(provider.requests[1]) == CRITIC_SCOPED_V3
    assert second.critic_prompt_version == CRITIC_SCOPED_V3_VERSION
    ids = {i.issue_id: i.severity for i in second.issues if not i.issue_id.startswith("guard_")}
    assert ids == {"unsearchable_c2": "WARNING", "carried_c1": "MATERIAL"}
    assert [(r.review_round, r.issue_id) for r in critic.set_asides] == [(1, "c2")]
    assert second.status == "REVISE"  # the carried MATERIAL issue is untouched


async def test_an_issue_that_cites_any_query_stands():
    # Unsearchable branches hold no queries, so a cited query is a real, searchable one:
    # the complaint is about the plan as written, not purely about an unsearchable branch.
    plan = await v2_plan()
    cited = plan.intents[0].query_id
    filed = issue(mcu_id="mcu_control", evidence_family="PATENT", query_ids=[cited])
    review, critic, _ = await critique(response(issues=[filed]), plan=plan)
    assert model_issues(review)["i1"].severity == "MATERIAL" and review.status == "REVISE"
    assert critic.set_asides == []


async def test_a_v3_retry_cannot_shed_a_citation_to_be_set_aside():
    plan = await v2_plan()
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    first = short(response(issues=[issue(query_ids=[plan.intents[0].query_id], **scope)]))
    with pytest.raises(ValueError, match=reask.STEP_VERDICT_CHANGED):
        await critique(first, response(issues=[issue(**scope)]), plan=plan)


async def test_a_v3_retry_may_add_a_citation_or_change_which_query_is_cited():
    plan = await v2_plan()
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    q0, q1 = plan.intents[0].query_id, plan.intents[1].query_id
    for first, retry in (
        (issue(**scope), issue(query_ids=[q0], **scope)),
        (issue(query_ids=[q0], **scope), issue(query_ids=[q1], **scope)),
    ):
        review, critic, provider = await critique(
            short(response(issues=[first])), response(issues=[retry]), plan=plan
        )
        assert len(provider.requests) == 2
        assert model_issues(review)["i1"].severity == "MATERIAL" and critic.set_asides == []


@pytest.mark.parametrize("query_ids", ["q1", [1], [None]])
async def test_unreadable_citations_on_a_rejected_v3_answer_forbid_a_retry_pass(query_ids):
    scope = {"mcu_id": "mcu_control", "evidence_family": "PATENT"}
    first = short(response(issues=[{**issue(**scope), "query_ids": query_ids}]))
    with pytest.raises(ValueError, match=reask.STEP_VERDICT_CHANGED):
        await critique(first, response(status="PASS", issues=[issue(**scope)]))
