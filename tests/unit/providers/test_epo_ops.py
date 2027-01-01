"""ADR-151 (Proposed): the EPO patent adapter, on hand-made answers. No network, no key.

The fixture is written from the EPO's published description of OPS 3.2. It is not a
recording, so these tests prove the code against that description, not the service."""

import base64
import json
import pickle
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.normalization.models import CanonicalIdentifiers
from novelty_harness.evidence.pipeline import _identifier_overlap
from novelty_harness.ports.models import SearchQuery
from novelty_harness.ports.retrieval import NativeRetrievalProvider
from novelty_harness.ports.retrieval_audit import BudgetedRetrievalProvider, BudgetExhausted
from novelty_harness.providers.epo_ops import (
    LONGEST_WAIT,
    SECONDS_BETWEEN,
    EpoOpsProvider,
    content_words,
    one_per_family,
    split_words,
)
from novelty_harness.providers.errors import FailureCategory, ProviderError
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.research.fusion.clustering import cluster_candidates
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.retrieval.executor import strategy_for
from novelty_harness.research.source_guard import SourceGuard, parse_exclusions
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from novelty_harness.web.assessment import MetadataOnlyResolver
from tests.contract.provider_contracts import assert_search_provider_contract
from tests.fixtures.phase4 import assessment

PAGE = (Path(__file__).parents[2] / "fixtures/provider_responses/epo_ops/search.xml").read_text()
KEY, SECRET, TOKEN = "made-up-key-0001", "made-up-secret-0002", "made-up-token-0003"
AS_OF = date(2020, 1, 1)


class Value:
    def __init__(self, value):
        self.value = value

    def resolve(self):
        return self.value


class Service:
    """The two OPS addresses the adapter uses."""

    def __init__(self, *searches, token=None):
        self.requests: list[httpx.Request] = []
        self.searches = list(searches)
        self.token = token or httpx.Response(
            200, json={"access_token": TOKEN, "expires_in": "1199"}
        )

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/3.2/auth/accesstoken":
            return self.token
        if self.searches:
            return self.searches.pop(0)
        return httpx.Response(200, text=PAGE)

    @property
    def queries(self):
        return [r.url.params["q"] for r in self.requests if r.method == "GET"]


class Clock:
    def __init__(self):
        self.now, self.waits = datetime(2026, 1, 1, tzinfo=UTC), []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)


def provider(service, *, clock=None, key=KEY, secret=SECRET):
    clock = clock or Clock()
    runtime = HTTPRuntime(
        httpx.AsyncClient(transport=httpx.MockTransport(service)),
        policy=RetryPolicy(max_attempts=1),
        clock=clock,
        sleeper=clock.sleep,
    )
    return EpoOpsProvider(runtime, key=Value(key), secret=Value(secret))


def intent(text="thermal relay bimetal latch", family=EvidenceFamily.PATENT) -> SearchIntent:
    return SearchIntent(
        query_id="qry_p",
        mcu_id="mcu_a",
        evidence_family=family,
        query_family=QueryFamily.DIRECT_CANONICAL,
        text=text,
        rationale="Screen patents",
        concepts=("thermal relay",),
    )


async def retrieve(adapter, wanted=None, *, as_of=AS_OF):
    wanted = wanted or intent()
    return await adapter.retrieve(intent=wanted, strategy=strategy_for(wanted), as_of=as_of)


def numbers(batch) -> list[str]:
    return [c.source.provider_source_id for c in batch.candidates]


async def test_one_search_returns_comparable_patents_best_match_first() -> None:
    service = Service()
    adapter = provider(service)
    assert isinstance(adapter, NativeRetrievalProvider)
    assert isinstance(adapter, BudgetedRetrievalProvider)
    batch = await retrieve(adapter)
    assert [r.method for r in service.requests] == ["POST", "GET"]
    search = service.requests[1]
    assert search.url.path == "/3.2/rest-services/published-data/search/biblio,abstract"
    assert service.queries == ['ta all "thermal relay bimetal latch" and pd<=20200101']
    assert search.url.params["Range"] == "1-25"
    assert search.headers["accept"] == "application/xml"
    # The US and EP papers of one invention take one place: the earlier, US one.
    assert numbers(batch) == ["US2016900002A1", "JPH09000004A", "EP9000001A1", "DE9000003U1"]
    best = batch.candidates[0]
    assert best.source.title == "Thermal relay with bimetal latch"
    assert best.raw_metadata["abstract"].startswith("A thermal relay opens")
    assert "Same invention as US2016900002A1, folded into it: EP9000002A1" in batch.limitations
    assert best.raw_metadata["authors"] == ["MADE UP TWO [XX]"]
    assert best.raw_metadata["patent_priority_date"] == "2014-11-03"
    assert best.raw_metadata["date_parts"] == {"published": {"date-parts": [[2016, 5, 12]]}}
    german = batch.candidates[3].raw_metadata
    assert german["abstract"] is None  # only an English abstract is compared (ADR-152)
    assert "1 records with an abstract in another language only" in batch.limitations
    assert batch.candidates[1].raw_metadata["abstract"] is None
    assert batch.next_cursor is None and batch.exhausted


async def test_the_callers_share_is_cut_after_ordering() -> None:
    adapter = provider(Service())
    adapter.set_document_limit(lambda: 1)
    assert numbers(await retrieve(adapter)) == ["US2016900002A1"]


async def test_dates_cut_off_and_guard() -> None:
    assert numbers(await retrieve(provider(Service()), as_of=date(2015, 3, 4))) == [
        "JPH09000004A",
        "EP9000001A1",
        "DE9000003U1",
    ]
    guarded = provider(Service())
    # A patent dated the first of a month has an exact day, so the guard keeps it.
    guarded.set_source_guard(SourceGuard(date(2012, 1, 1), frozenset({"jph09000004a"})))
    assert numbers(await retrieve(guarded)) == ["DE9000003U1"]


async def test_no_secret_reaches_a_record() -> None:
    service = Service()
    adapter = provider(service)
    batch = await retrieve(adapter)
    basic = base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
    assert service.requests[0].headers["authorization"] == "Basic " + basic
    assert service.requests[0].content == b"grant_type=client_credentials"
    assert service.requests[1].headers["authorization"] == "Bearer " + TOKEN
    events = adapter.retrieval_request_events()
    assert [e.compiled_query.method for e in events] == ["POST", "GET"]
    written = batch.model_dump_json() + "".join(e.model_dump_json() for e in events)
    echoed = json.dumps(adapter.runtime.redact(f"{KEY} {SECRET} {basic} {TOKEN}"))
    for private in (KEY, SECRET, basic, TOKEN):
        assert private not in written and private not in echoed


async def test_the_token_is_kept_until_it_runs_out() -> None:
    service, clock = Service(), Clock()
    adapter = provider(service, clock=clock)
    await retrieve(adapter)
    await retrieve(adapter)
    assert [r.method for r in service.requests] == ["POST", "GET", "GET"]
    clock.now += timedelta(seconds=1200)
    await retrieve(adapter)
    assert [r.method for r in service.requests][-2:] == ["POST", "GET"]


async def test_searches_keep_to_ten_a_minute_or_less_when_told() -> None:
    clock = Clock()
    slow = httpx.Response(
        200, text=PAGE, headers={"X-Throttling-Control": "busy (images=green:100, search=yellow:5)"}
    )
    adapter = provider(Service(httpx.Response(200, text=PAGE), slow), clock=clock)
    for _ in range(3):
        await retrieve(adapter)
    # The slower pace holds from the very next search.
    assert clock.waits == [1, SECONDS_BETWEEN, 12]


async def test_an_empty_search_is_tried_once_more_with_fewer_words() -> None:
    service = Service(httpx.Response(404, text="<fault/>"))
    batch = await retrieve(provider(service), intent("cheap thermal relay bimetal latch motor"))
    assert service.queries == [
        'ta all "cheap thermal relay bimetal latch motor" and pd<=20200101',
        'ta all "cheap thermal bimetal" and pd<=20200101',
    ]
    assert batch.candidates and any("3 longest" in n for n in batch.limitations)
    nothing = Service(httpx.Response(404), httpx.Response(404))
    empty = await retrieve(provider(nothing))
    assert empty.candidates == () and len(nothing.queries) == 2
    assert any("no matching patent" in n for n in empty.limitations)


async def test_a_short_empty_search_is_not_repeated() -> None:
    service = Service(httpx.Response(404))
    assert (await retrieve(provider(service), intent("thermal relay"))).candidates == ()
    assert len(service.queries) == 1


@pytest.mark.parametrize(
    ("answer", "category"),
    [
        (httpx.Response(403), FailureCategory.AUTHORIZATION_FAILURE),
        (httpx.Response(500), FailureCategory.SERVER_FAILURE),
        (httpx.Response(200, text="not xml"), FailureCategory.PARSE_FAILURE),
        (
            httpx.Response(200, text="<!DOCTYPE a [<!ENTITY b 'c'>]><a/>"),
            FailureCategory.PARSE_FAILURE,
        ),
    ],
)
async def test_failures_are_named(answer, category) -> None:
    with pytest.raises(ProviderError) as raised:
        await retrieve(provider(Service(answer)))
    assert raised.value.failure.category == category


@pytest.mark.parametrize(
    ("token", "category"),
    [
        (httpx.Response(401), FailureCategory.AUTHENTICATION_FAILURE),
        (httpx.Response(200, text="oops"), FailureCategory.PARSE_FAILURE),
        (httpx.Response(200, json={"access_token": "a b"}), FailureCategory.PARSE_FAILURE),
    ],
)
async def test_a_refused_or_odd_token_answer_stops_before_any_search(token, category) -> None:
    service = Service(token=token)
    with pytest.raises(ProviderError) as raised:
        await retrieve(provider(service))
    assert raised.value.failure.category == category and service.queries == []


async def test_without_a_key_nothing_is_sent() -> None:
    service = Service()
    with pytest.raises(ProviderError) as raised:
        await retrieve(provider(service, key=None))
    assert raised.value.failure.category == FailureCategory.AUTHENTICATION_FAILURE
    assert service.requests == []


async def test_the_token_request_counts_against_the_request_limit() -> None:
    service = Service()
    adapter = provider(service)
    left = iter([True])

    def guard():
        if not next(left, False):
            raise BudgetExhausted("limit")

    adapter.set_request_guard(guard)
    with pytest.raises(BudgetExhausted):
        await retrieve(adapter)
    assert [r.method for r in service.requests] == ["POST"]


@pytest.mark.parametrize(
    "bad",
    [
        intent(family=EvidenceFamily.SCHOLARLY),
        intent("relay OR latch"),
        intent("the of and"),
        intent().model_copy(update={"filters": {"cpc": "H01H"}}),
    ],
)
async def test_what_it_cannot_search_is_refused_unsent(bad) -> None:
    service = Service()
    with pytest.raises(ProviderError) as raised:
        await retrieve(provider(service), bad)
    assert raised.value.failure.category == FailureCategory.CAPABILITY_MISMATCH
    assert service.requests == []


def test_query_text_cannot_leave_its_quotes() -> None:
    assert content_words('relay" and pa="x) latch* (bi-metal)') == ("relay", "latch", "bi-metal")


def test_accents_are_folded_and_short_or_foreign_words_are_named() -> None:
    assert split_words("Résistance Schrödinger UV LED 3D ai x \u7ee7\u7535\u5668") == (
        ("resistance", "schrodinger", "uv", "led", "3d"),
        ("ai", "x", "\u7ee7\u7535\u5668"),
    )
    assert content_words("Re\u0301sistance on a CAN bus") == ("resistance", "can", "bus")
    assert content_words("THE GATE CAN OPEN") == ("gate", "open")


async def test_a_long_suspension_is_a_failure_not_a_wait() -> None:
    clock = Clock()
    adapter = provider(Service(httpx.Response(403, headers={"retry-after": "60000"})), clock=clock)
    for expected in (FailureCategory.AUTHORIZATION_FAILURE, FailureCategory.RATE_LIMITED):
        with pytest.raises(ProviderError) as raised:
            await retrieve(adapter)
        assert raised.value.failure.category == expected
    assert max(clock.waits) <= LONGEST_WAIT


async def test_a_token_that_runs_out_early_is_renewed_once() -> None:
    page = httpx.Response(200, text=PAGE)
    service = Service(page, httpx.Response(400), httpx.Response(200, text=PAGE))
    adapter = provider(service)
    await retrieve(adapter)
    assert (await retrieve(adapter)).candidates
    assert [r.method for r in service.requests] == ["POST", "GET", "GET", "POST", "GET"]
    refused = Service(httpx.Response(400), httpx.Response(400))
    with pytest.raises(ProviderError):  # a new token is not renewed again
        await retrieve(provider(refused))
    assert len(refused.queries) == 1


async def test_a_renewed_token_does_not_hide_that_the_query_was_loosened() -> None:
    page = httpx.Response(200, text=PAGE)
    service = Service(page, httpx.Response(401), httpx.Response(404), page)
    adapter = provider(service)
    await retrieve(adapter)
    batch = await retrieve(adapter)
    assert "No match for all words; searched the 3 longest" in batch.limitations


async def test_a_token_replaced_by_the_clock_is_not_renewed_again() -> None:
    clock = Clock()
    service = Service(httpx.Response(200, text=PAGE), httpx.Response(400))
    adapter = provider(service, clock=clock)
    await retrieve(adapter)
    clock.now += timedelta(hours=1)
    with pytest.raises(ProviderError):
        await retrieve(adapter)
    assert [r.method for r in service.requests] == ["POST", "GET", "POST", "GET"]


def test_the_fuller_of_two_records_with_one_number_is_kept() -> None:
    row = {"number": "EP1A1", "family_id": None, "title": "t", "abstract": None, "published": None}
    full = {**row, "abstract": "a", "published": "2015-01-01"}
    assert one_per_family([row, full]) == one_per_family([full, row]) == [(full, [])]


async def test_odd_records_cost_only_themselves() -> None:
    record = PAGE[
        PAGE.index("      <exchange-document ") : PAGE.index("      </exchange-documents>")
    ]
    first = record[: record.index("</exchange-document>") + len("</exchange-document>")]
    again = first.replace('family-id="70000001"', "")
    withheld = first.replace("9000001", "9000009").replace("70000001", "70000009")
    withheld = withheld.replace("Garden gate", "This record is not available through OPS")
    broken = first.replace("9000001", "9000008").replace("<p>A gate", "<p>One.</p><p>A gate")
    broken = broken.replace("70000001", "70000008").replace("hinge", "CO<sub>2</sub> hinge")
    odd = PAGE.replace(
        "      </exchange-documents>", again + withheld + broken + "</exchange-documents>"
    )
    batch = await retrieve(provider(Service(httpx.Response(200, text=odd))))
    assert "1 records without title and abstract, or withheld, left out" in batch.limitations
    assert "EP9000009A1" not in numbers(batch) and numbers(batch).count("EP9000001A1") == 1
    texts = {c.source.provider_source_id: c.raw_metadata["abstract"] for c in batch.candidates}
    assert texts["EP9000008A1"] == "One. A gate with a spring CO2 hinge."


async def test_one_patent_found_twice_is_no_disagreement() -> None:
    adapter = provider(Service())
    found = [
        *(await retrieve(adapter)).candidates,
        *(await retrieve(adapter, intent("relay"))).candidates,
    ]
    assert all(not c.metadata_conflicts for c in cluster_candidates(found))


async def test_the_shared_provider_contract() -> None:
    await assert_search_provider_contract(
        provider(Service()),
        SearchQuery(
            query_id="qry_contract",
            text="thermal relay",
            purpose="transport contract",
            evidence_family=EvidenceFamily.PATENT,
            filters={"as_of": "2020-01-01"},
        ),
    )


async def test_the_evidence_step_reads_a_patent_as_a_patent(tmp_path) -> None:
    from types import SimpleNamespace

    batch = await retrieve(provider(Service()))
    evidence = await Phase5EvidenceComponents().execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=tuple(cluster_candidates(batch.candidates))),
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    assert all(s.source_type.value == "PATENT" for s in evidence.sources)
    by_number = {s.identifiers.patent_numbers: s for s in evidence.sources}
    source = by_number[("US2016900002A1",)]
    assert source.source_type.value == "PATENT"
    assert source.dates.model_dump(mode="json")["patent_priority_date"] == "2014-11-03"
    assert len(evidence.passages) == 2  # every patent with an English abstract


def shared_identity(one: str, two: str) -> bool:
    return _identifier_overlap(
        CanonicalIdentifiers(patent_numbers=(one,)), CanonicalIdentifiers(patent_numbers=(two,))
    )


def test_two_forms_of_one_patent_are_joined_and_two_patents_are_not() -> None:
    assert shared_identity("EP9000001", "EP9000001A1")
    assert not shared_identity("EP9000001", "EP9000003A1")


async def test_an_exclusion_works_in_every_form_of_the_number() -> None:
    for name in ("EP9000001", "ep 9000001 b1", "JP09000004"):
        adapter = provider(Service())
        adapter.set_source_guard(SourceGuard(AS_OF, parse_exclusions(name)))
        left = numbers(await retrieve(adapter))
        gone = "JPH09000004A" if name.startswith("JP") else "EP9000001A1"
        assert gone not in left and len(left) == 3, name


async def test_it_has_its_http_runtime_for_itself() -> None:
    adapter = provider(Service())
    ask = {"query_id": "qry_1", "method": "GET", "endpoint": "https://a.example/x"}
    with pytest.raises(RuntimeError, match="reserved"):
        await adapter.runtime.request(provider="openalex", **ask)
    with pytest.raises(ValueError, match="its own"):
        EpoOpsProvider(adapter.runtime, key=Value(KEY), secret=Value(SECRET))
    used = HTTPRuntime(httpx.AsyncClient(transport=httpx.MockTransport(Service())))
    await used.request(provider="openalex", **ask)
    with pytest.raises(ValueError, match="its own"):
        EpoOpsProvider(used, key=Value(KEY), secret=Value(SECRET))


async def test_the_token_hides_itself() -> None:
    adapter = provider(Service())
    await retrieve(adapter)
    token = adapter._token
    assert TOKEN not in f"{token} {token!r} {vars(adapter)}"
    with pytest.raises(TypeError):
        pickle.dumps(token)


async def test_every_member_of_a_family_is_noted_whatever_is_left_out() -> None:
    adapter = provider(Service())
    await retrieve(adapter, as_of=date(1990, 1, 1))  # all are later
    assert adapter.families_seen["EP9000002A1"] == adapter.families_seen["US2016900002A1"]
    assert len(adapter.families_seen) == 5


async def test_a_caller_can_ask_for_one_search_at_a_time() -> None:
    empty = httpx.Response(404, text="<error/>")
    service = Service(empty, empty)
    adapter = provider(service)
    adapter.words = "all"
    assert (await retrieve(adapter)).candidates == ()
    adapter.words = "fewer"
    assert (await retrieve(adapter)).candidates == ()
    assert [q.count(" ") for q in service.queries] == [7, 6]
    assert service.queries[1].startswith('ta all "thermal relay bimetal"')


def test_an_exclusion_list_can_name_a_family_and_must_say_the_lookup_was_done() -> None:
    from novelty_harness.research.source_guard import patent_list_refusal

    listed = parse_exclusions("W123\n10.1000/x1\npatent-lookup:done\nfamily:70000002\n")
    assert patent_list_refusal(listed) is None
    assert "not done" in (patent_list_refusal(parse_exclusions("W123")) or "")
    by_number = parse_exclusions("patent-lookup:done,EP9000002A1")
    assert "family instead" in (patent_list_refusal(by_number) or "")
    assert patent_list_refusal(parse_exclusions("patent-lookup:done,family:x"))
    guard = SourceGuard(AS_OF, listed)
    assert guard.excludes_family("70000002", ()) and not guard.excludes_family("7", ("EP1A1",))
    assert SourceGuard(AS_OF, by_number).excludes_family(None, ("EP9000002B1",))


async def test_a_listed_family_is_dropped_from_a_page() -> None:
    adapter = provider(Service())
    adapter.set_source_guard(SourceGuard(AS_OF, frozenset({"family:70000002"})))
    assert "US2016900002A1" not in numbers(await retrieve(adapter))
