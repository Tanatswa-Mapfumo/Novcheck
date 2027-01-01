"""ADR-153: the paid check of the web search. Offline, made-up answers."""

import hashlib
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


def service(calls, *, before=None, plain=None, status=200):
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
            rows = plain or [
                page("2020-01-01T00:00:00+08:00"),
                page("2012-01-01T00:00:00+08:00"),
                page(None, content=""),
            ]
        return httpx.Response(200, json={"type": "text", "results": rows})

    return httpx.MockTransport(respond)


@pytest.fixture
def go(tmp_path):
    record = tmp_path / "record.json"
    kit = tmp_path / ".novelty-harness"
    evidence = kit / "alpha-evidence"
    evidence.mkdir(parents=True)
    config = kit / "alpha-private/alpha.env"
    config.parent.mkdir()
    config.touch(mode=0o600)

    def run(transport, said, *, approve=True, indent=None, places=None, **changes):
        filled = script.template(kit / "alpha-evidence") | {
            "status": "EXPLICITLY_APPROVED",
            "owner_card_id": "cmsg_madeup",
        }
        record.write_text(json.dumps(filled | changes, indent=indent))
        args = type("Args", (), {})()
        args.i_approve_paid_check, args.approval_record = approve, record
        args.config, args.evidence_root = places or (config, evidence)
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
    assert said["spend"] == {
        "searches_sent": 9,
        "with_results": 8,
        "outcome_unknown": 0,
        "cost_usd_if_every_search_is_charged": 0.00675,
        "cost_usd_if_only_those_with_results_are": 0.006,
    }
    assert {q: a["answer"] for q, a in said["answers"].items()} == {
        "before: keeps later dates out": True,
        "before: keeps undated pages out": True,
        "after: keeps earlier dates out": True,
        "site: keeps other sites out": True,
        "half of the plain results have a date": True,
        "half of the plain results have page text": True,
        "a page dated before the limit names a later year": False,
        "a search for nothing finds nothing": True,
    }
    assert said["1 plain"]["snippet_is_page_text"] == 2
    assert said["1 plain"]["summary_is_page_text"] == 0
    everything = json.dumps(said) + "".join(
        p.read_text()
        for p in (tmp_path / ".novelty-harness/alpha-evidence").rglob("*")
        if p.is_file()
    )
    assert "zebra" not in everything and KEY not in everything and "a.example" not in everything
    files = [p for p in (tmp_path / ".novelty-harness/alpha-evidence").rglob("*") if p.is_file()]
    assert len(files) == 4 and all(p.stat().st_mode & 0o777 == 0o600 for p in files)
    for indent in (None, 1):  # the card is what is used up, not the file's bytes
        with pytest.raises(script.Refused, match="used"):
            go(service(calls), {}, indent=indent)
    # Another complete kit, here with its own key file, is another place: not this card's.
    other = tmp_path / "copy/.novelty-harness"
    (other / "alpha-evidence").mkdir(parents=True)
    (other / "alpha-private").mkdir()
    (other / "alpha-private/alpha.env").touch(mode=0o600)
    with pytest.raises(script.Refused, match="own"):
        go(service(calls), {}, places=(other / "alpha-private/alpha.env", other / "alpha-evidence"))
    assert len(calls) == 9


def test_the_ceiling_stops_the_next_search(go, monkeypatch) -> None:
    monkeypatch.setattr(script, "PRICE_USD", 0.004)
    calls, said = [], {}
    assert go(service(calls), said) is False
    assert len(calls) == 2 and said["spend"]["searches_sent"] == 2
    assert said["3 plain"] == {"not_sent": "the ceiling"}


def ask(go, **pages):
    said: dict[str, dict] = {}
    go(
        service([], **pages),
        said,
        owner_card_id=f"cmsg_{hashlib.md5(json.dumps(pages).encode()).hexdigest()}",
    )
    return {q: a["answer"] for q, a in said["answers"].items()}


def test_a_page_that_slips_through_is_a_no(go) -> None:
    leak = [page("2019-01-01T00:00:00+08:00", content="built in 2021"), page(None)]
    found = ask(go, before=leak)
    assert found["before: keeps later dates out"] is False
    assert found["before: keeps undated pages out"] is False
    # The page that names 2021 is not dated before the limit: it says nothing about old pages.
    assert found["a page dated before the limit names a later year"] is None
    old = ask(go, before=[page(content="built in 2021")])
    assert old["a page dated before the limit names a later year"] is True


def test_what_it_cannot_tell_is_null(go) -> None:
    # Nothing in the plain results that a filter had to keep out.
    calm = ask(go, plain=[page(url="https://en.wikipedia.org/wiki/Y")])
    assert calm["before: keeps later dates out"] is None
    assert calm["before: keeps undated pages out"] is None
    assert calm["site: keeps other sites out"] is None
    late = ask(go, plain=[page("2020-01-01T00:00:00+08:00")])
    assert late["after: keeps earlier dates out"] is None
    # A page dated on the limit itself is on neither side.
    on = page(f"{script.LIMIT}T00:00:00+08:00")
    assert ask(go, before=[page(), on])["before: keeps later dates out"] is None
    slipped = ask(go, before=[page("2016-01-02T00:00:00+08:00"), on])
    assert slipped["before: keeps later dates out"] is False
    # A date in another form is no date that can be compared.
    odd = ask(go, before=[page("1577836800")])
    assert odd["before: keeps later dates out"] is None
    assert {a["answer"] for a in script.answers({}).values()} == {None}


def test_one_odd_result_costs_only_itself(go) -> None:
    odd = [
        page(url="http://a.b:x/"),
        {k: v for k, v in page().items() if k != "url"},
        page(authority=None, rerank_score=None, content=None),
        "not a result",
    ]
    said: dict[str, dict] = {}
    assert go(service([], plain=odd, before=odd), said) is True
    assert said["1 plain"]["results"] == 3 and said["1 plain"]["with_address"] == 1


def test_the_spend_is_written_even_if_the_run_is_cut_off(go, tmp_path) -> None:
    good, count, said = service([]), iter(range(9)), {}

    def cut(request: httpx.Request) -> httpx.Response:
        turn = next(count)
        if turn == 1:
            raise httpx.ReadTimeout("late")
        if turn == 3:
            raise KeyboardInterrupt
        return good.handler(request)

    with pytest.raises(KeyboardInterrupt):
        go(httpx.MockTransport(cut), said)
    (spend,) = (tmp_path / ".novelty-harness").rglob("spend.json")
    # Answered: 1 and 3. Unknown: the late one and the cut-off one.
    assert json.loads(spend.read_text()) == {
        "searches_sent": 4,
        "with_results": 2,
        "outcome_unknown": 2,
        "cost_usd_if_every_search_is_charged": 0.003,
        "cost_usd_if_only_those_with_results_are": 0.0015,
    }
    assert said["spend"] == json.loads(spend.read_text())


@pytest.mark.parametrize("wrong", ["other", "split", "missing", "loose", "link", "inner link"])
def test_a_wrong_folder_sends_nothing(go, tmp_path, wrong) -> None:
    kit = tmp_path / ".novelty-harness"
    config, evidence = kit / "alpha-private/alpha.env", kit / "alpha-evidence"
    if wrong == "other":
        evidence = tmp_path
    elif wrong == "split":
        evidence = tmp_path / "x/.novelty-harness/alpha-evidence"
        evidence.mkdir(parents=True)
    elif wrong == "missing":
        config.unlink()
    elif wrong == "loose":
        config.chmod(0o644)
    elif wrong == "link":
        (tmp_path / "y").mkdir()
        link = tmp_path / "y/.novelty-harness"
        link.symlink_to(kit)
        config, evidence = link / "alpha-private/alpha.env", link / "alpha-evidence"
    else:
        (tmp_path / "public").mkdir()
        evidence.rmdir()
        evidence.symlink_to(tmp_path / "public")
    before = sorted(tmp_path.rglob("*"))
    calls = []
    with pytest.raises(script.Refused):
        go(service(calls), {}, places=(config, evidence))
    assert not calls
    assert [p for p in sorted(tmp_path.rglob("*")) if p.name != "record.json"] == before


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
        {"kit_sha256": "0"},
    ],
)
def test_any_other_record_sends_nothing(go, tmp_path, changes) -> None:
    calls = []
    with pytest.raises(script.Refused):
        go(service(calls), {}, **changes)
    assert not calls and not list((tmp_path / ".novelty-harness/alpha-evidence").iterdir())


def test_the_ceiling_covers_every_search() -> None:
    assert len(script.SEARCHES) * script.PRICE_USD < script.MAX_USD
