"""ADR-060 review findings F1-F3 (independent review of run 10 changes)."""

import pytest

from novelty_harness.research.critique import _keep_cited, _cited_facts, _keep_v4, _v4_facts
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError
from tests.fixtures.step_reask import Cut
from tests.unit.research.test_critic_truncation_retry import critique as cut_critique
from tests.unit.research.test_critic_v4_bounds import critique, issue, response, warnings


def facts(**data):
    return _v4_facts({"status": "REVISE", **data})


# F1: an unreadable first answer may not reach PASS through the code-derived status.


async def test_f1_unread_counts_retry_revise_without_material_is_refused():
    first = response(status="REVISE", issues=warnings(1))
    del first["unlisted_material_count"], first["unlisted_warning_count"]
    with pytest.raises(reask.StepVerdictChanged):
        await critique(first, response(status="REVISE", issues=warnings(1)))


def test_f1_guard_refuses_a_derived_pass_and_a_settable_aside_material():
    first = facts(issues=[issue(severity="WARNING")])  # counts unread
    with pytest.raises(reask.StepVerdictChanged):
        _keep_v4(first, facts(issues=[issue(severity="WARNING")], **_zero()))
    # An uncited MATERIAL issue with a family might be set aside: not enough.
    aside = issue(evidence_family="PATENT", mcu_id="mcu_control")
    with pytest.raises(reask.StepVerdictChanged):
        _keep_v4(first, facts(issues=[aside, issue(severity="WARNING")], **_zero()))
    # A MATERIAL issue that can never be set aside, or an unlisted one, keeps REVISE.
    _keep_v4(first, facts(issues=[issue(), issue(severity="WARNING")], **_zero()))
    _keep_v4(
        first,
        facts(
            issues=[issue(severity="WARNING")],
            unlisted_material_count=1,
            unlisted_warning_count=0,
        ),
    )


def test_f1_v3_guard_refuses_a_derived_pass_after_an_unread_status():
    first = _cited_facts({"issues": [issue(severity="WARNING")]})  # status unread
    after = _cited_facts({"status": "REVISE", "issues": [issue(severity="WARNING")]})
    with pytest.raises(reask.StepVerdictChanged):
        _keep_cited(first, after)
    # Readable first answers keep the v3 behaviour.
    readable = _cited_facts({"status": "REVISE", "issues": [issue(severity="WARNING")]})
    _keep_cited(readable, after)


def _zero():
    return {"unlisted_material_count": 0, "unlisted_warning_count": 0}


# F2: a prefix whose issue list was cut never shows PASS.


async def test_f2_cut_issue_list_after_counts_does_not_show_pass():
    text = (
        '{"prompt_version":"search-critic-v4","status":"PASS",'
        '"unlisted_material_count":0,"unlisted_warning_count":0,"issues":[{"issue_id":"a","sev'
    )
    with pytest.raises(reask.StepVerdictChanged):
        await cut_critique(Cut(text), response(status="PASS"))


async def test_f2_complete_issue_list_with_counts_still_shows_pass():
    text = (
        '{"prompt_version":"search-critic-v4","status":"PASS","issues":[],'
        '"unlisted_material_count":0,"unlisted_warning_count":0,"checked_categories":["Q'
    )
    review, _, _ = await cut_critique(Cut(text), response(status="PASS"))
    assert review.status == "PASS"
