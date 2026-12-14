"""ADR-056: one guarded fixed-note re-ask of criticize_search (reference profile only)."""

import json

import pytest

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.research import critique as module
from novelty_harness.research.critique import CRITIC, CRITIC_VERSION, SearchPlanCritic
from novelty_harness.research.models import SearchPlanIssueCategory
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import SRC, QueuedLLM, blocks, instruction, raised_messages
from tests.unit.research.test_strategist import build

CHECKLIST = "critic must examine the complete checklist"
REFERENCES = "critic issue has unknown references"
DUPLICATE = "duplicate review issue IDs"


def response(status="REVISE", issues=(), checked=None):
    return {
        "prompt_version": "search-critic-v2",
        "status": status,
        "issues": list(issues),
        "checked_categories": checked
        if checked is not None
        else [c.value for c in SearchPlanIssueCategory],
    }


def issue(issue_id="i1", severity="MATERIAL", category="TERMINOLOGY_GAP", **extra):
    return {
        "issue_id": issue_id,
        "category": category,
        "severity": severity,
        "explanation": "Synonyms are missing",
        "required_correction": "Add synonyms",
        **extra,
    }


def short_checklist(data):
    data["checked_categories"] = data["checked_categories"][:-1]
    return data


async def critique(*queued, reask_on=True, deny_after=None):
    plan, _ = await build()
    fixture = make_fixture()
    provider = QueuedLLM(
        {"criticize_search": response()},
        {"criticize_search": list(queued)},
        deny_after=deny_after,
    )
    log = reask.StepReask() if reask_on else None
    critic = SearchPlanCritic(SemanticRunner(provider), reask=log)
    review = await critic.review(
        idea=fixture.idea, mcus=fixture.graph.mcus, applicability=plan.family_assessments, plan=plan
    )
    return review, provider, log


async def test_incomplete_checklist_is_reasked_once_with_fixed_note():
    first = short_checklist(response(issues=[issue()]))
    review, provider, log = await critique(first, response(issues=[issue()]))
    assert len(provider.requests) == 2 and review.status == "REVISE"
    category, note = module.CRITIC_NOTES[CHECKLIST]
    text = instruction(provider.requests[1])
    assert instruction(provider.requests[0]) == CRITIC
    assert text.startswith(CRITIC) and note in text and CHECKLIST not in text
    assert provider.requests[1][3].metadata["prompt_version"] == CRITIC_VERSION
    rejected = json.loads(blocks(provider.requests[1])[reask.STEP_REJECTED_LABEL])
    assert rejected["issues"][0]["issue_id"] == "i1"
    assert [(r.task, r.category, r.message, r.will_retry) for r in log.records] == [
        ("criticize_search", category, CHECKLIST, True)
    ]


async def test_unknown_reference_and_duplicate_ids_are_noted():
    bad = response(issues=[issue(query_ids=["qry_absent"])])
    _, provider, log = await critique(bad, response(issues=[issue()]))
    assert [r.category for r in log.records] == [module.CRITIC_NOTES[REFERENCES][0]]
    dup = response(issues=[issue("i1"), issue("i1", severity="INFO")])
    _, provider, log = await critique(dup, response(issues=[issue("i1"), issue("i2", "INFO")]))
    assert [r.category for r in log.records] == [module.CRITIC_NOTES[DUPLICATE][0]]


async def test_second_rejection_is_terminal():
    with pytest.raises(ValueError, match="complete checklist"):
        await critique(short_checklist(response()), short_checklist(response()))


@pytest.mark.parametrize(
    "retry",
    [
        response(status="PASS", issues=[issue(severity="INFO")]),  # toward PASS, issue softened
        response(status="REVISE", issues=[]),  # MATERIAL issue dropped
        response(issues=[issue(category="HISTORICAL_GAP")]),  # category changed
        response(issues=[issue(mcu_id="mcu_status")]),  # scope changed
    ],
)
async def test_guard_rejects_a_softened_or_dropped_finding(retry):
    first = short_checklist(response(issues=[issue()]))
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, retry)


async def test_guard_rejects_a_status_moving_toward_pass():
    first = short_checklist(response(status="BLOCKED"))
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="REVISE"))


async def test_guard_allows_renamed_issue_and_corrected_references():
    first = response(issues=[issue("i1", query_ids=["qry_absent"]), issue("i1", "INFO")])
    review, _, _ = await critique(first, response(issues=[issue("j1"), issue("j2", "INFO")]))
    assert [i.issue_id for i in review.issues][:2] == ["j1", "j2"]


async def test_budget_denial_on_the_reask_is_terminal():
    with pytest.raises(BudgetExhausted):
        await critique(short_checklist(response()), deny_after=1)


async def test_legacy_profile_never_reasks_and_request_is_byte_identical():
    _, legacy, _ = await critique(response(), reask_on=False)
    _, reference, _ = await critique(response())
    assert legacy.requests[0][2] == reference.requests[0][2]
    with pytest.raises(ValueError, match="complete checklist"):
        await critique(short_checklist(response()), reask_on=False)


def test_every_critic_message_is_classified_exactly_once():
    messages = raised_messages(SRC / "research" / "critique.py", "_check_proposal") | (
        raised_messages(SRC / "research" / "models.py", "SearchPlanReview")
    )
    assert {CHECKLIST, REFERENCES, DUPLICATE} <= messages
    # ADR-060: the v4 notes extend the v2/v3 notes with the answer-bound messages.
    assert messages == set(module.CRITIC_NOTES_V4) | module.CRITIC_TERMINAL
    assert set(module.CRITIC_NOTES) <= set(module.CRITIC_NOTES_V4)
    assert not set(module.CRITIC_NOTES_V4) & module.CRITIC_TERMINAL
    for notes in (module.CRITIC_NOTES, module.CRITIC_NOTES_V4):
        for message, (category, note) in notes.items():
            assert message not in note and category.startswith("CRITIC_")


# --- review B1: a schema-rejected first answer still has a status and findings ---


async def test_status_toward_pass_after_a_schema_rejection_is_caught():
    first = response(issues=[issue(explanation="")])  # schema: blank explanation
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=[]))


async def test_unreadable_severity_after_a_schema_rejection_is_terminal():
    first = response(issues=[issue(severity="HIGH")])
    with pytest.raises(ValueError, match="invalid structured semantic output"):
        _, provider, _ = await critique(first, response(status="PASS", issues=[]))


# --- second review BLOCKING: a readable status is always guarded ---


@pytest.mark.parametrize("missing", [{}, {"issues": None}])
async def test_blocked_status_without_issues_cannot_become_pass(missing):
    first = {k: v for k, v in response(status="BLOCKED").items() if k != "issues"} | missing
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=[]))


async def test_unreadable_issues_with_readable_status_forbid_pass():
    first = response(status="REVISE") | {"issues": "not a list"}
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=[]))
    review, provider, _ = await critique(first, response(status="REVISE", issues=[issue()]))
    assert len(provider.requests) == 2 and review.status == "REVISE"


async def test_missing_status_with_readable_material_issue_forbids_pass():
    first = {k: v for k, v in response(issues=[issue()]).items() if k != "status"}
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=[]))


# --- status rule (option B): the guard compares with the first answer's effective status ---


async def test_retry_pass_on_a_warning_only_first_answer_is_accepted():
    first = short_checklist(response(issues=[issue(severity="WARNING")]))
    review, provider, _ = await critique(
        first, response(status="PASS", issues=[issue(severity="WARNING")])
    )
    assert len(provider.requests) == 2 and review.status == "PASS"
    assert [i.severity for i in review.issues] == ["WARNING"]


async def test_retry_pass_on_a_first_answer_with_a_material_issue_is_caught():
    issues = [issue("i1", "WARNING"), issue("i2")]
    first = short_checklist(response(issues=issues))
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=issues))


@pytest.mark.parametrize("unreadable", [{"issues": "not a list"}, {"issues": None}])
async def test_retry_pass_on_a_first_answer_with_unreadable_issues_is_caught(unreadable):
    first = short_checklist(response()) | unreadable
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="PASS", issues=[]))
