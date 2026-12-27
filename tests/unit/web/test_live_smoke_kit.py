"""Offline: live smoke pre-flight refusal and bounded deadline override. No network."""

import argparse
import json
from datetime import UTC, datetime

import pytest

from novelty_harness.web.config import AlphaSettings, read_private_settings
from scripts import live_smoke
from tests.fixtures.reference_alpha_transport import small_reference_recording

SECRETS = {"DEEPSEEK_API_KEY": "recorded-only-key", "password": "recorded-only-password"}


def test_kit_uses_the_recorded_reference_idea():
    assert live_smoke.REFERENCE_IDEA == small_reference_recording()[0]


@pytest.mark.parametrize(("cap", "deadline"), [(0, 5400), (101, 5400), (60, 1799), (60, 5401)])
def test_run_bounds_refuse_raised_cap_or_unbounded_deadline(cap, deadline):
    with pytest.raises(ValueError):
        live_smoke.validate_run_bounds(cap, deadline)


def test_run_bounds_accept_approved_values():
    live_smoke.validate_run_bounds(33, 5400)
    live_smoke.validate_run_bounds(60, 5400)  # ADR-054
    live_smoke.validate_run_bounds(75, 5400)  # ADR-106
    live_smoke.validate_run_bounds(100, 5400)  # ADR-109 (proposed)
    live_smoke.validate_run_bounds(1, 1800)
    from novelty_harness.web.config import LIVE_SMOKE_MAX_MODEL_CALLS as SETTINGS_CAP

    assert live_smoke.HARD_CALL_CAP == SETTINGS_CAP == 100  # kit and settings agree
    assert live_smoke.parse(["--dry-run"]).cap == 60  # the default is unchanged


@pytest.mark.parametrize("cap", [75, 100])
def test_an_overlay_at_75_or_100_calls_reaches_the_settings(tmp_path, cap):
    from novelty_harness.web.config import read_private_settings

    tmp_path.chmod(0o700)
    base = tmp_path / "alpha.env"
    base.write_text("DEEPSEEK_API_KEY=" + "k" * 24 + "\nNOVCHECK_ALPHA_PASSWORD=" + "p" * 24 + "\n")
    base.chmod(0o600)
    derived = tmp_path / "derived.env"
    live_smoke.write_smoke_overlay(base, derived, live_smoke.overrides(cap, 5400))
    settings = read_private_settings(derived)
    assert settings.max_model_calls == cap and settings.deadline_seconds == 5400


def test_web_default_deadline_is_unchanged_and_ordinary_configs_stay_capped():
    assert AlphaSettings(**SECRETS, _env_file=None).deadline_seconds == 1800
    with pytest.raises(ValueError):
        AlphaSettings(**SECRETS, deadline_seconds=1801, _env_file=None)
    with pytest.raises(ValueError):  # marker alone is not enough: legacy profile
        AlphaSettings(**SECRETS, deadline_seconds=5400, live_smoke_run=True, _env_file=None)
    AlphaSettings(  # top of the proposed live smoke cap (ADR-109)
        **SECRETS,
        deadline_seconds=5400,
        live_smoke_run=True,
        execution_profile=live_smoke.PROFILE,
        max_model_calls=100,  # ADR-109 (proposed)
        _env_file=None,
    )
    with pytest.raises(ValueError):  # reference profile but cap above 100
        AlphaSettings(
            **SECRETS,
            deadline_seconds=5400,
            live_smoke_run=True,
            execution_profile=live_smoke.PROFILE,
            max_model_calls=101,
            _env_file=None,
        )
    for marked, profile in ((False, live_smoke.PROFILE), (True, "legacy-v1")):
        with pytest.raises(ValueError):  # 61 to 100 only on a marked reference live smoke run
            AlphaSettings(
                **SECRETS,
                live_smoke_run=marked,
                execution_profile=profile,
                max_model_calls=61,
                _env_file=None,
            )
    with pytest.raises(ValueError):  # never above 90 minutes
        AlphaSettings(
            **SECRETS,
            deadline_seconds=5401,
            live_smoke_run=True,
            execution_profile=live_smoke.PROFILE,
            max_model_calls=33,
            _env_file=None,
        )


def private(path, text):
    path.write_text(text)
    path.chmod(0o600)
    return path


BASE_TEXT = (
    "DEEPSEEK_API_KEY=recorded-only-key\nNOVCHECK_ALPHA_PASSWORD=recorded-only-password\n"
    "NOVCHECK_ALPHA_MAX_MODEL_CALLS=40\nNOVCHECK_ALPHA_DEADLINE_SECONDS=1800\n"
)


def test_smoke_overlay_holds_no_secret_and_reads_key_from_base(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    live_smoke.write_smoke_overlay(base, overlay, live_smoke.overrides(33, 5400))
    text = overlay.read_text()
    assert "recorded-only" not in text and "API_KEY" not in text and "PASSWORD" not in text
    assert overlay.stat().st_mode & 0o777 == 0o600
    settings = read_private_settings(overlay)
    assert settings.api_key.get_secret_value() == "recorded-only-key"
    assert settings.execution_profile == live_smoke.PROFILE
    assert (settings.max_model_calls, settings.deadline_seconds) == (33, 5400)
    assert (settings.max_report_calls, settings.max_output_tokens) == (0, 32768)
    assert settings.live_smoke_run and settings.model == "deepseek-v4-pro"
    assert settings.data_dir == base.parent / "data"
    assert read_private_settings(base).deadline_seconds == 1800  # original untouched
    assert base.read_text() == BASE_TEXT


@pytest.mark.parametrize(
    "extra",
    [
        "DEEPSEEK_API_KEY=other\n",
        "NOVCHECK_ALPHA_PASSWORD=another-password\n",
        "NOVCHECK_ALPHA_DATA_DIR=/tmp/elsewhere\n",
    ],
)
def test_overlay_may_not_carry_secrets_or_relocate_data(tmp_path, extra):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = private(
        tmp_path / "overlay.env",
        f"NOVCHECK_ALPHA_BASE_CONFIG={base}\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\n" + extra,
    )
    with pytest.raises(ValueError):
        read_private_settings(overlay)


def test_overlay_is_only_for_marked_smoke_runs_and_never_chains(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    unmarked = private(tmp_path / "unmarked.env", f"NOVCHECK_ALPHA_BASE_CONFIG={base}\n")
    with pytest.raises(ValueError):
        read_private_settings(unmarked)
    first = private(
        tmp_path / "first.env",
        f"NOVCHECK_ALPHA_BASE_CONFIG={base}\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\n",
    )
    chained = private(
        tmp_path / "chained.env",
        f"NOVCHECK_ALPHA_BASE_CONFIG={first}\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\n",
    )
    with pytest.raises(ValueError):
        read_private_settings(chained)
    public_base = tmp_path / "public.env"
    public_base.write_text(BASE_TEXT)
    public_base.chmod(0o644)
    via_public = private(
        tmp_path / "via-public.env",
        f"NOVCHECK_ALPHA_BASE_CONFIG={public_base}\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\n",
    )
    with pytest.raises(ValueError):
        read_private_settings(via_public)


def write_ledger(jobs, counts):
    for index, count in enumerate(counts):
        job = jobs / f"{index:032x}"
        job.mkdir(parents=True)
        (job / "model-attempts.jsonl").write_text("{}\n" * count)
        (job / "status.json").write_text(json.dumps({"state": "failed"}))


def namespace(tmp_path, **changes):
    values = {
        "config": tmp_path / "alpha.env",
        "evidence_root": tmp_path / "evidence",
        "cap": 33,
        "deadline_seconds": 5400,
        "approval_record": None,
        "assumed_input_tokens_per_call": 140_000,
        "price_input_per_mtok": None,
        "price_output_per_mtok": None,
        "max_spend": None,
        "overall_cap": live_smoke.OVERALL_CALL_CAP,
        "native_guard_dir": None,
        "phase6_max_sources_per_mcu": None,
        "search_review_failure_permission": None,
        "peak_hours_permission": None,
        "search_max_documents": None,
        "search_page_floor": None,
        "idea_file": None,
        "as_of": None,
        "stop_after_freeze": False,
        "max_targets": 8,  # ADR-113: the kit's default
        "stop_after_decomposition": False,
        "decomposition_scope": "part-scope-v1",
        "probe_full_run_cap": None,
        "dry_run": False,
        "i_approve_paid_run": True,
    }
    values.update(changes)
    return argparse.Namespace(**values)


def by_name(checks):
    return {c.name: c for c in checks}


def test_preflight_refuses_missing_config_and_exhausted_ledger(tmp_path):
    write_ledger(tmp_path / "data" / "jobs", [100, 40])
    args = namespace(tmp_path)
    checks, facts = live_smoke.preflight(args)
    names = by_name(checks)
    assert not names["credential_file_present"].ok
    assert facts["remaining_overall"] == 29 and not names["overall_ledger"].ok
    assert live_smoke.refusal(args, checks).startswith("pre-flight failed")


def test_preflight_presence_check_never_reads_and_rejects_shared_mode(tmp_path):
    config = tmp_path / "alpha.env"
    config.write_text("unreadable")
    config.chmod(0o000)  # unreadable: presence must rely on metadata only
    assert live_smoke.config_presence(config).ok
    config.chmod(0o644)
    assert not live_smoke.config_presence(config).ok


def test_refusal_requires_explicit_flag_and_approval(tmp_path):
    passing = [live_smoke.Check("x", True, "")]
    assert "--i-approve-paid-run" in live_smoke.refusal(
        namespace(tmp_path, i_approve_paid_run=False), passing
    )
    assert "--approval-record" in live_smoke.refusal(namespace(tmp_path), passing)


def approval(**changes):
    record = {
        "status": "EXPLICITLY_APPROVED",
        "input_sha256": live_smoke.REFERENCE_IDEA_SHA256,
        "execution_profile": live_smoke.PROFILE,
        "model": "deepseek-v4-pro",
        "authorized_submissions": 1,
        "automatic_resubmission": False,
        "maximum_output_tokens_per_call": 32768,
        "overall_cap": 169,
        "prior_actual_calls": 136,
        "maximum_new_calls": 33,
        "deadline_seconds": 5400,
    }
    record.update(changes)
    return record


def test_approval_must_cover_this_exact_run():
    check = live_smoke.validate_approval
    assert check(approval(), cap=33, deadline=5400, prior_calls=136) == []
    assert check(approval(maximum_new_calls=20), cap=33, deadline=5400, prior_calls=136)
    assert check(approval(deadline_seconds=1800), cap=33, deadline=5400, prior_calls=136)
    assert check(approval(), cap=33, deadline=5400, prior_calls=137)
    assert check(approval(input_sha256="0" * 64), cap=33, deadline=5400, prior_calls=136)
    assert check(approval(authorized_submissions=2), cap=33, deadline=5400, prior_calls=136)


def test_consumed_approval_is_refused(tmp_path):
    record = tmp_path / "approval.json"
    record.write_text(json.dumps(approval()))
    write_ledger(tmp_path / "data" / "jobs", [136])
    used = tmp_path / "evidence" / "20261212" / "live-smoke-01"
    used.mkdir(parents=True)
    import hashlib

    digest = hashlib.sha256(record.read_bytes()).hexdigest()
    (used / "submission-reservation.json").write_text(json.dumps({"approval_sha256": digest}))
    checks, _ = live_smoke.preflight(namespace(tmp_path, approval_record=record))
    assert "already consumed" in by_name(checks)["approval_record"].detail
    assert live_smoke.next_evidence_dir(tmp_path / "evidence", "20261212").name == "live-smoke-02"


def test_spend_ceiling_is_token_derived():
    assert live_smoke.token_bound(33, input_tokens_per_call=1000)["max_output_tokens"] == 1081344
    assert live_smoke.spend_bound(
        1, input_tokens_per_call=1_000_000, price_in=1.0, price_out=0.0
    ) == pytest.approx(1.0)


def test_peak_window_detection_covers_whole_run():
    from datetime import UTC, datetime

    saturday = datetime(2026, 12, 12, 21, 0, tzinfo=UTC)
    assert not live_smoke.peak_conflict(saturday, 5400 + 600)
    monday_late_sunday = datetime(2026, 12, 13, 23, 50, tzinfo=UTC)  # Sunday night
    assert live_smoke.peak_conflict(monday_late_sunday, 5400)  # runs into Mon 01:00
    assert live_smoke.peak_conflict(datetime(2026, 12, 14, 7, 0, tzinfo=UTC), 60)
    assert not live_smoke.peak_conflict(datetime(2026, 12, 14, 4, 30, tzinfo=UTC), 3600)


def test_running_spend_prices_unobserved_calls_worst_case_and_projects_next(tmp_path):
    worst = live_smoke.worst_call_cost(160_000, 0.66, 1.98)
    (tmp_path / "model-attempts.jsonl").write_text("{}\n" * 4)
    (tmp_path / "model-observations.jsonl").write_text(
        json.dumps({"input_tokens": 1_000_000, "output_tokens": 500_000})
        + "\n"
        + json.dumps({"input_tokens": None, "output_tokens": None})
        + "\n"
    )
    spend = live_smoke.running_spend(tmp_path, price_in=0.66, price_out=1.98, worst_call=worst)
    measured = 0.66 + 0.99
    assert spend["in_flight_calls"] == 2
    assert spend["measured_cost"] == pytest.approx(measured, abs=1e-3)
    assert spend["committed_cost_bound"] == pytest.approx(measured + 3 * worst, abs=1e-3)
    assert spend["projected_with_next_call"] == pytest.approx(measured + 4 * worst, abs=1e-3)


def test_paid_run_refuses_without_running_spend_ceiling():
    args = argparse.Namespace(i_approve_paid_run=True, approval_record=None)
    checks = [live_smoke.Check("running_spend_ceiling", False, "missing")]
    assert "running_spend_ceiling" in live_smoke.refusal(args, checks)


def test_invalid_config_error_never_contains_secret_values(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT + "NOVCHECK_ALPHA_PORT=1\n")
    with pytest.raises(ValueError) as caught:
        read_private_settings(base)
    assert "recorded-only" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_plain_config_cannot_be_a_live_smoke_run(tmp_path):
    base = private(
        tmp_path / "alpha.env",
        BASE_TEXT.replace("NOVCHECK_ALPHA_MAX_MODEL_CALLS=40\n", "")
        + "NOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\n",
    )
    with pytest.raises(ValueError):
        read_private_settings(base)


def test_overlay_rejects_mismatched_quotes(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = private(
        tmp_path / "overlay.env",
        f"NOVCHECK_ALPHA_BASE_CONFIG={base}\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN='true\"\n",
    )
    with pytest.raises(ValueError):
        read_private_settings(overlay)


def test_running_spend_prefers_the_live_per_call_journal(tmp_path):
    worst = live_smoke.worst_call_cost(160_000, 0.66, 1.98)
    (tmp_path / "model-attempts.jsonl").write_text("{}\n" * 2)
    (tmp_path / "model-usage-live.jsonl").write_text(
        json.dumps({"input_tokens": 1_000_000, "output_tokens": 0}) + "\n"
    )
    spend = live_smoke.running_spend(tmp_path, price_in=0.66, price_out=1.98, worst_call=worst)
    assert spend["observed_calls"] == 1 and spend["in_flight_calls"] == 1
    assert spend["measured_cost"] == pytest.approx(0.66, abs=1e-3)


def test_approval_must_name_the_overall_cap_in_force():
    record = {
        "status": "EXPLICITLY_APPROVED",
        "input_sha256": live_smoke.REFERENCE_IDEA_SHA256,
        "execution_profile": live_smoke.PROFILE,
        "model": live_smoke.MODEL,
        "authorized_submissions": 1,
        "automatic_resubmission": False,
        "maximum_output_tokens_per_call": live_smoke.MAX_OUTPUT_TOKENS,
        "overall_cap": 216,
        "prior_actual_calls": 141,
        "maximum_new_calls": 33,
        "deadline_seconds": 5400,
    }
    ok = live_smoke.validate_approval(
        record, cap=33, deadline=5400, prior_calls=141, overall_cap=216
    )
    assert ok == []
    assert live_smoke.validate_approval(record, cap=33, deadline=5400, prior_calls=141)
    over = live_smoke.validate_approval(
        {**record, "prior_actual_calls": 200},
        cap=33,
        deadline=5400,
        prior_calls=200,
        overall_cap=216,
    )
    assert any("exceeds overall cap" in p for p in over)


# --- Per-run Phase 6 source limit (tightening only; ADR-059) ---------------------

SMOKE = {
    **SECRETS,
    "live_smoke_run": True,
    "execution_profile": live_smoke.PROFILE,
    "max_model_calls": 45,
}


def test_phase6_source_limit_is_absent_by_default_and_overrides_are_unchanged():
    assert AlphaSettings(**SECRETS, _env_file=None).phase6_max_sources_per_mcu is None
    assert live_smoke.overrides(33, 5400) == {
        "NOVCHECK_ALPHA_MODEL": "deepseek-v4-pro",
        "NOVCHECK_ALPHA_MAX_MODEL_CALLS": "33",
        "NOVCHECK_ALPHA_MAX_OUTPUT_TOKENS": "32768",
        "NOVCHECK_ALPHA_MAX_REPORT_CALLS": "0",
        "NOVCHECK_ALPHA_EXECUTION_PROFILE": live_smoke.PROFILE,
        "NOVCHECK_ALPHA_DEADLINE_SECONDS": "5400",
        "NOVCHECK_ALPHA_LIVE_SMOKE_RUN": "true",
    }
    assert live_smoke.parse(["--dry-run"]).phase6_max_sources_per_mcu is None


@pytest.mark.parametrize("value", [1, 2, 3])
def test_phase6_source_limit_may_only_tighten_on_a_marked_reference_run(value):
    settings = AlphaSettings(**SMOKE, phase6_max_sources_per_mcu=value, _env_file=None)
    assert settings.phase6_max_sources_per_mcu == value


@pytest.mark.parametrize("value", [0, 4, -1, 12])
def test_phase6_source_limit_outside_one_to_three_is_rejected(value):
    with pytest.raises(ValueError):
        AlphaSettings(**SMOKE, phase6_max_sources_per_mcu=value, _env_file=None)
    with pytest.raises(ValueError):
        live_smoke.validate_phase6_sources(value)
    with pytest.raises(ValueError):
        live_smoke.overrides(33, 5400, phase6_max_sources_per_mcu=value)


def test_phase6_source_limit_is_refused_on_legacy_or_unmarked_configs():
    with pytest.raises(ValueError):  # legacy profile is never affected
        AlphaSettings(
            **{**SMOKE, "execution_profile": "legacy-v1"},
            phase6_max_sources_per_mcu=1,
            _env_file=None,
        )
    with pytest.raises(ValueError):  # not a marked single live smoke run
        AlphaSettings(
            **{**SMOKE, "live_smoke_run": False}, phase6_max_sources_per_mcu=1, _env_file=None
        )


def test_kit_carries_the_phase6_source_limit_through_the_overlay(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    values = live_smoke.overrides(33, 5400, phase6_max_sources_per_mcu=1)
    assert values["NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU"] == "1"
    live_smoke.write_smoke_overlay(base, overlay, values)
    settings = read_private_settings(overlay)
    assert settings.phase6_max_sources_per_mcu == 1
    assert settings.execution_profile == live_smoke.PROFILE
    assert (
        live_smoke.parse(
            ["--dry-run", "--phase6-max-sources-per-mcu", "1"]
        ).phase6_max_sources_per_mcu
        == 1
    )


def test_overlay_without_the_limit_reads_back_as_default(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    live_smoke.write_smoke_overlay(base, overlay, live_smoke.overrides(33, 5400))
    assert "PHASE6" not in overlay.read_text()
    assert read_private_settings(overlay).phase6_max_sources_per_mcu is None


def test_approval_record_must_name_exactly_the_requested_source_limit():
    check = live_smoke.validate_approval
    one = approval(phase6_max_sources_per_mcu=1)
    assert check(one, cap=33, deadline=5400, prior_calls=136, phase6_max_sources_per_mcu=1) == []
    # A record approving one source cannot run with the default, and vice versa.
    assert check(one, cap=33, deadline=5400, prior_calls=136)
    assert check(approval(), cap=33, deadline=5400, prior_calls=136, phase6_max_sources_per_mcu=1)
    assert check(
        approval(phase6_max_sources_per_mcu=2),
        cap=33,
        deadline=5400,
        prior_calls=136,
        phase6_max_sources_per_mcu=1,
    )
    assert check(approval(), cap=33, deadline=5400, prior_calls=136) == []


def test_preflight_reports_the_phase6_source_limit_and_rejects_raising_it(tmp_path):
    checks, facts = live_smoke.preflight(namespace(tmp_path, phase6_max_sources_per_mcu=1))
    assert by_name(checks)["phase6_source_limit"].ok
    assert facts["effective_overlay"]["NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU"] == "1"
    checks, facts = live_smoke.preflight(namespace(tmp_path, phase6_max_sources_per_mcu=4))
    assert not by_name(checks)["phase6_source_limit"].ok
    assert "NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU" not in facts["effective_overlay"]
    checks, facts = live_smoke.preflight(namespace(tmp_path))
    assert "phase6_source_limit" not in by_name(checks)
    assert "NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU" not in facts["effective_overlay"]


def test_job_summary_records_the_per_run_source_limit_only_when_set(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "status.json").write_text(json.dumps({"state": "succeeded"}))
    assert "phase6_max_sources_per_mcu" not in live_smoke.summarize_job(job)
    (job / "run-settings.json").write_text(json.dumps({"phase6_max_sources_per_mcu": 1}))
    assert live_smoke.summarize_job(job)["phase6_max_sources_per_mcu"] == 1


# --- One peak-hours run on the owner's recorded permission (ADR-064) -----------
# Confirmed deepseek-v4-pro prices (official DeepSeek pricing page, stored copy
# retrieved 2026-12-14T23:00Z): peak 1.32 / 3.96, off-peak 0.66 / 1.98 USD per M
# tokens (input priced as cache miss).

PEAK_ID = "owner-peak-20261215"
PEAK_IN, PEAK_OUT = 1.32, 3.96
MONDAY_PEAK = datetime(2026, 12, 14, 7, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
PEAK_RECORD = {
    "peak_hours_permission": PEAK_ID,
    "peak_price_input_per_mtok": PEAK_IN,
    "peak_price_output_per_mtok": PEAK_OUT,
    "peak_price_source": "DeepSeek pricing page, stored copy 2026-12-14T23:00Z",
}


def peak_args(tmp_path, record=None, **changes):
    write_ledger(tmp_path / "data" / "jobs", [136])
    path = None
    if record is not None:
        path = tmp_path / "approval.json"
        path.write_text(json.dumps(record))
    values = {
        "approval_record": path,
        "price_input_per_mtok": PEAK_IN,
        "price_output_per_mtok": PEAK_OUT,
        "max_spend": 20.0,
        "peak_hours_permission": PEAK_ID,
    }
    values.update(changes)
    return namespace(tmp_path, **values)


def test_peak_window_without_permission_fails_exactly_as_before(tmp_path):
    args = peak_args(tmp_path, approval(), peak_hours_permission=None)
    check = by_name(live_smoke.preflight(args, now=MONDAY_PEAK)[0])["off_peak_window"]
    assert not check.ok
    assert check.detail == "run window from 2026-12-14T07:00+00:00 must avoid peak pricing"
    assert "peak_permission_unused" not in by_name(live_smoke.preflight(args, now=SATURDAY)[0])


def test_approval_must_name_the_peak_permission_exactly_with_peak_prices():
    check = live_smoke.validate_approval
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(approval(**PEAK_RECORD), **run, peak_hours_permission=PEAK_ID) == []
    assert check(approval(), **run, peak_hours_permission=PEAK_ID)  # flag, record silent
    assert check(approval(**PEAK_RECORD), **run)  # record names it, flag absent
    assert check(approval(**PEAK_RECORD), **run, peak_hours_permission="other-id")
    no_prices = {"peak_hours_permission": PEAK_ID}
    assert any(
        "peak_price_input_per_mtok" in p
        for p in check(approval(**no_prices), **run, peak_hours_permission=PEAK_ID)
    )
    for bad in (0, -1.0, "1.32", True):
        record = approval(**{**PEAK_RECORD, "peak_price_output_per_mtok": bad})
        assert check(record, **run, peak_hours_permission=PEAK_ID)


def test_peak_run_with_wrong_prices_fails(tmp_path):
    args = peak_args(
        tmp_path, approval(**PEAK_RECORD), price_input_per_mtok=0.66, price_output_per_mtok=1.98
    )
    check = by_name(live_smoke.preflight(args, now=MONDAY_PEAK)[0])["off_peak_window"]
    assert not check.ok
    assert check.detail == "peak run must be priced at the recorded peak prices"


def test_peak_run_with_recorded_permission_and_peak_prices_passes(tmp_path):
    args = peak_args(tmp_path, approval(**PEAK_RECORD))
    checks, facts = live_smoke.preflight(args, now=MONDAY_PEAK)
    names = by_name(checks)
    assert names["off_peak_window"].ok
    assert names["off_peak_window"].detail == (
        f"peak hours permitted for this one run by {PEAK_ID}; peak prices apply"
    )
    assert names["peak_permission_unused"].ok
    assert names["approval_record"].ok, names["approval_record"].detail
    overlay = facts["effective_overlay"]
    assert overlay["NOVCHECK_ALPHA_PEAK_HOURS_PERMISSION"] == PEAK_ID
    assert overlay["NOVCHECK_ALPHA_PEAK_PRICE_INPUT_PER_MTOK"] == "1.32"
    assert overlay["NOVCHECK_ALPHA_PEAK_PRICE_OUTPUT_PER_MTOK"] == "3.96"


def test_peak_permission_missing_from_record_fails_the_window(tmp_path):
    args = peak_args(tmp_path, approval())
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["off_peak_window"].ok
    assert not by_name(checks)["approval_record"].ok


def test_peak_permission_off_peak_passes_normally(tmp_path):
    args = peak_args(tmp_path, approval(**PEAK_RECORD))
    check = by_name(live_smoke.preflight(args, now=SATURDAY)[0])["off_peak_window"]
    assert check.ok and check.detail.endswith("must avoid peak pricing")


def test_peak_permission_is_good_for_one_run_only(tmp_path):
    args = peak_args(tmp_path, approval(**PEAK_RECORD))
    earlier = tmp_path / "data" / "jobs" / f"{0:032x}"
    (earlier / "run-settings.json").write_text(json.dumps({"peak_hours_permission": PEAK_ID}))
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["peak_permission_unused"].ok
    assert live_smoke.refusal(args, checks).startswith("pre-flight failed")
    (earlier / "run-settings.json").write_text("{}")
    summary = tmp_path / "evidence" / "20261214" / "live-smoke-01" / "summary.json"
    summary.parent.mkdir(parents=True)
    summary.write_text(json.dumps({"peak_hours_permission": PEAK_ID}))
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["peak_permission_unused"].ok
    summary.write_text(json.dumps({"peak_hours_permission": "another-id"}))
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert by_name(checks)["peak_permission_unused"].ok


def test_invalid_peak_permission_id_is_refused(tmp_path):
    args = peak_args(tmp_path, approval(**PEAK_RECORD), peak_hours_permission="Not Valid")
    checks, facts = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["peak_hours_permission"].ok
    assert not by_name(checks)["off_peak_window"].ok
    assert "NOVCHECK_ALPHA_PEAK_HOURS_PERMISSION" not in facts["effective_overlay"]


def test_peak_permission_and_prices_travel_through_overlay_settings_and_summary(tmp_path):
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    values = live_smoke.overrides(
        33, 5400, peak_hours_permission=PEAK_ID, peak_prices=(PEAK_IN, PEAK_OUT)
    )
    live_smoke.write_smoke_overlay(base, overlay, values)
    settings = read_private_settings(overlay)
    assert settings.peak_hours_permission == PEAK_ID
    assert (settings.peak_price_input_per_mtok, settings.peak_price_output_per_mtok) == (
        PEAK_IN,
        PEAK_OUT,
    )
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert "PEAK" not in plain.read_text()
    assert read_private_settings(plain).peak_hours_permission is None
    with pytest.raises(ValueError):
        live_smoke.overrides(33, 5400, peak_hours_permission=PEAK_ID)  # prices required
    with pytest.raises(ValueError):  # not a marked live smoke run
        AlphaSettings(**{**SMOKE, "live_smoke_run": False}, **PEAK_SETTINGS, _env_file=None)
    with pytest.raises(ValueError):  # permission without prices
        AlphaSettings(**SMOKE, peak_hours_permission=PEAK_ID, _env_file=None)
    assert AlphaSettings(**SMOKE, **PEAK_SETTINGS, _env_file=None).peak_hours_permission
    parsed = live_smoke.parse(["--dry-run", "--peak-hours-permission", PEAK_ID])
    assert parsed.peak_hours_permission == PEAK_ID
    assert live_smoke.parse(["--dry-run"]).peak_hours_permission is None
    job = tmp_path / "job"
    job.mkdir()
    (job / "status.json").write_text(json.dumps({"state": "succeeded"}))
    assert "peak_hours_permission" not in live_smoke.summarize_job(job)
    (job / "run-settings.json").write_text(json.dumps(PEAK_SETTINGS))
    summary = live_smoke.summarize_job(job)
    assert {key: summary[key] for key in PEAK_SETTINGS} == PEAK_SETTINGS


PEAK_SETTINGS = {
    "peak_hours_permission": PEAK_ID,
    "peak_price_input_per_mtok": PEAK_IN,
    "peak_price_output_per_mtok": PEAK_OUT,
}


def test_peak_permission_is_used_up_by_a_reservation_or_copied_approval(tmp_path):
    """F1: a kit stopped before the worker wrote run-settings.json still uses the id."""
    args = peak_args(tmp_path, approval(**PEAK_RECORD))
    evidence = tmp_path / "evidence" / "20261214" / "live-smoke-01"
    evidence.mkdir(parents=True)
    reservation = evidence / "submission-reservation.json"
    reservation.write_text(
        json.dumps(
            {"state": "SUBMITTING", "effective_settings": {"peak_hours_permission": PEAK_ID}}
        )
    )
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["peak_permission_unused"].ok
    reservation.write_text(json.dumps({"state": "SUBMITTING", "effective_settings": {}}))
    assert by_name(live_smoke.preflight(args, now=MONDAY_PEAK)[0])["peak_permission_unused"].ok
    (evidence / "live-submission-approval.json").write_text(json.dumps(approval(**PEAK_RECORD)))
    checks, _ = live_smoke.preflight(args, now=MONDAY_PEAK)
    assert not by_name(checks)["peak_permission_unused"].ok


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_peak_prices_must_be_finite(bad):
    record = approval(**{**PEAK_RECORD, "peak_price_input_per_mtok": bad})
    problems = live_smoke.validate_approval(
        record, cap=33, deadline=5400, prior_calls=136, peak_hours_permission=PEAK_ID
    )
    assert any("peak_price_input_per_mtok" in p for p in problems)
    with pytest.raises(ValueError):
        AlphaSettings(
            **SMOKE, **{**PEAK_SETTINGS, "peak_price_output_per_mtok": bad}, _env_file=None
        )


# ADR-104: --idea-file runs another idea; only its hash, size and date are recorded.
IDEA = "A detailed idea.\nPart A (a passive-infrared sensor) reports motion to part B.\n"


def idea_args(tmp_path, text=IDEA, as_of="2026-12-20", **changes):
    path = tmp_path / "idea.txt"
    path.write_bytes(text.encode())
    return namespace(tmp_path, idea_file=path, as_of=as_of, **changes)


def test_no_idea_file_keeps_the_reference_idea():
    assert live_smoke.load_idea(None, None) == (
        live_smoke.REFERENCE_IDEA,
        live_smoke.REFERENCE_IDEA_SHA256,
        live_smoke.REFERENCE_AS_OF,
    )
    with pytest.raises(ValueError, match="only for --idea-file"):
        live_smoke.load_idea(None, "2026-12-20")


def test_idea_file_is_read_exactly_with_its_hash(tmp_path):
    import hashlib

    path = tmp_path / "idea.txt"
    path.write_bytes(IDEA.encode())
    text, digest, as_of = live_smoke.load_idea(path, "2026-12-20")
    assert text == IDEA and as_of == "2026-12-20"
    assert digest == hashlib.sha256(IDEA.encode()).hexdigest()


@pytest.mark.parametrize(
    ("text", "as_of", "message"),
    [
        (IDEA, None, "needs --as-of"),
        ("  \n", "2026-12-20", "empty"),
        ("x" * 32001, "2026-12-20", "over 32000 bytes"),
        (IDEA, "2999-01-01", "future"),
    ],
)
def test_bad_idea_file_or_date_is_refused(tmp_path, text, as_of, message):
    path = tmp_path / "idea.txt"
    path.write_bytes(text.encode())
    with pytest.raises(ValueError, match=message):
        live_smoke.load_idea(path, as_of)


def test_approval_must_name_the_idea_file_hash_and_date(tmp_path):
    import hashlib

    digest = hashlib.sha256(IDEA.encode()).hexdigest()
    check = live_smoke.validate_approval
    ok = approval(input_sha256=digest, as_of="2026-12-20")
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(ok, **run, input_sha256=digest, as_of="2026-12-20") == []
    assert check(approval(as_of="2026-12-20"), **run, input_sha256=digest, as_of="2026-12-20")
    assert check(ok, **run, input_sha256=digest, as_of="2026-12-21")
    assert check(approval(input_sha256=digest), **run, input_sha256=digest, as_of="2026-12-20")
    # The reference record still passes only without an idea file.
    assert check(approval(), **run) == []
    assert check(approval(), **run, input_sha256=digest, as_of="2026-12-20")


def test_preflight_records_only_the_idea_hash_size_and_date(tmp_path):
    args = idea_args(tmp_path)
    checks, facts = live_smoke.preflight(args)
    names = by_name(checks)
    assert names["idea_file"].ok and "reference_idea" not in names
    assert facts["idea_bytes"] == len(IDEA.encode()) and facts["as_of"] == "2026-12-20"
    dumped = json.dumps(facts, default=str) + json.dumps([c.detail for c in checks])
    assert "passive-infrared" not in dumped


def test_preflight_refuses_an_unreadable_or_undated_idea_file(tmp_path):
    checks, _ = live_smoke.preflight(idea_args(tmp_path, as_of=None))
    assert not by_name(checks)["idea_file"].ok
    missing = namespace(tmp_path, idea_file=tmp_path / "absent.txt", as_of="2026-12-20")
    checks, _ = live_smoke.preflight(missing)
    assert not by_name(checks)["idea_file"].ok
    assert live_smoke.refusal(missing, checks).startswith("pre-flight failed")


@pytest.mark.parametrize("as_of", ["20261220", "2026-W51-7"])
def test_non_canonical_as_of_is_refused(tmp_path, as_of):
    path = tmp_path / "idea.txt"
    path.write_bytes(IDEA.encode())
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        live_smoke.load_idea(path, as_of)


def test_a_record_naming_another_date_cannot_authorise_a_reference_run():
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert live_smoke.validate_approval(approval(as_of="2026-12-20"), **run)
    assert live_smoke.validate_approval(approval(as_of=live_smoke.REFERENCE_AS_OF), **run) == []


def test_a_scoped_run_must_name_a_stated_unknown_rule(tmp_path):
    """Mac review, 28 Dec: under scoped-v1 a stated unknown blocks nothing, so a scoped
    run must name one version of Rule 4 (ADR-127)."""
    scoped = {"decomposition_scope": "part-scope-v3", "max_targets": 8}
    plain, _ = live_smoke.preflight(namespace(tmp_path))
    assert "stated_unknown_rule" not in by_name(plain)
    checks, _ = live_smoke.preflight(namespace(tmp_path, disagreement_scope="scoped-v1", **scoped))
    assert not by_name(checks)["stated_unknown_rule"].ok
    for rule in ("stated-unknown-limits-v1", "stated-unknown-limits-v2"):
        checks, _ = live_smoke.preflight(
            namespace(tmp_path, disagreement_scope="scoped-v1", verdict_rule=[rule], **scoped)
        )
        assert by_name(checks)["stated_unknown_rule"].ok
