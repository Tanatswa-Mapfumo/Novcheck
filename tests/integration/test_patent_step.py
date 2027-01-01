"""ADR-152 (Proposed): the patent step through the real Phase 4 pipeline and the real EPO
adapter. Offline: made-up patents, hand-made answers in the service's described form."""

import itertools
import json
from collections.abc import Callable
from datetime import date
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import httpx
import pytest

from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.providers.epo_ops import EpoOpsProvider, family_numbers
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.patent_step import RECORD_PATH, PatentStep
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.source_guard import SourceGuard, parse_exclusions
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, stop_policy
from tests.integration.test_phase4_unit_round_robin import (
    FIXED,
    REFERENCE_LIMITS,
    five_unit_plan,
)
from tests.unit.providers.test_epo_ops import Clock, Value

A, B = "mcu_unit1", "mcu_unit2"
EMPTY = httpx.Response(404, text="<error/>")


LIMITS = REFERENCE_LIMITS.model_copy(update={"max_retrieved_documents": 36})


def live_index():
    """OpenAlex, made up: every result a work of its own, with an abstract."""
    serial = itertools.count(1)

    def work(number: int) -> dict[str, object]:
        words = "a thermal relay senses heat".split()
        return {
            "id": f"https://openalex.org/W{number}",
            "title": f"Prior work {number}",
            "publication_date": "2020-01-02",
            "publication_year": 2020,
            "relevance_score": 10.0,
            "authorships": [],
            "abstract_inverted_index": {word: [at] for at, word in enumerate(words)},
        }

    def respond(request: httpx.Request) -> httpx.Response:
        works = [work(next(serial)) for _ in range(int(request.url.params["per_page"]))]
        return httpx.Response(
            200, json={"meta": {"count": 500, "next_cursor": None}, "results": works}
        )

    return respond


def patent(number, family, *, title="Relay", text="A bimetal relay.", lang="en", day="20150304"):
    abstract = f'<abstract lang="{lang}"><p>{escape(text)}</p></abstract>' if text else ""
    return (
        f'<exchange-document family-id="{family}" country="{number[:2]}" '
        f'doc-number="{number[2:-2]}" kind="{number[-2:]}"><bibliographic-data>'
        f"<publication-reference><document-id><date>{day}</date></document-id>"
        f'</publication-reference><invention-title lang="en">{title}</invention-title>'
        f"</bibliographic-data>{abstract}</exchange-document>"
    )


def page(*documents: str) -> httpx.Response:
    return httpx.Response(200, text="<world>" + "".join(documents) + "</world>")


class Office:
    """Answers a search by the first rule whose word is in its query."""

    def __init__(self, rules: dict[str, httpx.Response | Callable[[], httpx.Response]]):
        self.rules, self.queries, self.tokens = rules, [], 0

    def __call__(self, request):
        if request.method == "POST":
            self.tokens += 1
            return httpx.Response(200, json={"access_token": "made-up", "expires_in": "1199"})
        q = request.url.params["q"]
        self.queries.append(q)
        for word, answer in self.rules.items():
            if word in q:
                found = answer() if callable(answer) else answer
                return httpx.Response(found.status_code, text=found.text, headers=found.headers)
        return EMPTY


def ask(unit, text, number=1, **more) -> SearchIntent:
    return SearchIntent(
        query_id=f"qry_extra_{unit[-1]}{number}",
        mcu_id=unit,
        evidence_family=EvidenceFamily.SCHOLARLY,
        query_family=QueryFamily.FUNCTIONAL,
        text=text,
        rationale="Test",
        concepts=(text,),
        **more,
    )


def plan_of(*intents):
    """The two-part plan with these paper queries in place of its own."""
    plan = five_unit_plan((A, B))
    return plan.model_construct(**{**plan.__dict__, "intents": tuple(intents)})


async def step(tmp_path, office, plan, *, requests=16, excluded=None, spare=True, **over):
    """The step alone, on a finished paper search."""
    first = await papers(tmp_path / "papers")
    clock = Clock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(office)) as client:
        runtime = HTTPRuntime(
            client, policy=RetryPolicy(max_attempts=1), sleeper=clock.sleep, clock=clock
        )
        provider = EpoOpsProvider(runtime, key=Value("k-made-up"), secret=Value("s-made-up"))
        guard = None
        if excluded is not None:
            guard = SourceGuard(plan.as_of, parse_exclusions(excluded))
            provider.set_source_guard(guard)
        for name, value in over.items():
            setattr(provider, name, value)
        found = await PatentStep(
            provider, max_requests=requests, guard=guard, time_to_spare=lambda: spare
        ).run(
            assessment_id=assessment().assessment_id,
            first=first,
            mcus=units(),
            plan=plan,
            writer=RunArtifactWriter(tmp_path / "step"),
            clock=lambda: FIXED,
        )
    record = json.loads(next((tmp_path / "step").rglob(RECORD_PATH.split("/")[1])).read_text())
    return first, found, record


def units():
    base = make_fixture().graph.mcus[0]
    return [base.model_copy(update={"mcu_id": u}) for u in (A, B)]


async def papers(tmp_path, patents=None, allowance=None):
    respond = live_index()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        clock = Clock()
        provider = OpenAlexRetrievalProvider(HTTPRuntime(client, sleeper=clock.sleep, clock=clock))
        registry = ProviderRegistry()
        registry.register(provider, provider.descriptor, compiler=provider.compiler)
        phase4 = Phase4ResearchComponents(
            registry,
            CoveragePolicy.standard(),
            LIMITS,
            stop_policy(),
            initial_scheduling=UNIT_ROUND_ROBIN_V2,
            initial_page_floor=3,
            patents=patents,
        )
        result = await phase4.execute(
            assessment=assessment(),
            mcus=units(),
            plan=five_unit_plan((A, B)),
            trace_sink=InMemoryTraceSink(),
            writer=RunArtifactWriter(tmp_path),
            clock=lambda: FIXED,
            budget_allowance=allowance,
        )
    return result if patents is None else (result, phase4)


def handed(result) -> dict[str, str]:
    return {
        c.mcu_id: c.source.provider_source_id
        for b in result.batches
        for c in b.candidates
        if c.evidence_family == EvidenceFamily.PATENT
    }


async def test_every_parts_first_search_goes_before_any_second(tmp_path) -> None:
    office = Office({"relay": page(patent("EP9000001A1", 1))})
    plan = plan_of(
        ask(A, "alpha gate", 1),
        ask(A, "alpha cam", 2),
        ask(B, "relay beta", 1),
        ask(B, "later beta", 9),
    )
    _, found, record = await step(tmp_path, office, plan)
    words = [q.split('"')[1] for q in office.queries]
    assert words == ["alpha gate", "relay beta", "alpha cam", "later beta"]
    assert [(q["part"], q["outcome"], q["patents"]) for q in record["queries"]] == [
        (A, "ANSWERED", 0),
        (B, "ANSWERED", 1),
        (A, "ANSWERED", 0),
        (B, "ANSWERED", 0),
    ]
    assert record["requests"] == 5  # the access token is one of them
    assert record["complete"] is True and record["reason"] is None
    assert handed(found) == {B: "EP9000001A1"}


async def test_the_shorter_search_waits_until_every_part_was_searched(tmp_path) -> None:
    office = Office({"beta": page(patent("EP9000001A1", 1))})
    plan = plan_of(ask(A, "alphabet gear lever cam"), ask(B, "beta gear lever cam"))
    _, _, record = await step(tmp_path, office, plan)
    # B has its patent, so only A is searched again with fewer words.
    assert [(q["part"], q["words"]) for q in record["queries"]] == [
        (A, "all"),
        (B, "all"),
        (A, "fewer"),
    ]


async def test_a_combinations_query_comes_after_the_parts_own(tmp_path) -> None:
    plan = plan_of(
        ask(A, "whole idea", 1, combination_id="comb_1"), ask(A, "part only", 2), ask(B, "beta", 1)
    )
    office = Office({})
    await step(tmp_path, office, plan)
    assert [q.split('"')[1] for q in office.queries] == ["part only", "beta", "whole idea"]


async def test_no_patent_hands_back_the_very_result(tmp_path) -> None:
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    first, found, record = await step(tmp_path, Office({}), plan)
    assert found is first
    assert record["status"] == "RAN" and record["complete"] is True


async def test_one_family_over_all_searches_with_its_earliest_english_text(tmp_path) -> None:
    us = patent("US2016000002A1", 7, day="20160512")
    ep = patent("EP9000002A1", 7, day="20150101")
    german = patent("DE9000003A1", 7, text="Ein Relais", lang="de", day="20140101")
    office = Office({"alpha": page(us), "beta": page(german, ep)})
    _, found, record = await step(tmp_path, office, plan_of(ask(A, "alpha"), ask(B, "beta")))
    assert handed(found) == {A: "EP9000002A1", B: "EP9000002A1"}
    assert [(p["found_as"], p["published"]) for p in record["parts"]] == [
        ("US2016000002A1", "2015-01-01"),
        ("EP9000002A1", "2015-01-01"),
    ]


async def test_one_patent_a_part_and_the_rest_are_listed(tmp_path) -> None:
    office = Office(
        {
            "alpha": page(
                patent("EP9000001A1", 1, title="Gate", text="A gate."),
                patent("EP9000002A1", 2, title="Alpha", text="An alpha."),
                patent("EP9000003A1", 3, title="Alpha", text=None),
            )
        }
    )
    _, found, record = await step(tmp_path, office, plan_of(ask(A, "alpha"), ask(B, "beta")))
    assert handed(found) == {A: "EP9000002A1"}
    assert record["parts"][0]["families_not_compared"] == ["1"]
    assert record["families_without_usable_text"] == ["3"]


@pytest.mark.parametrize("listed", ["family:7", "EP9000002A1"])
async def test_any_member_of_an_excluded_family_excludes_it(tmp_path, listed) -> None:
    # The first search shows only the US member; the listed one appears in the second, and
    # is dated after the cut-off there.
    office = Office(
        {
            "alpha": page(patent("US2016000002A1", 7)),
            "beta": page(patent("EP9000002A1", 7, day="20991231")),
        }
    )
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    first, found, record = await step(tmp_path, office, plan, excluded=listed)
    assert found is first
    assert record["excluded_families"] == ["7"]


async def test_a_patent_after_the_cut_off_is_never_compared(tmp_path) -> None:
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    after = date(plan.as_of.year + 1, 1, 1).strftime("%Y%m%d")
    office = Office({"alpha": page(patent("EP9000001A1", 1, day=after))})
    first, found, _ = await step(tmp_path, office, plan)
    assert found is first


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.Response(429), "RATE_LIMITED"),
        (httpx.Response(403), "AUTHORIZATION_FAILURE"),
    ],
)
async def test_a_suspension_keeps_what_was_found_and_claims_nothing(
    tmp_path, answer, reason
) -> None:
    office = Office({"alpha": page(patent("EP9000001A1", 1)), "beta": answer})
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"), ask(A, "second", 2))
    _, found, record = await step(tmp_path, office, plan)
    assert handed(found) == {A: "EP9000001A1"}
    assert record["reason"] == reason and record["complete"] is False
    assert len(office.queries) == 2  # nothing after the refusal
    assert [p["searched"] for p in record["parts"]] == [True, False]


async def test_one_failed_search_costs_only_itself(tmp_path) -> None:
    office = Office({"alpha": httpx.Response(500), "second": page(patent("EP9000001A1", 1))})
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"), ask(A, "second", 2))
    _, found, record = await step(tmp_path, office, plan)
    assert handed(found) == {A: "EP9000001A1"}
    assert record["queries"][0]["failure"] == "SERVER_FAILURE"


async def test_the_request_limit_holds_and_an_unsearched_part_is_named(tmp_path) -> None:
    office = Office({"alpha": page(patent("EP9000001A1", 1))})
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    _, found, record = await step(tmp_path, office, plan, requests=2)
    assert office.tokens + len(office.queries) == 2 == record["requests"]
    assert handed(found) == {A: "EP9000001A1"}
    assert record["complete"] is False and record["reason"] == "REQUEST_LIMIT"


async def test_an_unexpected_error_leaves_the_paper_result(tmp_path) -> None:
    office = Office({"alpha": page(patent("EP9000001A1", 1))})
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    first, found, record = await step(tmp_path, office, plan, families_seen=None)
    assert found is first
    assert record["status"] in {"FAILED", "RAN"} and record["complete"] is False


async def test_no_time_left_sends_nothing(tmp_path) -> None:
    office = Office({})
    first, found, record = await step(tmp_path, office, plan_of(ask(A, "alpha")), spare=False)
    assert found is first and not office.queries and not office.tokens
    assert (record["status"], record["reason"]) == ("SKIPPED", "TIME_NEEDED_TO_FINISH")


async def test_only_the_patent_is_added_and_the_room_left_stays(tmp_path) -> None:
    async def with_step(name, rules):
        clock = Clock()
        async with httpx.AsyncClient(transport=httpx.MockTransport(Office(rules))) as client:
            runtime = HTTPRuntime(client, sleeper=clock.sleep, clock=clock)
            provider = EpoOpsProvider(runtime, key=Value("k-made-up"), secret=Value("s-made-up"))
            return await papers(tmp_path / name, PatentStep(provider, max_requests=16))

    off = await papers(tmp_path / "off")
    none, sealed = await with_step("none", {})
    assert none == off and sealed.budget_limits == LIMITS

    some, phase4 = await with_step("some", {"ta all": page(patent("EP9000001A1", 1))})
    assert set(handed(some)) == {A, B}
    for name in ("branch_states", "stop_assessments", "coverage_matrix", "limitations"):
        assert getattr(some, name) == getattr(off, name)
    for name in ("batches", "fused_candidates", "candidate_clusters", "request_events"):
        kept = getattr(off, name)
        assert getattr(some, name)[: len(kept)] == kept
    check = BudgetController().check
    before, after = check(off.budget_usage, LIMITS), check(some.budget_usage, phase4.budget_limits)
    for name in ("provider_calls", "retrieved_documents"):
        assert before.remaining[name] == after.remaining[name]
    assert before.exhausted_dimensions == after.exhausted_dimensions
    saved = next((tmp_path / "some").rglob("research_result.json")).read_text()
    assert "EP9000001A1" in saved


async def test_a_query_that_cannot_be_searched_uses_up_no_turn(tmp_path) -> None:
    office = Office({"second": page(patent("EP9000001A1", 1))})
    odd = ask(A, "\u71b1 \u7e7c\u96fb\u5668", 1)
    plan = plan_of(odd, ask(A, "second", 2), ask(B, "beta gear lever cam"))
    _, found, record = await step(tmp_path, office, plan, requests=3)
    assert handed(found) == {A: "EP9000001A1"}
    assert record["complete"] is True
    assert record["queries_not_searchable"] == [odd.query_id]


@pytest.mark.parametrize("order", [("alpha", "beta"), ("beta", "alpha")])
async def test_a_page_without_the_family_number_does_not_undo_the_exclusion(
    tmp_path, order
) -> None:
    bare = page(patent("EP9000002A1", ""))
    office = Office({order[0]: page(patent("EP9000002A1", 7)), order[1]: bare})
    plan = plan_of(ask(A, "alpha"), ask(B, "beta"))
    first, found, _ = await step(tmp_path, office, plan, excluded="family:7")
    assert found is first


async def test_a_phase_7_research_request_sends_no_patent_search(tmp_path) -> None:
    office, clock = Office({"ta all": page(patent("EP9000001A1", 1))}), Clock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(office)) as client:
        runtime = HTTPRuntime(client, sleeper=clock.sleep, clock=clock)
        provider = EpoOpsProvider(runtime, key=Value("k-made-up"), secret=Value("s-made-up"))
        result, _ = await papers(tmp_path, PatentStep(provider, max_requests=16), allowance=LIMITS)
    assert not office.queries and not office.tokens and not handed(result)


def test_a_number_listed_twice_on_a_page_keeps_its_family() -> None:
    twice = patent("EP9000001A1", 7) + patent("EP9000001A1", "")
    for documents in (twice, patent("EP9000001A1", "") + patent("EP9000001A1", 7)):
        root = ElementTree.fromstring(f"<world>{documents}</world>")
        assert family_numbers(root) == {"EP9000001A1": "7"}
