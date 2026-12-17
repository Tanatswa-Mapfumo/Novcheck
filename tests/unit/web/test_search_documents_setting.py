"""ADR-068: per-run search documents and page floor, owner-approved, live smoke only."""

import json

import pytest
from pydantic import ValidationError

from novelty_harness.web.config import AlphaSettings, read_private_settings
from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import (
    BASE_TEXT,
    SECRETS,
    SMOKE,
    approval,
    by_name,
    namespace,
    private,
)
from tests.unit.web.test_reference_composition import _phase6_composition

KEYS = ("NOVCHECK_ALPHA_SEARCH_MAX_DOCUMENTS", "NOVCHECK_ALPHA_SEARCH_PAGE_FLOOR")


def test_absent_by_default_and_overrides_are_unchanged():
    settings = AlphaSettings(**SECRETS, _env_file=None)
    assert settings.search_max_documents is None and settings.search_page_floor is None
    assert settings.max_documents == 12 and settings.max_provider_calls == 24
    assert not set(KEYS) & set(live_smoke.overrides(33, 5400))
    args = live_smoke.parse(["--dry-run"])
    assert args.search_max_documents is None and args.search_page_floor is None


@pytest.mark.parametrize(("documents", "floor"), [(36, 3), (13, 2), (24, 3)])
def test_a_marked_reference_run_may_set_both(documents, floor):
    settings = AlphaSettings(
        **SMOKE, search_max_documents=documents, search_page_floor=floor, _env_file=None
    )
    assert (settings.search_max_documents, settings.search_page_floor) == (documents, floor)
    live_smoke.validate_search_documents(documents, floor)


@pytest.mark.parametrize(
    ("documents", "floor"),
    [(37, 3), (12, 3), (36, 4), (36, 1), (36, None), (None, 3)],
)
def test_out_of_range_or_unpaired_values_are_refused(documents, floor):
    with pytest.raises(ValidationError):
        AlphaSettings(
            **SMOKE, search_max_documents=documents, search_page_floor=floor, _env_file=None
        )
    with pytest.raises(ValueError):
        live_smoke.validate_search_documents(documents, floor)
    with pytest.raises(ValueError):
        live_smoke.overrides(33, 5400, search_max_documents=documents, search_page_floor=floor)


def test_refused_on_legacy_or_unmarked_configs():
    for base in ({**SMOKE, "execution_profile": "legacy-v1"}, {**SMOKE, "live_smoke_run": False}):
        with pytest.raises(ValidationError, match="marked reference-profile"):
            AlphaSettings(**base, search_max_documents=36, search_page_floor=3, _env_file=None)


def test_kit_carries_both_through_the_overlay(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    values = live_smoke.overrides(33, 5400, search_max_documents=36, search_page_floor=3)
    assert [values[key] for key in KEYS] == ["36", "3"]
    live_smoke.write_smoke_overlay(base, overlay, values)
    settings = read_private_settings(overlay)
    assert (settings.search_max_documents, settings.search_page_floor) == (36, 3)
    args = live_smoke.parse(
        ["--dry-run", "--search-max-documents", "36", "--search-page-floor", "3"]
    )
    assert (args.search_max_documents, args.search_page_floor) == (36, 3)
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert "SEARCH_MAX_DOCUMENTS" not in plain.read_text()


def test_approval_record_must_name_exactly_the_requested_values():
    check = live_smoke.validate_approval
    record = approval(search_max_documents=36, search_page_floor=3)
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(record, **run, search_max_documents=36, search_page_floor=3) == []
    assert check(record, **run)  # approved values cannot run without the flags
    assert check(approval(), **run, search_max_documents=36, search_page_floor=3)
    assert check(record, **run, search_max_documents=24, search_page_floor=3)
    assert check(record, **run, search_max_documents=36, search_page_floor=2)
    assert check(approval(), **run) == []
    # A float or bool that compares equal is not the approved integer.
    assert check(
        approval(search_max_documents=36.0, search_page_floor=3),
        **run,
        search_max_documents=36,
        search_page_floor=3,
    )


def test_preflight_reports_the_values_and_rejects_bad_ones(tmp_path):
    checks, facts = live_smoke.preflight(
        namespace(tmp_path, search_max_documents=36, search_page_floor=3)
    )
    assert by_name(checks)["search_documents"].ok
    assert [facts["effective_overlay"][key] for key in KEYS] == ["36", "3"]
    checks, facts = live_smoke.preflight(
        namespace(tmp_path, search_max_documents=48, search_page_floor=3)
    )
    assert not by_name(checks)["search_documents"].ok
    assert not set(KEYS) & set(facts["effective_overlay"])
    checks, facts = live_smoke.preflight(namespace(tmp_path))
    assert "search_documents" not in by_name(checks)


def test_job_summary_records_the_values_only_when_set(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "status.json").write_text(json.dumps({"state": "succeeded"}))
    assert "search_max_documents" not in live_smoke.summarize_job(job)
    (job / "run-settings.json").write_text(
        json.dumps({"search_max_documents": 36, "search_page_floor": 3})
    )
    summary = live_smoke.summarize_job(job)
    assert (summary["search_max_documents"], summary["search_page_floor"]) == (36, 3)


def _settings(**extra):
    return AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "live_smoke_run": True,
            "max_model_calls": 33,
            "max_report_calls": 0,
            **extra,
        }
    )


@pytest.mark.asyncio
async def test_per_run_documents_reach_phase4_and_the_job_record(tmp_path, monkeypatch):
    settings = _settings(search_max_documents=36, search_page_floor=3)
    call = await _phase6_composition(tmp_path, monkeypatch, settings)
    research = call["adaptive_research"]
    assert research.budget_limits.max_retrieved_documents == 36
    assert research.budget_limits.max_provider_calls == 24
    assert research.initial_scheduling == "unit-round-robin-v2"
    assert research.initial_page_floor == 3
    assert json.loads((tmp_path / "run-settings.json").read_text()) == {
        "search_max_documents": 36,
        "search_default_max_documents": 12,
        "search_page_floor": 3,
        "search_scheduling": "unit-round-robin-v2",
        "search_documents_source": "live-smoke per-run owner approval (ADR-068)",
    }


@pytest.mark.asyncio
async def test_without_the_setting_the_reference_run_keeps_12_documents_and_v1(
    tmp_path, monkeypatch
):
    call = await _phase6_composition(tmp_path, monkeypatch, _settings())
    research = call["adaptive_research"]
    assert research.budget_limits.max_retrieved_documents == 12
    assert research.initial_scheduling == "unit-round-robin-v1"
    assert research.initial_page_floor is None
    assert not (tmp_path / "run-settings.json").exists()
