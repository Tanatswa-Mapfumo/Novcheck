"""unit-round-robin-v1 through the real Phase 4 pipeline and native providers.

The search fixture behaves like a live index with many hits: every lexical request
returns as many distinct works as the page size asks for, up to 20 per page.
"""

import itertools
import json
from datetime import UTC, date, datetime

import httpx
import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.pipeline import run_adaptive_research
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V1, UNIT_ROUND_ROBIN_V2
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.critique import bind_review
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanReview,
)
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, stop_policy
from tests.integration.test_phase4_retrieval_pipeline import run as legacy_fixture_run
from tests.unit.providers.test_openalex import no_sleep

UNITS = tuple(f"mcu_unit{i}" for i in range(1, 6))
FAMILIES = (
    QueryFamily.DIRECT_CANONICAL,
    QueryFamily.DIRECT_CANONICAL,
    QueryFamily.FUNCTIONAL,
    QueryFamily.MECHANISM,
)
REFERENCE_LIMITS = BudgetLimits(
    max_provider_calls=24,
    max_retrieved_documents=12,
    max_deep_search_rounds=1,
    max_full_text_fetches=0,
    max_elapsed_seconds=1800,
)
FIXED = datetime(2026, 9, 27, tzinfo=UTC)
# Pinned on the code before unit-round-robin-v1 existed: the default (off) path must
# stay byte-identical, both on the shared Phase 4 fixture and on the 5-unit plan.
# The fingerprint covers every wire request in order, every batch, usage, coverage,
# stops and limitations; whole-result JSON is not used because frozenset fields
# serialise in hash-seed order and so differ between processes.
LEGACY_FIXTURE_FINGERPRINT = "1d9d1ff1982c552965680b0fea05c64a6ae0596a672835b519ac60fb0e377441"
LEGACY_FIVE_UNIT_FINGERPRINT = "f3a97b08061f93735c159adeef473f9dfd50e033cbff43ea6bdd8517636663e4"


def five_unit_plan(units=UNITS, families=FAMILIES) -> ResearchPlan:
    plan = ResearchPlan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        mcu_ids=units,
        family_assessments=tuple(
            EvidenceFamilyAssessment(
                mcu_id=unit,
                evidence_family=EvidenceFamily.SCHOLARLY,
                applicability=FamilyApplicability.APPLICABLE,
                rationale="Scholarly literature is plausible",
            )
            for unit in units
        ),
        intents=tuple(
            SearchIntent(
                query_id=f"qry_{unit}_{index}",
                mcu_id=unit,
                evidence_family=EvidenceFamily.SCHOLARLY,
                query_family=family,
                text=f"{unit.removeprefix('mcu_')} thermal relay variant {index}",
                rationale="Screen this unit",
                concepts=("thermal relay",),
            )
            for unit in units
            for index, family in enumerate(families)
        ),
    )
    review = SearchPlanReview(
        review_id="review_rr",
        plan_hash=plan.content_hash(),
        status="PASS",
        issues=(),
        critic_prompt_version="fixture",
    )
    return bind_review(plan, review)


def many_hits():
    serial = itertools.count(1)

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org":
            size = min(20, int(request.url.params.get("per_page", "20")))
            works = [
                {
                    "id": f"https://openalex.org/W{next(serial)}",
                    "title": "Thermal relay prior work",
                    "publication_date": "2020-01-02",
                    "publication_year": 2020,
                    "relevance_score": 10.0,
                    "authorships": [],
                }
                for _ in range(size)
            ]
            return httpx.Response(
                200, json={"meta": {"count": 500, "next_cursor": None}, "results": works}
            )
        size = min(20, int(request.url.params.get("rows", "20")))
        items = [
            {
                "DOI": f"10.5555/rr{next(serial)}",
                "title": ["Thermal relay prior work"],
                "type": "journal-article",
                "published": {"date-parts": [[2020, 1, 2]]},
                "URL": "https://doi.org/10.5555/rr",
                "score": 5.0,
            }
            for _ in range(size)
        ]
        return httpx.Response(200, json={"status": "ok", "message": {"items": items}})

    return respond


async def run_five(
    *,
    limits=REFERENCE_LIMITS,
    writer=None,
    units=UNITS,
    families=FAMILIES,
    respond=None,
    **scheduling,
):
    requests: list[httpx.Request] = []
    respond = respond or many_hits()

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return respond(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        runtime = HTTPRuntime(
            client, policy=RetryPolicy(max_attempts=1), sleeper=no_sleep, clock=lambda: FIXED
        )
        registry = ProviderRegistry()
        for cls in (OpenAlexRetrievalProvider, CrossrefRetrievalProvider):
            p = cls(runtime)
            registry.register(p, p.descriptor, compiler=p.compiler)
        mcu = make_fixture().graph.mcus[0]
        sink = InMemoryTraceSink()
        result = await run_adaptive_research(
            assessment=assessment(),
            mcus=[mcu.model_copy(update={"mcu_id": unit}) for unit in units],
            reviewed_plan=five_unit_plan(units, families),
            provider_registry=registry,
            coverage_policy=CoveragePolicy.standard(),
            budget_controller=BudgetController(),
            budget_limits=limits,
            stopping_policy=stop_policy(),
            trace_sink=sink,
            artifact_writer=writer,
            clock=lambda: FIXED,
            **scheduling,
        )
    return result, requests, sink


def page(event) -> int:
    params = event.compiled_query.params
    return int(params.get("per_page", params.get("rows", 0)))


def wire_pages(requests) -> list[int]:
    return [int(r.url.params.get("per_page", r.url.params.get("rows", 0))) for r in requests]


def screened_pairs(result) -> set[tuple[str, str]]:
    return {(c.mcu_id, c.provider_name) for b in result.batches for c in b.candidates}


async def test_round_robin_reaches_every_unit_on_both_providers_and_no_request_takes_all():
    result, requests, sink = await run_five(initial_scheduling=UNIT_ROUND_ROBIN_V1)
    assert screened_pairs(result) == {(u, p) for u in UNITS for p in ("openalex", "crossref")}
    # A = 5 units x 4 queries x 2 providers = 40 initial actions > D = 12, so
    # max(1, 12 // 40) = 1 from the start: twelve one-document requests, round 1
    # for every unit plus unit 1's second-ranked query on both providers.
    assert wire_pages(requests) == [1] * 12
    assert [len(b.candidates) for b in result.batches] == [1] * 12
    assert [(b.candidates[0].query_id, b.provider_name) for b in result.batches[10:]] == [
        (f"qry_{UNITS[0]}_2", "openalex"),
        (f"qry_{UNITS[0]}_2", "crossref"),
    ]
    assert result.budget_usage.retrieved_documents == 12
    assert result.budget_usage.provider_calls == len(requests) <= 24
    # Round 1 is unit 1..5 query 1 on OpenAlex then Crossref, in plan MCU order.
    # (request_events are grouped by provider; batches keep wire order.)
    first = [(b.candidates[0].query_id, b.provider_name) for b in result.batches[:10]]
    assert first == [(f"qry_{u}_0", p) for u in UNITS for p in ("openalex", "crossref")]
    assert UNIT_ROUND_ROBIN_V1 in " ".join(result.limitations)
    schedule = [e for e in sink.events if e.reason_code == "RESEARCH_SCHEDULING"]
    assert len(schedule) == 1
    assert schedule[0].data["artifact"]["scheduling"] == UNIT_ROUND_ROBIN_V1
    assert schedule[0].data["artifact"]["unit_order"] == list(UNITS)
    # Budget exhaustion is reported as BUDGET_STOPPED, never SATURATED.
    reasons = {c.stop.reason.value for c in result.coverage_matrix}
    assert "BUDGET_STOPPED" in reasons and "SATURATED" not in reasons
    # The arithmetic limit: 12 documents cannot give every unit the coverage floor.
    assert not all(c.screening.state.value == "SCREENED" for c in result.coverage_matrix)


async def test_round_robin_with_documents_at_least_actions_splits_the_budget_evenly():
    # A = 2 units x 1 query x 2 providers = 4 <= D = 12: pages 12//4, 9//3, 6//2, 3//1.
    units = UNITS[:2]
    result, requests, _ = await run_five(
        units=units, families=FAMILIES[:1], initial_scheduling=UNIT_ROUND_ROBIN_V1
    )
    assert wire_pages(requests) == [3, 3, 3, 3]
    assert [len(b.candidates) for b in result.batches] == [3, 3, 3, 3]
    assert screened_pairs(result) == {(u, p) for u in units for p in ("openalex", "crossref")}
    assert result.budget_usage.retrieved_documents == 12
    reasons = {c.stop.reason.value for c in result.coverage_matrix}
    assert "SATURATED" not in reasons


async def test_round_robin_tag_is_recorded_in_phase4_artifacts(tmp_path):
    await run_five(initial_scheduling=UNIT_ROUND_ROBIN_V1, writer=RunArtifactWriter(tmp_path))
    stored = json.loads((tmp_path / "asm_research" / "phase4" / "research_result.json").read_text())
    assert stored["contract_kind"] == "adaptive-research-v1"
    assert any(UNIT_ROUND_ROBIN_V1 in item for item in stored["limitations"])


async def test_default_keeps_plan_order_and_first_request_takes_all_documents():
    result, requests, sink = await run_five()
    assert len(requests) == 1
    assert page(result.request_events[0]) == 12
    assert result.request_events[0].compiled_query.query_id == f"qry_{UNITS[0]}_0"
    assert screened_pairs(result) == {(UNITS[0], "openalex")}
    assert not any(UNIT_ROUND_ROBIN_V1 in item for item in result.limitations)
    assert not any(e.reason_code == "RESEARCH_SCHEDULING" for e in sink.events)
    reasons = {c.stop.reason.value for c in result.coverage_matrix}
    assert "BUDGET_STOPPED" in reasons and "SATURATED" not in reasons


def fingerprint(result, requests) -> str:
    return canonical_hash(
        {
            "wire": [[r.method, str(r.url)] for r in requests],
            "batches": [
                [
                    b.provider_name,
                    b.strategy.value,
                    b.next_cursor,
                    b.complete,
                    [[c.candidate_key, c.query_id, c.mcu_id, c.local_rank] for c in b.candidates],
                ]
                for b in result.batches
            ],
            "request_events": [
                e.compiled_query.model_dump(mode="json") for e in result.request_events
            ],
            "usage": result.budget_usage.model_dump(mode="json"),
            "coverage": [
                [
                    c.screening.mcu_id,
                    c.screening.evidence_family.value,
                    c.screening.state.value,
                    c.depth.value,
                    c.stop.reason.value,
                    c.rounds,
                ]
                for c in result.coverage_matrix
            ],
            "expansions": [e.model_dump(mode="json") for e in result.expansion_events],
            "limitations": list(result.limitations),
        }
    )


async def test_default_path_is_byte_identical_to_the_pinned_legacy_result():
    result, requests, _ = await run_five()
    explicit, explicit_requests, _ = await run_five(initial_scheduling=None)
    assert fingerprint(result, requests) == fingerprint(explicit, explicit_requests)
    assert fingerprint(result, requests) == LEGACY_FIVE_UNIT_FINGERPRINT


async def test_shared_phase4_fixture_result_is_unchanged_by_default():
    from tests.fixtures.phase4 import wire

    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return wire(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as client:
        result, _, _ = await legacy_fixture_run(client, clock=lambda: FIXED)
    assert fingerprint(result, requests) == LEGACY_FIXTURE_FINGERPRINT


async def test_budget_exhausted_under_round_robin_is_budget_stopped_never_saturated():
    limits = REFERENCE_LIMITS.model_copy(update={"max_provider_calls": 3})
    result, requests, _ = await run_five(limits=limits, initial_scheduling=UNIT_ROUND_ROBIN_V1)
    assert len(requests) == result.budget_usage.provider_calls == 3
    stopped = {s.mcu_id for s in result.branch_states if s.budget_stopped}
    assert stopped  # the BudgetExhausted raised by the request guard was caught
    reasons = {c.stop.reason.value for c in result.coverage_matrix}
    assert "BUDGET_STOPPED" in reasons and "SATURATED" not in reasons
    assert all(
        c.stop.reason.value == "BUDGET_STOPPED"
        for c in result.coverage_matrix
        if c.screening.mcu_id in stopped
    )


THIRTY_SIX = REFERENCE_LIMITS.model_copy(update={"max_retrieved_documents": 36})


async def test_v2_with_36_documents_takes_three_per_request_and_reaches_more_queries(tmp_path):
    # ADR-068: A = 40 initial actions, D = 36, floor 3: twelve three-document requests,
    # so 12 query/provider pairs are screened (v1 at 12 documents also sends 12, at
    # one document each); every request stays within 24 provider calls.
    result, requests, sink = await run_five(
        limits=THIRTY_SIX,
        initial_scheduling=UNIT_ROUND_ROBIN_V2,
        initial_page_floor=3,
        writer=RunArtifactWriter(tmp_path),
    )
    assert wire_pages(requests) == [3] * 12
    assert [len(b.candidates) for b in result.batches] == [3] * 12
    assert result.budget_usage.retrieved_documents == 36
    assert result.budget_usage.provider_calls == len(requests) <= 24
    assert screened_pairs(result) == {(u, p) for u in UNITS for p in ("openalex", "crossref")}
    (schedule,) = [e for e in sink.events if e.reason_code == "RESEARCH_SCHEDULING"]
    assert schedule.data["artifact"]["scheduling"] == UNIT_ROUND_ROBIN_V2
    assert "max(3," in schedule.data["artifact"]["page_rule"]
    stored = json.loads((tmp_path / "asm_research" / "phase4" / "research_result.json").read_text())
    assert any(UNIT_ROUND_ROBIN_V2 in item and "max(3," in item for item in stored["limitations"])


async def test_v1_schedule_record_is_unchanged_by_the_v2_rule():
    _, _, sink = await run_five(initial_scheduling=UNIT_ROUND_ROBIN_V1)
    (schedule,) = [e for e in sink.events if e.reason_code == "RESEARCH_SCHEDULING"]
    assert schedule.data["artifact"]["page_rule"] == (
        "page = max(1, remaining_documents // remaining_initial_actions)"
    )


@pytest.mark.parametrize(
    ("scheduling", "floor"),
    [(None, 3), (UNIT_ROUND_ROBIN_V1, 3), (UNIT_ROUND_ROBIN_V2, None), (UNIT_ROUND_ROBIN_V2, 5)],
)
async def test_page_floor_and_schedule_must_agree(scheduling, floor):
    with pytest.raises(ValueError):
        await run_five(initial_scheduling=scheduling, initial_page_floor=floor)


def short_crossref_pages(hits: int):
    """OpenAlex fills every page; Crossref returns at most ``hits`` works a request."""
    full = many_hits()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org":
            return full(request)
        rows = min(hits, int(request.url.params.get("rows", "20")))
        items = [
            {
                "DOI": f"10.5555/short{request.url.params.get('query', '')}{index}",
                "title": ["Thermal relay prior work"],
                "type": "journal-article",
                "published": {"date-parts": [[2020, 1, 2]]},
                "URL": "https://doi.org/10.5555/short",
                "score": 5.0,
            }
            for index in range(rows)
        ]
        return httpx.Response(200, json={"status": "ok", "message": {"items": items}})

    return respond


async def test_v2_documents_not_a_multiple_of_the_floor_end_with_a_smaller_page():
    # Mac review, 27 Dec: D = 35, k = 3, A = 40: eleven pages of 3, then the
    # remaining 2; never more than D documents and within 24 provider calls.
    result, requests, _ = await run_five(
        limits=REFERENCE_LIMITS.model_copy(update={"max_retrieved_documents": 35}),
        initial_scheduling=UNIT_ROUND_ROBIN_V2,
        initial_page_floor=3,
    )
    assert wire_pages(requests) == [3] * 11 + [2]
    assert result.budget_usage.retrieved_documents == 35
    assert result.budget_usage.provider_calls == len(requests) <= 24


async def test_v2_short_pages_leave_documents_for_further_queries():
    # Mac review, 27 Dec: when Crossref returns one work for a page of 3, only the
    # documents received are counted, so the remainder reaches further query texts.
    result, requests, _ = await run_five(
        limits=THIRTY_SIX,
        initial_scheduling=UNIT_ROUND_ROBIN_V2,
        initial_page_floor=3,
        respond=short_crossref_pages(1),
    )
    received = [len(b.candidates) for b in result.batches]
    assert sum(received) == result.budget_usage.retrieved_documents == 36
    assert 1 in received  # the short Crossref pages
    assert len(requests) > 12  # more requests than the twelve full pages would need
    assert result.budget_usage.provider_calls == len(requests) <= 24
    assert all(page <= 3 for page in wire_pages(requests))
    assert screened_pairs(result) == {(u, p) for u in UNITS for p in ("openalex", "crossref")}
