"""ADR-161: the paid sending of the frozen control. Offline, with made-up answers."""

import asyncio
import fcntl
import json
import os
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


def answer(data, *, tokens=(20_000, 3_000), finish="stop", model=live_smoke.MODEL):
    return httpx.Response(
        200,
        json={
            "model": model,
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
    """One approved sending, with everything made up."""
    jobs, evidence, record = tmp_path / "jobs", tmp_path / "evidence", tmp_path / "record.json"
    for folder in (jobs, evidence):
        folder.mkdir()
    (jobs / "old").mkdir()
    (jobs / "old/model-attempts.jsonl").write_text("{}\n" * 7)

    def run(
        transport,
        *,
        changes=None,
        permission="control-1",
        now=SUNDAY,
        cap=100,
        approve=True,
        key=None,
    ):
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
        return script.run(args, transport=transport, read_key=key or (lambda _: KEY), now=now)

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
    summary = go(service([], httpx.Response(500), wrong(), perfect()))
    assert summary["passed"] is False
    assert [r["passed"] for r in summary["runs"]] == [False, True, True]


def test_an_unreadable_answer_is_the_sorters_own_fault(go):
    summary = go(service([], answer(perfect(), finish="length")))
    assert summary["passed"] is False
    assert summary["runs"][0]["failed_calls"] == [script.UNREADABLE] * 2
    assert summary["runs"][0]["of_these_the_services"] == []
    kept = (folder_of(go, summary) / "unreadable.jsonl").read_text().splitlines()
    assert json.loads(kept[0])["kind"] == "OUTPUT_LIMIT"


def test_a_finished_answer_that_is_no_json_is_the_sorters_own_fault(go):
    broken = {"finish_reason": "stop", "message": {"content": '{"answers": ['}}
    summary = go(
        service([], httpx.Response(200, json={"model": live_smoke.MODEL, "choices": [broken]}))
    )
    assert summary["passed"] is False and summary["runs"][0]["of_these_the_services"] == []


def test_the_lock_is_held_while_it_sends(go):
    tried = []

    def respond(_):
        with (go.jobs / lock_name(go)).open() as handle, pytest.raises(BlockingIOError):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        tried.append(1)
        return answer(perfect())

    assert go(httpx.MockTransport(respond))["passed"] is True and len(tried) == 3


def lock_name(go):
    return next(p.name for p in go.jobs.iterdir() if p.is_file())


def test_the_money_stops_it_before_a_call_that_could_pass_the_ceiling(go):
    """Calls whose cost is not known count at their worst."""
    calls = []
    late = httpx.ReadTimeout("late")
    summary = go(service(calls, late, perfect(), late, perfect(), late, perfect()))
    assert summary["passed"] is None and summary["runs"][-1]["broke_off"] == "ProbeSpendStop"
    assert sum(r["calls"] for r in summary["runs"]) == len(calls) + 1  # the refused one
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


HTML = httpx.Response(200, text="<html>busy</html>", headers={"content-type": "text/html"})
CUT = httpx.Response(200, text="data: {", headers={"content-type": "text/event-stream"})


@pytest.mark.parametrize(
    "reply",
    [
        HTML,
        CUT,
        answer(perfect(), finish="insufficient_system_resource"),
        answer(perfect(), finish="content_filter"),
    ],
)
def test_an_answer_the_service_broke_is_not_the_sorters_fault(go, reply):
    summary = go(service([], reply))
    assert summary["passed"] is None
    assert summary["runs"][0]["of_these_the_services"] == [script.UNREADABLE] * 2


def few_right(left):
    """Every pair answered, but only ``left`` of the fitting ones as the same job."""
    data = perfect()
    same = [i for i in data["answers"] if i["relation"] == "SAME_JOB"]
    for item in same[left:]:
        item |= {"relation": "NOT_THIS", "products": []}
    return data


def test_a_run_that_fails_by_itself_fails_beside_a_service_fault(go):
    summary = go(service([], httpx.Response(500), few_right(4), perfect()))
    assert [r["passed"] for r in summary["runs"]] == [False, True, True]
    assert summary["passed"] is False


@pytest.mark.parametrize("model", ["deepseek-flash", None])
def test_another_model_never_passes(go, model):
    summary = go(service([], answer(perfect(), model=model)))
    assert summary["passed"] is None
    assert summary["runs"][0]["answered_by"] == [model or "unknown"]


def kept_of(answers, *, service=(), models=(live_smoke.MODEL,)):
    kept = script.Keeping(None, None)
    kept.answers, kept.service, kept.failures = list(answers), list(service), list(service)
    kept.models = set(models)
    return kept


def test_what_was_sorted_live_must_be_what_the_kept_answers_give():
    live = control.replay([perfect()])
    assert script.judged(kept_of([perfect()]), live)["passed"] is True
    other = script.judged(kept_of([few_right(9)]), live)
    assert other["passed"] is None and other["same_when_replayed"] is False


@pytest.mark.parametrize("field", ["name", "provider"])
def test_a_wrong_name_or_maker_fails_beside_a_service_fault(field):
    """The name stands in the page, or code would take it out before the score."""
    texts = {p["address"]: p["text"] for p in control.control()["pages"]}
    address = {p.ref: p.address for p in control.replay([]).pages}
    data = perfect()
    item = next(i for i in data["answers"] if i["relation"] == "SAME_JOB")
    words = texts[address[item["page"]]].split()
    right = item["products"][0]
    item["products"] = [right, right | {"name": words[0]}]
    if field == "provider":
        item["products"] = [right | {"provider": words[0]}]
    live = control.replay([None, data])
    score = control.score(live)
    assert score["wrong_names" if field == "name" else "wrong_makers"]
    judged = script.judged(kept_of([None, data], service=["DEEPSEEK_TIMEOUT"]), live)
    assert judged["passed"] is False


def test_a_run_broken_off_is_cannot_tell_unless_it_already_failed():
    half = {"answers": perfect()["answers"][:20]}
    live = control.replay([half]).model_copy(update={"broke_off": "ProbeSpendStop"})
    assert script.judged(kept_of([half]), live)["passed"] is None
    assert script.judged(kept_of([half]), None)["passed"] is None
    assert script.judged(kept_of([perfect()]), None)["passed"] is None  # not seen to its end
    assert script.judged(kept_of([wrong()]), None)["passed"] is False


@pytest.mark.parametrize(
    ("each", "result"),
    [
        ([True] * 3, True),
        ([True] * 2, None),
        ([], None),
        ([True, None, True], None),
        ([None, False], False),
    ],
)
def test_only_three_passes_pass(each, result):
    assert script.verdict([{"passed": p} for p in each]) is result


def test_the_time_ends_it_and_what_came_is_judged(go, monkeypatch):
    monkeypatch.setattr(script, "DEADLINE_SECONDS", 2)
    monkeypatch.setattr(fsp, "CALL_TIMEOUT", timedelta(seconds=1))
    real = script.sort_pages

    async def slow(runner, *asked):
        result = await real(runner, *asked)
        await asyncio.sleep(0 if result.broke_off else 30)
        return result

    async def waits(folder, **more):
        monkeypatch.setattr(script, "sort_pages", slow)
        await real_runs(folder, **more)

    real_runs = script.three_runs
    monkeypatch.setattr(script, "three_runs", waits)
    monkeypatch.setattr(fsp, "gates", always(go))
    summary = go(service([], wrong()))
    assert summary["stop"] == "the time is up" and summary["passed"] is False


def always(go):
    """The gates, which refuse so short a time, replaced by a yes."""

    def gates(args, **_):
        data = args.approval_record.read_bytes()
        found = Namespace(record=json.loads(data), data=data)
        gates.seen = getattr(gates, "seen", None) or found
        return [], gates.seen

    return gates


def no_key(_):
    pytest.fail("the key was read")


def test_no_refusal_reads_the_key(go):
    for more in ({"approve": False}, {"now": MONDAY_PEAK}, {"changes": {"kind": "x"}}):
        with pytest.raises(fsp.ProbeRefused):
            go(service([], perfect()), key=no_key, **more)


@pytest.mark.parametrize("key", ["", "two lines\nkey", "sch\u00fc"])
def test_a_key_that_cannot_be_sent_does_not_use_the_permission(go, key):
    with pytest.raises(fsp.ProbeRefused, match="the key"):
        go(service([], perfect()), key=lambda _: key)
    assert not list(go.evidence.iterdir()) and not (go.jobs / "probe-control-1").exists()
    assert go(service([], perfect()))["passed"] is True


def test_a_record_changed_between_the_two_looks_sends_nothing(go, monkeypatch):
    real, seen = fsp.gates, []

    def gates(args, **more):
        if more["locked"]:
            record = json.loads(args.approval_record.read_text())
            args.approval_record.write_text(json.dumps(record | {"owner_card_id": "cmsg_other01"}))
        seen.append(more["locked"])
        return real(args, **more)

    monkeypatch.setattr(fsp, "gates", gates)
    with pytest.raises(fsp.ProbeRefused):
        go(service([], perfect()), key=no_key)
    assert seen == [False, True]


def test_a_second_sending_at_the_same_time_is_refused(go):
    lock = fsp._execution_lock(go.jobs)
    try:
        with pytest.raises(fsp.ProbeRefused):
            go(service([], perfect()), key=no_key)
    finally:
        os.close(lock)


def test_it_follows_no_redirect_and_keeps_the_approval(go):
    calls = []
    summary = go(service(calls, httpx.Response(307, headers={"location": "https://else.test/"})))
    assert {str(c.url) for c in calls} == {fsp.ENDPOINT} and summary["passed"] is None
    record = json.loads((folder_of(go, summary) / "probe-approval.json").read_text())
    assert record["probe_permission"] == "control-1"


def test_the_digest_follows_the_script_and_what_reads_the_answers(monkeypatch, tmp_path):
    before = script.packet_digest()
    copy = tmp_path / "script.py"
    copy.write_bytes(Path(script.__file__).read_bytes() + b"#")
    monkeypatch.setattr(script, "__file__", str(copy))
    assert script.packet_digest() != before
    monkeypatch.undo()
    monkeypatch.setattr(script, "READ_BY", script.READ_BY[1:])
    assert script.packet_digest() != before
