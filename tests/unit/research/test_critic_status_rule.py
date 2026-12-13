"""Critic status rule: when the search-plan critic returns PASS, REVISE or BLOCKED."""

import pytest

from novelty_harness.research.critique import (
    CRITIC,
    CRITIC_SCOPED,
    CRITIC_SCOPED_VERSION,
    CRITIC_VERSION,
    CriticProposal,
    ScopedCriticProposal,
    bind_review,
)
from novelty_harness.research.models import SearchPlanIssueCategory
from tests.unit.research.test_per_mcu_planning import SliceReviser, build_batched
from tests.unit.research.test_scoped_recritique import PartialReviser, QueuedCritic, finding, loop
from tests.unit.research.test_search_critique import critic_response, critique
from tests.unit.research.test_strategist import build

STATUS_RULE = (
    "Status rule: return PASS when no MATERIAL issue remains, and still record every "
    "WARNING and INFO issue in full with faithful severity. Return REVISE when any "
    "MATERIAL issue exists. Return BLOCKED only when revising queries cannot correct the "
    "plan, for example because a required input or access is unavailable."
)


def issue(severity, issue_id="i1"):
    return {
        "issue_id": issue_id,
        "category": "TERMINOLOGY_GAP",
        "severity": severity,
        "explanation": "Synonyms are missing",
        "required_correction": "Add synonyms",
    }


def test_status_rule_prompts_are_new_versions():
    assert CRITIC_VERSION == "search-critic-v2"
    assert CRITIC_SCOPED_VERSION == "search-critic-changed-mcus-v2"
    for model, version in (
        (CriticProposal, CRITIC_VERSION),
        (ScopedCriticProposal, CRITIC_SCOPED_VERSION),
    ):
        data = {
            "prompt_version": version,
            "status": "PASS",
            "issues": [],
            "checked_categories": [c.value for c in SearchPlanIssueCategory],
        }
        assert model.model_validate(data).prompt_version == version


def test_both_critic_prompts_state_the_status_rule_and_keep_the_checklist():
    for prompt in (CRITIC, CRITIC_SCOPED):
        assert STATUS_RULE in " ".join(prompt.split())
        for kept in (
            "Independently critique this persisted plan using every checklist category.",
            "Record structured issues and actionable corrections. Do not reason about novelty.",
            "You receive no strategist private context or call history.",
        ):
            assert kept in prompt
    assert CRITIC_SCOPED.startswith(CRITIC)
    assert "Do not repeat problems that concern only unchanged\nMCUs." in CRITIC_SCOPED


async def test_warning_and_info_issues_are_kept_in_a_pass_review():
    plan, _ = await build()
    data = {**critic_response(), "issues": [issue("WARNING"), issue("INFO", "i2")]}
    review, _ = await critique(plan, data)
    assert review.status == "PASS"
    assert [(i.issue_id, i.severity) for i in review.issues] == [
        ("i1", "WARNING"),
        ("i2", "INFO"),
    ]


@pytest.mark.parametrize("issues", [[], [issue("WARNING")], [issue("INFO")]])
async def test_model_revise_without_material_issue_becomes_pass(issues):
    plan, _ = await build()
    data = {**critic_response(), "status": "REVISE", "issues": issues}
    review, _ = await critique(plan, data)
    assert review.status == "PASS"
    assert [i.severity for i in review.issues] == [i["severity"] for i in issues]
    assert bind_review(plan, review).reviewed


async def test_model_revise_with_material_issue_stays_revise():
    plan, _ = await build()
    data = {**critic_response(), "status": "REVISE", "issues": [issue("MATERIAL")]}
    review, _ = await critique(plan, data)
    assert review.status == "REVISE"


@pytest.mark.parametrize("issues", [[], [issue("WARNING")], [issue("MATERIAL")]])
async def test_model_blocked_stays_blocked(issues):
    plan, _ = await build()
    data = {**critic_response(), "status": "BLOCKED", "issues": issues}
    review, _ = await critique(plan, data)
    assert review.status == "BLOCKED"


async def test_model_pass_with_material_issue_still_becomes_revise():
    plan, _ = await build()
    data = {**critic_response(), "issues": [issue("MATERIAL")]}
    review, _ = await critique(plan, data)
    assert review.status == "REVISE"


async def test_scoped_warning_only_revise_passes_and_ends_the_loop():
    plan, _ = await build_batched()
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status")]),
        ("REVISE", [finding("i2", severity="WARNING", mcu_id="mcu_status")]),
    )
    final, reviews = await loop(plan, critic, SliceReviser())
    assert [r.status for r in reviews] == ["REVISE", "PASS"]
    assert reviews[-1].critic_prompt_version == CRITIC_SCOPED_VERSION
    assert final.reviewed and final.review == reviews[-1]


async def test_model_revise_with_only_a_guard_material_issue_stays_revise():
    plan, _ = await build()
    canonical = tuple(q for q in plan.intents if q.query_family.value == "DIRECT_CANONICAL")
    plan = plan.model_copy(update={"intents": canonical})
    review, _ = await critique(plan, {**critic_response(), "status": "REVISE"})
    assert review.status == "REVISE"
    assert review.issues and all(i.issue_id.startswith("guard_") for i in review.issues)
    assert any(i.severity == "MATERIAL" for i in review.issues)


async def test_scoped_revise_with_only_a_carried_material_issue_stays_revise():
    plan, _ = await build_batched()
    critic = QueuedCritic(
        ("REVISE", [finding("i1", mcu_id="mcu_status"), finding("i2", mcu_id="mcu_control")]),
        ("REVISE", []),
        ("REVISE", []),
    )
    _, reviews = await loop(plan, critic, PartialReviser({"mcu_status"}))
    second = reviews[1]
    assert second.critic_prompt_version == CRITIC_SCOPED_VERSION
    assert [(i.issue_id, i.severity) for i in second.issues] == [("carried_i2", "MATERIAL")]
    assert second.status == "REVISE"
