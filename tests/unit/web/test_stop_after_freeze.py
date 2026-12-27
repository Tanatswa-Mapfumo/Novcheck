"""ADR-105: a marked live smoke run may end at the Phase 7 freeze; fast checks of the
setting, the job store's frozen completion, the kit's flag and the report step's
refusals. The recorded end-to-end proof is
tests/integration/test_stop_after_freeze_live_smoke.py."""

import hashlib
import json
from datetime import UTC, datetime

import pytest

from novelty_harness.web import jobs
from novelty_harness.web.config import AlphaSettings
from scripts import job_continuation as cont
from scripts import live_smoke

SECRETS = {"DEEPSEEK_API_KEY": "k" * 24, "password": "p" * 24}


def test_only_a_marked_reference_live_smoke_run_may_stop_at_the_freeze():
    assert AlphaSettings(**SECRETS, _env_file=None).stop_after_freeze is False
    AlphaSettings(
        **SECRETS,
        live_smoke_run=True,
        execution_profile=live_smoke.PROFILE,
        stop_after_freeze=True,
        _env_file=None,
    )
    for marked, profile in ((False, live_smoke.PROFILE), (True, "legacy-v1")):
        with pytest.raises(ValueError, match="stopping at the freeze"):
            AlphaSettings(
                **SECRETS,
                live_smoke_run=marked,
                execution_profile=profile,
                stop_after_freeze=True,
                _env_file=None,
            )


def test_the_overlay_carries_the_setting_only_when_asked():
    plain = live_smoke.overrides(33, 5400)
    assert live_smoke.STOP_AFTER_FREEZE_KEY not in plain
    stopping = live_smoke.overrides(33, 5400, stop_after_freeze=True)
    assert stopping[live_smoke.STOP_AFTER_FREEZE_KEY] == "true"
    assert {k: v for k, v in stopping.items() if k != live_smoke.STOP_AFTER_FREEZE_KEY} == plain


def _private(path, text):
    path.write_text(text)
    path.chmod(0o600)


def test_the_overlay_setting_reaches_the_settings(tmp_path):
    from novelty_harness.web.config import read_private_settings

    tmp_path.chmod(0o700)
    base = tmp_path / "alpha.env"
    _private(base, "DEEPSEEK_API_KEY=" + "k" * 24 + "\nNOVCHECK_ALPHA_PASSWORD=" + "p" * 24 + "\n")
    derived = tmp_path / "derived.env"
    live_smoke.write_smoke_overlay(
        base, derived, live_smoke.overrides(33, 5400, stop_after_freeze=True)
    )
    assert read_private_settings(derived).stop_after_freeze is True
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert read_private_settings(plain).stop_after_freeze is False


def test_the_approval_record_must_name_the_stop_exactly():
    record = {
        "status": "EXPLICITLY_APPROVED",
        "input_sha256": live_smoke.REFERENCE_IDEA_SHA256,
        "execution_profile": live_smoke.PROFILE,
        "model": live_smoke.MODEL,
        "authorized_submissions": 1,
        "automatic_resubmission": False,
        "maximum_output_tokens_per_call": live_smoke.MAX_OUTPUT_TOKENS,
        "overall_cap": 560,
        "prior_actual_calls": 434,
        "maximum_new_calls": 60,
        "deadline_seconds": 5400,
    }
    bounds = {"cap": 60, "deadline": 5400, "prior_calls": 434, "overall_cap": 560}
    assert live_smoke.validate_approval(record, **bounds) == []
    assert live_smoke.validate_approval(record, **bounds, stop_after_freeze=True) == [
        "stop_after_freeze: expected True, found False"
    ]
    named = {**record, "stop_after_freeze": True}
    assert live_smoke.validate_approval(named, **bounds, stop_after_freeze=True) == []
    assert live_smoke.validate_approval(named, **bounds) == [
        "stop_after_freeze: expected False, found True"
    ]
    for wrong in ("true", 1):
        assert live_smoke.validate_approval(
            {**record, "stop_after_freeze": wrong}, **bounds, stop_after_freeze=True
        )


def test_the_kit_flag_is_off_unless_given():
    assert live_smoke.parse(["--dry-run"]).stop_after_freeze is False
    assert live_smoke.parse(["--dry-run", "--stop-after-freeze"]).stop_after_freeze is True


def _store(tmp_path):
    store = jobs.JobStore(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(
        jobs.AlphaSubmission(idea="An idea", as_of=datetime.now(UTC).date(), consent=True)
    )["job_id"]
    return store, job_id


def _stopping(store, job_id, settings='{"stop_after_freeze": true}'):
    (store.directory(job_id) / "run-settings.json").write_text(settings)


def test_a_frozen_stop_completes_the_job_with_its_record_alone(tmp_path):
    store, job_id = _store(tmp_path)
    _stopping(store, job_id)
    frozen = store.directory(job_id) / "frozen.json"
    frozen.write_text("{}")
    store.complete(job_id, {"frozen": frozen}, assessment_id="asm_a", report_id="p7frozen_a")
    record = store.get(job_id)
    assert record["state"] == "succeeded"
    assert record["stage"] == "Frozen; report step owed"
    assert record["formats"] == ["frozen"]
    with pytest.raises(FileNotFoundError):  # the frozen record is not a report download
        store.artifact(job_id, "frozen")


def test_a_frozen_stop_must_name_a_frozen_adjudication_and_stand_alone(tmp_path):
    store, job_id = _store(tmp_path)
    _stopping(store, job_id)
    frozen = store.directory(job_id) / "frozen.json"
    frozen.write_text("{}")
    with pytest.raises(ValueError, match="frozen adjudication"):
        store.complete(job_id, {"frozen": frozen}, assessment_id="asm_a", report_id="r")
    with pytest.raises(ValueError, match="all three"):
        store.complete(
            job_id,
            {"frozen": frozen, "md": frozen},
            assessment_id="asm_a",
            report_id="p7frozen_a",
        )
    assert store.get(job_id)["state"] == "queued"


@pytest.mark.parametrize(
    "settings", [None, "{}", '{"stop_after_freeze": false}', '{"stop_after_freeze": "true"}', "x"]
)
def test_only_a_job_run_with_stop_after_freeze_may_end_at_the_freeze(tmp_path, settings):
    """Mac review, 27 Dec: a p7frozen_ ID alone is not enough."""
    store, job_id = _store(tmp_path)
    if settings is not None:
        _stopping(store, job_id, settings)
    frozen = store.directory(job_id) / "frozen.json"
    frozen.write_text("{}")
    with pytest.raises(ValueError, match="stop_after_freeze"):
        store.complete(job_id, {"frozen": frozen}, assessment_id="asm_a", report_id="p7frozen_a")
    assert store.get(job_id)["state"] == "queued"


def test_run_settings_through_a_link_do_not_count(tmp_path):
    store, job_id = _store(tmp_path)
    real = tmp_path / "elsewhere.json"
    real.write_text('{"stop_after_freeze": true}')
    (store.directory(job_id) / "run-settings.json").symlink_to(real)
    frozen = store.directory(job_id) / "frozen.json"
    frozen.write_text("{}")
    with pytest.raises(ValueError, match="stop_after_freeze"):
        store.complete(job_id, {"frozen": frozen}, assessment_id="asm_a", report_id="p7frozen_a")


def test_the_supervisor_accepts_a_report_or_a_frozen_stop_only():
    assert jobs.valid_output_kinds({"frozen"})
    assert jobs.valid_output_kinds({"md", "json", "yaml"})
    assert jobs.valid_output_kinds({"md", "json", "yaml", "summary.md"})
    assert not jobs.valid_output_kinds({"frozen", "md", "json", "yaml"})
    assert not jobs.valid_output_kinds({"md"})
    assert not jobs.valid_output_kinds(set())


def _summarized(tmp_path, *, settings, state="succeeded", digest=None):
    job = tmp_path / "job"
    job.mkdir()
    frozen = json.dumps(
        {
            "adjudication_id": "p7frozen_a",
            "frozen_store_sha256": "a" * 64,
            "request_sha256": "b" * 64,
        }
    )
    (job / "frozen.json").write_text(frozen)
    digest = digest or hashlib.sha256(frozen.encode()).hexdigest()
    status = {"state": state, "stage": "x", "artifacts": {"frozen": {"sha256": digest}}}
    (job / "status.json").write_text(json.dumps(status))
    (job / "run-settings.json").write_text(json.dumps(settings))
    return live_smoke.summarize_job(job)


def test_the_summary_prints_the_values_the_report_step_needs(tmp_path):
    summary = _summarized(tmp_path, settings={"stop_after_freeze": True})
    assert summary["stop_after_freeze"] is True
    assert summary["adjudication_id"] == "p7frozen_a"
    assert summary["frozen_store_sha256"] == "a" * 64
    assert summary["request_sha256"] == "b" * 64
    assert summary["report_step"] == {"owed": True, "model_calls": 0}


@pytest.mark.parametrize(
    ("settings", "state"), [({}, "succeeded"), ({"stop_after_freeze": True}, "failed")]
)
def test_no_report_step_is_owed_without_a_frozen_stop(tmp_path, settings, state):
    summary = _summarized(tmp_path, settings=settings, state=state)
    assert "report_step" not in summary and "adjudication_id" not in summary


def test_no_report_step_is_owed_for_a_frozen_record_the_job_store_did_not_accept(tmp_path):
    summary = _summarized(tmp_path, settings={"stop_after_freeze": True}, digest="0" * 64)
    assert "report_step" not in summary and "adjudication_id" not in summary


@pytest.mark.parametrize(
    "extra",
    [
        ["--job", "j"],
        ["--expect-packet-digest", "d"],
        ["--report-from", "x"],
        ["--reuse-session", "x"],
    ],
)
def test_the_live_smoke_report_step_takes_only_its_own_arguments(tmp_path, capsys, extra):
    argv = ["--report-only", "--report-from-live-smoke", str(tmp_path), "--out", str(tmp_path)]
    argv += ["--expect-adjudication-id", "p7frozen_a", "--expect-frozen-store-sha256", "a" * 64]
    argv += ["--expect-request-sha256", "b" * 64]
    assert cont.main([*argv, *extra]) == 2
    assert "goes with --report-only alone" in capsys.readouterr().out


def test_the_live_smoke_report_step_is_a_report_only_mode(tmp_path, capsys):
    argv = ["--render", "--report-from-live-smoke", str(tmp_path), "--out", str(tmp_path)]
    assert cont.main(argv) == 2
    assert "goes with --report-only alone" in capsys.readouterr().out


def test_the_live_smoke_report_step_needs_every_printed_value(tmp_path, capsys):
    argv = ["--report-only", "--report-from-live-smoke", str(tmp_path), "--out", str(tmp_path)]
    assert cont.main([*argv, "--expect-adjudication-id", "p7frozen_a"]) == 2
    assert "needs --out, --expect-adjudication-id" in capsys.readouterr().out
    # Mac review, 27 Dec: the request hash is one of them.
    argv += ["--expect-adjudication-id", "p7frozen_a", "--expect-frozen-store-sha256", "a" * 64]
    assert cont.main(argv) == 2
    assert "--expect-request-sha256" in capsys.readouterr().out


def test_other_modes_still_need_the_job_and_packet(capsys, tmp_path):
    assert cont.main(["--render", "--out", str(tmp_path)]) == 2
    assert "--job and --expect-packet-digest are required" in capsys.readouterr().out


def test_an_evidence_folder_without_a_frozen_stop_is_refused(tmp_path):
    (tmp_path / "summary.json").write_text(json.dumps({"state": "succeeded"}))
    (tmp_path / "live-submission-approval.json").write_text("{}")
    (tmp_path / "submission-reservation.json").write_text("{}")
    (tmp_path / "job").mkdir()
    (tmp_path / "job" / "status.json").write_text("{}")
    (tmp_path / "job" / "frozen.json").write_text("{}")
    with pytest.raises(cont.ContinuationRefused, match="did not end at a frozen"):
        cont.report_from_live_smoke(
            tmp_path,
            tmp_path / "out",
            expect_adjudication_id="p7frozen_a",
            expect_frozen_store_sha256="a" * 64,
            expect_request_sha256="b" * 64,
        )
    assert not (tmp_path / "out").exists()


def test_the_job_refuses_to_freeze_a_store_with_a_side_file(tmp_path):
    from types import SimpleNamespace

    from novelty_harness.application.evidence_phase5 import GRAPH_REF
    from novelty_harness.web import assessment

    store = tmp_path / "runs" / "asm_a" / GRAPH_REF
    store.parent.mkdir(parents=True)
    store.write_bytes(b"store")
    store.with_name(store.name + "-wal").write_bytes(b"x")
    result = SimpleNamespace(run_dir=tmp_path / "runs" / "asm_a")
    with pytest.raises(RuntimeError, match="side file"):
        assessment._frozen_result(result, tmp_path, lambda stage: None)  # type: ignore[arg-type]
    assert not (tmp_path / "frozen.json").exists()


def test_the_frozen_record_binds_the_store_and_the_request(tmp_path):
    from types import SimpleNamespace

    from novelty_harness.application.evidence_phase5 import GRAPH_REF
    from novelty_harness.web import assessment

    store = tmp_path / "runs" / "asm_a" / GRAPH_REF
    store.parent.mkdir(parents=True)
    store.write_bytes(b"store")
    (tmp_path / "request.json").write_text('{"idea": "x"}')
    result = SimpleNamespace(
        run_dir=tmp_path / "runs" / "asm_a",
        record=SimpleNamespace(assessment_id="asm_a"),
        adjudication=SimpleNamespace(adjudication_id="p7frozen_a", run_id="p7run_a"),
    )
    done = assessment._frozen_result(result, tmp_path, lambda stage: None)  # type: ignore[arg-type]
    record = json.loads(done.outputs["frozen"].read_text())
    assert record["frozen_store_sha256"] == hashlib.sha256(b"store").hexdigest()
    assert record["request_sha256"] == hashlib.sha256(b'{"idea": "x"}').hexdigest()
    assert done.report_id == "p7frozen_a" and set(done.outputs) == {"frozen"}
