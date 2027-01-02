"""The two paid tests of a better search, offline. Everything here is made up."""

import fcntl
import json
import re
from argparse import Namespace
from dataclasses import replace
from datetime import UTC, datetime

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
        filled = script.template(given, bodies, script.ceiling(test, given.after)) | {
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
        32_768,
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


def test_another_model_decides_nothing(go) -> None:
    other = Model(finds(*ALL), odd={12: answer({"sheet": "", "last": 1, "best": [1]}, model=PRO)})
    said = go("1b-flash", other)
    assert said["passed"] is None and said["answered_by"] == [FLASH, PRO]


def test_the_money_stops_it_and_calls_without_usage_count_at_their_worst(go) -> None:
    plenty = Model(finds(*ALL, tokens=(9, 90_000)))
    said = go("1b-flash", plenty)
    assert said["passed"] is None and said["ended_early"] == "ProbeSpendStop"
    assert (
        said["spend"]["committed_cost_bound"] <= 0.40 < (said["spend"]["projected_with_next_call"])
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
    (go.folder(between) / "answers.json").write_text("{}")
    with pytest.raises(script.Refused, match="not the evidence"):
        go("1b-pro", model, after=go.folder(between), permission="five")


def test_flash_that_failed_in_its_first_run_lets_pro_be_asked(go) -> None:
    failed = go("1b-flash", Model(finds("Known one")))
    assert failed["passed"] is False and not failed["every_call_answered"]
    assert go("1b-pro", Model(finds(*ALL)), after=go.folder(failed))["passed"] is True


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
        ("3", 8_000, (2_000, 4_000)),
    ):
        plan = script.PLANS[test]
        price = live_smoke.MODEL_PRICES[plan.model]["off_peak"]
        each = (tokens[0] * price[0] + tokens[1] * price[1]) / 1_000_000
        assert (plan.calls - 1) * each + plan.worst(size) < plan.usd


# --- 3 ----------------------------------------------------------------------------------------


def names(*given):
    return Model(lambda _: answer({"titles": list(given)}, tokens=(2_000, 4_000)))


def look(go, said, service, **more):
    given = Namespace(
        **{k: getattr(go.ready.args, k) for k in ("test_dir", "gold", "out", "saved")},
        evidence=go.folder(said),
        credentials=more.get("credentials"),
    )
    transport = httpx.MockTransport(service)
    return script.lookups(given, go.ideas, transport=transport, sleep=lambda _: None)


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
        "per_page": "25",
    }
    assert len(sent) == 3  # one word is no title; the ideas name the same
    look(go, said, service)
    assert len(service.sent) == 3


def test_a_lost_lookup_is_tried_again_and_a_refused_one_is_not(go) -> None:
    said = go("3", names("A kettle that whistles", "Base and Glow in Pots"))
    service = Service(catalogue)
    service.broken = {1: httpx.Response(400)} | {n: httpx.Response(503) for n in (2, 3, 4)}
    assert look(go, said, service)["left"] == 1
    again = Service(catalogue)
    found = look(go, said, again)
    assert len(again.sent) == 1 and found["left"] == 0 and found["lookups_refused"] == 6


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
    ],
)
def test_the_same_title(one, other, same) -> None:
    assert script.same_title(one, other) is same and script.same_title(other, one) is same


def test_a_title_never_sends_an_operator() -> None:
    request = script.lookup('Carts NOT "shops" OR (rates)*', SUNDAY.date())
    assert dict(request.params)["search.title"] == "carts not shops or rates"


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
