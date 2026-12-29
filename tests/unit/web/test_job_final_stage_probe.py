"""Job-folder final-stage probe (scripts/job_final_stage_probe.py), on a synthetic job
folder built from the run 11 fixture (tests never read a real job or the evidence
directory). Mock transports only: no network, no credential, no paid call."""

import asyncio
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
from scripts.live_smoke import MODEL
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
    rows: list[dict[str, Any]] = [{"task": "map_evidence", "result": {"raw_text": "{}"}}]
    for task in job_probe.TASKS:
        raw = STATE.v4_answer(task)
        rows.append({"task": task, "result": {"data": json.loads(raw), "raw_text": raw}})
    (job / "model-results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    # ADR-136: a real job's end-of-run observations name the model that answered.
    (job / "model-observations.jsonl").write_text(json.dumps({"actual_model": MODEL}) + "\n")
    return job


@pytest.fixture
def job(tmp_path: Path) -> Path:
    return _job(tmp_path)


def test_load_reads_one_root_context_and_the_first_answers(job: Path) -> None:
    state = job_probe.JobState.load(job, arm="A", expect_packet_digest=DIGEST)
    assert state.expected["assessment_context_id"] == STATE.expected["assessment_context_id"]
    assert state.expected["attempt_token"] != STATE.expected["attempt_token"]
    for task in job_probe.TASKS:
        assert state.v4_answer(task) == STATE.v4_answer(task)  # the exact raw text


@pytest.mark.parametrize("missing", ["runs", "model-results.jsonl"])
def test_an_incomplete_job_folder_is_refused(job: Path, missing: str) -> None:
    target = job / missing
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with pytest.raises(job_probe.JobRefused):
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
        rendered=None,
    )


def test_render_then_paid_reproduce_the_rendered_requests(tmp_path: Path) -> None:
    """Render (run 11's first requests reproduced, Arm B rendered offline), then a paid
    run on mock transport pinned to that render: only network requests are counted."""
    job = _job(tmp_path / "jobfolder")
    before = {p: p.read_bytes() for p in job.rglob("*") if p.is_file()}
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
    assert set(arm_b["offline_first_answers"]) == set(job_probe.TASKS)
    seen: set[str] = set()
    for index, request in enumerate(arm_b["requests"], start=1):
        name = f"{index:02d}-{request['task']}.json"
        body = json.loads((tmp_path / "out" / "rendered" / "arm-b" / name).read_bytes())
        instruction = body["messages"][0]["content"]
        first = request["task"] not in seen
        seen.add(request["task"])
        assert ("Rejected rule: " in instruction) == (not first)
        assert probe.PLACEHOLDER_KEY not in json.dumps(body)
    retries = arm_b["sent_to_model"]
    assert retries == len(arm_b["requests"]) - 2 >= 1

    kit = _kit(tmp_path)
    network = _Network()
    args = _args(kit, job, _record())
    args.rendered = tmp_path / "out" / "render.json"
    paid = job_probe.paid(args, transport=network, read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
    sent = len(network.calls)
    assert sent == sum(a["sent_to_model"] for a in paid["arms"].values())
    # The mock answers attempt 2 with the unrepaired saved answer, so an Arm B role may
    # be rejected again and end its run before the other role's attempt 2 (as in run 15).
    # Arm B runs first, so the spend stop (unmeasured mock calls are priced worst case)
    # can only cut Arm A short.
    detail = json.dumps({"stops": paid["stops"], **{a: v["stop"] for a, v in paid["arms"].items()}})
    assert 1 <= paid["arms"]["B"]["sent_to_model"] <= retries, detail
    assert paid["arms"]["A"]["sent_to_model"] >= 1, detail
    assert sent <= 6
    assert paid["arms"]["B"]["requests"] == arm_b["requests"][: len(paid["arms"]["B"]["requests"])]
    assert set(paid["arms"]["B"]["offline_first_answers"]) == set(job_probe.TASKS)
    ledger = kit["jobs"] / "probe-probe-run11-adr065"
    assert len((ledger / "model-attempts.jsonl").read_text().splitlines()) == sent
    # Arm B's offline answers stay out of the spend stop's usage journal.
    usage = (ledger / "model-usage-live.jsonl").read_text().splitlines()
    assert len(usage) == sent
    assert live_smoke.ledger_total(kit["jobs"])[0] == PRIOR_JOB_CALLS + sent
    evidence = next(kit["evidence"].glob("*/probe-01"))
    assert (evidence / "summary.json").exists()
    for path in [*evidence.rglob("*"), *ledger.rglob("*")]:
        if path.is_file():
            assert FAKE_KEY.encode() not in path.read_bytes()
    assert {p: p.read_bytes() for p in job.rglob("*") if p.is_file()} == before
    with pytest.raises(probe.ProbeRefused, match="already used"):
        again = _args(kit, job, _record(prior_actual_calls=PRIOR_JOB_CALLS + sent))
        again.rendered = args.rendered
        job_probe.paid(
            again,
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


def test_unreadable_or_stale_saved_answers_are_refused(job: Path) -> None:
    rows = (job / "model-results.jsonl").read_text().splitlines()
    for bad in (
        "datetime.datetime(2026, 1, 1)",  # a repr literal_eval cannot read
        repr({"raw_text": json.dumps({"items": [{"prompt_version": "p7-prosecutor-v1"}]})}),
    ):
        row = json.loads(rows[1]) | {"result": bad}
        (job / "model-results.jsonl").write_text("\n".join([rows[0], json.dumps(row), *rows[2:]]))
        with pytest.raises(job_probe.JobRefused):
            job_probe.JobState.load(job, arm="A", expect_packet_digest=DIGEST)


def test_paid_requires_a_render_of_this_job(tmp_path: Path) -> None:
    kit = _kit(tmp_path)
    job = _job(tmp_path / "jobfolder")
    args = _args(kit, job, _record())
    incomplete = {
        "job": job.name,
        "packet_digest": DIGEST,
        "arms": {"A": {"requests": []}, "B": {"stop": None, "requests": []}},
    }
    for rendered in (None, {"job": "other", "packet_digest": DIGEST, "arms": {}}, incomplete):
        if rendered is None:
            args.rendered = None
        else:
            args.rendered = tmp_path / "render.json"
            args.rendered.write_text(json.dumps(rendered))
        with pytest.raises(probe.ProbeRefused):
            job_probe.paid(
                args, transport=_Network(), read_key=lambda _c: pytest.fail("key"), now=OFF_PEAK
            )
    assert not list(kit["evidence"].rglob("probe-approval.json"))


def test_rendered_pins_take_arm_a_firsts_and_arm_b_retries() -> None:
    summary = {
        "arms": {
            "A": {
                "requests": [
                    {"task": "p", "body_sha256": "a1"},
                    {"task": "d", "body_sha256": "a2"},
                    {"task": "p", "body_sha256": "a3"},
                ]
            },
            "B": {
                "requests": [
                    {"task": "p", "body_sha256": "b1"},
                    {"task": "d", "body_sha256": "b2"},
                    {"task": "p", "body_sha256": "b3"},
                    {"task": "d", "body_sha256": "b4"},
                ]
            },
        }
    }
    assert job_probe.rendered_pins(summary) == {
        "A": frozenset({"a1", "a2"}),
        "B": frozenset({"b3", "b4"}),
    }


@pytest.mark.asyncio
async def test_offline_first_refuses_a_resend_or_a_third_request(job: Path) -> None:
    state = job_probe.JobState.load(job, arm="B", expect_packet_digest=DIGEST)
    forwarded: list[bytes] = []

    async def send(request: httpx.Request) -> httpx.Response:
        forwarded.append(request.content)
        return httpx.Response(200)

    hybrid = job_probe.OfflineFirst(state, send)
    task = "phase7_batch_prosecution"

    def request(text: str) -> httpx.Request:
        body = {"messages": [{"content": f"Task: {task}\n{text}"}]}
        return httpx.Request("POST", probe.ENDPOINT, content=json.dumps(body).encode())

    first = request("first")
    assert hybrid.is_offline(first)
    await hybrid.handle_async_request(first)
    for bad in (request("first"), request("no note")):
        with pytest.raises(probe.RenderStop):
            await hybrid.handle_async_request(bad)
    await hybrid.handle_async_request(request("Rejected rule: x"))
    with pytest.raises(probe.RenderStop):
        await hybrid.handle_async_request(request("Rejected rule: y"))
    assert len(forwarded) == 1


def test_an_arm_failure_or_deadline_still_writes_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit = _kit(tmp_path)
    job = _job(tmp_path / "jobfolder")
    args = _args(kit, job, _record())
    args.rendered = tmp_path / "render.json"
    args.rendered.write_text(
        json.dumps(
            {
                "job": job.name,
                "packet_digest": DIGEST,
                "arms": {
                    "A": {
                        "requests": [
                            {"task": "phase7_batch_prosecution", "body_sha256": "a1"},
                            {"task": "phase7_batch_defense", "body_sha256": "a2"},
                        ]
                    },
                    "B": {
                        "stop": None,
                        "requests": [
                            {"task": "phase7_batch_prosecution", "body_sha256": "b1"},
                            {"task": "phase7_batch_prosecution", "body_sha256": "b2"},
                        ],
                    },
                },
            }
        )
    )

    async def broken(arm: str, *a: Any, **k: Any) -> Any:
        if arm == "B":  # the first arm in paid order
            raise RuntimeError("arm B broke")
        await asyncio.sleep(3600)

    monkeypatch.setattr(job_probe, "_arm", broken)
    args.deadline_seconds = 1800
    monkeypatch.setattr(job_probe.asyncio, "wait_for", _short_wait)
    summary = job_probe.paid(args, transport=_Network(), read_key=lambda _c: FAKE_KEY, now=OFF_PEAK)
    assert summary["stops"]["B"] == "RuntimeError: arm B broke"
    assert summary["stops"]["A"].startswith("TimeoutError")
    evidence = next(kit["evidence"].glob("*/probe-01"))
    assert json.loads((evidence / "summary.json").read_text())["stops"] == summary["stops"]


_WAIT_FOR = asyncio.wait_for


async def _short_wait(awaitable: Any, timeout: float) -> Any:
    return await _WAIT_FOR(awaitable, timeout=0.5)


def test_patch_for_names_only_the_changed_findings() -> None:
    answer = json.dumps(
        {
            "items": [
                {"challenges": [{"comparison_ids": ["c1"], "passage_ids": ["p1"]}]},
                {
                    "points": [
                        {"comparison_ids": ["c2"], "passage_ids": ["p2"]},
                        {"comparison_ids": ["c2"], "passage_ids": ["p9", "p2"]},
                    ]
                },
            ]
        }
    )
    allowed = {"c1": frozenset({"p1"}), "c2": frozenset({"p2"})}
    assert json.loads(job_probe.patch_for(answer, allowed)) == {
        "patches": [{"item_index": 1, "finding_index": 1, "passage_ids": ["p2"]}]
    }


def test_batch_recovery_selector_is_checked() -> None:
    try:
        job_probe.set_batch_recovery("patch-v1")
        assert probe.BATCH_METADATA["batch_recovery_note"] == "patch-v1"
        with pytest.raises(probe.ProbeRefused):
            job_probe.set_batch_recovery("patch-v2")
    finally:
        job_probe.set_batch_recovery("named-rule-v1")
    assert job_probe.batch_recovery() == "named-rule-v1"
