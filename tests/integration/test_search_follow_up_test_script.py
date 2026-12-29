"""ADR-150: the script of the first test, from labels to marks. Offline, made-up ideas."""

import asyncio
import hashlib
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from scripts import final_stage_probe as probe
from scripts import search_follow_up_test as script

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)  # off peak
SECRET_WORDS = ("zebra", "latch")  # stand for an idea's own text: never printed
KEY = "made-up-key"


def work(number: int, text: str) -> dict[str, object]:
    index: dict[str, list[int]] = {}
    for at, word in enumerate(text.split()):
        index.setdefault(word, []).append(at)
    return {
        "id": f"https://openalex.org/W{number}",
        "title": f"Work {number}",
        "display_name": f"Work {number}",
        "publication_date": "2020-01-02",
        "publication_year": 2020,
        "relevance_score": 10.0,
        "authorships": [],
        "abstract_inverted_index": index,
    }


def openalex(new_id=9001):
    serial, new = itertools.count(1), itertools.count(new_id)

    def respond(request: httpx.Request) -> httpx.Response:
        size = int(request.url.params["per_page"])
        fresh = "bimetal" in str(request.url.params)
        rows = [
            work(next(new) if fresh else next(serial), "bimetal strip" if fresh else "a relay")
            for _ in range(size)
        ]
        return httpx.Response(
            200, json={"meta": {"count": 9, "next_cursor": None}, "results": rows}
        )

    return httpx.MockTransport(respond)


def model(calls: list[dict[str, object]], *, tokens=2000):
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        text = json.dumps(body, ensure_ascii=False)
        idea = next(i for i in script.IDEAS if f"mcu_{i}_P1" in text)
        targets = [
            {
                "target_id": f"mcu_{idea}_P{n}",
                "uncovered_feature_ids": [f"P{n}_F1"],
                "field_terms": [{"term": "relay", "result_id": "R1"}],
                "queries": [f"bimetal actuator {idea} {n}"],
            }
            for n in (1, 2)
        ]
        answer = json.dumps({"prompt_version": "search-follow-up-v1", "targets": targets})
        usage = {
            "prompt_tokens": 9000,
            "completion_tokens": tokens,
            "total_tokens": 9000 + tokens,
        }
        stream = probe._sse(answer).replace(
            b'"usage": null', b'"usage": ' + json.dumps(usage).encode()
        )
        return httpx.Response(200, content=stream, headers={"content-type": "text/event-stream"})

    return httpx.MockTransport(respond)


@pytest.fixture
def base(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(script, "ROOT", tmp_path)
    root = tmp_path / ".novelty-harness" / "yardstick"
    gold = root / "gold"
    gold.mkdir(parents=True)
    ideas = (*script.IDEAS, *script.SPARES)
    rows = [
        {
            "name": f"Zebra latch {n}",
            "kind": "device",
            "statement": f"A zebra latch number{n} opens",
        }
        for n in (1, 2)
    ]
    labels = json.dumps({"ideas": {i: {"parts": rows} for i in ideas}})
    (root / "labels.json").write_text(labels)
    sources = {i: [f"W{8000 + 10 * k + n}" for n in range(1, 5)] for k, i in enumerate(ideas)}
    (gold / "GOLD.json").write_text(
        json.dumps(
            {"ideas": [{"idea": i, "cutoff": "2024-03-01", "sources": sources[i]} for i in ideas]}
        )
    )
    for i in ideas:
        (gold / f"exclude-{i}.txt").write_text(f"# none\n{sources[i][3]}\n")
    # The kit's own places, with one earlier call in the ledger.
    kit = root.parent
    (kit / "alpha-evidence").mkdir()
    earlier = kit / "alpha-private/data/jobs/job-1"
    earlier.mkdir(parents=True)
    (earlier / "model-attempts.jsonl").write_text("{}\n")
    (earlier.parent / "execution.lock").touch(mode=0o600)
    (kit / "alpha-private/alpha.env").touch(mode=0o600)
    return root


def arguments(base: Path, step: str, *more: str):
    digest = hashlib.sha256((base / "labels.json").read_bytes()).hexdigest()
    return script.parse(
        [
            step,
            *("--dir", str(base / "test"), "--gold", str(base / "gold")),
            *("--labels", str(base / "labels.json"), "--labels-sha256", digest),
            *("--probe-permission", "loop-test-1", *more),
        ]
    )


def read(base: Path, number: int, idea: str, shows) -> None:
    sheet = json.loads((base / f"test/reading-{number}/{idea}.json").read_text())
    marks = {d["document"]: shows(d) for d in sheet["documents"]}
    (base / f"test/reading-{number}/{idea}.marks.json").write_text(json.dumps(marks))


async def first(base: Path, *, shows=lambda d: ["P1"] if "relay" in d["abstract"] else []) -> None:
    serial = openalex()
    for idea in script.IDEAS:
        await script.first_round(arguments(base, "first"), idea, serial)
        read(base, 1, idea, shows)


def approve(base: Path, **changes) -> Path:
    record = script.run(arguments(base, "record"))
    assert record["status"] == "NOT_APPROVED"
    record |= {"status": "EXPLICITLY_APPROVED", "owner_card_id": "cmsg_madeup12345"} | changes
    path = base / "approval.json"
    path.write_text(json.dumps(record))
    return path


def pay(base: Path, calls, *, record=None, **options):
    args = arguments(
        base,
        "paid",
        *("--i-approve-paid-probe", "--approval-record", str(record or approve(base))),
    )
    return script.paid(
        args,
        model_transport=model(calls, **options),
        search_transport=openalex(),
        read_key=lambda _: KEY,
        now=NOW,
    )


def gold_client() -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        number = int(request.url.path.rsplit("/", 1)[-1][1:])
        return httpx.Response(200, json=work(number, "gold text"))

    return httpx.Client(transport=httpx.MockTransport(respond))


def second(base: Path, shows) -> None:
    args = arguments(base, "second")
    with gold_client() as client:
        for idea in script.IDEAS:
            script.second_sheet(args, idea, script.IDEAS, client)
            read(base, 2, idea, shows)


def by_text(d):
    """Relay documents read as showing nothing the second time, as a control must."""
    return ["P1", "P2"] if "bimetal" in d["abstract"] else ["P1"] if "gold" in d["abstract"] else []


def test_the_queries_use_only_the_parts_own_words() -> None:
    rows = script.queries("Pulse grip", "A handle with two electrodes that reads the pulse")
    assert rows[0] == "pulse grip"
    assert rows[1] == "handle two electrodes reads pulse"
    assert len(rows) == len(set(rows)) == 4  # a short statement: a spare query fills up
    assert not {"a", "with", "that", "the"} & set(" ".join(rows).split())


def test_from_labels_to_marks(base, capsys) -> None:
    asyncio.run(first(base))
    assert script.main(["status", "--dir", str(base / "test")]) == 0
    assert '"D04"' in capsys.readouterr().out
    calls: list[dict[str, object]] = []
    summary = pay(base, calls)
    assert summary["stop"] is None and len(calls) == 3 == summary["ledger_calls_after"] - 1
    assert summary["spend"]["measured_cost"] < 0.04

    second(base, by_text)
    sheet = (base / "test/reading-2/D04.json").read_text()
    # The reader sees neither why a document is there nor its id.
    assert not any(word in sheet for word in ("added", "again", "unrelated", "W900", "gold+"))
    kinds = [
        why
        for why, _ in json.loads((base / "test/key/2-D04.json").read_text())["documents"].values()
    ]
    assert kinds.count("gold") == 2 and kinds.count("unrelated") == 3
    assert kinds.count("added") == kinds.count("again") > 0
    assert "w8004" not in (base / "test/key/2-D04.json").read_text()  # excluded, so no control

    sheets = [
        {source for _, source in json.loads(p.read_text())["documents"].values()}
        for p in (base / "test/key").glob("2-*.json")
    ]
    assert not sheets[0] & sheets[1] | sheets[1] & sheets[2] | sheets[0] & sheets[2]
    # What was sent holds the idea's words: it stays in the test's own folder.
    assert len(list((base / "test/paid/sent").iterdir())) == 3
    assert not any(
        "relay" in p.read_text() for p in (base.parent / "alpha-evidence").rglob("*.json")
    )
    out = script.score(arguments(base, "score"))
    assert out["readings_count"] and out["controls"] == {"gold": 6, "unrelated": 9}
    assert out["parts_newly_covered_and_lost"] == [3, 0]
    assert out["passes"], out
    printed = json.dumps([summary, out]) + capsys.readouterr().out
    assert not any(word in printed.casefold() for word in (*SECRET_WORDS, KEY))
    everything = "".join(p.read_text() for p in base.parent.rglob("*") if p.is_file())
    assert KEY not in everything
    with pytest.raises(script.Refused):  # one use
        pay(base, calls)


def test_failed_controls_decide_nothing_and_a_dear_answer_fails(base) -> None:
    asyncio.run(first(base))
    pay(base, [], tokens=30_000)
    second(base, lambda d: ["P1"])  # a reader who sees the part everywhere
    out = script.score(arguments(base, "score"))
    assert not out["readings_count"] and not out["passes"]
    assert out["marks"]["4 it covers more (deciding)"] is None
    assert out["marks"]["6 it is cheap"] is False


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "NOT_APPROVED"},
        {"owner_card_id": None},
        {"probe_call_cap": 7},
        {"probe_max_spend_usd": 0.31},
        {"price_output_per_mtok": 0.5},
        {"packet_digest": "0" * 64},
        {"kind": probe.PROBE_KIND},
    ],
)
def test_the_paid_step_refuses_any_other_record(base, changes) -> None:
    asyncio.run(first(base))
    calls: list[dict[str, object]] = []
    with pytest.raises(script.Refused):
        pay(base, calls, record=approve(base, **changes))
    assert not calls and not (base / "test/paid").exists()


@pytest.mark.parametrize(
    ("option", "place", "text"),
    [
        ("--jobs-dir", "other/data/jobs", "must be"),
        ("--evidence-root", "alpha-evidence/2026", "must be"),
        ("--config", "alpha.env", "must be"),
        ("all", "empty/.novelty-harness", "no earlier call"),
        ("all", "missing/.novelty-harness", "no such folder"),
        ("all", "keyless/.novelty-harness", "missing"),
    ],
)
def test_a_wrong_folder_is_refused_before_the_permission_is_used(base, option, place, text) -> None:
    asyncio.run(first(base))
    record = approve(base)
    home = base.parent / place
    more = (option, str(home))
    if option == "all":
        jobs, evidence, config = (
            home / p
            for p in ("alpha-private/data/jobs", "alpha-evidence", "alpha-private/alpha.env")
        )
        if "missing" not in place:
            jobs.mkdir(parents=True)
            evidence.mkdir()
        if "empty" in place:
            config.touch(mode=0o600)
        more = ("--jobs-dir", str(jobs), "--evidence-root", str(evidence), "--config", str(config))
    with pytest.raises(script.Refused, match=text):
        script.approval_template(arguments(base, "record", *more))
    before = sorted(base.parent.rglob("*"))
    paid = arguments(
        base, "paid", "--i-approve-paid-probe", "--approval-record", str(record), *more
    )
    calls: list[dict[str, object]] = []
    with pytest.raises(script.Refused, match=text):
        script.paid(
            paid,
            model_transport=model(calls),
            search_transport=openalex(),
            read_key=lambda _: KEY,
            now=NOW,
        )
    assert not calls and sorted(base.parent.rglob("*")) == before  # nothing used or made


def test_a_covered_idea_is_replaced_and_too_few_stop_the_test(base) -> None:
    asyncio.run(first(base, shows=lambda d: ["P1", "P2"]))
    assert script.chosen(base / "test") == ([], "D09")
    serial = openalex()
    for spare in script.SPARES:
        asyncio.run(script.first_round(arguments(base, "first"), spare, serial))
        read(base, 1, spare, lambda d: ["P1"])
    assert script.chosen(base / "test") == (["D09", "D10"], None)
    read(base, 1, "D10", lambda d: ["P1", "P2"])
    with pytest.raises(script.Refused, match="fewer than two"):
        script.ready(base / "test")


def test_wrong_inputs_are_refused(base) -> None:
    (base / "link").symlink_to(base.parents[1])
    for outside in (
        "/tmp/elsewhere",
        "/tmp/x/.novelty-harness/yardstick/test",
        str(base.parent / "alpha-evidence"),
        str(base),
        str(base / "../other"),
        str(base / "link" / "test"),
    ):
        with pytest.raises(SystemExit):
            script.parse(["status", "--dir", outside])
    with pytest.raises(SystemExit):  # the held-back half
        script.parse(["first", "--dir", str(base / "test"), "--ideas", "H01"])
    args = arguments(base, "first")
    args.labels_sha256 = "0" * 64
    with pytest.raises(script.Refused):
        asyncio.run(script.first_round(args, "D04", openalex()))
    asyncio.run(first(base))
    (base / "test/reading-1/D04.marks.json").write_text('{"d01": ["P1"]}')
    with pytest.raises(script.Refused, match="exactly one entry"):
        script.ready(base / "test")


def test_a_first_round_with_a_failed_request_is_not_used(base) -> None:
    good, count = openalex(), itertools.count(1)

    def flaky(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400) if next(count) == 3 else good.handler(request)

    args = arguments(base, "first")
    for transport in (
        httpx.MockTransport(flaky),
        httpx.MockTransport(lambda _: httpx.Response(200, json={"meta": {}, "results": []})),
    ):
        with pytest.raises(script.Refused, match="run it again"):
            asyncio.run(script.first_round(args, "D04", transport))
        assert not (base / "test/first/D04").exists()
    asyncio.run(script.first_round(args, "D04", openalex()))


def test_a_round_that_uses_up_its_requests_is_a_clean_round(base) -> None:
    labels = json.loads((base / "labels.json").read_text())
    part = labels["ideas"]["D04"]["parts"][0]
    labels["ideas"]["D04"]["parts"] = [part | {"name": f"Zebra latch {n}"} for n in range(7)]
    (base / "labels.json").write_text(json.dumps(labels))
    serial = itertools.count(1)
    one_each = httpx.MockTransport(
        lambda _: httpx.Response(
            200, json={"meta": {"count": 1}, "results": [work(next(serial), "a relay")]}
        )
    )
    out = asyncio.run(script.first_round(arguments(base, "first"), "D04", one_each))
    assert out["requests"] == 24 and out["queries"] == 28


def test_a_stop_at_any_other_limit_is_not_a_clean_round(base, monkeypatch) -> None:
    good, count = openalex(), itertools.count(1)

    def stopping(request: httpx.Request) -> httpx.Response:
        if next(count) == 3:
            raise BudgetExhausted("made-up document or time limit")
        return good.handler(request)

    with pytest.raises(script.Refused, match="1 failed requests"):
        asyncio.run(
            script.first_round(arguments(base, "first"), "D04", httpx.MockTransport(stopping))
        )


def test_no_work_stands_in_two_ideas_sheets(base) -> None:
    asyncio.run(first(base))
    pay(base, [])
    # Every work of D06's first round but three is made gold for D06, and D04 (whose
    # unrelated controls come from D06) must leave those alone.
    path = base / "gold/GOLD.json"
    kept = sorted(script.documents(script.result_of(base / "test", "first", "D06")))
    gold = json.loads(path.read_text())
    for row in gold["ideas"]:
        if row["idea"] == "D06":
            row["sources"] = [w.upper() for w in kept[3:]]
    path.write_text(json.dumps(gold))
    args = arguments(base, "second")
    with gold_client() as client:
        for idea in script.IDEAS:
            script.second_sheet(args, idea, script.IDEAS, client)
    keys = {
        i: json.loads((base / f"test/key/2-{i}.json").read_text())["documents"].values()
        for i in script.IDEAS
    }
    assert {n for why, n in keys["D04"] if why == "unrelated"} == set(kept[:3])
    shown = [n for rows in keys.values() for _, n in rows]
    assert len(shown) == len(set(shown))
    # A gold source that another sheet already shows is passed over.
    (base / "test/key/2-D06.json").unlink()
    (base / "test/reading-2/D06.json").unlink()
    first_two = [w for w in kept[3:]][:2]
    other = json.loads((base / "test/key/2-D04.json").read_text())
    other["documents"] |= {f"x{n}": ["unrelated", n] for n in first_two}
    (base / "test/key/2-D04.json").write_text(json.dumps(other))
    with gold_client() as client:
        script.second_sheet(args, "D06", script.IDEAS, client)
    again = json.loads((base / "test/key/2-D06.json").read_text())["documents"].values()
    assert not set(first_two) & {n for _, n in again}


def test_ideas_that_share_their_gold_are_refused_before_the_paid_step(base) -> None:
    asyncio.run(first(base))
    path = base / "gold/GOLD.json"
    path.write_text(path.read_text().replace("W8011", "W8001").replace("W8012", "W8002"))
    with pytest.raises(script.Refused, match="gold sources of its own"):
        script.approval_template(arguments(base, "record"))


def test_a_work_added_for_a_second_part_counts_as_added(base) -> None:
    asyncio.run(first(base))
    pay(base, [])
    path = base / "test/paid/D04/record.json"
    record = json.loads(path.read_text())
    works = [script.documents(script.result_of(base / "test", s, "D04")) for s in ("first", "paid")]
    known = min(set(works[0]) & set(works[1]))
    record["added_sources"].append(known.upper())  # new to one part, known for another
    path.write_text(json.dumps(record))
    second(base, by_text)
    kinds = json.loads((base / "test/key/2-D04.json").read_text())["documents"].values()
    assert ["added", known] in kinds
    out = script.score(arguments(base, "score"))
    on_topic, total = out["added_on_topic_of_added"]
    assert total == on_topic + 1


def test_a_first_reading_changed_after_the_approval_is_refused(base) -> None:
    asyncio.run(first(base))
    pay(base, [])
    read(base, 1, "D04", lambda d: [])
    with pytest.raises(script.Refused, match="changed after"):
        script.score(arguments(base, "score"))


def test_a_gold_doi_is_refused_and_an_error_does_not_quote_its_text(base, capsys) -> None:
    path = base / "gold/GOLD.json"
    path.write_text(path.read_text().replace("W8001", "10.5555/zebra"))
    with pytest.raises(script.Refused, match="not an OpenAlex"):
        script.gold_of(base / "gold", "D04")
    path.write_text('{"ideas": [{"idea": "D04", "cutoff": "zebra", "sources": []}]}')
    digest = hashlib.sha256((base / "labels.json").read_bytes()).hexdigest()
    paths = ("--dir", str(base / "t"), "--gold", str(base / "gold"))
    labels = ("--labels", str(base / "labels.json"), "--labels-sha256", digest)
    assert script.main(["first", *paths, *labels]) == 1
    assert capsys.readouterr().out == "STOPPED: ValueError\n"


def test_two_ideas_run_through_to_the_score(base) -> None:
    asyncio.run(first(base))
    read(base, 1, "D07", lambda d: ["P1", "P2"])
    serial = openalex()
    for spare in script.SPARES:
        asyncio.run(script.first_round(arguments(base, "first"), spare, serial))
        read(base, 1, spare, lambda d: ["P1", "P2"])
    assert pay(base, [])["ideas"] == ["D04", "D06"]
    args = arguments(base, "second")
    with gold_client() as client:
        for idea in ("D04", "D06"):
            script.second_sheet(args, idea, ("D04", "D06"), client)
            read(base, 2, idea, by_text)
    out = script.score(arguments(base, "score"))
    assert out["controls"] == {"gold": 4, "unrelated": 6} and out["passes"]
