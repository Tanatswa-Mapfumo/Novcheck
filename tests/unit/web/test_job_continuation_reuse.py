"""ADR-093: a continuation may reuse an earlier paid continuation's accepted first passes.

Fast checks of the reuse record, the in-process answer, the transport, the live usage
journal and the render gate. The slow equivalence test in test_job_continuation.py runs a
whole reused continuation (no first-pass request reaches the transport, no ledger row,
the reader report's section G). Mock data only: no network, no credential."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

from scripts import final_stage_probe as probe
from scripts import job_continuation as cont

JOB = "c" * 32
DIGEST = "d" * 64
TASKS = cont.FIRST_PASS_TASKS


def body(task: str, extra: str = "") -> bytes:
    return json.dumps(
        {
            "messages": [
                {"role": "system", "content": f"Task: {task}\nJSON schema: {{}}"},
                {
                    "role": "user",
                    "content": "[]" + extra,
                },
            ]
        }
    ).encode()


@dataclass
class FakeJob:
    path: Path
    packet_digest: str = DIGEST


def session(tmp_path: Path, **summary: Any) -> Path:
    source = tmp_path / "probe-01"
    (source / "sent").mkdir(parents=True)
    (source / "work").mkdir()
    record = {
        "mode": "paid-continuation",
        "kind": cont.KIND,
        "job": JOB,
        "packet_digest": DIGEST,
        "started_at": "2026-12-19T02:00:38+00:00",
        "first_pass_outcomes": [{"status": "ACCEPTED"}, {"status": "ACCEPTED"}],
    } | summary
    (source / "summary.json").write_text(json.dumps(record))
    for index, task in enumerate((*TASKS, "phase7_rebuttal"), start=1):
        (source / "sent" / f"{index:02d}-{task}.json").write_bytes(body(task))
    rows = [
        {"task": task, "result": {"raw_text": json.dumps({"answer": task})}}
        for task in (*TASKS, "phase7_rebuttal")
    ]
    (source / "work" / "model-results.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows)
    )
    return source


def load(tmp_path: Path, **summary: Any) -> cont.Reuse:
    return cont.Reuse.load(session(tmp_path, **summary), FakeJob(tmp_path / JOB))  # type: ignore[arg-type]


def request(content: bytes) -> httpx.Request:
    return httpx.Request("POST", probe.ENDPOINT, content=content)


def test_a_session_of_this_job_and_packet_is_loaded(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    assert set(reuse.bodies) == set(reuse.answers) == set(TASKS)
    described = reuse.describe()
    assert described["reused"] is True and described["calls"] == 0
    assert described["source"] == "probe-01"
    assert set(described["request_sha256"]) == set(TASKS)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"job": "e" * 32}, "another job"),
        ({"packet_digest": "e" * 64}, "another job"),
        ({"kind": "final-stage-probe-v1"}, "another job"),
        ({"mode": "render"}, "another job"),
        ({"first_pass_outcomes": [{"status": "ACCEPTED"}, {"status": "REJECTED"}]}, "accepted"),
        ({"first_passes": {"reused": True}}, "itself reused"),
        ({"started_at": None}, "no start time"),
        (
            {"first_pass_outcomes": [{"status": "ACCEPTED"}] * 3},  # a retry was made
            "accepted",
        ),
    ],
)
def test_another_or_unaccepted_session_is_refused(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(cont.ContinuationRefused, match=message):
        load(tmp_path, **change)


def test_a_session_without_a_sent_first_pass_is_refused(tmp_path: Path) -> None:
    source = session(tmp_path)
    next(source.glob("sent/*prosecution*")).unlink()
    with pytest.raises(cont.ContinuationRefused, match="no sent first-pass request"):
        cont.Reuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]


def test_only_an_identical_request_gets_the_saved_answer(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    task = TASKS[0]
    with pytest.raises(cont.RequestNotRendered, match="differs from the reused session"):
        reuse.answer(request(body(task, " ")))
    assert not reuse.offline_hashes
    response = reuse.answer(request(body(task)))
    assert response.status_code == 200
    assert json.dumps({"answer": task}).replace('"', '\\"') in response.content.decode()
    assert len(reuse.offline_hashes) == 1


def test_the_transport_answers_each_first_pass_once_and_sends_the_rest(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    sent: list[str] = []

    def network(r: httpx.Request) -> httpx.Response:
        sent.append(probe.task_of(json.loads(r.content)))
        return httpx.Response(200, json={})

    transport = cont.ReuseFirstPasses(reuse, httpx.MockTransport(network))

    async def run() -> None:
        for content in (body(TASKS[0]), body(TASKS[1]), body(TASKS[0]), body("phase7_rebuttal")):
            await transport.handle_async_request(request(content))

    asyncio.run(run())
    # The transport answers only each role's first request; paid mode's guard refuses a
    # first-pass retry under reuse before it reaches the transport.
    assert sent == [TASKS[0], "phase7_rebuttal"]


def test_the_live_usage_journal_skips_requests_answered_in_process(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    reuse.answer(request(body(TASKS[0])))
    (offline,) = reuse.offline_hashes
    rows: list[str] = []

    @dataclass
    class Observation:
        request_hash: str

    journal = cont._SkipReused(lambda o: rows.append(o.request_hash), reuse)  # pyright: ignore[reportPrivateUsage]
    journal(Observation(offline))
    journal(Observation("f" * 64))
    assert rows == ["f" * 64]


def test_the_offline_hash_is_the_provider_request_hash(tmp_path: Path) -> None:
    """The provider journals ``canonical_hash(payload)``; the request body is that payload."""
    from novelty_harness.runtime.tracing.hashing import canonical_hash

    reuse = load(tmp_path)
    payload = json.loads(body(TASKS[1]))
    reuse.answer(request(json.dumps(payload).encode()))
    assert canonical_hash(payload) in reuse.offline_hashes


def _render_file(tmp_path: Path, **extra: Any) -> Path:
    path = tmp_path / "render.json"
    path.write_text(
        json.dumps(
            {
                "kind": cont.KIND,
                "job": JOB,
                "packet_digest": DIGEST,
                "complete": True,
                "batch_recovery": cont.BATCH_RECOVERY[0],
                "first_pass_pins": {t: "0" * 64 for t in TASKS},
            }
            | extra
        )
    )
    return path


def test_paid_reuse_needs_a_render_of_the_same_reuse(tmp_path: Path) -> None:
    import argparse

    reuse = load(tmp_path)
    job = FakeJob(tmp_path / JOB)
    plain = argparse.Namespace(rendered=_render_file(tmp_path))
    with pytest.raises(cont.ContinuationRefused, match="reuses other first passes"):
        cont._rendered_pins(plain, job, reuse)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]
    same = argparse.Namespace(rendered=_render_file(tmp_path, first_passes=reuse.describe()))
    assert set(cont._rendered_pins(same, job, reuse)) == set(TASKS)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(cont.ContinuationRefused, match="reuses other first passes"):
        cont._rendered_pins(same, job, None)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]


def test_the_reader_notice_states_the_reuse(tmp_path: Path) -> None:
    from novelty_harness.reporting.reused_first_pass_notice import (
        appendix_lines,
        statement_lines,
    )

    notice = load(tmp_path).notice()
    statement = "\n".join(statement_lines(notice))
    assert "not asked of the model again" in statement and "[G]" in statement
    assert "probe-01" in statement
    appendix = "\n".join(appendix_lines(notice))
    assert appendix.startswith("## G. Reused first passes")
    assert appendix.count("model calls in this run 0") == len(TASKS)


def test_paid_reuse_is_refused_behind_a_proxy_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    cont.refuse_proxied_reuse()
    monkeypatch.setenv("all_proxy", "socks5://example.invalid:1080")
    with pytest.raises(cont.ContinuationRefused, match="proxy"):
        cont.refuse_proxied_reuse()


def test_reused_requests_are_marked_not_sent(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    result = cont.Continued()
    for task in (*TASKS, "phase7_rebuttal", TASKS[0]):
        content = body(task)
        result.sent.append(probe.Sent(task, "0" * 64, content))
    requests = cont._outcome(result, reuse)["requests"]  # pyright: ignore[reportPrivateUsage]
    assert [r.get("reused_not_sent", False) for r in requests] == [True, True, False, False]
    assert not any("reused_not_sent" in r for r in cont._outcome(result)["requests"])  # pyright: ignore[reportPrivateUsage]


def test_the_paid_guard_refuses_a_first_pass_retry_after_a_reused_first_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review fixes 19 Dec: under ADR-093 reuse, each role's first request is answered in
    process (no ledger row); a second request of a first-pass task (the reused answer was
    refused and the code asks again) is refused by the paid guard before it is sent or
    takes a ledger row, and the paid summary records that stop."""
    from tests.unit.web.test_job_continuation import (
        OFF_PEAK,
        RUN11_DIGEST,
        _args,  # pyright: ignore[reportPrivateUsage]
        _kit,  # pyright: ignore[reportPrivateUsage]
        _record,  # pyright: ignore[reportPrivateUsage]
        _request,  # pyright: ignore[reportPrivateUsage]
        run11_job,  # pyright: ignore[reportPrivateUsage]
    )

    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("all_proxy", raising=False)
    folder = run11_job(tmp_path / "jobfolder")
    _request(folder)
    job = cont.Job.load(folder, expect_packet_digest=RUN11_DIGEST, need_answers=True)
    reuse = cont.Reuse.load(
        session(tmp_path / "earlier", job=folder.name, packet_digest=RUN11_DIGEST), job
    )
    kit = _kit(tmp_path)
    args = _args(kit, folder, RUN11_DIGEST, _record(RUN11_DIGEST))
    args.rendered = tmp_path / "render.json"
    args.rendered.write_text(
        json.dumps(
            {
                "kind": cont.KIND,
                "job": folder.name,
                "packet_digest": RUN11_DIGEST,
                "complete": True,
                "batch_recovery": cont.BATCH_RECOVERY[0],
                "first_pass_pins": reuse.request_pins(),
                "first_passes": reuse.describe(),
            }
        )
    )
    answered: list[str] = []

    async def fake_continue(_job: Any, _workdir: Path, **kwargs: Any) -> cont.Continued:
        guard = kwargs["guard"]
        result: cont.Continued = kwargs["result"]
        for task in TASKS:  # the pinned first passes: answered in process, not a call
            assert guard(request(reuse.bodies[task])) is None
            answered.append(task)
        guard(request(body(TASKS[0], " retry")))  # the first-pass retry
        result.adjudication_id = "p7frozen_never"
        return result

    monkeypatch.setattr(cont, "continue_job", fake_continue)
    never = httpx.MockTransport(lambda _r: pytest.fail("a request reached the transport"))
    summary = cont.paid(
        args, job, transport=never, read_key=lambda _c: "sk-fake", now=OFF_PEAK, reuse=reuse
    )
    assert answered == list(TASKS)
    assert summary["stop"] is not None
    assert summary["stop"].endswith(
        f"RequestNotRendered: {TASKS[0]}: a reused first pass was not accepted"
    )
    assert summary["adjudication_id"] is None
    assert summary["report_step"] == cont.report_step(owed=False)
    assert summary["first_passes"] == reuse.describe()
    ledger = kit["jobs"] / "probe-continuation-test-01" / "model-attempts.jsonl"
    assert not ledger.exists() or not ledger.read_text().strip()
