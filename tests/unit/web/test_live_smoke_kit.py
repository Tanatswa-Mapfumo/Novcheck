"""Offline: live smoke pre-flight refusal and bounded deadline override. No network."""

import argparse
import json

import pytest

from novelty_harness.web.config import AlphaSettings, read_private_settings
from scripts import live_smoke
from tests.fixtures.reference_alpha_transport import small_reference_recording

SECRETS = {"DEEPSEEK_API_KEY": "recorded-only-key", "password": "recorded-only-password"}


def test_kit_uses_the_recorded_reference_idea():
    assert live_smoke.REFERENCE_IDEA == small_reference_recording()[0]


@pytest.mark.parametrize(("cap", "deadline"), [(0, 5400), (34, 5400), (33, 1799), (33, 5401)])
def test_run_bounds_refuse_raised_cap_or_unbounded_deadline(cap, deadline):
    with pytest.raises(ValueError):
        live_smoke.validate_run_bounds(cap, deadline)


def test_run_bounds_accept_approved_values():
    live_smoke.validate_run_bounds(33, 5400)
    live_smoke.validate_run_bounds(1, 1800)


def test_web_default_deadline_is_unchanged_and_ordinary_configs_stay_capped():
    assert AlphaSettings(**SECRETS, _env_file=None).deadline_seconds == 1800
    with pytest.raises(ValueError):
        AlphaSettings(**SECRETS, deadline_seconds=1801, _env_file=None)
    with pytest.raises(ValueError):  # marker alone is not enough: legacy profile
        AlphaSettings(**SECRETS, deadline_seconds=5400, live_smoke_run=True, _env_file=None)
    with pytest.raises(ValueError):  # reference profile but cap above 33
        AlphaSettings(
            **SECRETS,
            deadline_seconds=5400,
            live_smoke_run=True,
            execution_profile=live_smoke.PROFILE,
            max_model_calls=34,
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


def test_derived_config_overlays_only_bounded_values(tmp_path):
    base = tmp_path / "alpha.env"
    base.write_text(
        "DEEPSEEK_API_KEY=recorded-only-key\nNOVCHECK_ALPHA_PASSWORD=recorded-only-password\n"
        "NOVCHECK_ALPHA_MAX_MODEL_CALLS=40\nNOVCHECK_ALPHA_DEADLINE_SECONDS=1800\n"
    )
    base.chmod(0o600)
    derived = tmp_path / "derived.env"
    live_smoke.write_derived_config(base, derived, live_smoke.overrides(33, 5400))
    settings = read_private_settings(derived)
    assert settings.execution_profile == live_smoke.PROFILE
    assert (settings.max_model_calls, settings.deadline_seconds) == (33, 5400)
    assert (settings.max_report_calls, settings.max_output_tokens) == (0, 32768)
    assert settings.live_smoke_run and settings.model == "deepseek-v4-pro"
    assert read_private_settings(base).deadline_seconds == 1800  # original untouched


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
