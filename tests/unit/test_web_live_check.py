"""ADR-153: the paid check of the web search. Offline, made-up answers."""

import json

import httpx
import pytest

from scripts import web_live_check as script

KEY = "made-up-key"
SECRET = "zebra page words"


def page(date="2014-05-01T00:00:00+08:00", *, url="https://a.example/x", content=SECRET, **more):
    return {
        "rerank_score": 2.0,
        "title": "zebra title",
        "url": url,
        "snippet": SECRET,
        "summary": "another wording",
        "content": content,
        "date": date,
        "authority": 1,
    } | more


def service(calls, *, before=None, status=200):
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request, body))
        query = body["query"]
        if status != 200:
            return httpx.Response(status, json={"error": KEY})
        if query == script.NOTHING:
            rows = []
        elif "before:" in query:
            rows = before if before is not None else [page()]
        elif "after:" in query:
            rows = [page("2020-01-01T00:00:00+08:00")]
        elif "site:" in query:
            rows = [page(url="https://en.wikipedia.org/wiki/X")]
        else:
            rows = [page("2020-01-01T00:00:00+08:00"), page(None, content="")]
        return httpx.Response(200, json={"type": "text", "results": rows})

    return httpx.MockTransport(respond)


@pytest.fixture
def go(tmp_path):
    record = tmp_path / "record.json"
    evidence = tmp_path / "evidence"
    evidence.mkdir()

    def run(transport, said, *, approve=True, **changes):
        filled = script.template() | {
            "status": "EXPLICITLY_APPROVED",
            "owner_card_id": "cmsg_madeup",
        }
        record.write_text(json.dumps(filled | changes))
        args = type("Args", (), {})()
        args.i_approve_paid_check, args.approval_record = approve, record
        args.config, args.evidence_root = tmp_path / "none", evidence
        return script.run(
            args,
            transport=transport,
            read_key=lambda _: KEY,
            say=lambda label, value: said.update({label: value}),
        )

    return run


def test_it_answers_with_counts_only_and_uses_the_record_once(go, tmp_path) -> None:
    calls, said = [], {}
    assert go(service(calls), said) is True
    assert len(calls) == len(script.SEARCHES) == 9
    assert all(str(r.url) == script.URL for r, _ in calls)
    assert said["summary"] == {
        "searches_answered": 9,
        "searches_with_results": 8,
        "estimated_usd": 0.006,
    }
    assert said["answers"] == {
        "before: keeps later dates out": True,
        "before: keeps undated pages out": True,
        "after: keeps earlier dates out": True,
        "site: keeps other sites out": True,
        "half of the plain results have a date": True,
        "half of the plain results have page text": True,
        "an old page can carry newer text": False,
        "a search for nothing finds nothing": True,
    }
    assert said["1 plain"]["snippet_is_page_text"] == 1
    assert said["1 plain"]["summary_is_page_text"] == 0
    everything = json.dumps(said) + "".join(
        p.read_text() for p in (tmp_path / "evidence").rglob("*") if p.is_file()
    )
    assert "zebra" not in everything and KEY not in everything and "a.example" not in everything
    with pytest.raises(script.Refused, match="used"):
        go(service(calls), {})
    assert len(calls) == 9


def test_what_it_cannot_tell_is_null_and_a_leak_is_false(go) -> None:
    said: dict[str, object] = {}
    leak = [page("2019-01-01T00:00:00+08:00", content="built in 2021"), page(None)]
    go(service([], before=leak), said)
    assert said["answers"]["before: keeps later dates out"] is False
    assert said["answers"]["before: keeps undated pages out"] is False
    assert said["answers"]["an old page can carry newer text"] is True
    empty = script.answers({})
    assert set(empty.values()) == {None}


def test_a_refused_key_stops_after_one_request(go) -> None:
    calls, said = [], {}
    assert go(service(calls, status=401), said) is False
    assert len(calls) == 1 and KEY not in json.dumps(said)


@pytest.mark.parametrize(
    "changes",
    [
        {"approve": False},
        {"status": "NOT_APPROVED"},
        {"owner_card_id": None},
        {"max_spend_usd": 1},
        {"searches_sha256": "0"},
        {"kind": "other"},
    ],
)
def test_any_other_record_sends_nothing(go, tmp_path, changes) -> None:
    calls = []
    with pytest.raises(script.Refused):
        go(service(calls), {}, **changes)
    assert not calls and not list((tmp_path / "evidence").iterdir())


def test_the_ceiling_covers_every_search() -> None:
    assert len(script.SEARCHES) * script.PRICE_USD < script.MAX_USD
