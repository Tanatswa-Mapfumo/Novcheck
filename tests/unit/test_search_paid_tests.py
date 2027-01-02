"""The two paid tests of a better search, offline. Everything here is made up."""

import asyncio
import fcntl
import gzip
import hashlib
import json
import math
import re
from argparse import Namespace
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from scripts import deep_search_measures as base
from scripts import final_stage_probe as fsp
from scripts import live_smoke
from scripts import read_titles_test as titles
from scripts import search_paid_tests as script
from tests.unit.test_deep_search_measures import SECRET, Service, args, work  # noqa: F401
from tests.unit.test_read_titles_test import ready  # noqa: F401 - a fixture

KEY = "made-up-key"
SUNDAY = datetime(2027, 1, 3, 12, tzinfo=UTC)
MONDAY_PEAK = datetime(2027, 1, 4, 1, 30, tzinfo=UTC)
PRO, FLASH = live_smoke.MODEL, script.FLASH


def answer(data, *, tokens=(30_000, 3_000), finish="stop", model=None, text=None):
    def give(asked):
        choice = {"finish_reason": finish, "message": {"content": text or json.dumps(data)}}
        usage = {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}
        return httpx.Response(
            200, json={"model": model or asked, "usage": usage, "choices": [choice]}
        )

    return give


def shown(body):
    """The instruction and the data of a request."""
    system, user = json.loads(body)["messages"]
    return system["content"], json.loads(user["content"])[0]["text"]


def finds(*wanted, tokens=(30_000, 3_000)):
    """A reader that puts the works with these titles first, and no other known one."""

    def read(request):
        _, sheet = shown(request.content)
        rows = re.findall(r"^\[(\d+)\] (.*?) \|", sheet, re.M)
        first = [int(n) for n, title in rows if title in wanted]
        rest = [int(n) for n, title in rows if title not in ALL]
        return answer({"sheet": "s", "last": 0, "best": [*first, *rest][:10]}, tokens=tokens)

    return read


class Model:
    """Answers by ``reply``, and by ``odd`` where a call's number stands in it."""

    def __init__(self, reply, odd=None):
        self.reply, self.odd, self.sent = reply, odd or {}, []

    def __call__(self, request):
        assert str(request.url) == fsp.ENDPOINT
        self.sent.append(request)
        reply = self.odd.get(len(self.sent), self.reply)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        given = reply(request) if reply is self.reply else reply
        return given(json.loads(request.content)["model"])


ALL = ("Known one", "Known two", "Plain title")


@pytest.fixture
def go(ready, tmp_path, monkeypatch):  # noqa: F811
    """Three ideas of two parts: 12 calls for 1b. D06 has two known works in its lists and
    D07 one; the other three are in none."""
    for name, calls in (("1b-flash", 12), ("1b-pro", 12)):
        monkeypatch.setitem(script.PLANS, name, replace(script.PLANS[name], calls=calls))
    for name, value in {"KEPT": 3, "AMONG_THREE": 3, "NOT_KEPT": 1, "NOWHERE": 3}.items():
        monkeypatch.setattr(script, name, value)
    monkeypatch.setattr(script, "passed_1a", lambda *_: True)
    jobs, evidence, record = tmp_path / "jobs", tmp_path / "evidence", tmp_path / "record.json"
    for folder in (jobs, evidence):
        folder.mkdir()
    (jobs / "old").mkdir()
    (jobs / "old/model-attempts.jsonl").write_text("{}\n" * 7)
    ready.args.out, ready.args.saved = ready.out, ready.saved
    ideas = base.read_ideas(ready.args, ready.saved)

    def run(test, model, *, changes=None, now=SUNDAY, permission=None, key=None, **more):
        given = Namespace(
            **{k: getattr(ready.args, k) for k in ("test_dir", "gold", "out", "saved")},
            test=test,
            after=more.pop("after", None),
            jobs_dir=jobs,
            evidence_root=evidence,
            approval_record=record,
            probe_permission=permission or f"test-{test}",
            overall_cap=more.pop("cap", 200),
            config=tmp_path / "alpha.env",
            i_approve_paid_test=more.pop("approve", True),
        )
        asks = script.prepared(test, given, ideas)
        bodies = script.requests(script.PLANS[test], asks)
        agreed = script.terms(test, given.after, asks, bodies)
        filled = script.template(given, bodies, agreed) | {
            "status": "EXPLICITLY_APPROVED",
            "probe_permission": given.probe_permission,
            "owner_card_id": "cmsg_madeup0001",
        }
        record.write_text(json.dumps(filled | (changes or {})))

        async def no_wait(_):
            pass

        return script.run(
            given,
            ideas,
            transport=httpx.MockTransport(model),
            read_key=key or (lambda _: KEY),
            now=now,
            sleep=no_wait,
        )

    run.jobs, run.evidence, run.ideas, run.ready = jobs, evidence, ideas, ready
    run.folder = lambda said: evidence / SUNDAY.strftime("%Y%m%d") / said["evidence"]
    return run


def test_a_reader_that_finds_them_passes_and_every_call_is_recorded(go) -> None:
    model = Model(finds(*ALL))
    said = go("1b-flash", model)
    assert said["passed"] is True and said["ended_early"] is None and said["lists_hold"] == 3
    row = {"kept": 3, "among_the_best_three": 3, "named": 3, "unusable_answers": 0}
    assert said["runs"] == [row, row]
    assert len(model.sent) == 12 == len(said["calls"]) and said["ceiling_usd"] == 0.40
    assert said["calls"][0] == {
        "model": FLASH,
        "input_tokens": 30_000,
        "output_tokens": 3_000,
        "usd": 0.0063,
        "outcome": "SUCCESS",
    }
    assert said["spend"]["measured_cost"] == pytest.approx(12 * 0.0063)
    assert (said["ledger_calls_before"], said["ledger_calls_after"]) == (7, 19)
    body = json.loads(model.sent[0].content)
    assert (body["model"], body["thinking"], body["reasoning_effort"], body["max_tokens"]) == (
        FLASH,
        {"type": "enabled"},
        "low",
        16_384,
    )


def test_what_is_sent_is_the_frozen_sheet_in_two_orders(go) -> None:
    model = Model(finds(*ALL))
    go("1b-flash", model)
    texts = []
    for request, ask in zip(model.sent, script.reading(go.ready.args, go.ideas), strict=True):
        rules, rest = shown(request.content)
        name = titles.sheet_name(ask.run, ask.idea, ask.part)
        sheet = (go.ready.out / "sheets" / f"{name}.txt").read_text()
        assert sheet == ask.instruction + "\n" + rest and rules.startswith(ask.instruction)
        assert rest.startswith("FEATURE\n") and rest.endswith("END OF LIST\n")
        texts.append(rest)
    assert [a.run for a in script.reading(go.ready.args, go.ideas)] == [1] * 6 + [2] * 6
    for one, two in zip(texts[:6], texts[6:], strict=True):
        assert one != two and len(one) == len(two)


def test_a_first_run_that_fails_ends_it(go) -> None:
    model = Model(finds("Known one"))
    said = go("1b-flash", model)
    assert said["passed"] is False and len(model.sent) == 6
    assert said["ended_early"] == "the first run has settled it" and said["runs"][1] is None


def test_between_the_marks_is_cannot_tell(go) -> None:
    said = go("1b-flash", Model(finds("Known one", "Known two")))
    assert said["passed"] is None and [r["kept"] for r in said["runs"]] == [2, 2]
    assert said["every_call_answered"]


@pytest.mark.parametrize(
    ("runs", "result"),
    [
        (((5, 3), (5, 3)), True),
        (((5, 3), (5, 2)), None),
        (((5, 3), (4, 4)), None),
        (((9, 9), (3, 3)), False),
        (((3, 3), None), False),
        (((9, 9), None), None),
        ((None, None), None),
    ],
)
def test_the_marks_of_1b(runs, result) -> None:
    rows = [r and {"kept": r[0], "among_the_best_three": r[1]} for r in runs]
    assert script.verdict_1b(rows) is result


@pytest.mark.parametrize(
    ("runs", "result"),
    [
        (((3, 1), (4, 2)), True),
        (((3, 1), (3, 0)), None),
        (((2, 1), (3, 1)), None),
        (((9, 0), (9, 0)), False),
    ],
)
def test_the_marks_of_3(runs, result) -> None:
    rows = [{"found": a, "of_these_in_no_list": b} for a, b in runs]
    assert script.verdict_3(rows) is result


def test_the_marks_are_those_of_the_page() -> None:
    page = (script.ROOT / "docs/evaluation/read-titles-marks.md").read_text()
    assert f"in both runs at least {script.KEPT} of 19 kept" in page
    assert f"at least {script.AMONG_THREE} of 19 among the best three" in page
    assert f"in either run {script.NOT_KEPT} or fewer kept" in page
    assert f"at least {script.FOUND} of 19 named and found, one of them from the 7" in page
    page = (script.ROOT / "docs/evaluation/search-paid-tests.md").read_text()
    for plan in script.PLANS.values():
        assert f"`{plan.model}`" in page and f"{plan.max_output_tokens:,}" in page
    assert sum(p.usd for p in script.PLANS.values()) == pytest.approx(1.70)
    assert script.PLANS["1b-flash"].calls == script.PLANS["1b-pro"].calls == 30


@pytest.mark.parametrize(
    "bad",
    [
        answer({"sheet": "s", "last": 1, "best": ["a"]}),
        answer({"sheet": "s", "last": 1, "best": 3}),
        answer({"sheet": "s", "last": 1, "best": [0, 999]}),
        answer({"more": 1}),
        answer({}, text="no json"),
        answer({}, finish="length"),
    ],
)
def test_an_answer_that_cannot_be_used_names_nothing_and_is_not_asked_again(go, bad) -> None:
    model = Model(finds(*ALL), odd={1: bad})
    said = go("1b-flash", model)
    assert len(model.sent) == 12 and said["runs"][0]["unusable_answers"] == 1
    assert said["passed"] is True  # the first list is D04's and holds no known work


@pytest.mark.parametrize("defect", ["text", "float", "no last", "no sheet", "more"])
def test_a_flaw_in_the_form_costs_one_entry_at_most(go, defect) -> None:
    def read(request):
        row = json.loads(finds(*ALL)(request)("x").json()["choices"][0]["message"]["content"])
        row["best"] = row["best"][:9]
        if defect == "text":
            row["best"].append("7")
        elif defect == "float":
            row["best"].append(7.0)
        elif defect == "more":
            row["why"] = "because"
        else:
            del row[defect.split()[1]]
        return answer(row)

    said = go("1b-flash", Model(read))
    assert said["passed"] is True and said["runs"][0]["unusable_answers"] == 0


def test_the_model_is_still_asked_for_numbers(go) -> None:
    model = Model(finds(*ALL))
    go("1b-flash", model)
    rules, _ = shown(model.sent[0].content)
    schema = json.loads(rules.split("JSON schema:\n")[1])
    assert schema["properties"]["best"]["items"] == {"type": "integer"}


@pytest.mark.parametrize(
    "fault", [httpx.Response(500), httpx.ReadTimeout("late"), httpx.Response(429)]
)
def test_a_fault_is_sent_once_more_and_then_ends_it(go, fault) -> None:
    model = Model(finds(*ALL), odd={3: fault})
    said = go("1b-flash", model)
    assert said["passed"] is True and len(model.sent) == 13 == len(said["calls"])
    model = Model(finds(*ALL), odd={8: fault, 9: fault})
    said = go("1b-flash", model, permission="again")
    assert said["passed"] is None and len(model.sent) == 9
    assert said["ended_early"] == "the service gave no answer" and said["runs"][1] is None


@pytest.mark.parametrize("finish", ["content_filter", "insufficient_system_resource"])
def test_an_answer_that_the_service_broke_is_no_answer(go, finish) -> None:
    said = go("1b-flash", Model(finds(*ALL), odd={2: answer({}, finish=finish)}))
    assert said["passed"] is None and not said["every_call_answered"]


@pytest.mark.parametrize(
    ("asked", "name", "same"),
    [
        (FLASH, "deepseek-flash", True),
        (FLASH, "deepseek-flash-1214", True),
        (FLASH, "deepseek-flash-v4.1", True),
        (FLASH, "deepseek-flash-2026-12-14", True),
        (FLASH, "DeepSeek-V4.1-Flash-1214", True),
        (FLASH, "deepseek-v4-flash", True),
        (FLASH, "deepseek-flash-lite", False),
        (FLASH, "deepseek-flash2", False),
        (FLASH, "my-deepseek-flash", False),
        (FLASH, PRO, False),
        (FLASH, "unknown", False),
        (PRO, "DeepSeek-V4-Pro-0813", True),
        (PRO, "deepseek-v4-pro-lite", False),
        (PRO, FLASH, False),
        (PRO, "deepseek-v4-flash", False),
    ],
)
def test_which_reported_names_are_the_asked_model(asked, name, same) -> None:
    assert script.strangers(asked, [asked, name]) == ([] if same else [name])


def test_a_versioned_name_is_accepted_recorded_and_lets_pro_follow(go) -> None:
    served = "DeepSeek-V4.1-Flash-1214"
    model = Model(lambda q: lambda _: finds("Known one", "Known two")(q)(served))
    said = go("1b-flash", model)
    assert said["every_call_answered"] and said["answered_by"] == [served]
    assert said["calls"][0]["model"] == served
    pro = Model(lambda q: lambda _: finds(*ALL)(q)("DeepSeek-V4-Pro-0813"))
    assert go("1b-pro", pro, after=go.folder(said))["passed"] is True


def test_another_model_decides_nothing(go) -> None:
    def last_by_pro(request):
        given = finds(*ALL)(request)
        return lambda asked: given(PRO if len(model.sent) == 12 else asked)

    model = Model(last_by_pro)
    said = go("1b-flash", model)
    assert all(r["kept"] == 3 for r in said["runs"]) and said["every_call_answered"]
    assert said["passed"] is None and said["answered_by"] == [FLASH, PRO]
    with pytest.raises(script.Refused, match="another model answered"):
        go("1b-pro", Model(finds(*ALL)), after=go.folder(said))
    wrong = Model(lambda q: lambda _: finds("Known one")(q)(PRO))
    said = go("1b-flash", wrong, permission="again")
    assert said["passed"] is None and len(wrong.sent) == 1
    assert said["ended_early"] == "another model answered"


def test_the_money_stops_it_before_the_ceiling(go, monkeypatch) -> None:
    plan = replace(script.PLANS["1b-flash"], usd=0.10)
    monkeypatch.setitem(script.PLANS, "1b-flash", plan)
    plenty = Model(finds(*ALL, tokens=(9, 16_000)))
    said = go("1b-flash", plenty)
    assert said["passed"] is None and said["ended_early"] == "ProbeSpendStop"
    assert (
        said["spend"]["committed_cost_bound"] <= 0.10 < (said["spend"]["projected_with_next_call"])
    )


def test_pro_is_asked_only_after_a_whole_flash_that_did_not_pass(go) -> None:
    with pytest.raises(script.Refused, match="--after"):
        go("1b-pro", Model(finds(*ALL)))
    passed = go("1b-flash", Model(finds(*ALL)), permission="one")
    broken = go("1b-flash", Model(finds(*ALL), odd={1: httpx.Response(402)}), permission="two")
    between = go("1b-flash", Model(finds("Known one", "Known two")), permission="three")
    for said, why in ((passed, "Flash passed"), (broken, "not asked in full")):
        with pytest.raises(script.Refused, match=why):
            go("1b-pro", Model(finds(*ALL)), after=go.folder(said))
    model = Model(finds(*ALL))
    said = go("1b-pro", model, after=go.folder(between))
    assert said["passed"] is True and said["ceiling_usd"] == 1.12  # 1.20 - 12 x 0.0063
    assert {json.loads(r.content)["model"] for r in model.sent} == {PRO}
    with pytest.raises(script.Refused, match="--after"):
        go("1b-flash", Model(finds(*ALL)), after=go.folder(between), permission="four")
    record = json.loads((go.folder(said) / "probe-approval.json").read_text())
    digest = hashlib.sha256((go.folder(between) / "summary.json").read_bytes()).hexdigest()
    assert record["flash_summary_sha256"] == digest and record["transport_resends"] == 4
    (go.folder(between) / "answers.json").write_text("{}")
    with pytest.raises(script.Refused, match="not the evidence"):
        go("1b-pro", model, after=go.folder(between), permission="five")


def test_flash_that_failed_in_its_first_run_lets_pro_be_asked(go) -> None:
    failed = go("1b-flash", Model(finds("Known one")))
    assert failed["passed"] is False and not failed["every_call_answered"]
    assert go("1b-pro", Model(finds(*ALL)), after=go.folder(failed))["passed"] is True


def test_what_flash_may_have_cost_is_taken_from_pros_money(go, monkeypatch) -> None:
    """A call without usage counts at its worst, and the ledger holds Pro to what is left."""
    lost = Model(finds("Known one", "Known two"), odd={1: httpx.ReadTimeout("late")})
    flash = go("1b-flash", lost)
    spend = flash["spend"]
    assert spend["committed_cost_bound"] > spend["measured_cost"] + 0.01
    caps = []
    real = fsp.ProbeLedger
    monkeypatch.setattr(
        fsp, "ProbeLedger", lambda **k: caps.append((k["max_spend"], k["cap"])) or real(**k)
    )
    said = go("1b-pro", Model(finds(*ALL)), after=go.folder(flash))
    left = math.floor((1.20 - spend["committed_cost_bound"]) * 100) / 100
    assert caps == [(left, 12 + 4)] and said["ceiling_usd"] == left


def test_money_that_may_not_reach_sends_nothing(go, monkeypatch) -> None:
    plan = script.PLANS["1b-flash"]
    given = Namespace(saved=go.ready.saved, out=go.ready.out)
    asks = script.prepared("1b-flash", given, go.ideas)
    bodies = script.requests(plan, asks)
    needed = plan.expected(bodies) * 11 / 12 + 2 * plan.worst(bodies)
    for usd, enough in ((needed + 0.001, True), (needed - 0.001, False)):
        monkeypatch.setitem(script.PLANS, "1b-flash", replace(plan, usd=usd))
        if enough:
            assert script.terms("1b-flash", None, asks, bodies).usd == usd
        else:
            with pytest.raises(script.Refused, match="may not reach"):
                script.terms("1b-flash", None, asks, bodies)


def test_the_money_reaches_for_lists_of_the_real_size() -> None:
    """The five lists read in 1a hold 226 to 350 works, 272 on average."""
    bodies = [b"x" * n for n in [110_000] * 29 + [145_000]]
    flash, pro = script.PLANS["1b-flash"], script.PLANS["1b-pro"]
    for plan, usd in ((flash, flash.usd), (pro, 1.20 - flash.expected(bodies))):
        assert plan.expected(bodies) * 29 / 30 + 2 * plan.worst(bodies) < usd
    assert flash.worst([b"x", b"xxx"]) == flash.worst([b"xxx"])


def test_1b_waits_for_1a(ready, capsys) -> None:  # noqa: F811
    assert ready("sheets", "--ideas", "D06") == 0
    sheets = [r["sheet"] for r in json.loads(capsys.readouterr().out)["D06"]["sheets"]]
    given = Namespace(saved=ready.saved, out=ready.out)
    ideas = base.read_ideas(ready.args, ready.saved)
    with pytest.raises(script.Refused):
        script.prepared("1b-flash", given, ideas)
    (ready.out / "answers").mkdir()
    for name in sheets:
        text = json.dumps({"sheet": name, "last": 51, "best": [1]})
        (ready.out / "answers" / f"{name}.json").write_text(text)
    passed = titles.score(Namespace(**vars(given), order=0), ideas[1:2])["test 1a"] == "passed"
    assert script.passed_1a(given, ideas) is passed is False
    with pytest.raises(script.Refused, match="after 1a has passed"):
        script.prepared("1b-flash", given, ideas)


def test_1b_is_asked_after_1a_has_passed(ready, capsys) -> None:  # noqa: F811
    assert ready("sheets", "--ideas", "D06") == 0
    (ready.out / "answers").mkdir()
    for row in json.loads(capsys.readouterr().out)["D06"]["sheets"]:
        text = (ready.out / "sheets" / f"{row['sheet']}.txt").read_text()
        best = [int(n) for n in re.findall(r"^\[(\d+)\] Known", text, re.M)]
        said = json.dumps({"sheet": row["sheet"], "last": 51, "best": best})
        (ready.out / "answers" / f"{row['sheet']}.json").write_text(said)
    given = Namespace(saved=ready.saved, out=ready.out)
    assert script.passed_1a(given, base.read_ideas(ready.args, ready.saved)) is True


def test_pro_is_not_asked_after_flash_read_other_lists(go, monkeypatch) -> None:
    flash = go("1b-flash", Model(finds("Known one", "Known two")))
    monkeypatch.setattr(script, "lists_digest", lambda _: "other")
    with pytest.raises(script.Refused, match="other lists"):
        go("1b-pro", Model(finds(*ALL)), after=go.folder(flash))


def test_the_time_ends_it_and_the_answers_are_kept(go, monkeypatch) -> None:
    monkeypatch.setattr(script, "DEADLINE_SECONDS", 2)
    monkeypatch.setattr(fsp, "CALL_TIMEOUT", timedelta(seconds=1))
    monkeypatch.setattr(live_smoke, "MIN_DEADLINE_SECONDS", 1)
    real, done = script.Keeping.generate_structured, []

    async def slow(self, **call):
        kept = list(go.evidence.rglob("answers.json"))
        done.append(len(json.loads(kept[0].read_text())) if kept else 0)
        if len(done) == 4:
            await asyncio.sleep(30)
        return await real(self, **call)

    model = Model(finds(*ALL))
    monkeypatch.setattr(script, "requests", lambda plan, asks: [b"x" * 100] * plan.calls)
    monkeypatch.setattr(script.Keeping, "generate_structured", slow)
    said = go("1b-flash", model)
    assert said["ended_early"] == "the time is up" and said["passed"] is None
    assert done == [0, 1, 2, 3] and len(model.sent) == 3


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "NOT_APPROVED"},
        {"kind": "search-read-pro-v1"},
        {"model": PRO},
        {"model_settings": {}},
        {"maximum_output_tokens_per_call": 1},
        {"owner_card_id": None},
        {"packet_digest": "0" * 64},
        {"probe_call_cap": 30},
        {"probe_max_spend_usd": 0.41},
        {"probe_max_spend_usd": 0.1},
        {"price_input_per_mtok": 0.01},
        {"transport_resends": 0},
        {"prior_actual_calls": 6},
        {"more": 1},
    ],
)
def test_a_record_that_is_not_the_filled_template_sends_nothing(go, changes) -> None:
    model = Model(finds(*ALL))
    with pytest.raises(script.Refused):
        go("1b-flash", model, changes=changes, key=no_key)
    assert not model.sent and not list(go.evidence.iterdir())


def no_key(_):
    pytest.fail("the key was read")


@pytest.mark.parametrize("more", [{"approve": False}, {"now": MONDAY_PEAK}, {"cap": 20}])
def test_other_refusals_read_no_key_and_send_nothing(go, more) -> None:
    model = Model(finds(*ALL))
    with pytest.raises(script.Refused):
        go("1b-flash", model, key=no_key, **more)
    assert not model.sent


def test_a_permission_is_used_once_but_not_by_a_bad_key(go) -> None:
    with pytest.raises(script.Refused, match="the key"):
        go("1b-flash", Model(finds(*ALL)), key=lambda _: "two\nlines")
    assert go("1b-flash", Model(finds(*ALL)))["passed"] is True
    model = Model(finds(*ALL))
    with pytest.raises(script.Refused, match="already used"):
        go("1b-flash", model)
    assert not model.sent


def test_the_lock_is_held_while_it_sends(go) -> None:
    def look(request):
        with (go.jobs / "execution.lock").open() as handle, pytest.raises(BlockingIOError):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return finds(*ALL)(request)

    assert go("1b-flash", Model(look))["passed"] is True


def test_a_record_changed_between_the_two_looks_sends_nothing(go, monkeypatch) -> None:
    real, seen = fsp.gates, []

    def gates(given, **more):
        if more["locked"]:
            record = json.loads(given.approval_record.read_text())
            given.approval_record.write_text(
                json.dumps(record | {"owner_card_id": "cmsg_madeup0002"})
            )
        seen.append(more["locked"])
        return real(given, **more)

    monkeypatch.setattr(fsp, "gates", gates)
    with pytest.raises(script.Refused, match="changed"):
        go("1b-flash", Model(finds(*ALL)), key=no_key)
    assert seen == [False, True]


def test_lists_that_hold_too_little_send_nothing(go, monkeypatch) -> None:
    monkeypatch.setattr(script, "KEPT", 4)
    with pytest.raises(script.Refused, match="too few known works"):
        go("1b-flash", Model(finds(*ALL)))
    monkeypatch.setattr(script, "NOWHERE", 7)
    with pytest.raises(script.Refused, match="3 known works are in no list"):
        go("3", Model(finds(*ALL)))


def test_the_digest_follows_the_requests_and_the_code(monkeypatch) -> None:
    before = script.packet_digest([b"a", b"b"])
    assert before != script.packet_digest([b"a", b"c"])
    monkeypatch.setattr(script, "COVERED", script.COVERED[1:])
    assert before != script.packet_digest([b"a", b"b"])


def test_a_worst_call_leaves_room_for_every_call_at_the_expected_size() -> None:
    for test, size, tokens in (
        ("1b-flash", 130_000, (33_000, 3_000)),
        ("3", 8_000, (2_000, 3_000)),
    ):
        plan = script.PLANS[test]
        price = live_smoke.MODEL_PRICES[plan.model]["off_peak"]
        each = (tokens[0] * price[0] + tokens[1] * price[1]) / 1_000_000
        assert (plan.calls - 1) * each + 2 * plan.worst([b"x" * size]) < plan.usd


# --- 3 ----------------------------------------------------------------------------------------


def names(*given):
    return Model(lambda _: answer({"titles": list(given)}, tokens=(2_000, 3_000)))


def look(go, said, service, today=None):
    given = Namespace(
        **{k: getattr(go.ready.args, k) for k in ("test_dir", "gold", "out", "saved")},
        evidence=go.folder(said),
        credentials=None,
    )
    transport = httpx.MockTransport(service)
    return script.lookups(given, go.ideas, transport=transport, sleep=lambda _: None, today=today)


def catalogue(params):
    """D04's two works and D07's second are in no list; W31 is, and stands in no catalogue."""
    rows = {
        "a kettle that whistles": [work(11, title="A Kettle that Whistles: A Study"), work(900)],
        "the kettle s cap": [],
        "steam": [],
        "lids of iron": [work(12, title="Lids of Iron", day="2023-01-01")],
        "base and glow in pots": [
            work(32, title="Base and Glow in Pots"),
            work(901, title="Base and glow in pots 2"),
        ],
    }
    return rows.get(params["search.title"], [])


def test_the_naming_call_gets_the_parts_and_no_list(go) -> None:
    model = names("x y")
    said = go("3", model)
    assert len(model.sent) == 6 and said["passed"] is None and said["every_call_answered"]
    rules, parts = shown(model.sent[0].content)
    assert "published up to 2022-06-30" in rules
    assert (
        parts == "P1: Lid A kettle lid that whistles D04\nP2: Base A kettle base that glows D04\n"
    )
    body = json.loads(model.sent[0].content)
    assert (body["model"], body["max_tokens"]) == (PRO, 12_000)
    assert model.sent[0].content == model.sent[3].content  # the same call twice


def test_named_works_are_looked_up_once_and_counted(go) -> None:
    said = go(
        "3", names("A kettle that whistles", "Base and Glow in Pots: More", "Lids of Iron", "Steam")
    )
    service = Service(catalogue)
    found = look(go, said, service)
    assert found["test 3"] == "cannot tell" and found["left"] == 0
    assert found["runs"] == [{"named": 12, "there": 6, "found": 2, "of_these_in_no_list": 1}] * 2
    sent = [dict(r.url.params) for r in service.sent]
    assert sent[0] == {
        "search.title": "a kettle that whistles",
        "filter": "to_publication_date:2022-06-30",
        "per_page": "100",
    }
    # One word is no title; the ideas name the same; "More" is asked without it as well.
    asked = [s["search.title"] for s in sent]
    assert asked == [
        "a kettle that whistles",
        "base and glow in pots more",
        "base and glow in pots",
        "lids of iron",
    ]
    look(go, said, service)
    assert len(service.sent) == 4


HTML = httpx.Response(200, text="<html>busy</html>")


@pytest.mark.parametrize("fault", [httpx.Response(400), HTML, httpx.Response(503)])
def test_a_title_that_openalex_never_answers_lets_the_test_not_fail(go, fault) -> None:
    said = go("3", names("Nothing of the kind", "Base and Glow in Pots"))
    for day, left in ((3, 1), (3, 1), (4, 0)):
        service = Service(catalogue)
        service.broken = {n: fault for n in range(1, 4 if fault.status_code == 503 else 2)}
        found = look(go, said, service, today=date(2027, 1, day))
        assert found["left"] == left
    assert found["test 3"] == "cannot tell" and found["titles_without_an_answer"] == 3
    assert found["runs"][0]["of_these_in_no_list"] == 0
    service = Service(catalogue)
    look(go, said, service, today=date(2027, 1, 5))
    assert not service.sent


def test_an_open_title_does_not_keep_the_test_from_passing(go, monkeypatch) -> None:
    monkeypatch.setattr(script, "FOUND", 2)
    said = go("3", names("Nothing of the kind", "A kettle that whistles", "Base and Glow in Pots"))
    for day in (3, 4):
        service = Service(catalogue)
        service.broken = {1: HTML}
        found = look(go, said, service, today=date(2027, 1, day))
    assert found["test 3"] == "passed" and found["titles_without_an_answer"] == 3


def test_works_named_but_in_no_catalogue_fail(go) -> None:
    said = go("3", names("Nothing of the kind", "Base and Glow in Pots"))
    assert look(go, said, Service(catalogue))["test 3"] == "failed"


def test_a_lost_connection_is_tried_again_for_ever_and_three_stop_the_day(go) -> None:
    said = go("3", names(*(f"Title number {n}" for n in "abcde")))
    sent = []

    def offline(request):
        sent.append(request)
        raise httpx.ConnectError("no network")

    for day in (3, 4, 5):
        found = look(go, said, offline, today=date(2027, 1, day))
        assert found == {"left": 5, "stopped": "three faults in a row"}
    assert len(sent) == 3 * 3 * base.TRIES
    assert look(go, said, Service(catalogue))["left"] == 0


def test_twenty_titles_count_and_a_work_needs_a_text(go) -> None:
    filler = [f"Title number {chr(97 + n)}" for n in range(19)]
    said = go("3", names(7, *filler[:18], "A kettle that whistles", "Base and Glow in Pots"))
    found = look(go, said, Service(catalogue))
    assert found["runs"][0]["named"] == 3 * 19  # the number is no title; the 21st is not read
    assert found["runs"][0]["found"] == 1

    def without(params):
        return [row | {"abstract_inverted_index": None} for row in catalogue(params)]

    assert script.titles.LETTERS == 300
    for path in (go.ready.out / "named" / "answers").iterdir():
        path.unlink()
    assert look(go, said, Service(without))["runs"][0]["found"] == 0


def test_another_model_or_other_lists_make_test_3_no_result(go, monkeypatch) -> None:
    reply = answer({"titles": ["x y"]}, tokens=(2_000, 3_000), model=FLASH)
    usual = names("x y").reply
    said = go("3", Model(usual, odd={6: reply}))
    assert said["every_call_answered"]
    service = Service(catalogue)
    assert look(go, said, service)["test 3"] == "cannot tell" and not service.sent
    monkeypatch.setattr(script, "NOWHERE", 2)
    with pytest.raises(script.Refused, match="not the ones of the marks"):
        look(go, said, service)


def test_the_follow_up_rounds_lists_count_as_lists(go) -> None:
    idea = go.ideas[0]
    assert len(script.in_no_list(go.ready.saved, idea)) == 2
    request = idea.parts[0].later[0]
    path = go.ready.saved / "answers" / f"{request.name}.json.gz"
    path.write_bytes(gzip.compress(json.dumps({"answer": {"results": [work(11)]}}).encode()))
    assert len(script.in_no_list(go.ready.saved, idea)) == 1


def test_turns_to_36_and_the_best_three(go, monkeypatch) -> None:
    """The fourth of a part is not among its best three, and what is beyond the limit is
    named but not kept."""

    def fourth(request):
        row = json.loads(finds(*ALL)(request)("x").json()["choices"][0]["message"]["content"])
        known = len(
            re.findall(r"\] (?:Known one|Known two|Plain title) \|", shown(request.content)[1])
        )
        best = row["best"]
        row["best"] = [*best[known : known + 3], *best[:known]]
        return answer(row)

    row = go("1b-flash", Model(fourth))["runs"][0]
    assert row["named"] == row["kept"] == 3 and row["among_the_best_three"] == 0
    monkeypatch.setattr(base, "MAX_KEPT", 4)
    monkeypatch.setattr(script, "NOT_KEPT", -1)
    row = go("1b-flash", Model(fourth), permission="again")["runs"][0]
    assert row["named"] == 3 and row["kept"] == 0


def test_a_naming_test_cut_short_is_cannot_tell(go) -> None:
    said = go("3", Model(names("x y").reply, odd={2: httpx.Response(402)}))
    service = Service(catalogue)
    assert look(go, said, service)["test 3"] == "cannot tell" and not service.sent


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("The Cart's Wheel", "the cart wheel", True),
        ("Heart-rate carts in large shops", "Heart rate carts in large shops: a study", True),
        ("Carts: a study", "Carts", False),
        ("Heart rate carts in large shops", "Heart rate carts in small shops", False),
        ("Carts in large shops: one", "Carts in large shops: two", False),
        ("", "", False),
        ("Carts in Café Rooms", "Carts in Cafe Rooms", True),
        ("Caf\u00e9 carts", "Cafe\u0301 carts", True),
        ("The <i>fast</i> cart", "The fast cart", True),
        ("Carts &amp; wheels", "Carts and Wheels", True),
        ("Carts & wheels", "Carts and wheels", True),
        ("E-mail by cart", "Email by cart", True),
        ("Carts in large shops", "Carts in large shops - a study", True),
        ("Carts in large shops", "Carts in large shops. A study", True),
        ("Carts in shops", "Carts in shops: a study", False),
        ("Growth of E. coli in large shops: a study", "Growth of E. coli in large shops", True),
        (
            "Manual vs. automatic carts in shops - a study",
            "Manual vs automatic carts in shops",
            True,
        ),
    ],
)
def test_the_same_title(one, other, same) -> None:
    assert script.same_title(one, other) is same and script.same_title(other, one) is same


def test_a_title_never_sends_an_operator() -> None:
    assert asked_for('Carts NOT "shops" OR (rates)*') == ["carts not shops or rates"]


def asked_for(title):
    return [dict(r.params)["search.title"] for r in script.ways(title, SUNDAY.date())]


def test_a_title_is_asked_whole_before_its_main_part() -> None:
    assert asked_for("Comparison of manual vs. automatic carts in shops: a study") == [
        "comparison of manual vs automatic carts in shops a study",
        "comparison of manual vs automatic carts in shops",
    ]
    assert asked_for("Design of the cart - wheels") == [
        "design of the cart wheels",
        "design of the cart",
    ]
    assert asked_for("Carts: a study") == ["carts a study"] and asked_for("Carts") == []


def test_the_command_prints_no_title_and_hides_what_went_wrong(go, capsys, monkeypatch) -> None:
    given = {
        "--test-dir": go.ready.args.test_dir,
        "--gold": go.ready.args.gold,
        "--saved": go.ready.saved,
        "--out": go.ready.out,
        "--jobs-dir": go.jobs,
        "--overall-cap": 200,
        "--evidence-root": go.evidence,
    }
    where = [str(x) for pair in given.items() for x in pair]
    assert script.main(["template", "--test", "1b-flash", *where]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["status"] == "NOT_APPROVED" and record["model"] == FLASH
    assert script.main(["run", "--test", "1b-flash", *where]) == 2

    def breaks(*_):
        raise ValueError(SECRET)

    monkeypatch.setattr(script, "run", breaks)
    assert script.main(["run", "--test", "3", *where]) == 1
    out = capsys.readouterr().out
    assert SECRET not in out and "kettle" not in out


def test_the_summary_holds_counts_and_the_key_is_nowhere(go) -> None:
    said = go("3", names("A kettle that whistles"))
    assert "kettle" not in json.dumps(said)
    everything = b"".join(p.read_bytes() for p in go.evidence.parent.rglob("*") if p.is_file())
    assert KEY.encode() not in everything
