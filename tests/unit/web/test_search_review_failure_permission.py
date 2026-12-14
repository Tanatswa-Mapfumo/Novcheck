"""ADR-062: the owner's per-run permission to record a failed search-plan review and go on.

Default off; carried by the kit (flag + approval-record field matched exactly) into the
job through the derived overlay; accepted only on a marked reference-profile live smoke
run; recorded in run-settings.json and summary.json.
"""

import json

import pytest

from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
from novelty_harness.research.review_failure import record_review_failure
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings, read_private_settings
from tests.unit.web.test_live_smoke_kit import (
    BASE_TEXT,
    SECRETS,
    SMOKE,
    approval,
    by_name,
    live_smoke,
    namespace,
    private,
)
from tests.unit.web.test_reference_composition import _phase6_composition

PERMISSION = "owner-run-11"
KEY = "NOVCHECK_ALPHA_SEARCH_REVIEW_FAILURE_PERMISSION"


def _settings(**extra):
    return AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "max_model_calls": 33,
            "max_report_calls": 0,
            **extra,
        }
    )


def test_permission_is_off_by_default_and_only_for_a_marked_reference_smoke_run():
    assert AlphaSettings(**SECRETS, _env_file=None).search_review_failure_permission is None
    accepted = AlphaSettings(**SMOKE, search_review_failure_permission=PERMISSION, _env_file=None)
    assert accepted.search_review_failure_permission == PERMISSION
    with pytest.raises(ValueError):
        AlphaSettings(
            **{**SMOKE, "live_smoke_run": False},
            search_review_failure_permission=PERMISSION,
            _env_file=None,
        )
    with pytest.raises(ValueError):
        AlphaSettings(
            **{**SMOKE, "execution_profile": "legacy-v1"},
            search_review_failure_permission=PERMISSION,
            _env_file=None,
        )
    with pytest.raises(ValueError):
        AlphaSettings(**SMOKE, search_review_failure_permission="Not Valid", _env_file=None)


def test_kit_carries_the_permission_through_the_overlay(tmp_path):
    values = live_smoke.overrides(33, 5400, search_review_failure_permission=PERMISSION)
    assert values[KEY] == PERMISSION
    assert KEY not in live_smoke.overrides(33, 5400)
    with pytest.raises(ValueError):
        live_smoke.overrides(33, 5400, search_review_failure_permission="Not Valid")
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    live_smoke.write_smoke_overlay(base, overlay, values)
    assert read_private_settings(overlay).search_review_failure_permission == PERMISSION
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert read_private_settings(plain).search_review_failure_permission is None


def test_approval_record_must_name_the_permission_exactly():
    check = live_smoke.validate_approval
    named = approval(search_review_failure_permission=PERMISSION)
    assert (
        check(
            named,
            cap=33,
            deadline=5400,
            prior_calls=136,
            search_review_failure_permission=PERMISSION,
        )
        == []
    )
    # A record without the field cannot run with the permission ...
    assert check(
        approval(),
        cap=33,
        deadline=5400,
        prior_calls=136,
        search_review_failure_permission=PERMISSION,
    )
    # ... a record with it cannot run without the same flag ...
    assert check(named, cap=33, deadline=5400, prior_calls=136)
    # ... and a different identity does not match.
    assert check(
        approval(search_review_failure_permission="owner-run-12"),
        cap=33,
        deadline=5400,
        prior_calls=136,
        search_review_failure_permission=PERMISSION,
    )


def test_preflight_reports_the_permission_and_refuses_an_invalid_one(tmp_path):
    checks, facts = live_smoke.preflight(
        namespace(tmp_path, search_review_failure_permission=PERMISSION)
    )
    assert by_name(checks)["search_review_failure_permission"].ok
    assert facts["effective_overlay"][KEY] == PERMISSION
    checks, facts = live_smoke.preflight(
        namespace(tmp_path, search_review_failure_permission="Not Valid")
    )
    assert not by_name(checks)["search_review_failure_permission"].ok
    assert KEY not in facts["effective_overlay"]
    checks, facts = live_smoke.preflight(namespace(tmp_path))
    assert "search_review_failure_permission" not in by_name(checks)
    assert KEY not in facts["effective_overlay"]


def test_parse_defaults_to_no_permission():
    assert live_smoke.parse(["--dry-run"]).search_review_failure_permission is None
    parsed = live_smoke.parse(["--dry-run", "--search-review-failure-permission", PERMISSION])
    assert parsed.search_review_failure_permission == PERMISSION


async def _failed_review_job(tmp_path):
    from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
    from novelty_harness.research.review_failure import record_review_failure
    from tests.unit.research.test_strategist import build

    plan, _ = await build()
    issues = tuple(
        SearchPlanIssue(
            issue_id=issue_id,
            category="TERMINOLOGY_GAP",
            severity="MATERIAL",
            explanation="Synonyms are missing",
        )
        for issue_id in ("m1", "m2")
    )
    reviews = tuple(
        SearchPlanReview(
            review_id=f"r{i}",
            plan_hash=plan.content_hash(),
            status="BLOCKED" if i == 2 else "REVISE",
            issues=issues,
            critic_prompt_version="search-critic-v4",
        )
        for i in range(3)
    )
    failure = record_review_failure(plan, reviews, max_revisions=2, permission_id=PERMISSION)
    assert failure is not None
    job = tmp_path / "job"
    phase3 = job / "runs" / plan.assessment_id / "phase3"
    phase3.mkdir(parents=True)
    (job / "status.json").write_text(json.dumps({"state": "succeeded", "stage": "done"}))
    (job / "run-settings.json").write_text(
        json.dumps({"search_review_failure_permission": PERMISSION})
    )
    (phase3 / "search_plan.json").write_text(plan.model_dump_json())
    (phase3 / "search_plan_review_failure.json").write_text(failure.model_dump_json())
    return job, plan, failure


def test_summary_without_a_failure_says_nothing(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "status.json").write_text(json.dumps({"state": "succeeded", "stage": "done"}))
    plain = live_smoke.summarize_job(job)
    assert "search_review_failure_permission" not in plain
    assert "search_plan_review_failed" not in plain


@pytest.mark.asyncio
async def test_summary_records_the_permission_and_a_bound_failed_review(tmp_path):
    job, plan, failure = await _failed_review_job(tmp_path)
    summary = live_smoke.summarize_job(job)
    assert summary["search_review_failure_permission"] == PERMISSION
    assert "phase6_max_sources_per_mcu" not in summary
    assert summary["search_plan_review_failed"] is True
    recorded = summary["search_plan_review_failure"]
    assert recorded["open_material_issue_ids"] == ["m1", "m2"]
    assert recorded["permission_id"] == PERMISSION
    assert recorded["plan_hash"] == plan.content_hash() == failure.plan_hash


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["schema", "plan", "permission", "missing_plan", "two"])
async def test_summary_fails_loudly_on_an_unbound_failure_record(tmp_path, damage):
    """F4: the kit never summarizes a record it has not checked."""
    job, plan, failure = await _failed_review_job(tmp_path)
    phase3 = job / "runs" / plan.assessment_id / "phase3"
    record = phase3 / "search_plan_review_failure.json"
    if damage == "schema":
        data = json.loads(record.read_text())
        data["plan_reviewed"] = True
        record.write_text(json.dumps(data))
    elif damage == "plan":
        changed = plan.model_copy(update={"assessment_id": "asm_other"})
        (phase3 / "search_plan.json").write_text(changed.model_dump_json())
    elif damage == "permission":
        (job / "run-settings.json").write_text(
            json.dumps({"search_review_failure_permission": "another-run"})
        )
    elif damage == "missing_plan":
        (phase3 / "search_plan.json").rename(phase3 / "search_plan.moved")
    else:
        other = job / "runs" / "asm_second" / "phase3"
        other.mkdir(parents=True)
        (other / "search_plan_review_failure.json").write_text(record.read_text())
    with pytest.raises(live_smoke.SummaryError, match="search-plan review failure"):
        live_smoke.summarize_job(job)


@pytest.mark.asyncio
async def test_without_permission_no_run_settings_and_phase3_keeps_blocked_a_stop(
    tmp_path, monkeypatch
):
    call = await _phase6_composition(tmp_path, monkeypatch, _settings())
    assert call["research"].review_failure_permission is None
    assert not (tmp_path / "run-settings.json").exists()


@pytest.mark.asyncio
async def test_permission_reaches_phase3_and_the_job_record(tmp_path, monkeypatch):
    settings = _settings(live_smoke_run=True, search_review_failure_permission=PERMISSION)
    call = await _phase6_composition(tmp_path, monkeypatch, settings)
    assert call["research"].review_failure_permission == PERMISSION
    assert call["research"].max_revisions == 2  # the two revision rounds are unchanged
    assert json.loads((tmp_path / "run-settings.json").read_text()) == {
        "search_review_failure_permission": PERMISSION,
        "search_review_failure_permission_source": (
            "live-smoke per-run owner permission (ADR-062)"
        ),
    }
    assert call["adaptive_research"].budget_limits.max_retrieved_documents == 12
    assert call["adaptive_research"].budget_limits.max_provider_calls == 24


@pytest.mark.asyncio
async def test_both_per_run_settings_keep_the_adr059_keys_first(tmp_path, monkeypatch):
    settings = _settings(
        live_smoke_run=True,
        phase6_max_sources_per_mcu=1,
        search_review_failure_permission=PERMISSION,
    )
    await _phase6_composition(tmp_path, monkeypatch, settings)
    recorded = json.loads((tmp_path / "run-settings.json").read_text())
    assert list(recorded) == [
        "phase6_max_sources_per_mcu",
        "phase6_default_max_sources_per_mcu",
        "source",
        "search_review_failure_permission",
        "search_review_failure_permission_source",
    ]


class _Context:
    def __init__(self, plan):
        self.manifest = type("M", (), {"research_plan": plan})()


class _Repository:
    def __init__(self, plan):
        self.plan = plan
        self.calls = []

    def load_phase7_context(self, assessment_id, *, context_id):
        self.calls.append((assessment_id, context_id))
        return _Context(self.plan)


async def _failure_on_disk(tmp_path):
    from tests.unit.research.test_strategist import build

    plan, _ = await build()
    issue = SearchPlanIssue(
        issue_id="m1", category="TERMINOLOGY_GAP", severity="MATERIAL", explanation="Missing"
    )
    reviews = tuple(
        SearchPlanReview(
            review_id=f"r{i}",
            plan_hash=plan.content_hash(),
            status="BLOCKED" if i == 2 else "REVISE",
            issues=(issue,),
            critic_prompt_version="search-critic-v4",
        )
        for i in range(3)
    )
    failure = record_review_failure(plan, reviews, max_revisions=2, permission_id=PERMISSION)
    assert failure is not None
    (tmp_path / "phase3").mkdir()
    (tmp_path / "phase3" / "search_plan_review_failure.json").write_text(failure.model_dump_json())
    return plan, failure


@pytest.mark.asyncio
async def test_export_binds_the_record_to_the_sealed_plan_and_permission(tmp_path):
    assert (
        assessment.bound_review_failure(
            tmp_path,
            _Repository(None),  # type: ignore[arg-type]
            assessment_id="asm_research",
            assessment_context_id="ctx",
            permission_id=None,
        )
        is None
    )
    plan, failure = await _failure_on_disk(tmp_path)
    repository = _Repository(plan)
    bound = assessment.bound_review_failure(
        tmp_path,
        repository,  # type: ignore[arg-type]
        assessment_id="asm_research",
        assessment_context_id="ctx",
        permission_id=PERMISSION,
    )
    assert bound == failure and repository.calls == [("asm_research", "ctx")]
    notice = assessment.review_failure_notice(failure)
    assert notice.permission_id == PERMISSION
    assert [i.issue_id for i in notice.open_material_issues] == ["m1"]
    for permission, sealed in (
        (None, plan),
        ("owner-run-12", plan),
        (PERMISSION, plan.model_copy(update={"intents": plan.intents[:-1]})),
        (PERMISSION, None),
    ):
        with pytest.raises(ValueError, match="does not bind"):
            assessment.bound_review_failure(
                tmp_path,
                _Repository(sealed),  # type: ignore[arg-type]
                assessment_id="asm_research",
                assessment_context_id="ctx",
                permission_id=permission,
            )


def test_job_store_and_server_accept_the_failure_record_format():
    from novelty_harness.web.jobs import REPORT_FORMATS, REQUIRED_FORMATS

    assert assessment.REVIEW_FAILURE_FORMAT in REPORT_FORMATS
    assert assessment.REVIEW_FAILURE_FORMAT not in REQUIRED_FORMATS
