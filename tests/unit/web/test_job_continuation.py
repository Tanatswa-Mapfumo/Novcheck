"""Job continuation (scripts/job_continuation.py): from a saved job store through Phase 7,
the zero-call report and its exports. Tests never read a real job or the evidence
directory: the slow test runs the recorded reference workflow (as
tests/integration/test_reference_batch_alpha.py) into a job folder, then continues it
on the same recorded transport and checks every Phase 7 request against the workflow's
own, byte for byte. Mock transports only: no network, no credential, no paid call."""

import argparse
import asyncio
import contextlib
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from scripts import final_stage_probe as probe
from scripts import job_continuation as cont
from scripts import live_smoke
from tests.unit.web.test_final_stage_probe import FAKE_KEY, PRIOR_JOB_CALLS
from tests.unit.web.test_job_final_stage_probe import DIGEST as RUN11_DIGEST
from tests.unit.web.test_job_final_stage_probe import (
    _job as run11_job,  # pyright: ignore[reportPrivateUsage]
)

OFF_PEAK = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
PHASE7 = ("phase7_batch_prosecution", "phase7_batch_defense", "phase7_rebuttal", "phase7_judge")


def _request(job: Path, text: str = "An idea used only by this test.") -> None:
    (job / "request.json").write_text(json.dumps({"idea": text, "as_of": "2026-11-29"}))


def _record(digest: str, **changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "status": "EXPLICITLY_APPROVED",
        "kind": cont.KIND,
        "probe_permission": "continuation-test-01",
        "owner_card_id": "cmsg_0123456789abcdef",
        "model": probe.MODEL,
        "maximum_output_tokens_per_call": probe.MAX_OUTPUT_TOKENS,
        "method_set": probe.METHOD_SET,
        "packet_digest": digest,
        "prior_actual_calls": PRIOR_JOB_CALLS,
        "automatic_resubmission": False,
        "probe_call_cap": 24,
        "probe_max_spend_usd": 2.00,
        "price_input_per_mtok": 0.66,
        "price_output_per_mtok": 1.98,
        "overall_cap": 335,
    }
    return record | changes


def _kit(tmp_path: Path) -> dict[str, Path]:
    jobs = tmp_path / "jobs"
    prior = jobs / ("a" * 32)
    prior.mkdir(parents=True)
    (prior / "model-attempts.jsonl").write_text('{"attempt":1}\n{"attempt":2}\n{"attempt":3}\n')
    (prior / "status.json").write_text('{"state":"succeeded"}')
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    return {"jobs": jobs, "evidence": evidence, "root": tmp_path}


def _args(kit: dict[str, Path], job: Path, digest: str, record: dict[str, Any]) -> Any:
    path = kit["root"] / "approval.json"
    path.write_text(json.dumps(record))
    return argparse.Namespace(
        job=job,
        expect_packet_digest=digest,
        out=None,
        rendered=None,
        scratch_dir=kit["root"] / "scratch",
        config=kit["root"] / "never-read.env",
        jobs_dir=kit["jobs"],
        evidence_root=kit["evidence"],
        approval_record=path,
        probe_permission=record["probe_permission"],
        assumed_input_tokens_per_call=probe.DEFAULT_ASSUMED_INPUT_TOKENS,
        deadline_seconds=1800,
        overall_cap=335,
        render=False,
        i_approve_paid_continuation=True,
    )


def _snapshot(job: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in job.rglob("*") if p.is_file()}


# --- fast tests on the run 11 fixture job ------------------------------------------------


@pytest.fixture
def job11(tmp_path: Path) -> Path:
    job = run11_job(tmp_path / "jobfolder")
    _request(job)
    return job


def test_load_reads_the_root_context_idea_and_answers(job11: Path) -> None:
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    assert job.context_id and job.assessment_id
    assert set(job.answers) == set(cont.FIRST_PASS_TASKS)
    assert job.idea_text == "An idea used only by this test."
    assert job.settings == {}


@pytest.mark.parametrize("missing", ["runs", "request.json", "model-results.jsonl"])
def test_an_incomplete_job_folder_is_refused(job11: Path, missing: str) -> None:
    import shutil

    target = job11 / missing
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with pytest.raises(cont.ContinuationRefused):
        cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)


def test_paid_refuses_without_a_complete_render_of_this_job(job11: Path, tmp_path: Path) -> None:
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, job11, RUN11_DIGEST, _record(RUN11_DIGEST))
    never = httpx.MockTransport(lambda _r: pytest.fail("sent before the render check"))

    def no_key(_c: Path) -> str:
        raise AssertionError("credential read before the render check")

    with pytest.raises(cont.ContinuationRefused, match="--rendered"):
        cont.paid(args, job, transport=never, read_key=no_key, now=OFF_PEAK)
    for rendered in (
        {"kind": "final-stage-probe-v1"},
        {"kind": cont.KIND, "job": job11.name, "packet_digest": RUN11_DIGEST, "complete": False},
        {"kind": cont.KIND, "job": "other", "packet_digest": RUN11_DIGEST, "complete": True},
    ):
        (tmp_path / "render.json").write_text(json.dumps(rendered))
        args.rendered = tmp_path / "render.json"
        with pytest.raises(cont.ContinuationRefused, match="render"):
            cont.paid(args, job, transport=never, read_key=no_key, now=OFF_PEAK)
    assert not list(kit["evidence"].rglob("*"))


def test_a_wrong_packet_digest_sends_nothing(job11: Path, tmp_path: Path) -> None:
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest="0" * 64, need_answers=True)
    args = _args(kit, job11, "0" * 64, _record("0" * 64))
    never = httpx.MockTransport(lambda _r: pytest.fail("sent with a wrong packet"))
    with pytest.raises(Exception, match="differs"):
        cont.paid(args, job, transport=never, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
    assert not list(kit["evidence"].rglob("*"))


def test_the_approval_record_must_be_of_this_kind_and_within_its_caps(
    job11: Path, tmp_path: Path
) -> None:
    for changes, reason in (
        ({"kind": probe.PROBE_KIND}, "kind"),
        ({"probe_call_cap": 25}, "probe_call_cap"),
        ({"probe_max_spend_usd": 2.01}, "probe_max_spend_usd"),
    ):
        problems = probe.validate_probe_approval(
            _record(RUN11_DIGEST, **changes),
            permission="continuation-test-01",
            packet_digest=RUN11_DIGEST,
            prior_calls=PRIOR_JOB_CALLS,
            overall_cap=335,
            limits=cont.LIMITS,
        )
        assert any(p.startswith(reason) for p in problems), problems
    assert not probe.validate_probe_approval(
        _record(RUN11_DIGEST),
        permission="continuation-test-01",
        packet_digest=RUN11_DIGEST,
        prior_calls=PRIOR_JOB_CALLS,
        overall_cap=335,
        limits=cont.LIMITS,
    )
    # The probe's own limits are unchanged: a continuation record is not a probe record.
    assert probe.validate_probe_approval(
        _record(RUN11_DIGEST),
        permission="continuation-test-01",
        packet_digest=RUN11_DIGEST,
        prior_calls=PRIOR_JOB_CALLS,
        overall_cap=335,
    )


def _sent() -> list[probe.Sent]:
    return [
        probe.Sent("phase7_batch_prosecution", "p" * 64, b"{}"),
        probe.Sent("phase7_batch_defense", "d" * 64, b"{}"),
    ]


def _render_stop(task: str) -> str:
    try:
        raise probe.RenderStop(f"render stops at {task}: it depends on a model answer")
    except probe.RenderStop as error:
        return cont.stop_text(error)


def test_render_complete_needs_both_first_passes_accepted() -> None:
    sent, accepted = _sent(), [{"status": "ACCEPTED"}, {"status": "ACCEPTED"}]
    later = _render_stop("phase7_rebuttal")
    assert cont.render_complete(cont.Continued(sent=sent, first_pass_outcomes=accepted, stop=later))
    assert not cont.render_complete(
        cont.Continued(sent=sent, first_pass_outcomes=accepted[:1], stop=later)
    )
    assert not cont.render_complete(
        cont.Continued(sent=sent, first_pass_outcomes=accepted, stop="ValueError")
    )
    # A RenderStop that did not end the render (another error wraps it) does not count.
    try:
        try:
            raise probe.RenderStop("render stops at phase7_rebuttal: it depends on a model answer")
        except probe.RenderStop as inner:
            raise RuntimeError("later failure") from inner
    except RuntimeError as error:
        wrapped = cont.stop_text(error)
    assert not cont.render_complete(
        cont.Continued(sent=sent, first_pass_outcomes=accepted, stop=wrapped)
    )
    assert cont.first_pass_pins(cont.Continued(sent=sent)) == {
        "phase7_batch_prosecution": "p" * 64,
        "phase7_batch_defense": "d" * 64,
    }


def test_render_is_incomplete_when_a_second_batch_group_would_go_unpinned() -> None:
    accepted = [{"status": "ACCEPTED"}, {"status": "ACCEPTED"}]
    second = _render_stop("phase7_batch_defense")
    assert not cont.render_complete(
        cont.Continued(sent=_sent(), first_pass_outcomes=accepted, stop=second)
    )


IDEA = "A secret idea sentence that must never be printed."


def test_stop_text_keeps_only_types_for_foreign_errors(tmp_path: Path) -> None:
    try:
        try:
            raise ValueError(f"field quotes the input: {IDEA}")
        except ValueError as inner:
            raise RuntimeError("wrapped") from inner
    except RuntimeError as error:
        text = cont.stop_text(error, tmp_path / "detail.txt")
    assert text == "RuntimeError <- ValueError"
    # A context hidden with ``from None`` (as the settings reader does) is not followed.
    try:
        try:
            raise ValueError(f"settings value {IDEA}")
        except ValueError:
            raise RuntimeError("settings invalid") from None
    except RuntimeError as error:
        hidden = cont.stop_text(error, tmp_path / "hidden.txt")
    assert hidden == "RuntimeError"
    assert IDEA not in (tmp_path / "hidden.txt").read_text()
    assert (tmp_path / "hidden.txt").stat().st_mode & 0o777 == 0o600
    assert IDEA in (tmp_path / "detail.txt").read_text()  # the work directory only
    own = cont.stop_text(cont.RequestNotRendered("phase7_batch_defense request 0123 differs"))
    assert own.endswith("RequestNotRendered: phase7_batch_defense request 0123 differs")


def _fake_render(path: Path, job: Path, pins: dict[str, str]) -> Path:
    path.write_text(
        json.dumps(
            {
                "kind": cont.KIND,
                "job": job.name,
                "packet_digest": RUN11_DIGEST,
                "complete": True,
                "first_pass_pins": pins,
                "batch_recovery": cont.BATCH_RECOVERY[0],
            }
        )
    )
    return path


def test_a_failed_credential_read_still_writes_the_summary(job11: Path, tmp_path: Path) -> None:
    _request(job11, IDEA)
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, job11, RUN11_DIGEST, _record(RUN11_DIGEST))
    args.rendered = _fake_render(
        tmp_path / "render.json", job11, dict.fromkeys(cont.FIRST_PASS_TASKS, "0" * 64)
    )
    never = httpx.MockTransport(lambda _r: pytest.fail("sent without a credential"))

    def missing(_c: Path) -> str:
        raise probe.ProbeRefused("private settings file missing")

    summary = cont.paid(args, job, transport=never, read_key=missing, now=OFF_PEAK)
    assert summary["stop"] and "ProbeRefused" in summary["stop"]
    assert summary["requests"] == []
    written = next(kit["evidence"].glob("*/probe-01")) / "summary.json"
    assert json.loads(written.read_text())["stop"] == summary["stop"]


def test_a_first_pass_that_differs_from_the_render_is_never_sent(
    job11: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _request(job11, IDEA)
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, job11, RUN11_DIGEST, _record(RUN11_DIGEST))
    args.rendered = _fake_render(
        tmp_path / "render.json", job11, dict.fromkeys(cont.FIRST_PASS_TASKS, "0" * 64)
    )
    never = httpx.MockTransport(lambda _r: pytest.fail("an unrendered request was sent"))
    summary = cont.paid(args, job, transport=never, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
    assert summary["stop"] and "RequestNotRendered" in summary["stop"]
    ledger = kit["jobs"] / "probe-continuation-test-01" / "model-attempts.jsonl"
    assert not ledger.exists() or not ledger.read_text().strip()
    evidence = next(kit["evidence"].glob("*/probe-01"))
    for path in [evidence / "summary.json", evidence / "preflight.json"]:
        assert IDEA not in path.read_text() and FAKE_KEY not in path.read_text()
    assert IDEA not in json.dumps(summary)
    assert IDEA not in capsys.readouterr().out


# --- slow: the recorded reference workflow, continued ------------------------------------


class _Capture:
    """The recorded reference transport, keeping each model request's task and body."""

    def __init__(self) -> None:
        from tests.fixtures.reference_alpha_transport import ReferenceHTTPRecording

        self.recording = ReferenceHTTPRecording()
        self.bodies: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.deepseek.com":
            self.bodies.append(
                (
                    probe.task_of(json.loads(request.content)),
                    hashlib.sha256(request.content).hexdigest(),
                )
            )
        return self.recording(request)


def _workflow(directory: Path) -> tuple[Path, _Capture, Any]:
    from novelty_harness.domain.assessment import AssessmentRequest
    from novelty_harness.web.assessment import run_live_assessment
    from novelty_harness.web.config import AlphaSettings

    capture = _Capture()
    original = httpx.AsyncClient

    def clients(**kwargs: Any) -> httpx.AsyncClient:
        return original(transport=httpx.MockTransport(capture), **kwargs)

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-only-owner-password",
            "execution_profile": cont.PROFILE,
            "model": probe.MODEL,
            "max_model_calls": 33,
            "max_report_calls": 0,
            "max_output_tokens": probe.MAX_OUTPUT_TOKENS,
        }
    )
    text = capture.recording.input_text
    request = AssessmentRequest(
        idea_id="idea_reference_alpha", input_text=text, as_of=date(2026, 11, 29)
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", clients)
        result = asyncio.run(
            run_live_assessment(
                request, settings=settings, data_dir=directory, progress=lambda _s: None
            )
        )
    _request(directory, text)
    return directory, capture, result


def test_continuation_reproduces_the_recorded_workflow_from_its_saved_store(
    tmp_path: Path,
) -> None:
    directory, workflow, result = _workflow(tmp_path / ("c" * 32))
    check_continuation(directory, workflow.bodies, result.report_id, tmp_path)
    check_reuse(directory, workflow.bodies, tmp_path)
    check_session(directory, workflow.bodies, tmp_path)


_FRESH_IDS = re.compile(
    rb"p8report\\?_[0-9a-f]{64}|p8invoke\\?_[0-9a-f]{32}"
    rb"|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(?:\+00:00|Z)?"
)


def _fresh_ids_masked(path: Path) -> bytes:
    """A report export with the report ID, invocation IDs and times masked."""
    return _FRESH_IDS.sub(b"*", path.read_bytes())


def check_continuation(
    directory: Path, bodies: list[tuple[str, str]], report_id: str, tmp_path: Path
) -> None:
    """The continuation of a recorded workflow's job folder (also run by hand on a kept
    copy while developing)."""
    original = [tuple(b) for b in bodies if b[0] in PHASE7]
    assert original, "the recorded workflow made no Phase 7 request"
    before = _snapshot(directory)

    # The packet digest the workflow sealed (read the same way the tool does).
    loaded = cont.Job.load(directory, expect_packet_digest="", need_answers=False)
    from novelty_harness.adjudication.packet import build_adjudication_case
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )

    repository = SqlAlchemyEvidenceGraphRepository(
        loaded.asm_dir / "phase5" / "evidence_graph.sqlite3", read_only=True
    )
    try:
        context = repository.load_phase7_context(loaded.assessment_id, context_id=loaded.context_id)
        digest = build_adjudication_case(
            context,
            repository.load_phase6_assessment(
                loaded.assessment_id, snapshot_id=context.snapshot_id
            ),
        ).digest
    finally:
        repository.close()

    job = cont.Job.load(directory, expect_packet_digest=digest, need_answers=True)
    rendered = cont.render(job, tmp_path / "render")
    assert rendered["complete"], rendered["stop"]
    firsts = {t: h for t, h in reversed(original) if t in cont.FIRST_PASS_TASKS}
    assert rendered["first_pass_pins"] == firsts  # the workflow's own first requests

    kit = _kit(tmp_path)
    args = _args(kit, directory, digest, _record(digest))
    args.rendered = tmp_path / "render" / "render.json"
    replay = _Capture()
    summary = cont.paid(
        args,
        job,
        transport=httpx.MockTransport(replay),
        read_key=lambda _c: FAKE_KEY,
        now=OFF_PEAK,
    )
    assert summary["stop"] is None, summary["stop"]
    # ADR-094: the paid step ends at freeze; the report is owed to the zero-call step.
    assert summary["adjudication_id"] and summary["report_id"] is None
    assert summary["report_step"]["owed"] is True and not summary["outputs"]
    paid_dir = next(kit["evidence"].glob("*/probe-01"))
    store_before = (paid_dir / "work" / cont.PAID_STORE).read_bytes()
    reported = cont.report_only(job, paid_dir, tmp_path / "report-1")
    assert reported["stop"] is None, reported["stop"]
    assert (
        reported["model_calls"] == 0 and reported["adjudication_id"] == summary["adjudication_id"]
    )
    assert {"md", "json", "yaml", "summary.md", "evidence.md"} <= set(reported["outputs"])
    # Repeatable from the same frozen store, which it never changes.
    again = cont.report_only(job, paid_dir, tmp_path / "report-2")
    assert again["stop"] is None and again["adjudication_id"] == reported["adjudication_id"]
    # Each compile draws fresh report invocation IDs and times (phase8_execution and
    # phase8_sections), so the report ID differs; everything else is the same.
    for name in ("summary.md", "evidence.md", "md"):
        assert _fresh_ids_masked(Path(again["output_paths"][name])) == _fresh_ids_masked(
            Path(reported["output_paths"][name])
        )
    assert (paid_dir / "work" / cont.PAID_STORE).read_bytes() == store_before
    with pytest.raises(cont.ContinuationRefused, match="not empty"):
        cont.report_only(job, paid_dir, tmp_path / "report-2")
    # Every Phase 7 request equals the live workflow's own, byte for byte, and nothing else
    # (no Phase 1 to 6 request, no report request) was sent.
    assert Counter(replay.bodies) == Counter(original)
    # The first passes in the same order (later calls may run concurrently).
    assert [b for b in replay.bodies if b[0] in cont.FIRST_PASS_TASKS] == [
        b for b in original if b[0] in cont.FIRST_PASS_TASKS
    ]
    sent = len(replay.bodies)
    ledger = kit["jobs"] / "probe-continuation-test-01"
    assert len((ledger / "model-attempts.jsonl").read_text().splitlines()) == sent
    assert len((ledger / "model-usage-live.jsonl").read_text().splitlines()) == sent
    assert live_smoke.ledger_total(kit["jobs"])[0] == PRIOR_JOB_CALLS + sent
    evidence = next(kit["evidence"].glob("*/probe-01"))
    for path in [*evidence.rglob("*"), *ledger.rglob("*")]:
        if path.is_file():
            assert FAKE_KEY.encode() not in path.read_bytes()
    assert _snapshot(directory) == before  # the job folder is only read
    assert report_id != reported["report_id"]  # a new run beside the job's own
    with pytest.raises(cont.ContinuationRefused, match="already used"):
        again = _args(
            kit, directory, digest, _record(digest, prior_actual_calls=PRIOR_JOB_CALLS + sent)
        )
        again.rendered = args.rendered
        cont.paid(
            again,
            job,
            transport=httpx.MockTransport(replay),
            read_key=lambda _c: pytest.fail("credential read on a refused continuation"),
            now=OFF_PEAK,
        )


def test_the_runner_metadata_mirrors_the_reference_profile() -> None:
    """ADR-083: as web.assessment's runner(), only compact_role runners (rebuttal and
    judge) carry the named step recovery note; batches carry their own note."""
    import ast
    import inspect

    from novelty_harness.adjudication.step_recovery import STEP_RECOVERY_KEY

    tree = ast.parse(inspect.getsource(cont))
    branches: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name):
            keys = {
                ast.unparse(target.slice)
                for statement in node.body
                if isinstance(statement, ast.Assign)
                for target in statement.targets
                if isinstance(target, ast.Subscript) and ast.unparse(target.value) == "metadata"
            }
            if keys:
                branches[node.test.id] = keys
    assert "STEP_RECOVERY_KEY" in branches["compact_role"]
    assert "STEP_RECOVERY_KEY" not in branches["batch"]
    assert STEP_RECOVERY_KEY == "phase7_step_recovery_note"


def test_paid_refuses_a_render_of_another_batch_recovery_selector(
    job11: Path, tmp_path: Path
) -> None:
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, job11, RUN11_DIGEST, _record(RUN11_DIGEST))
    before = cont.BATCH_RECOVERY[0]
    never = httpx.MockTransport(lambda _r: pytest.fail("sent before the render check"))
    try:
        for selector in cont.BATCH_RECOVERIES:
            cont.set_batch_recovery(selector)
            other = next(s for s in cont.BATCH_RECOVERIES if s != selector)
            args.rendered = _fake_render(
                tmp_path / "render.json", job11, dict.fromkeys(cont.FIRST_PASS_TASKS, "0" * 64)
            )
            cont.set_batch_recovery(other)  # the render was made under the other one
            with pytest.raises(cont.ContinuationRefused, match="batch recovery selector"):
                cont.paid(args, job, transport=never, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
        with pytest.raises(cont.ContinuationRefused):
            cont.set_batch_recovery("patch-v2")
    finally:
        cont.set_batch_recovery(before)
    assert not list(kit["evidence"].rglob("*"))


def check_reuse(directory: Path, bodies: list[tuple[str, str]], tmp_path: Path) -> None:
    """ADR-093: a second continuation reuses the first one's accepted first passes. No
    first-pass request reaches the transport, the ledger or the live usage journal; every
    later request is the workflow's own; the reader report states the reuse."""
    original = [tuple(b) for b in bodies if b[0] in PHASE7]
    later = [b for b in original if b[0] not in cont.FIRST_PASS_TASKS]
    first = next((tmp_path / "evidence").glob("*/probe-01"))
    digest = json.loads((first / "summary.json").read_text())["packet_digest"]
    job = cont.Job.load(directory, expect_packet_digest=digest, need_answers=True)
    reuse = cont.Reuse.load(first, job)
    rendered = cont.render(job, tmp_path / "render-reuse", reuse)
    assert rendered["complete"], rendered["stop"]
    assert rendered["first_passes"] == reuse.describe()
    assert rendered["first_pass_pins"] == reuse.request_pins()

    kit = {
        "jobs": tmp_path / "jobs",
        "evidence": tmp_path / "evidence",
        "root": tmp_path / "kit-reuse",
    }
    kit["root"].mkdir()
    before = live_smoke.ledger_total(kit["jobs"])[0]
    record = _record(digest, probe_permission="continuation-test-02", prior_actual_calls=before)
    args = _args(kit, directory, digest, record)
    args.rendered = tmp_path / "render-reuse" / "render.json"
    replay = _Capture()
    with pytest.MonkeyPatch.context() as env:
        # Paid reuse refuses any proxy variable; the mock transport sends nothing, so the
        # test clears them (a CI or cloud runner may set one).
        for name in cont.PROXY_VARIABLES:
            env.delenv(name, raising=False)
            env.delenv(name.lower(), raising=False)
        summary = cont.paid(
            args,
            job,
            transport=httpx.MockTransport(replay),
            read_key=lambda _c: FAKE_KEY,
            now=OFF_PEAK,
            reuse=reuse,
        )
    assert summary["stop"] is None, summary["stop"]
    assert summary["adjudication_id"] and summary["first_passes"] == reuse.describe()
    assert not [b for b in replay.bodies if b[0] in cont.FIRST_PASS_TASKS]
    assert Counter(replay.bodies) == Counter(later)
    sent = len(replay.bodies)
    ledger = kit["jobs"] / "probe-continuation-test-02"
    assert len((ledger / "model-attempts.jsonl").read_text().splitlines()) == sent
    assert len((ledger / "model-usage-live.jsonl").read_text().splitlines()) == sent
    assert live_smoke.ledger_total(kit["jobs"])[0] == before + sent
    second = next(kit["evidence"].glob("*/probe-02"))
    assert len(list((second / "sent").glob("*.reused-not-sent.json"))) == 2
    assert sum(1 for r in summary["requests"] if r.get("reused_not_sent")) == 2
    reported = cont.report_only(job, second, tmp_path / "report-reuse")
    assert reported["stop"] is None, reported["stop"]
    summary_md = Path(reported["output_paths"]["summary.md"]).read_text()
    evidence_md = Path(reported["output_paths"]["evidence.md"]).read_text()
    assert "**How this run was made.**" in summary_md and "probe-01" in summary_md
    assert "## G. Reused first passes" in evidence_md


def test_a_render_without_the_selector_key_is_read_as_named_rule_v1(
    job11: Path, tmp_path: Path
) -> None:
    """A render made before ADR-087 has no "batch_recovery" key: it was named-rule-v1,
    so a patch-v1 paid step refuses it (fail-safe), and nothing is sent."""
    assert cont.LEGACY_RENDER_BATCH_RECOVERY == "named-rule-v1"
    kit = _kit(tmp_path)
    job = cont.Job.load(job11, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    args = _args(kit, job11, RUN11_DIGEST, _record(RUN11_DIGEST))
    before = cont.BATCH_RECOVERY[0]
    never = httpx.MockTransport(lambda _r: pytest.fail("sent before the render check"))
    path = _fake_render(
        tmp_path / "render.json", job11, dict.fromkeys(cont.FIRST_PASS_TASKS, "0" * 64)
    )
    legacy = json.loads(path.read_text())
    del legacy["batch_recovery"]
    path.write_text(json.dumps(legacy))
    args.rendered = path
    try:
        cont.set_batch_recovery("patch-v1")
        with pytest.raises(cont.ContinuationRefused, match="batch recovery selector"):
            cont.paid(args, job, transport=never, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
    finally:
        cont.set_batch_recovery(before)
    assert not list(kit["evidence"].rglob("*"))


class _StopAtFirstJudge(_Capture):
    """The recorded transport, failing the first judge request (a stop part-way)."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if probe.task_of(json.loads(request.content)) == "phase7_judge":
            raise httpx.ConnectError("test stop at the first judge", request=request)
        return super().__call__(request)


def _paid_run(
    kit: dict[str, Path],
    directory: Path,
    digest: str,
    job: Any,
    *,
    permission: str,
    rendered: Path,
    transport: _Capture,
    reuse: Any = None,
) -> dict[str, Any]:
    before = live_smoke.ledger_total(kit["jobs"])[0]
    record = _record(digest, probe_permission=permission, prior_actual_calls=before)
    args = _args(kit, directory, digest, record)
    args.rendered = rendered
    with pytest.MonkeyPatch.context() as env:
        for name in cont.PROXY_VARIABLES:
            env.delenv(name, raising=False)
            env.delenv(name.lower(), raising=False)
        return cont.paid(
            args,
            job,
            transport=httpx.MockTransport(transport),
            read_key=lambda _c: FAKE_KEY,
            now=OFF_PEAK,
            reuse=reuse,
        )


_RUN_IDENTITY = re.compile(
    r"^(p7batchinvoke|p7batchoutcome|p7batchitem|wirereservation|wirecheckpoint)_[0-9a-f]+$"
)


def _frozen_findings(paid: Path, adjudication_id: str) -> Any:
    """The frozen document with the run's own identities masked by kind and position."""
    with contextlib.closing(
        sqlite3.connect(f"file:{paid / 'work' / 'phase6.sqlite3'}?mode=ro", uri=True)
    ) as store:
        (document,) = store.execute(
            "select document_json from phase7_frozen_manifests where adjudication_id = ?",
            (adjudication_id,),
        ).fetchone()
    frozen = json.loads(document)
    del frozen["adjudication_id"], frozen["frozen_at"]
    seen: dict[str, str] = {}

    def mask(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: mask(v) for k, v in cast(dict[str, Any], value).items()}
        if isinstance(value, list):
            return [mask(v) for v in cast(list[Any], value)]
        if isinstance(value, str) and (match := _RUN_IDENTITY.match(value)):
            return seen.setdefault(value, f"{match.group(1)}#{len(seen)}")
        return value

    return mask(frozen)


def check_session(directory: Path, bodies: list[tuple[str, str]], tmp_path: Path) -> None:
    """ADR-096: a paid continuation that stopped at its first judge is carried on from
    every answer it received. The carried-on run sends only the requests from the stop
    on, writes ledger rows only for those, freezes the same findings as the full run,
    and its reader report states the reused answers."""
    original = [(t, h) for t, h in bodies if t in PHASE7]
    first = next((tmp_path / "evidence").glob("*/probe-01"))
    full = json.loads((first / "summary.json").read_text())
    digest = full["packet_digest"]
    job = cont.Job.load(directory, expect_packet_digest=digest, need_answers=True)
    kit = {"jobs": tmp_path / "jobs", "evidence": tmp_path / "evidence", "root": tmp_path}

    # 1. A paid run that stops at its first judge request.
    (tmp_path / "kit-stop").mkdir()
    kit["root"] = tmp_path / "kit-stop"
    stopping = _StopAtFirstJudge()
    stopped = _paid_run(
        kit,
        directory,
        digest,
        job,
        permission="continuation-test-03",
        rendered=tmp_path / "render" / "render.json",
        transport=stopping,
    )
    assert stopped["stop"] is not None and stopped["adjudication_id"] is None
    assert not [b for b in stopping.bodies if b[0] == "phase7_judge"]
    source = next(kit["evidence"].glob("*/probe-03"))

    # 2. The render walks the stopped run's answers and stops at the judge.
    reuse = cont.SessionReuse.load(source, job)
    rendered = cont.render(job, tmp_path / "render-session", reuse)
    assert rendered["complete"], rendered["stop"]
    assert rendered["reused_session"] == reuse.describe()
    walked = [r["request_sha256"] for r in rendered["walk"]]
    assert walked == [h for _t, h in stopping.bodies]  # everything answered before
    assert not Counter(stopping.bodies) - Counter(original)  # the workflow's own requests
    assert len(rendered["requests_after_walk"]) == 1

    # 3. The carried-on paid run sends only the rest, and freezes the same findings.
    (tmp_path / "kit-session").mkdir()
    kit["root"] = tmp_path / "kit-session"
    before = live_smoke.ledger_total(kit["jobs"])[0]
    carry = _Capture()
    reuse = cont.SessionReuse.load(source, job)
    summary = _paid_run(
        kit,
        directory,
        digest,
        job,
        permission="continuation-test-04",
        rendered=tmp_path / "render-session" / "render.json",
        transport=carry,
        reuse=reuse,
    )
    assert summary["stop"] is None, summary["stop"]
    # Each run draws its own batch invocation, outcome, item and wire identities, so the
    # frozen ID differs (it does for an ADR-093 reuse run too); the frozen findings match.
    second = next(kit["evidence"].glob("*/probe-04"))
    assert summary["adjudication_id"] and summary["adjudication_id"] != full["adjudication_id"]
    assert _frozen_findings(second, summary["adjudication_id"]) == _frozen_findings(
        first, full["adjudication_id"]
    )
    assert Counter(carry.bodies) == Counter(original) - Counter(stopping.bodies)
    sent = len(carry.bodies)
    assert live_smoke.ledger_total(kit["jobs"])[0] == before + sent
    ledger = kit["jobs"] / "probe-continuation-test-04"
    assert len((ledger / "model-usage-live.jsonl").read_text().splitlines()) == sent
    assert len(list((second / "sent").glob("*.reused-not-sent.json"))) == len(walked)
    assert summary["walk"] == rendered["walk"] and summary["walk_calls"] == 0
    reported = cont.report_only(job, second, tmp_path / "report-session")
    assert reported["stop"] is None, reported["stop"]
    evidence_md = Path(reported["output_paths"]["evidence.md"]).read_text()
    summary_md = Path(reported["output_paths"]["summary.md"]).read_text()
    assert "carried on from an earlier session" in summary_md and "probe-03" in summary_md
    assert "## G. Reused earlier answers" in evidence_md
