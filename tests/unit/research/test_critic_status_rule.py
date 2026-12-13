"""Critic status rule: when the search-plan critic returns PASS, REVISE or BLOCKED."""

from novelty_harness.research.critique import (
    CRITIC,
    CRITIC_SCOPED,
    CRITIC_SCOPED_VERSION,
    CRITIC_VERSION,
    CriticProposal,
    ScopedCriticProposal,
)
from novelty_harness.research.models import SearchPlanIssueCategory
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


async def test_model_status_is_kept_when_no_material_issue_forces_revise():
    # Option A changes only the prompt: the code still keeps the model's own status.
    plan, _ = await build()
    data = {**critic_response(), "status": "REVISE", "issues": [issue("WARNING")]}
    review, _ = await critique(plan, data)
    assert review.status == "REVISE"
