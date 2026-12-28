"""ADR-105: the recorded reference workflow, run as a live smoke job that stops at the
Phase 7 freeze, then finished by the separate zero-call report step on its evidence folder.

No network, no credential, no model call beyond the recording: the paid part's model
calls are answered by the same recording as test_reference_batch_alpha.py."""

import asyncio
import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.adjudication.batch_frozen import FrozenAdjudicationV2
from novelty_harness.application.evidence_phase5 import GRAPH_REF
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.reader import render_reader_report, validate_reader_renditions
from novelty_harness.web.assessment import run_live_assessment
from novelty_harness.web.config import AlphaSettings
from novelty_harness.web.jobs import AlphaSubmission, JobStore
from scripts import job_continuation as cont
from scripts import live_smoke
from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

AS_OF = date(2026, 11, 29)


@pytest.fixture(scope="module")
def frozen_workflow(tmp_path_factory):
    root = tmp_path_factory.mktemp("stop-after-freeze")
    recording = ReferenceHTTPRecording()
    # The real job store: submission writes request.json, completion writes status.json.
    store = JobStore(root / "data" / "jobs", launcher=lambda directory, fd: 1)
    job_id = str(
        store.submit(AlphaSubmission(idea=recording.input_text, as_of=AS_OF, consent=True))[
            "job_id"
        ]
    )
    job = store.directory(job_id)
    original = httpx.AsyncClient

    def clients(**kwargs):
        return original(transport=httpx.MockTransport(recording), **kwargs)

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-only-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "model": "deepseek-v4-pro",
            "max_model_calls": 33,
            "max_report_calls": 0,
            "max_output_tokens": 32768,
            "live_smoke_run": True,
            "stop_after_freeze": True,
        }
    )
    request = AssessmentRequest(
        idea_id="idea_reference_alpha", input_text=recording.input_text, as_of=AS_OF
    )
    progress: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", clients)
        result = asyncio.run(
            run_live_assessment(request, settings=settings, data_dir=job, progress=progress.append)
        )
    # As the worker: the job store accepts the frozen output alone (web/worker.py).
    store.complete(
        job_id, result.outputs, assessment_id=result.assessment_id, report_id=result.report_id
    )
    # As live_smoke.paid_run: the approval record, the reservation naming its sha256 and
    # the job, the copied job folder, and the summary.
    evidence = root / "evidence" / "20261227" / "live-smoke-01"
    evidence.mkdir(parents=True)
    approval = json.dumps({"status": "EXPLICITLY_APPROVED", "stop_after_freeze": True})
    (evidence / "live-submission-approval.json").write_text(approval)
    reservation = {
        "state": "SUBMITTED",
        "job_id": job_id,
        "approval_sha256": hashlib.sha256(approval.encode()).hexdigest(),
    }
    live_smoke.dump(evidence / "submission-reservation.json", reservation)
    shutil.copytree(job, evidence / "job", symlinks=True)
    summary = live_smoke.summarize_job(job)  # as paid_run: the job folder itself
    summary.update(kit_observation_timed_out=False, spend_stop=None)
    live_smoke.dump(evidence / "summary.json", summary)
    yield SimpleNamespace(
        store=store,
        job_id=job_id,
        root=root,
        job=job,
        evidence=evidence,
        recording=recording,
        result=result,
        request=request,
        summary=summary,
        progress=progress,
    )


def test_the_live_smoke_job_ends_at_the_freeze_with_no_report(frozen_workflow):
    world = frozen_workflow
    result = world.result
    assert set(result.outputs) == {"frozen"}
    assert result.report_id.startswith("p7frozen_")
    record = json.loads(result.outputs["frozen"].read_text())
    store = world.job / "runs" / result.assessment_id / GRAPH_REF
    assert record == {
        "contract_kind": "private-alpha-frozen-stop-v1",
        "assessment_id": result.assessment_id,
        "adjudication_id": result.report_id,
        "phase7_run_id": record["phase7_run_id"],
        "store": f"runs/{result.assessment_id}/{GRAPH_REF}",
        "frozen_store_sha256": hashlib.sha256(store.read_bytes()).hexdigest(),
        "report_step_owed": True,
        "request_sha256": hashlib.sha256((world.job / "request.json").read_bytes()).hexdigest(),
    }
    repository = SqlAlchemyEvidenceGraphRepository(store, read_only=True)
    try:
        frozen = repository.load_frozen_adjudication(
            result.assessment_id, adjudication_id=result.report_id
        )
        assert isinstance(frozen, FrozenAdjudicationV2)
    finally:
        repository.close()
    # The paid part made every Phase 7 call and no report call; nothing was exported.
    assert world.recording.tasks.count("phase7_batch_prosecution") == 1
    assert world.recording.tasks.count("phase7_judge") >= 2
    assert all(not task.startswith("phase8") for task in world.recording.tasks)
    assert not list((world.job / "runs").glob("*/reports"))
    assert world.progress[-1] == "Frozen; the report is written afterwards at no cost"
    settings = json.loads((world.job / "run-settings.json").read_text())
    assert settings["stop_after_freeze"] is True
    assert world.summary["stop_after_freeze"] is True
    assert world.summary["adjudication_id"] == result.report_id
    assert world.summary["frozen_store_sha256"] == record["frozen_store_sha256"]
    assert world.summary["request_sha256"] == record["request_sha256"]
    assert world.summary["report_step"] == {"owed": True, "model_calls": 0}
    status = world.store.get(world.job_id)
    assert status["state"] == "succeeded" and status["stage"] == "Frozen; report step owed"
    assert status["formats"] == ["frozen"] and status["report_id"] == result.report_id
    assert not list(store.parent.glob(store.name + "-*"))  # no journal side file


def test_the_report_step_finishes_the_report_from_the_evidence_folder(frozen_workflow):
    world = frozen_workflow
    out = world.root / "report-01"
    store = world.evidence / "job" / "runs" / world.result.assessment_id / GRAPH_REF
    before = hashlib.sha256(store.read_bytes()).hexdigest()
    calls_before = len(world.recording.tasks)
    code = cont.main(
        [
            "--report-only",
            "--report-from-live-smoke",
            str(world.evidence),
            "--out",
            str(out),
            "--expect-adjudication-id",
            world.summary["adjudication_id"],
            "--expect-frozen-store-sha256",
            world.summary["frozen_store_sha256"],
            "--expect-request-sha256",
            world.summary["request_sha256"],
        ]
    )
    assert code == 0
    summary = json.loads((out / "report-summary.json").read_text())
    assert summary["stop"] is None and summary["model_calls"] == 0
    assert summary["mode"] == "report-only-live-smoke"
    assert {"md", "json", "yaml", "summary.md", "evidence.md"} <= set(summary["outputs"])
    assert len(world.recording.tasks) == calls_before  # no request of any kind
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before  # only read
    repository = SqlAlchemyEvidenceGraphRepository(out / "work" / "evidence_graph.sqlite3")
    try:
        accepted = repository.load_compiled_report(
            world.result.assessment_id, report_id=summary["report_id"]
        )
        assert accepted.scope.adjudication_id == world.summary["adjudication_id"]
        assert tuple(s.question_id for s in accepted.ir.sections) == tuple(range(1, 10))
        reader = render_reader_report(accepted, idea_text=world.request.input_text)
        validate_reader_renditions(accepted, reader, idea_text=world.request.input_text)
        assert reader.summary == Path(summary["output_paths"]["summary.md"]).read_text()
    finally:
        repository.close()


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("--expect-adjudication-id", "p7frozen_other", "frozen adjudication ID differs"),
        ("--expect-frozen-store-sha256", "0" * 64, "frozen store hash differs"),
        ("--expect-request-sha256", "0" * 64, "job request hash differs"),
    ],
)
def test_the_report_step_refuses_other_printed_values(
    frozen_workflow, tmp_path, capsys, field, value, reason
):
    world = frozen_workflow
    values = {
        "--expect-adjudication-id": world.summary["adjudication_id"],
        "--expect-frozen-store-sha256": world.summary["frozen_store_sha256"],
        "--expect-request-sha256": world.summary["request_sha256"],
        field: value,
    }
    argv = ["--report-only", "--report-from-live-smoke", str(world.evidence)]
    argv += ["--out", str(tmp_path / "out")]
    for key, item in values.items():
        argv += [key, item]
    assert cont.main(argv) == 2
    assert reason in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_the_report_step_refuses_a_run_that_did_not_stop_at_the_freeze(
    frozen_workflow, tmp_path, capsys
):
    world = frozen_workflow
    evidence = tmp_path / "live-smoke-02"
    shutil.copytree(world.evidence, evidence, symlinks=True)
    (evidence / "live-submission-approval.json").write_text(
        json.dumps({"status": "EXPLICITLY_APPROVED"})
    )
    argv = ["--report-only", "--report-from-live-smoke", str(evidence)]
    argv += ["--out", str(tmp_path / "out")]
    argv += ["--expect-adjudication-id", world.summary["adjudication_id"]]
    argv += ["--expect-frozen-store-sha256", world.summary["frozen_store_sha256"]]
    argv += ["--expect-request-sha256", world.summary["request_sha256"]]
    assert cont.main(argv) == 2
    assert "did not end at a frozen adjudication" in capsys.readouterr().out


def _copy(world, tmp_path):
    evidence = tmp_path / "live-smoke-03"
    shutil.copytree(world.evidence, evidence, symlinks=True)
    return evidence


def _argv(world, evidence, out):
    argv = ["--report-only", "--report-from-live-smoke", str(evidence), "--out", str(out)]
    argv += ["--expect-adjudication-id", world.summary["adjudication_id"]]
    argv += ["--expect-frozen-store-sha256", world.summary["frozen_store_sha256"]]
    return [*argv, "--expect-request-sha256", world.summary["request_sha256"]]


def test_a_consistently_edited_frozen_record_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    frozen = evidence / "job" / "frozen.json"
    frozen.write_text(
        frozen.read_text().replace('"report_step_owed": true', '"report_step_owed":true')
    )
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "do not belong together" in capsys.readouterr().out


def test_another_approval_record_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    (evidence / "live-submission-approval.json").write_text(json.dumps({"stop_after_freeze": True}))
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "do not belong together" in capsys.readouterr().out


@pytest.mark.parametrize("side", ["-wal", "-journal"])
def test_a_store_with_a_journal_side_file_is_refused(frozen_workflow, tmp_path, capsys, side):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    store = evidence / "job" / "runs" / world.result.assessment_id / GRAPH_REF
    store.with_name(store.name + side).write_bytes(b"x")
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "side file" in capsys.readouterr().out


def test_a_job_folder_through_a_link_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = tmp_path / "live-smoke-04"
    evidence.mkdir()
    for name in ("summary.json", "live-submission-approval.json", "submission-reservation.json"):
        shutil.copyfile(world.evidence / name, evidence / name)
    (evidence / "job").symlink_to(world.evidence / "job")
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "goes through a link" in capsys.readouterr().out


def test_a_summary_with_a_spend_stop_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    live_smoke.dump(evidence / "summary.json", {**world.summary, "spend_stop": {"at": "x"}})
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "did not end at a frozen adjudication" in capsys.readouterr().out


def test_an_edited_job_request_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    request = evidence / "job" / "request.json"
    request.write_text(request.read_text().replace("rowing", "Rowing").replace("idea", "Idea"))
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "job request differs" in capsys.readouterr().out


def test_a_run_folder_through_a_link_is_refused(frozen_workflow, tmp_path, capsys):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    run = evidence / "job" / "runs" / world.result.assessment_id
    moved = tmp_path / "elsewhere"
    run.rename(moved)
    run.symlink_to(moved)
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "goes through a link" in capsys.readouterr().out


def test_store_bytes_changed_behind_consistent_records_are_refused(
    frozen_workflow, tmp_path, capsys
):
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    store = evidence / "job" / "runs" / world.result.assessment_id / GRAPH_REF
    with store.open("ab") as stream:
        stream.write(b"\0")
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "differs from the live smoke run's" in capsys.readouterr().out


def test_a_request_edited_together_with_its_records_is_refused(frozen_workflow, tmp_path, capsys):
    """Mac review, 27 Dec: request.json, frozen.json and status.json edited so that they
    agree with each other still differ from the printed request hash."""
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    job = evidence / "job"
    request = job / "request.json"
    request.write_text(request.read_text().replace("rowing", "Rowing").replace("idea", "Idea"))
    new_request = hashlib.sha256(request.read_bytes()).hexdigest()
    frozen = job / "frozen.json"
    record = json.loads(frozen.read_text())
    record["request_sha256"] = new_request
    frozen.write_text(json.dumps(record))
    status = json.loads((job / "status.json").read_text())
    status["artifacts"]["frozen"]["sha256"] = hashlib.sha256(frozen.read_bytes()).hexdigest()
    (job / "status.json").write_text(json.dumps(status))
    assert cont.main(_argv(world, evidence, tmp_path / "out")) == 2
    assert "job request hash differs" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_the_report_step_lists_what_the_part_scope_check_set_aside(frozen_workflow, tmp_path):
    """ADR-115: a frozen run's part-scope record is read by the free report step, so the
    reader report is redone at 0 calls with its "Treated as background" list."""
    world = frozen_workflow
    evidence = _copy(world, tmp_path)
    asm = evidence / "job" / "runs" / world.result.assessment_id
    idea = json.loads((asm / "canonical_idea.json").read_text())
    assert idea["constraints"]  # the reference idea states a limit
    bound = {
        "idea_id": idea["idea_id"],
        "original_input_sha256": hashlib.sha256(idea["original_input"].encode()).hexdigest(),
    }
    record = {
        "contract_kind": "part-scope-v1",
        "decompositions": {
            "decompose_a": [
                {
                    "mcu_id": "mcu_limit",
                    "rule": "framing",
                    "first_position": 3,
                    "named_proposal": 1,
                    "matched": ["constraints[0]"],
                    "outcome": "set_aside_as_background",
                    "features": 0,
                    "features_carried_by_kept_candidates": 0,
                    "features_in_matched_framing": 0,
                }
            ],
            "decompose_b": [],
        },
        "ideas": dict.fromkeys(("decompose_a", "decompose_b"), bound),
        "stopped": [],
    }
    job = evidence / "job"
    (job / "part-scope-v1.json").write_text(json.dumps(record))
    # As a part-scope run writes them: the scope in the run settings and the counts in
    # the finish check, which must agree with the record.
    for name, key, value in (
        (
            "finish-check-v1.json",
            "part_scope",
            {
                "decompose_a": {"named": 1, "set_aside_as_background": 1},
                "decompose_b": {"named": 0},
            },
        ),
        ("run-settings.json", "decomposition_scope", "part-scope-v1"),
    ):
        path = job / name
        data = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps(data | {key: value}))
    calls_before = len(world.recording.tasks)
    out = tmp_path / "out"
    assert cont.main(_argv(world, evidence, out)) == 0
    assert len(world.recording.tasks) == calls_before  # no request of any kind
    summary = json.loads((out / "report-summary.json").read_text())
    reader = Path(summary["output_paths"]["summary.md"]).read_text()
    limit = idea["constraints"][0].strip().rstrip(".")
    assert "## Treated as background, not searched" in reader
    assert f'- Reading A, answer 1, candidate 4: restates a limit: "{limit}".' in reader
