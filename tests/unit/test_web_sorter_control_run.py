"""ADR-161: the paid sending of the frozen control. Offline, with made-up answers."""

import json
from argparse import Namespace
from datetime import UTC, datetime

import httpx
import pytest

from scripts import final_stage_probe as fsp
from scripts import live_smoke
from scripts import web_sorter_control as control
from scripts import web_sorter_control_run as script
from tests.unit.research.test_web_sorting import perfect

KEY = "made-up-key"
SUNDAY = datetime(2027, 1, 3, 12, tzinfo=UTC)
MONDAY_PEAK = datetime(2027, 1, 4, 1, 30, tzinfo=UTC)


def answer(data, *, tokens=(20_000, 3_000), finish="stop"):
    return httpx.Response(
        200,
        json={
            "model": live_smoke.MODEL,
            "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
            "choices": [{"finish_reason": finish, "message": {"content": json.dumps(data)}}],
        },
    )


def service(calls, *replies):
    """Gives the replies in turn, the last one again and again."""

    def respond(request):
        calls.append(request)
        reply = replies[min(len(calls), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else answer(reply)

    return httpx.MockTransport(respond)


@pytest.fixture
def go(tmp_path):
    jobs, evidence, record = tmp_path / "jobs", tmp_path / "evidence", tmp_path / "record.json"
    for folder in (jobs, evidence):
        folder.mkdir()
    (jobs / "old").mkdir()
    (jobs / "old/model-attempts.jsonl").write_text("{}\n" * 7)

    def run(transport, *, changes=None, permission="control-1", now=SUNDAY, cap=100, approve=True):
        filled = script.template(jobs, cap) | {
            "status": "EXPLICITLY_APPROVED",
            "probe_permission": permission,
            "owner_card_id": "cmsg_madeup0001",
        }
        record.write_text(json.dumps(filled | (changes or {})))
        args = Namespace(
            i_approve_paid_control=approve,
            jobs_dir=jobs,
            evidence_root=evidence,
            approval_record=record,
            probe_permission=permission,
            overall_cap=cap,
            config=tmp_path / "alpha.env",
        )
        return script.run(args, transport=transport, read_key=lambda _: KEY, now=now)

    run.jobs, run.evidence = jobs, evidence
    return run


def sent_rows(go):
    path = go.jobs / "probe-control-1/model-attempts.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def folder_of(go, summary):
    return go.evidence / SUNDAY.strftime("%Y%m%d") / summary["evidence"]


def test_three_right_runs_pass_and_every_call_is_in_the_ledger(go):
    calls = []
    summary = go(service(calls, perfect()))
    assert summary["passed"] is True and len(calls) == 3 == len(sent_rows(go))
    assert [r["passed"] for r in summary["runs"]] == [True] * 3
    assert (summary["ledger_calls_before"], summary["ledger_calls_after"]) == (7, 10)
    assert summary["spend"]["measured_cost"] == pytest.approx(0.0574, abs=1e-4)
    assert {str(c.url) for c in calls} == {fsp.ENDPOINT}
    assert all(c.content == script.first_request() for c in calls)


def test_the_kept_answers_score_the_same_by_the_controls_own_script(go, capsys):
    summary = go(service([], perfect()))
    folder = folder_of(go, summary)
    files = [str(folder / f"run-{n}.json") for n in (1, 2, 3)]
    assert control.main(["score", *files]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["passed"] and printed["sha256"] == script.FROZEN
    assert sorted(summary["answers_sha256"].values()) == sorted(printed["answers_sha256"])
    everything = "".join(p.read_text() for p in go.jobs.parent.rglob("*") if p.is_file())
    assert KEY not in everything


def wrong():
    """A right answer but for one page that does not fit."""
    data = perfect()
    first = next(i for i in data["answers"] if i["relation"] == "NOT_THIS")
    first |= {"relation": "SAME_JOB", "products": data["answers"][0]["products"]}
    assert not control.score(control.replay([data]))["passed"]
    return data


def test_one_wrong_run_of_three_fails(go):
    summary = go(service([], perfect(), wrong(), perfect()))
    assert summary["passed"] is False
    assert [r["passed"] for r in summary["runs"]] == [True, False, True]


def test_what_was_left_out_is_asked_once_more_within_six_calls(go):
    half = {"answers": perfect()["answers"][:20]}
    calls = []
    summary = go(service(calls, half))
    assert summary["passed"] is False and len(calls) == 6 == script.MAX_CALLS
    assert len(calls[1].content) < len(calls[0].content)


def test_a_service_that_fails_gives_cannot_tell_and_no_more_is_sent(go):
    calls = []
    summary = go(service(calls, httpx.Response(402)))
    assert summary["passed"] is None and len(calls) == 2 and len(summary["runs"]) == 1
    assert summary["runs"][0]["failed_calls"] == ["DEEPSEEK_HTTP_402"] * 2


def test_a_wrong_page_fails_even_beside_a_service_fault(go):
    summary = go(service([], httpx.Response(500), wrong()))
    assert summary["passed"] is False


def test_an_unreadable_answer_is_the_sorters_own_fault(go):
    summary = go(service([], answer(perfect(), finish="length")))
    assert summary["passed"] is False
    assert summary["runs"][0]["failed_calls"] == [script.THE_MODELS_OWN] * 2


def test_the_money_stops_it_before_a_call_that_could_pass_the_ceiling(go):
    """Calls whose cost is not known count at their worst."""
    calls = []
    late = httpx.ReadTimeout("late")
    summary = go(service(calls, late, perfect(), late, perfect(), late, perfect()))
    assert summary["passed"] is None and summary["runs"][-1]["broke_off"] == "ProbeSpendStop"
    spend = summary["spend"]
    assert spend["committed_cost_bound"] <= script.MAX_USD < spend["projected_with_next_call"]
    assert len(calls) == len(sent_rows(go)) < script.MAX_CALLS


def test_no_answer_can_cost_more_than_the_worst_call():
    size = len(script.first_request())
    assert 60_000 < size < script.ASSUMED_INPUT_TOKENS
    worst = live_smoke.worst_call_cost(size, 0.66, 1.98)
    assert 3 * worst < script.MAX_USD


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "NOT_APPROVED"},
        {"kind": "final-stage-probe-v1"},
        {"owner_card_id": None},
        {"packet_digest": "0" * 64},
        {"control_sha256": "0" * 64},
        {"model_settings": {}},
        {"probe_call_cap": 7},
        {"probe_call_cap": 5},
        {"probe_max_spend_usd": 0.41},
        {"price_input_per_mtok": 0.01},
        {"prior_actual_calls": 6},
        {"overall_cap": 101},
        {"more": 1},
    ],
)
def test_a_record_that_is_not_the_filled_template_sends_nothing(go, changes):
    calls = []
    with pytest.raises(fsp.ProbeRefused):
        go(service(calls, perfect()), changes=changes)
    assert not calls and not list(go.evidence.iterdir())


@pytest.mark.parametrize("more", [{"approve": False}, {"now": MONDAY_PEAK}, {"cap": 12}])
def test_other_refusals_send_nothing(go, more):
    calls = []
    with pytest.raises(fsp.ProbeRefused):
        go(service(calls, perfect()), **more)
    assert not calls


def test_a_permission_is_used_once(go):
    go(service([], perfect()))
    calls = []
    with pytest.raises(fsp.ProbeRefused, match="already used"):
        go(service(calls, perfect()))
    assert not calls


def test_another_control_than_the_frozen_one_sends_nothing(go, monkeypatch):
    monkeypatch.setattr(control, "digest", lambda: "0" * 64)
    with pytest.raises(fsp.ProbeRefused, match="not the frozen one"):
        go(service([], perfect()))


def test_the_digest_follows_the_settings(monkeypatch):
    before = script.packet_digest()
    assert before == script.packet_digest()
    other = script.SETTINGS.model_copy(update={"metadata": {}})
    monkeypatch.setattr(script, "SETTINGS", other)
    assert script.packet_digest() != before


def test_the_command_prints_a_template_and_hides_what_went_wrong(tmp_path, capsys, monkeypatch):
    base = ["--jobs-dir", str(tmp_path), "--overall-cap", "50"]
    assert script.main(["template", *base]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_APPROVED"
    assert script.main(["run", *base]) == 2

    def breaks(_):
        raise ValueError(KEY)

    monkeypatch.setattr(script, "run", breaks)
    assert script.main(["run", *base]) == 1
    assert KEY not in capsys.readouterr().out
