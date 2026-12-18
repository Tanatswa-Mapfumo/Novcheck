"""Job-folder final-stage probe (scripts/job_final_stage_probe.py), on a synthetic job
folder built from the run 11 fixture (tests never read a real job or the evidence
directory). Mock transports only: no network, no credential, no paid call."""

import ast
import gzip
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from scripts import final_stage_probe as probe
from scripts import job_final_stage_probe as job_probe
from scripts import live_smoke
from tests.unit.web.test_final_stage_probe import FAKE_KEY, PRIOR_JOB_CALLS, _record

FIXTURE = probe.DEFAULT_STATE
STATE = probe.SavedState.load(FIXTURE)
DIGEST = STATE.expected["packet_digest"]
OFF_PEAK = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
# The run 11 probe's rendered first-pass requests (final_stage_probe.py --render).
PROSECUTION_FIRST = "2f6989d2608c7d90ac14e37bea426f5159249c23516151f6b4d83c9a7bc42a1e"
DEFENSE_FIRST = "011888167e08af3cf39d76d67f2fccfc7ab76e1c47b97ba4c3d6976b7c805476"


def _job(root: Path) -> Path:
    """A job folder shaped like a real one: its graph, metadata-only journal rows, then a
    Phase 7 reservation of the job's own (which the probe must not copy), and the saved
    answers as repr strings in model-results.jsonl."""
    job = root / ("b" * 32)
    graph = job / "runs" / "asm_fixture" / "phase5"
    graph.mkdir(parents=True)
    with gzip.open(FIXTURE / "phase6.sqlite3.gz", "rb") as packed:
        (graph / "evidence_graph.sqlite3").write_bytes(packed.read())
    prefix = (FIXTURE / "attempts-prefix.jsonl").read_text()
    (job / "model-attempts.jsonl").write_text(prefix + '{"contract_kind":"foreign"}\n')
    rows = [{"task": "map_evidence", "result": repr({"data": {}})}]
    for task in job_probe.TASKS:
        rows.append({"task": task, "result": repr({"data": json.loads(STATE.v4_answer(task))})})
    (job / "model-results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return job


@pytest.fixture
def job(tmp_path: Path) -> Path:
    return _job(tmp_path)


def test_load_reads_one_root_context_and_the_first_answers(job: Path) -> None:
    state = job_probe.JobState.load(job, arm="A", expect_packet_digest=DIGEST)
    assert state.expected["assessment_context_id"] == STATE.expected["assessment_context_id"]
    assert state.expected["attempt_token"] != STATE.expected["attempt_token"]
    for task in job_probe.TASKS:
        assert json.loads(state.v4_answer(task)) == json.loads(STATE.v4_answer(task))


@pytest.mark.parametrize("missing", ["runs", "model-results.jsonl"])
def test_an_incomplete_job_folder_is_refused(job: Path, missing: str) -> None:
    target = job / missing
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with pytest.raises((job_probe.JobRefused, FileNotFoundError)):
        job_probe.JobState.load(job, arm="A", expect_packet_digest=DIGEST)


def test_restore_reads_the_job_only_and_drops_its_phase7_reservations(
    job: Path, tmp_path: Path
) -> None:
    before = {p: p.read_bytes() for p in job.rglob("*") if p.is_file()}
    state = job_probe.JobState.load(job, arm="B", expect_packet_digest=DIGEST)
    database, journal = state.restore(tmp_path / "work")
    assert database.read_bytes()  # a full copy
    assert journal.read_text() == (FIXTURE / "attempts-prefix.jsonl").read_text()
    assert {p: p.read_bytes() for p in job.rglob("*") if p.is_file()} == before
    with pytest.raises(job_probe.JobRefused, match="already exists"):
        state.restore(tmp_path / "work")


def test_repaired_removes_only_refused_passage_ids() -> None:
    answer = json.dumps(
        {
            "items": [
                {
                    "challenges": [
                        {"comparison_ids": ["cls_a"], "passage_ids": ["p1", "p2"], "x": 1},
                        {"comparison_ids": [], "passage_ids": ["p1"]},
                    ]
                }
            ]
        }
    )
    fixed = json.loads(job_probe.repaired(answer, {"cls_a": frozenset({"p1"})}))
    first, second = fixed["items"][0]["challenges"]
    assert first == {"comparison_ids": ["cls_a"], "passage_ids": ["p1"], "x": 1}
    assert second["passage_ids"] == []


def test_render_reproduces_the_run11_probe_and_renders_arm_b_offline(
    job: Path, tmp_path: Path
) -> None:
    summary = job_probe.render(job, DIGEST, tmp_path / "out")
    assert summary["credential_read"] is False and summary["network"] is False
    arm_a, arm_b = summary["arms"]["A"], summary["arms"]["B"]
    assert arm_a["packet_digest"] == arm_b["packet_digest"] == DIGEST
    firsts = {r["task"]: r["body_sha256"] for r in reversed(arm_a["requests"])}
    # Same packet, same production path as final_stage_probe: the same first requests.
    assert firsts == {
        "phase7_batch_prosecution": PROSECUTION_FIRST,
        "phase7_batch_defense": DEFENSE_FIRST,
    }
    assert arm_b["offline_first_answers"] == list(job_probe.TASKS) or set(
        arm_b["offline_first_answers"]
    ) == set(job_probe.TASKS)
    seen: set[str] = set()
    for index, request in enumerate(arm_b["requests"], start=1):
        body = json.loads(
            (
                tmp_path / "out" / "rendered" / "arm-b" / f"{index:02d}-{request['task']}.json"
            ).read_bytes()
        )
        instruction = body["messages"][0]["content"]
        first = request["task"] not in seen
        seen.add(request["task"])
        assert ("Rejected rule: " in instruction) == (not first)
        assert probe.PLACEHOLDER_KEY not in json.dumps(body)
    assert arm_b["sent_to_model"] == len(arm_b["requests"]) - 2 >= 1


class _Network(httpx.AsyncBaseTransport):
    """Stands in for the model: answers with the saved answer each time."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        task = probe.task_of(json.loads(request.content))
        self.calls.append(task)
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=probe._sse(STATE.v4_answer(task)),  # pyright: ignore[reportPrivateUsage]
        )


def _kit(tmp_path: Path) -> dict[str, Path]:
    jobs = tmp_path / "jobs"
    prior = jobs / ("a" * 32)
    prior.mkdir(parents=True)
    (prior / "model-attempts.jsonl").write_text('{"attempt":1}\n{"attempt":2}\n{"attempt":3}\n')
    (prior / "status.json").write_text('{"state":"succeeded"}')
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    return {"jobs": jobs, "evidence": evidence, "root": tmp_path}


def _args(kit: dict[str, Path], job: Path, record: dict[str, Any]) -> Any:
    import argparse

    path = kit["root"] / "approval.json"
    path.write_text(json.dumps(record))
    return argparse.Namespace(
        job=job,
        expect_packet_digest=DIGEST,
        out=None,
        config=kit["root"] / "never-read.env",
        jobs_dir=kit["jobs"],
        evidence_root=kit["evidence"],
        approval_record=path,
        probe_permission="probe-run11-adr065",
        assumed_input_tokens_per_call=probe.DEFAULT_ASSUMED_INPUT_TOKENS,
        deadline_seconds=1800,
        overall_cap=335,
        render=False,
        i_approve_paid_probe=True,
    )


def test_paid_counts_only_what_reaches_the_model(tmp_path: Path) -> None:
    kit = _kit(tmp_path)
    job = _job(tmp_path / "jobfolder")
    network = _Network()
    summary = job_probe.paid(
        _args(kit, job, _record()), transport=network, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK
    )
    sent = len(network.calls)
    paid_requests = sum(a["sent_to_model"] for a in summary["arms"].values())
    assert sent == paid_requests and 2 < sent <= 6
    ledger = kit["jobs"] / "probe-probe-run11-adr065"
    assert len((ledger / "model-attempts.jsonl").read_text().splitlines()) == sent
    assert live_smoke.ledger_total(kit["jobs"])[0] == PRIOR_JOB_CALLS + sent
    # Arm B's first answers never reached the network.
    assert set(summary["arms"]["B"]["offline_first_answers"]) == set(job_probe.TASKS)
    evidence = next(kit["evidence"].glob("*/probe-01"))
    for path in [*evidence.rglob("*"), *ledger.rglob("*")]:
        if path.is_file():
            assert FAKE_KEY.encode() not in path.read_bytes()
    with pytest.raises(probe.ProbeRefused, match="already used"):
        job_probe.paid(
            _args(kit, job, _record(prior_actual_calls=PRIOR_JOB_CALLS + sent)),
            transport=network,
            read_key=lambda _c: pytest.fail("credential read on a refused probe"),
            now=OFF_PEAK,
        )


def test_a_wrong_expected_digest_sends_nothing(tmp_path: Path) -> None:
    kit = _kit(tmp_path)
    job = _job(tmp_path / "jobfolder")
    args = _args(kit, job, _record(packet_digest="0" * 64))
    args.expect_packet_digest = "0" * 64
    network = _Network()
    with pytest.raises(job_probe.JobRefused, match="differs"):
        job_probe.paid(
            args,
            transport=network,
            read_key=lambda _c: pytest.fail("credential read before the digest check"),
            now=OFF_PEAK,
        )
    assert network.calls == [] and not list(kit["evidence"].rglob("probe-approval.json"))


def test_result_rows_are_python_reprs() -> None:
    # model-results.jsonl stores repr strings: the loader parses them with literal_eval.
    assert ast.literal_eval(repr({"data": {"items": []}})) == {"data": {"items": []}}
