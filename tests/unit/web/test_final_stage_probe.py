"""Final-stage probe (scripts/final_stage_probe.py): renders offline, refuses to send
without the owner's explicit probe permission, and in paid mode counts, prices and
validates every call through the live kit's rules. Mock transport only: no network,
no credential (the key reader is a test double), no paid call."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from novelty_harness.adjudication import prompts
from novelty_harness.adjudication.output_rules import rules_section
from scripts import final_stage_probe as probe
from scripts import live_smoke

STATE = probe.SavedState.load(probe.DEFAULT_STATE)
OFF_PEAK = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)  # a Saturday
PEAK = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)  # a Wednesday, 07:00 UTC
FAKE_KEY = "sk-test-double-not-a-credential-0123456789"
PRIOR_JOB_CALLS = 3


def _record(**changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "status": "EXPLICITLY_APPROVED",
        "kind": probe.PROBE_KIND,
        "probe_permission": "probe-run11-adr065",
        "owner_card_id": "cmsg_0123456789abcdef",
        "model": probe.MODEL,
        "maximum_output_tokens_per_call": probe.MAX_OUTPUT_TOKENS,
        "method_set": probe.METHOD_SET,
        "packet_digest": STATE.expected["packet_digest"],
        "prior_actual_calls": PRIOR_JOB_CALLS,
        "automatic_resubmission": False,
        "probe_call_cap": 6,
        "probe_max_spend_usd": 0.60,
        "price_input_per_mtok": 0.66,
        "price_output_per_mtok": 1.98,
        "overall_cap": 335,
    }
    return record | changes


@pytest.fixture
def kit(tmp_path: Path) -> dict[str, Path]:
    jobs = tmp_path / "jobs"
    job = jobs / ("a" * 32)
    job.mkdir(parents=True)
    (job / "model-attempts.jsonl").write_text('{"attempt":1}\n{"attempt":2}\n{"attempt":3}\n')
    (job / "status.json").write_text('{"state":"succeeded"}')
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    return {"jobs": jobs, "evidence": evidence, "root": tmp_path}


def _args(
    kit: dict[str, Path], record: dict[str, Any] | None, **changes: Any
) -> argparse.Namespace:
    path: Path | None = None
    if record is not None:
        path = kit["root"] / "approval.json"
        path.write_text(json.dumps(record))
    values: dict[str, Any] = {
        "state": probe.DEFAULT_STATE,
        "out": None,
        "config": kit["root"] / "never-read.env",
        "jobs_dir": kit["jobs"],
        "evidence_root": kit["evidence"],
        "approval_record": path,
        "probe_permission": "probe-run11-adr065",
        "assumed_input_tokens_per_call": probe.DEFAULT_ASSUMED_INPUT_TOKENS,
        "deadline_seconds": 1800,
        "overall_cap": 335,
        "render": False,
        "i_approve_paid_probe": True,
    }
    return argparse.Namespace(**(values | changes))


def _no_key(_config: Path) -> str:
    raise AssertionError("the credential must not be read when the probe is refused")


class _NoNetwork(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing may be sent")


class _Saved(httpx.AsyncBaseTransport):
    """Answers each role's n-th request with run 11's n-th saved answer, restated as
    the current role version, and records how many ledger rows existed when each
    request arrived."""

    def __init__(self, ledger: Path | None = None) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.ledger = ledger
        self.rows_at_send: list[int] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == probe.ENDPOINT
        if self.ledger is not None:
            rows = self.ledger / "model-attempts.jsonl"
            self.rows_at_send.append(len(rows.read_text().splitlines()) if rows.exists() else 0)
        task = probe.task_of(json.loads(request.content))
        self.calls.append((task, dict(request.headers)))
        saved = [a for a in STATE.expected["answers"] if a["task"] == task]
        order = sum(t == task for t, _ in self.calls)
        items = json.loads(saved[order - 1]["raw_text"])["items"]
        text = json.dumps({"items": [i | {"prompt_version": probe.V4[task]} for i in items]})
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=probe._sse(text)
        )


# --- refusals: nothing sent, no credential read ------------------------------------------


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"probe_permission": None}, "probe_permission"),
        ({"owner_card_id": None}, "owner_card_id"),
        ({"owner_card_id": "card 1"}, "owner_card_id"),
        ({"probe_call_cap": 7}, "probe_call_cap"),
        ({"probe_call_cap": 0}, "probe_call_cap"),
        ({"probe_call_cap": True}, "probe_call_cap"),
        ({"probe_max_spend_usd": 0.61}, "probe_max_spend_usd"),
        ({"probe_max_spend_usd": float("nan")}, "probe_max_spend_usd"),
        ({"price_input_per_mtok": 0}, "price_input_per_mtok"),
        ({"packet_digest": "0" * 64}, "packet_digest"),
        ({"prior_actual_calls": 2}, "prior_actual_calls"),
        ({"overall_cap": 8}, "overall_cap"),
        ({"kind": "live-smoke"}, "kind"),
        ({"method_set": "default"}, "method_set"),
        ({"status": "PENDING"}, "status"),
    ],
)
def test_a_record_without_the_explicit_probe_permission_is_refused(kit, changes, problem):
    args = _args(kit, _record(**changes))
    with pytest.raises(probe.ProbeRefused, match=problem):
        probe.paid_probe(args, STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK)
    assert not list(kit["evidence"].rglob("*")) and not (kit["jobs"] / "execution.lock").exists()
    assert sorted(p.name for p in kit["jobs"].iterdir()) == ["a" * 32]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"i_approve_paid_probe": False}, "--i-approve-paid-probe"),
        ({"approval_record": None}, "--approval-record"),
        ({"probe_permission": None}, "--probe-permission"),
        ({"probe_permission": "other-permission"}, "probe_permission"),
        ({"probe_permission": "Bad ID!"}, "--probe-permission"),
    ],
)
def test_flags_must_name_the_recorded_permission(kit, changes, problem):
    args = _args(kit, _record(), **changes)
    with pytest.raises(probe.ProbeRefused, match=problem):
        probe.paid_probe(args, STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK)


def test_a_probe_never_runs_in_peak_hours(kit):
    with pytest.raises(probe.ProbeRefused, match="off_peak_window"):
        probe.paid_probe(
            _args(kit, _record()), STATE, transport=_NoNetwork(), read_key=_no_key, now=PEAK
        )


def test_a_running_job_or_a_fence_refuses_the_probe(kit):
    (kit["jobs"] / "execution.blocked").write_text("")
    with pytest.raises(probe.ProbeRefused, match="admission_free"):
        probe.paid_probe(
            _args(kit, _record()), STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK
        )


def test_a_used_permission_or_record_is_refused(kit):
    used = kit["evidence"] / "20261215" / "probe-01"
    used.mkdir(parents=True)
    (used / "probe-approval.json").write_text(json.dumps(_record(owner_card_id="cmsg_aaaaaaaaaa")))
    with pytest.raises(probe.ProbeRefused, match="already used"):
        probe.paid_probe(
            _args(kit, _record()), STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK
        )


@pytest.mark.parametrize(
    ("spend", "cap", "ok"),
    [(0.60, 6, True), (0.6000001, 6, False), (0.60, 7, False), (0.01, 1, True)],
)
def test_the_caps_cannot_exceed_what_the_owner_was_asked_for(kit, spend, cap, ok):
    args = _args(kit, _record(probe_max_spend_usd=spend, probe_call_cap=cap))
    checks, approved = probe.gates(
        args, packet_digest=STATE.expected["packet_digest"], now=OFF_PEAK
    )
    assert (approved is not None) is ok, checks


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"deadline_seconds": 0}, "deadline"),
        ({"deadline_seconds": 99_999}, "deadline"),
        ({"assumed_input_tokens_per_call": 1}, "assumed_input_tokens"),
        ({"overall_cap": 400}, "overall_cap"),
    ],
)
def test_command_line_values_cannot_loosen_the_approved_terms(kit, changes, problem):
    args = _args(kit, _record(), **changes)
    with pytest.raises(probe.ProbeRefused, match=problem):
        probe.paid_probe(args, STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK)


def test_the_ledger_must_leave_room_for_the_whole_call_cap(kit):
    args = _args(kit, _record(overall_cap=8), overall_cap=8)  # 3 used + 6 > 8
    with pytest.raises(probe.ProbeRefused, match="exceeds overall cap"):
        probe.paid_probe(args, STATE, transport=_NoNetwork(), read_key=_no_key, now=OFF_PEAK)


def test_a_window_that_reaches_peak_hours_is_refused(kit):
    # Wednesday 05:30 UTC: 1800 s plus the kit's 600 s grace reaches 06:00 peak pricing.
    early = datetime(2026, 12, 16, 5, 30, tzinfo=UTC)
    with pytest.raises(probe.ProbeRefused, match="off_peak_window"):
        probe.paid_probe(
            _args(kit, _record()), STATE, transport=_NoNetwork(), read_key=_no_key, now=early
        )


def _ledger(kit: dict[str, Path], *, now: datetime, ends_at: datetime) -> probe.ProbeLedger:
    directory = kit["jobs"] / "probe-x"
    directory.mkdir()
    return probe.ProbeLedger(
        directory=directory,
        permission="x",
        cap=6,
        max_spend=0.6,
        worst_call=0.01,
        price_in=0.66,
        price_out=1.98,
        overall_cap=335,
        jobs_dir=kit["jobs"],
        ends_at=ends_at,
        clock=lambda: now,
    )


@pytest.mark.parametrize(
    ("now", "ends_at"),
    [
        (OFF_PEAK, OFF_PEAK),  # no time left before the deadline
        (datetime(2026, 12, 16, 5, 55, tzinfo=UTC), datetime(2026, 12, 16, 9, 0, tzinfo=UTC)),
    ],
)
def test_no_call_starts_that_could_run_past_the_deadline_or_into_peak(kit, now, ends_at):
    ledger = _ledger(kit, now=now, ends_at=ends_at)
    with pytest.raises(probe.ProbeCallCap, match="deadline or peak"):
        ledger(httpx.Request("POST", probe.ENDPOINT))
    assert not (ledger.directory / "model-attempts.jsonl").exists()


def test_each_call_is_in_the_ledger_before_it_is_sent(kit):
    ledger = _ledger(kit, now=OFF_PEAK, ends_at=OFF_PEAK + probe.timedelta(hours=1))
    ledger(httpx.Request("POST", probe.ENDPOINT))
    ledger(httpx.Request("POST", probe.ENDPOINT))
    assert live_smoke.ledger_total(kit["jobs"])[0] == PRIOR_JOB_CALLS + 2


# --- driven through the production path with a mock transport (slow) --------------------


def test_render_captures_both_first_requests_without_a_credential(tmp_path):
    summary = probe.render(STATE, tmp_path / "out")
    assert summary["packet_digest"] == STATE.expected["packet_digest"]
    assert set(summary["requests"]) == {"phase7_batch_prosecution", "phase7_batch_defense"}
    assert summary["credential_read"] is False and summary["network"] is False
    for task, version in probe.V4.items():
        body = json.loads((tmp_path / "out" / "rendered" / f"{task}.json").read_bytes())
        instruction = body["messages"][0]["content"]
        assert prompts.COMPACT_DISPLAY_LEGEND in instruction
        role = "PROSECUTION" if task == "phase7_batch_prosecution" else "DEFENSE"
        assert rules_section(role) in instruction  # the stated output rules (p7-*-v5)
        assert f"Set prompt_version to {version}" in instruction
        assert body["model"] == probe.MODEL and body["max_tokens"] == probe.MAX_OUTPUT_TOKENS
        assert probe.PLACEHOLDER_KEY not in json.dumps(body)


def test_paid_probe_counts_prices_and_validates_every_call(kit):
    transport = _Saved(kit["jobs"] / "probe-probe-run11-adr065")
    summary = probe.paid_probe(
        _args(kit, _record()),
        STATE,
        transport=transport,
        read_key=lambda _c: FAKE_KEY,
        now=OFF_PEAK,
    )
    sent = len(transport.calls)
    assert 2 <= sent <= 6 and len(summary["calls"]) == sent
    assert all(h["authorization"] == f"Bearer {FAKE_KEY}" for _t, h in transport.calls)
    ledger = kit["jobs"] / "probe-probe-run11-adr065"
    rows = (ledger / "model-attempts.jsonl").read_text().splitlines()
    assert len(rows) == sent
    assert transport.rows_at_send == list(range(1, sent + 1))  # each row before its send
    assert live_smoke.ledger_total(kit["jobs"])[0] == PRIOR_JOB_CALLS + sent
    assert summary["ledger_calls_after"] == PRIOR_JOB_CALLS + sent
    assert summary["spend"]["reserved_calls"] == sent
    assert {o["status"] for o in summary["outcomes"]} <= {"ACCEPTED", "REJECTED", "UNKNOWN"}
    assert len(summary["outcomes"]) == sent
    # The production validators judged run 11's prosecution: 8d2b's DIRECT cites no
    # packet comparison, which ADR-065 refuses.
    assert "REJECTED" in {o["status"] for o in summary["outcomes"]}
    evidence = next(kit["evidence"].glob("*/probe-01"))
    for path in evidence.rglob("*"):
        if path.is_file():
            assert FAKE_KEY.encode() not in path.read_bytes()
    for path in ledger.rglob("*"):
        assert FAKE_KEY.encode() not in path.read_bytes()
    # One use only: the same permission is refused afterwards.
    with pytest.raises(probe.ProbeRefused, match="already used"):
        probe.paid_probe(
            _args(kit, _record(prior_actual_calls=PRIOR_JOB_CALLS + sent)),
            STATE,
            transport=_NoNetwork(),
            read_key=_no_key,
            now=OFF_PEAK,
        )


def test_spend_stop_sends_nothing_that_could_pass_the_dollar_cap(kit):
    transport = _Saved()
    # Worst case at 180k input tokens is about 0.18 USD a call, above a 0.10 cap.
    summary = probe.paid_probe(
        _args(kit, _record(probe_max_spend_usd=0.10)),
        STATE,
        transport=transport,
        read_key=lambda _c: FAKE_KEY,
        now=OFF_PEAK,
    )
    assert transport.calls == [] and summary["calls"] == []
    assert "ProbeSpendStop" in (summary["stop"] or "")
    ledger = kit["jobs"] / "probe-probe-run11-adr065"
    assert not (ledger / "model-attempts.jsonl").exists()
    assert (ledger / "spend-stop.json").exists()


def test_a_cap_too_small_for_the_first_passes_is_refused_before_any_call(kit):
    # The production budget gate plans the first passes before any call: with a cap
    # of 1 they cannot fit, so nothing is sent and nothing enters the ledger.
    transport = _Saved()
    summary = probe.paid_probe(
        _args(kit, _record(probe_call_cap=1)),
        STATE,
        transport=transport,
        read_key=lambda _c: FAKE_KEY,
        now=OFF_PEAK,
    )
    assert transport.calls == [] and summary["calls"] == []
    assert "AssessmentBudgetInfeasible" in (summary["stop"] or "")
    ledger = kit["jobs"] / "probe-probe-run11-adr065"
    assert not (ledger / "model-attempts.jsonl").exists()
