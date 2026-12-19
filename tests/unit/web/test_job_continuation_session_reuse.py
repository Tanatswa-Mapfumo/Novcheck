"""ADR-096: a continuation may carry on from every answer an earlier paid continuation
received (accepted or refused), matched by request, and pay only from where it stopped.

Fast checks of the saved-answer index, the session record, the walk check of the paid
guard, the transport, the render transport and the reader notice. The slow equivalence
test in test_job_continuation.py stops a paid continuation part-way and carries it on.
Mock data only: no network, no credential."""

import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

from novelty_harness.reporting import reused_first_pass_notice as notice_text
from novelty_harness.runtime.tracing.hashing import canonical_hash
from scripts import final_stage_probe as probe
from scripts import job_continuation as cont

JOB = "c" * 32
DIGEST = "d" * 64
TASKS = cont.FIRST_PASS_TASKS
SAVED = (*TASKS, "phase7_rebuttal", "phase7_rebuttal")


def body(task: str, extra: str = "") -> bytes:
    return json.dumps(
        {
            "messages": [
                {"role": "system", "content": f"Task: {task}\nJSON schema: {{}}"},
                {"role": "user", "content": "[]" + extra},
            ]
        }
    ).encode()


def bodies() -> list[bytes]:
    return [body(task, str(i)) for i, task in enumerate(SAVED)]


@dataclass
class FakeJob:
    path: Path
    packet_digest: str = DIGEST


def session(tmp_path: Path, *, answered: int = len(SAVED), **summary: Any) -> Path:
    source = tmp_path / "probe-02"
    (source / "sent").mkdir(parents=True)
    (source / "work").mkdir()
    record = {
        "mode": "paid-continuation",
        "kind": cont.KIND,
        "job": JOB,
        "packet_digest": DIGEST,
        "started_at": "2026-12-20T10:00:00+00:00",
    } | summary
    (source / "summary.json").write_text(json.dumps(record))
    rows: list[dict[str, Any]] = []
    for index, (task, sent) in enumerate(zip(SAVED, bodies(), strict=True), start=1):
        (source / "sent" / f"{index:02d}-{task}.json").write_bytes(sent)
        if index <= answered:
            rows.append(
                {
                    "task": task,
                    "result": {
                        "raw_text": json.dumps({"answer": index}),
                        "call": {"request_hash": canonical_hash(json.loads(sent))},
                    },
                }
            )
    (source / "work" / "model-results.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows)
    )
    return source


def load(tmp_path: Path, **kwargs: Any) -> cont.SessionReuse:
    return cont.SessionReuse.load(session(tmp_path, **kwargs), FakeJob(tmp_path / JOB))  # type: ignore[arg-type]


def request(content: bytes) -> httpx.Request:
    return httpx.Request("POST", probe.ENDPOINT, content=content)


def test_only_requests_with_a_saved_answer_are_reusable(tmp_path: Path) -> None:
    reuse = load(tmp_path, answered=3)  # the second rebuttal's answer never arrived
    assert reuse.in_process_limit() == 3
    sent = bodies()
    assert [reuse.matches(request(b)) for b in sent] == [True, True, True, False]
    assert set(reuse.request_pins()) == set(TASKS)
    assert reuse.describe()["saved_requests"] == 3 and reuse.describe()["calls"] == 0


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"job": "e" * 32}, "another job"),
        ({"packet_digest": "e" * 64}, "another job"),
        ({"mode": "render"}, "another job"),
        ({"started_at": None}, "no start time"),
    ],
)
def test_a_session_of_another_job_or_kind_is_refused(
    tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(cont.ContinuationRefused, match=message):
        load(tmp_path, **changes)


def test_a_session_without_both_first_answers_is_refused(tmp_path: Path) -> None:
    with pytest.raises(cont.ContinuationRefused, match="no saved first answer per role"):
        load(tmp_path, answered=1)


def test_two_different_answers_for_one_request_are_refused(tmp_path: Path) -> None:
    source = session(tmp_path)
    results = source / "work" / "model-results.jsonl"
    first = json.loads(results.read_text().splitlines()[0])
    first["result"]["raw_text"] = "{}"
    results.write_text(results.read_text() + json.dumps(first) + "\n")
    with pytest.raises(cont.ContinuationRefused, match="two answers for one request"):
        cont.SessionReuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]


def test_mac_appledouble_files_in_the_saved_session_are_skipped(tmp_path: Path) -> None:
    # A copy made on a Mac can carry "._01-..." resource-fork files beside each request;
    # they are not JSON and are not requests, so the loader must not read them.
    source = session(tmp_path)
    for path in list((source / "sent").glob("*.json")):
        (source / "sent" / f"._{path.name}").write_bytes(b"\x00\x05\x16\x07\xff\xfe")
    reuse = cont.SessionReuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]
    assert reuse.in_process_limit() == len(SAVED)
    assert set(reuse.request_pins()) == set(TASKS)


def test_a_saved_answer_is_given_only_for_the_identical_request(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    sent = bodies()
    response = reuse.answer(request(sent[2]))
    assert response.status_code == 200
    assert reuse.consumed and reuse.offline_hashes == {canonical_hash(json.loads(sent[2]))}
    # Same canonical JSON, other bytes: refused, never answered.
    respaced = json.dumps(json.loads(sent[2]), indent=1).encode()
    with pytest.raises(cont.RequestNotRendered, match="hash, not its bytes"):
        reuse.answer(request(respaced))
    with pytest.raises(cont.RequestNotRendered, match="no saved answer"):
        reuse.answer(request(body("phase7_judge")))


def _sha(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()


def test_the_paid_guard_walks_only_the_rendered_requests(tmp_path: Path) -> None:
    reuse = load(tmp_path, answered=3)
    sent = bodies()
    reuse.walked = Counter(_sha(b) for b in sent[:3])
    reuse.stops = frozenset({_sha(sent[3])})
    # The render's stop request may be sent while the walk is still running (the two
    # rebuttals run together).
    assert reuse.check(request(sent[3])) is False
    # Any other call before the walk is done is refused before it is sent.
    with pytest.raises(cont.RequestNotRendered, match="before the rendered walk is done"):
        reuse.check(request(body("phase7_judge")))
    for content in sent[:3]:
        assert reuse.check(request(content)) is True
        reuse.answer(request(content))
    # A saved request a second time is outside the walk.
    with pytest.raises(cont.RequestNotRendered, match="outside the rendered walk"):
        reuse.check(request(sent[0]))
    # After the walk, new requests are calls.
    assert reuse.check(request(body("phase7_judge"))) is False


def test_a_saved_request_the_render_did_not_walk_is_refused(tmp_path: Path) -> None:
    reuse = load(tmp_path)
    sent = bodies()
    reuse.walked = Counter(_sha(b) for b in sent[:2])
    with pytest.raises(cont.RequestNotRendered, match="outside the rendered walk"):
        reuse.check(request(sent[2]))


def test_the_transport_sends_only_what_has_no_saved_answer(tmp_path: Path) -> None:
    reuse = load(tmp_path, answered=3)
    seen: list[bytes] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.content)
        return httpx.Response(200, json={})

    transport = cont.ReuseSession(reuse, httpx.MockTransport(handler))

    async def run() -> None:
        async with httpx.AsyncClient(transport=transport) as client:
            for content in bodies():
                await client.post(probe.ENDPOINT, content=content)

    asyncio.run(run())
    assert seen == [bodies()[3]]
    assert len(reuse.consumed) == 3


def test_the_render_walks_then_stops_at_the_first_unanswered_request(tmp_path: Path) -> None:
    reuse = load(tmp_path, answered=3)
    transport = cont.RenderFirstPasses(FakeJob(tmp_path / JOB), {}, reuse=reuse)  # type: ignore[arg-type]

    async def run() -> None:
        for content in bodies()[:3]:
            await transport.handle_async_request(request(content))
        with pytest.raises(probe.RenderStop, match="stops at phase7_rebuttal"):
            await transport.handle_async_request(request(bodies()[3]))

    asyncio.run(run())


def test_the_reader_notice_names_every_reused_answer() -> None:
    notice = notice_text.ReusedFirstPassNotice(
        source="probe-02",
        source_started_at="2026-12-20T10:00:00+00:00",
        requests=(("01-phase7_batch_prosecution", "a" * 64), ("02-phase7_rebuttal", "b" * 64)),
        answers=(("01-phase7_batch_prosecution", "c" * 64), ("02-phase7_rebuttal", "d" * 64)),
        scope="session",
    )
    statement = " ".join(notice_text.statement_lines(notice))
    appendix = "\n".join(notice_text.appendix_lines(notice))
    assert (
        "carried on from an earlier session" in statement and "first 2 model answers" in statement
    )
    assert "## G. Reused earlier answers" in appendix
    assert "02-phase7\\_rebuttal: request sha256 " + "b" * 64 in appendix
    assert "accepted or refused" in appendix


def test_the_command_line_refuses_both_kinds_of_reuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def job_load(*_args: object, **_kwargs: object) -> FakeJob:
        return FakeJob(tmp_path / JOB)

    monkeypatch.setattr(cont.Job, "load", job_load)
    argv = ["--job", str(tmp_path / JOB), "--expect-packet-digest", DIGEST, "--render"]
    argv += ["--out", str(tmp_path / "out"), "--reuse-first-passes", str(tmp_path / "a")]
    argv += ["--reuse-session", str(tmp_path / "b")]
    assert cont.main(argv) == 2
    assert "already covers the first passes" in capsys.readouterr().out


def _failure_row(content: bytes) -> str:
    return (
        json.dumps(
            {
                "task": "phase7_rebuttal",
                "result": {
                    "raw_text": None,
                    "call": {
                        "request_hash": canonical_hash(json.loads(content)),
                        "status": "FAILURE",
                        "failure_code": "DEEPSEEK_TRANSPORT_FAILURE",
                    },
                },
            }
        )
        + "\n"
    )


def test_a_failed_call_leaves_its_request_unanswered(tmp_path: Path) -> None:
    source = session(tmp_path, answered=3)
    results = source / "work" / "model-results.jsonl"
    results.write_text(results.read_text() + _failure_row(bodies()[3]))
    reuse = cont.SessionReuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]
    assert [reuse.matches(request(b)) for b in bodies()] == [True, True, True, False]


def test_a_failed_call_then_answered_on_resend_keeps_the_answer(tmp_path: Path) -> None:
    source = session(tmp_path)
    results = source / "work" / "model-results.jsonl"
    lines = results.read_text().splitlines(keepends=True)
    results.write_text("".join(lines[:3]) + _failure_row(bodies()[3]) + lines[3])
    reuse = cont.SessionReuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]
    assert reuse.matches(request(bodies()[3]))


def test_the_paid_gate_refuses_a_render_with_other_answers(tmp_path: Path) -> None:
    import argparse

    reuse = load(tmp_path, answered=3)
    sent = bodies()
    walk = [
        {"task": t, "request_sha256": _sha(b), "answer_sha256": "0" * 64}
        for t, b in zip(SAVED[:3], sent[:3], strict=True)
    ]
    rendered = tmp_path / "render.json"
    rendered.write_text(
        json.dumps(
            {
                "kind": cont.KIND,
                "job": JOB,
                "packet_digest": DIGEST,
                "complete": True,
                "batch_recovery": cont.BATCH_RECOVERY[0],
                "first_pass_pins": reuse.request_pins(),
                "reused_session": reuse.describe(),
                "walk": walk,
                "requests_after_walk": [_sha(sent[3])],
            }
        )
    )
    args = argparse.Namespace(rendered=rendered)
    with pytest.raises(cont.ContinuationRefused, match="other saved answers"):
        cont._rendered_pins(args, FakeJob(tmp_path / JOB), reuse)  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage]


def test_two_requests_in_flight_cannot_take_one_walk_use(tmp_path: Path) -> None:
    reuse = load(tmp_path, answered=3)
    sent = bodies()
    reuse.walked = Counter(_sha(b) for b in sent[:3])
    # Both checked before either is answered (the hooks of two concurrent requests).
    assert reuse.check(request(sent[2])) is True
    with pytest.raises(cont.RequestNotRendered, match="outside the rendered walk"):
        reuse.check(request(sent[2]))


def test_a_carried_on_session_is_not_an_adr_093_source(tmp_path: Path) -> None:
    source = session(
        tmp_path,
        first_pass_outcomes=[{"status": "ACCEPTED"}, {"status": "ACCEPTED"}],
        reused_session={"reused": True},
    )
    with pytest.raises(cont.ContinuationRefused, match="name the original"):
        cont.Reuse.load(source, FakeJob(tmp_path / JOB))  # type: ignore[arg-type]
