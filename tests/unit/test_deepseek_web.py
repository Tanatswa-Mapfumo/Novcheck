"""ADR-153: the web search source, with recorded answers only."""

import asyncio
import json
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers import deepseek_web
from novelty_harness.providers.deepseek_web import DeepSeekWebSource, product_phrase
from novelty_harness.providers.errors import ProviderError

KEY = "recorded-only-key"
ROW = {
    "url": "https://maker.example/a",
    "title": "A  pump",
    "content": "It stops\n by itself.",
    "date": "2024-05-06T00:00:00Z",
    "snippet": "not the page's words",
    "summary": "nor these",
}


class Service:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, headers={"location": "https://elsewhere.example/"})
        if isinstance(answer, bytes):
            return httpx.Response(200, content=answer)
        return httpx.Response(200, json=answer)


def source(tmp_path, service, **more):
    client = httpx.AsyncClient(transport=httpx.MockTransport(service))
    return DeepSeekWebSource(
        client, api_key=SecretStr(KEY), journal=tmp_path / "web-attempts.jsonl", **more
    )


def ask(web, phrase="bike pump automatic stop", **more):
    return asyncio.run(web.ask(phrase, **more))


def journal(tmp_path):
    return [json.loads(x) for x in (tmp_path / "web-attempts.jsonl").read_text().splitlines()]


def test_one_search_in_the_measured_shape_and_only_the_pages_own_words(tmp_path):
    service = Service({"results": [ROW]})
    answer = ask(source(tmp_path, service))
    (request,) = service.requests
    assert str(request.url) == "https://api.deepseek.com/v1/tools/search"
    assert json.loads(request.content) == {
        "query": "bike pump automatic stop",
        "count": 20,
        "need_content": True,
    }
    (page,) = answer.pages
    assert (answer.state, page.title, page.text) == ("ANSWERED", "A pump", "It stops by itself.")
    assert page.stated_date == "2024-05-06T00:00:00Z"
    assert "nor these" not in answer.model_dump_json() and "snippet" not in page.model_dump()


def test_a_dated_run_asks_for_pages_up_to_and_with_the_cutoff(tmp_path):
    service = Service({"results": []})
    ask(source(tmp_path, service), cutoff=date(2024, 2, 29))
    assert json.loads(service.requests[0].content)["query"].endswith(" before:2024-03-01")


@pytest.mark.parametrize(
    "phrase",
    [
        "",
        "two  spaces",
        'the "exact words"',
        "pump site:maker.example",
        "pump before:2020-01-01",
        "-pump",
        "pump\nhelmet",
        "a pump that stops when the tyre is full now",
        "pump OR helmet",
        "US 10123456",
        "10.5555/abc",
        "pump/helmet",
        "x" * 81,
    ],
)
def test_only_a_short_plain_phrase_leaves_the_machine(tmp_path, phrase):
    service = Service()
    web = source(tmp_path, service)
    with pytest.raises(ValueError):
        ask(web, phrase)
    assert not service.requests and not journal(tmp_path) and web.sent == 0
    assert product_phrase("clip-on guitar tuner") == "clip-on guitar tuner"


def test_the_journal_has_the_search_before_it_is_sent(tmp_path):
    seen = []

    def service(_request):
        seen.extend(journal(tmp_path))
        return httpx.Response(200, json={"results": [ROW, {**ROW, "url": ""}]})

    web = source(tmp_path, service)
    ask(web)
    assert [(r["state"], r["search"]) for r in seen] == [("SENDING", 1)]
    sent, answered = journal(tmp_path)
    assert (answered["state"], answered["results"], answered["pages"]) == ("ANSWERED", 2, 1)
    assert sent["highest_cost_usd"] == web.highest_cost_usd == 0.00075
    path = tmp_path / "web-attempts.jsonl"
    assert path.stat().st_mode & 0o777 == 0o600
    assert KEY not in path.read_text() and "It stops" not in path.read_text()


def test_scores_go_to_the_journal_and_nowhere_else(tmp_path):
    rows = [ROW | {"rerank_score": 2.3}, ROW | {"rerank_score": 1}, ROW | {"rerank_score": True}]
    answer = ask(source(tmp_path, Service({"results": rows})))
    line = journal(tmp_path)[1]
    assert (line["lowest_score"], line["highest_score"]) == (1, 2.3)
    assert "score" not in answer.model_dump_json()


def test_a_second_start_pays_nothing(tmp_path):
    source(tmp_path, Service())
    with pytest.raises(FileExistsError):
        source(tmp_path, Service())


@pytest.mark.parametrize("more", [{}, {"message": "success"}, {"code": 200}, {"error": None}])
def test_an_empty_answer_is_its_own_case(tmp_path, more):
    answer = ask(source(tmp_path, Service({"results": []} | more)))
    assert (answer.state, answer.failure) == ("EMPTY", None)


@pytest.mark.parametrize(
    ("bad", "failure"),
    [
        (b"not json", "PARSE_FAILURE"),
        (b"[]", "PARSE_FAILURE"),
        ({"results": [], "error": {"type": "x"}}, "PARSE_FAILURE"),
        ({"results": [], "status": "error"}, "PARSE_FAILURE"),
        ({"results": [], "code": 50000, "msg": "timeout"}, "PARSE_FAILURE"),
        ({"answer": []}, "PARSE_FAILURE"),
        ({"results": [ROW, "text"]}, "PARSE_FAILURE"),
        (500, "SERVER_FAILURE"),
        (400, "BAD_REQUEST"),
        (302, "BAD_REQUEST"),
        (httpx.ReadTimeout("x"), "TIMEOUT"),
        (httpx.ConnectError("x"), "TRANSPORT_FAILURE"),
    ],
)
def test_a_failed_search_is_never_empty_never_repeated_and_counts_as_paid(tmp_path, bad, failure):
    service = Service(bad, {"results": [ROW]})
    web = source(tmp_path, service)
    answer = ask(web)
    assert (answer.state, answer.failure, answer.pages) == ("FAILED", failure, ())
    assert len(service.requests) == 1 and web.highest_cost_usd == 0.00075
    assert ask(web).state == "ANSWERED"  # the next search may still go


def test_an_answer_that_is_too_large_is_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(deepseek_web, "MAX_BYTES", 50)
    assert ask(source(tmp_path, Service({"results": [ROW]}))).failure == "PARSE_FAILURE"


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_a_refusal_stops_every_later_search(tmp_path, status):
    service = Service(status, {"results": [ROW]})
    web = source(tmp_path, service)
    for _ in range(2):
        with pytest.raises(ProviderError) as error:
            ask(web)
        assert KEY not in str(error.value)
    assert len(service.requests) == 1


def test_the_limits_of_searches_and_time(tmp_path):
    service = Service({"results": []}, {"results": []})
    web = source(tmp_path, service, max_searches=1)
    ask(web)
    with pytest.raises(BudgetExhausted):
        ask(web)
    late = DeepSeekWebSource(
        web.client,
        api_key=SecretStr(KEY),
        journal=tmp_path / "other.jsonl",
        seconds_left=lambda: 0,
    )
    with pytest.raises(BudgetExhausted):
        ask(late)
    assert len(service.requests) == 1
    with pytest.raises(ValueError):
        source(tmp_path, service, max_searches=23)


def test_rows_without_an_address_or_text_are_counted_and_the_key_never_comes_back(tmp_path):
    rows = [
        ROW | {"content": f"say {KEY} now"},
        ROW | {"url": "javascript:alert(1)"},
        ROW | {"url": "https://maker.example:99999/"},
        ROW | {"content": None},
        ROW | {"content": 7},
    ]
    answer = ask(source(tmp_path, Service({"results": rows})))
    assert (answer.results, answer.without_address, answer.without_text) == (5, 2, 2)
    assert answer.pages[0].text == "say [REDACTED] now"


def test_a_slow_answer_ends_at_the_time_limit_and_not_at_its_last_read(tmp_path):
    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(50):
                await asyncio.sleep(0.02)
                yield b" "

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, stream=Slow()))
    )
    web = DeepSeekWebSource(
        client, api_key=SecretStr(KEY), journal=tmp_path / "j", seconds_left=lambda: 0.1
    )
    assert ask(web).failure == "TIMEOUT"


def test_two_searches_at_once_keep_their_own_numbers(tmp_path):
    web = source(tmp_path, Service({"results": []}, {"results": [ROW]}))

    async def both():
        await asyncio.gather(web.ask("bike pump"), web.ask("bird feeder"))

    asyncio.run(both())
    assert sorted(r["search"] for r in journal(tmp_path)) == [1, 1, 2, 2]


@pytest.mark.parametrize("key", ["", " ", "ké", "a b"])
def test_a_key_that_cannot_be_sent_is_refused_before_any_journal(tmp_path, key):
    with pytest.raises(ValueError) as error:
        DeepSeekWebSource(httpx.AsyncClient(), api_key=SecretStr(key), journal=tmp_path / "j")
    assert not (tmp_path / "j").exists() and "ké" not in str(error.value)


def test_page_words_come_without_codes_and_invisible_signs(tmp_path):
    row = ROW | {"content": "Salt &amp;amp; pep\u00adper", "url": "https://maker.example/a%2Fb"}
    (page,) = ask(source(tmp_path, Service({"results": [row]}))).pages
    assert (page.text, page.address) == ("Salt & pepper", "https://maker.example/a%2Fb")
