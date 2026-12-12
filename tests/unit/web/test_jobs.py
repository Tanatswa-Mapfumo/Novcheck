"""Persistent admission and download boundaries; no semantic assessment is faked."""

import importlib.util
import json
import os
import threading
from datetime import UTC, datetime

import pytest


def api():
    assert importlib.util.find_spec("novelty_harness.web.jobs") is not None, (
        "The approved private job service is not implemented"
    )
    from novelty_harness.web.jobs import AlphaSubmission, JobStore

    return AlphaSubmission, JobStore


def submission():
    model, _ = api()
    return model(
        idea="An idea with <script>untrusted text</script>",
        as_of=datetime.now(UTC).date(),
        consent=True,
    )


def test_only_one_worker_is_admitted_even_across_server_restart(tmp_path):
    _, store_type = api()
    held = []

    def launch(directory, lock_fd):
        held.append(os.dup(lock_fd))
        return 123

    store = store_type(tmp_path, launcher=launch)
    first = store.submit(submission())
    try:
        assert first["state"] == "queued"
        with pytest.raises(BlockingIOError):
            store.submit(submission())
        restarted = store_type(tmp_path, launcher=launch)
        assert restarted.get(first["job_id"])["state"] == "interrupted"
        with pytest.raises(BlockingIOError):
            restarted.submit(submission())
        assert len(held) == 1
    finally:
        for fd in held:
            os.close(fd)


def test_submission_preserves_original_text_and_artifacts_are_allowlisted(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    request = submission()
    job = store.submit(request)
    directory = store.directory(job["job_id"])
    assert json.loads((directory / "request.json").read_text())["idea"] == request.idea
    with pytest.raises(FileNotFoundError):
        store.artifact(job["job_id"], "md")
    report = directory / "report.md"
    report.write_text("# Recorded transport-boundary file, not an assessment")
    outputs = {"md": report}
    for kind in ("json", "yaml"):
        path = directory / ("report." + kind)
        path.write_text("transport-boundary bytes only")
        outputs[kind] = path
    store.complete(
        job["job_id"], outputs, assessment_id="asmt_boundary", report_id="report_boundary"
    )
    assert store.artifact(job["job_id"], "md") == report
    for path in ("../other", "/etc/passwd", "..%2fother", "not-a-job"):
        with pytest.raises(FileNotFoundError):
            store.get(path)
    with pytest.raises(FileNotFoundError):
        store.artifact(job["job_id"], "../../passwd")


def test_file_mutation_outside_path_and_symlink_are_never_downloads(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path / "jobs", launcher=lambda directory, fd: 1)
    job = store.submit(submission())
    outside = tmp_path / "outside.md"
    outside.write_text("outside")
    with pytest.raises(ValueError):
        store.complete(
            job["job_id"],
            dict.fromkeys(("md", "json", "yaml"), outside),
            assessment_id="a",
            report_id="r",
        )
    link = store.directory(job["job_id"]) / "report.md"
    link.symlink_to(outside)
    with pytest.raises(ValueError):
        store.complete(
            job["job_id"],
            dict.fromkeys(("md", "json", "yaml"), link),
            assessment_id="a",
            report_id="r",
        )


@pytest.mark.parametrize(
    "values",
    [
        {"idea": " ", "consent": True},
        {"idea": "x" * 32001, "consent": True},
        {"idea": "idea", "consent": False},
        {"idea": "idea", "consent": True, "path": "/etc/passwd"},
        {"idea": "idea", "consent": True, "as_of": "not-a-date"},
    ],
)
def test_invalid_or_unconsented_submission_is_rejected(values):
    model, _ = api()
    with pytest.raises(ValueError):
        model.model_validate(values)


def test_crash_fence_blocks_admission_even_after_process_lock_is_gone(tmp_path):
    _, store_type = api()
    started = []
    store = store_type(tmp_path, launcher=lambda directory, fd: started.append(directory) or 1)
    (tmp_path / "execution.blocked").write_text('{"job_id":"prior-crashed-job"}')
    with pytest.raises(BlockingIOError):
        store.submit(submission())
    assert started == []


def test_worker_bookkeeping_never_recovers_an_active_job(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    store.progress(job_id, "Native assessment running")
    worker = store_type(tmp_path, launcher=lambda directory, fd: 1, recover=False)
    assert worker.get(job_id)["state"] == "running"
    assert worker.get(job_id)["stage"] == "Native assessment running"


def test_partial_formats_cannot_be_published_as_a_completed_report(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    report = store.directory(job_id) / "report.md"
    report.write_text("transport-only test bytes")
    with pytest.raises(ValueError, match="all three"):
        store.complete(job_id, {"md": report}, assessment_id="a", report_id="r")
    assert store.get(job_id)["state"] == "queued"


def _completed_outputs(store, job_id):
    outputs = {}
    for kind in ("md", "json", "yaml"):
        path = store.directory(job_id) / ("report." + kind)
        path.write_text("Transport-only race regression, no scientific authority")
        outputs[kind] = path
    return outputs


def test_late_failure_never_overwrites_a_committed_success(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    store.complete(job_id, _completed_outputs(store, job_id), assessment_id="a", report_id="r")
    store.fail(job_id, "LATE_SUPERVISOR_FAILURE", interrupted=True)
    assert store.get(job_id)["state"] == "succeeded"
    assert store.get(job_id)["formats"] == ["json", "md", "yaml"]


def test_recovery_and_completion_share_one_locked_current_state_transition(tmp_path, monkeypatch):
    from novelty_harness.web.jobs import JobRecord

    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    outputs = _completed_outputs(store, job_id)
    loaded, release, completed = threading.Event(), threading.Event(), threading.Event()
    decode = JobRecord.model_validate_json
    errors = []

    def pause_read(*args, **kwargs):
        result = decode(*args, **kwargs)
        if threading.current_thread().name == "recovery":
            loaded.set()
            assert release.wait(3)
        return result

    monkeypatch.setattr(JobRecord, "model_validate_json", pause_read)

    def recover():
        try:
            store_type(tmp_path, launcher=lambda directory, fd: 1)
        except Exception as error:
            errors.append(error)

    def complete():
        try:
            store.complete(job_id, outputs, assessment_id="a", report_id="r")
            completed.set()
        except Exception as error:
            errors.append(error)

    recovery = threading.Thread(target=recover, name="recovery")
    recovery.start()
    assert loaded.wait(3)
    worker = threading.Thread(target=complete, name="worker")
    worker.start()
    try:
        overtook_recovery = completed.wait(0.2)
    finally:
        release.set()
        recovery.join(3)
        worker.join(3)
    assert not errors and not recovery.is_alive() and not worker.is_alive()
    assert not overtook_recovery, "completion passed an unlocked stale recovery read"
    assert store.get(job_id)["state"] == "succeeded"
    assert store.get(job_id)["assessment_id"] == "a"
    assert store.get(job_id)["formats"] == ["json", "md", "yaml"]


def test_reader_report_extras_publish_beside_the_three_required_formats(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    outputs = _completed_outputs(store, job_id)
    for kind in ("summary.md", "evidence.md"):
        path = store.directory(job_id) / ("report." + kind)
        path.write_text("Transport-only reader bytes, no scientific authority")
        outputs[kind] = path
    store.complete(job_id, outputs, assessment_id="a", report_id="r")
    assert store.get(job_id)["formats"] == ["evidence.md", "json", "md", "summary.md", "yaml"]
    assert store.artifact(job_id, "summary.md").read_text().startswith("Transport-only")


def test_extras_never_replace_a_required_format_or_admit_unknown_kinds(tmp_path):
    _, store_type = api()
    store = store_type(tmp_path, launcher=lambda directory, fd: 1)
    job_id = store.submit(submission())["job_id"]
    outputs = _completed_outputs(store, job_id)
    extra = store.directory(job_id) / "report.summary.md"
    extra.write_text("Transport-only reader bytes")
    with pytest.raises(ValueError, match="all three"):
        store.complete(
            job_id,
            {"md": outputs["md"], "json": outputs["json"], "summary.md": extra},
            assessment_id="a",
            report_id="r",
        )
    with pytest.raises(ValueError, match="unsupported"):
        store.complete(job_id, {**outputs, "pdf": extra}, assessment_id="a", report_id="r")
    assert store.get(job_id)["state"] == "queued"
