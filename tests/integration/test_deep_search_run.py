"""ADR-158 (Proposed): a run that fetches many results and keeps few. Offline."""

import json
import time

import httpx
import pytest

from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V1
from novelty_harness.research.deep_search import DeepSearch
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from tests.integration.test_phase4_unit_round_robin import (
    FAMILIES,
    REFERENCE_LIMITS,
    UNITS,
    page,
    run_five,
)

LIMITS = REFERENCE_LIMITS.model_copy(update={"max_retrieved_documents": 36})
DEEP = {"deep_search": DeepSearch(results_per_request=100)}


def library(request: httpx.Request) -> httpx.Response:
    """Every query finds its own works, all shared by the parts; place 90 alone is on topic."""
    if request.url.host != "api.openalex.org":
        return httpx.Response(200, json={"status": "ok", "message": {"items": []}})
    asked = request.url.params
    size = int(asked.get("per_page", "25"))
    start = (sum(asked.get("search", asked.get("search.semantic", "")).encode()) % 7) * 60
    works = []
    for place in range(1, size + 1):
        number = start + place
        text = "Thermal relay opens gate" if number % 60 == 30 else "Some other matter"
        works.append(
            {
                "id": f"https://openalex.org/W{number}",
                "title": f"Work {number}",
                "doi": f"https://doi.org/10.5555/w{number}",
                "publication_date": "2020-01-02",
                "publication_year": 2020,
                "authorships": [],
                "abstract_inverted_index": {w: [i] for i, w in enumerate(text.split())}
                if number % 2 == 0
                else None,
            }
        )
    return httpx.Response(200, json={"meta": {"count": 500, "next_cursor": None}, "results": works})


async def deep_run(**changes):
    values = {"limits": LIMITS, "respond": library, "initial_scheduling": UNIT_ROUND_ROBIN_V1}
    return await run_five(**(values | DEEP | changes))


async def test_requests_go_on_when_far_more_is_fetched_than_kept(tmp_path) -> None:
    began = time.perf_counter()
    result, requests, sink = await deep_run(writer=RunArtifactWriter(tmp_path))
    assert time.perf_counter() - began < 30
    assert len(requests) == result.budget_usage.provider_calls == 24
    sizes = {r.url.params.get("per_page", r.url.params.get("rows")) for r in requests}
    assert sizes == {"100"} and {page(e) for e in result.request_events} == {100}
    kept = {c.source.provider_source_id for b in result.batches for c in b.candidates}
    assert len(kept) == result.budget_usage.retrieved_documents == 36
    folder = tmp_path / "asm_research" / "phase4"
    record = json.loads((folder / "deep_search.json").read_text())
    assert record["fetched_works"] > 300 and record["fetched_results"] >= 1000
    assert (record["kept_works"], record["kept_limit"]) == (36, 36)
    pool = [json.loads(r) for r in (folder / "deep_search_pool.jsonl").read_text().splitlines()]
    assert {s[1] for row in pool if row["kept"] for s in row["sources"]} == kept
    assert len({row["candidate_key"] for row in pool}) == record["fetched_works"]
    assert not any("matter" in json.dumps(row) or "Work" in json.dumps(row) for row in pool)
    assert sum("the best 36 kept" in line for line in result.limitations) == 1
    assert not any("fair document share" in line for line in result.limitations)
    assert {c.mcu_id for b in result.batches for c in b.candidates} == set(UNITS)
    # The deep on-topic works are kept; no work without text is, while others have it.
    assert all(f"https://openalex.org/W{n}" in kept for n in (30, 90))
    assert all(int(k.rsplit("W", 1)[1]) % 2 == 0 for k in kept)
    (chosen,) = [e for e in sink.events if e.reason_code == "DEEP_SEARCH_SELECTION"]
    assert chosen.data["artifact"] == record
    # What later steps read holds the kept works only.
    left = {s.provider_source_id for f in result.fused_candidates for s in f.source_refs}
    assert left == kept and len(result.chronology) == sum(len(b.candidates) for b in result.batches)


async def test_the_same_answers_give_the_same_documents() -> None:
    first, _, _ = await deep_run()
    second, _, _ = await deep_run()
    assert first.batches == second.batches


async def test_a_search_by_meaning_asks_for_no_more_than_its_own_limit() -> None:
    result, requests, _ = await deep_run(units=UNITS[:2], families=FAMILIES[:1])
    by_meaning = [r for r in requests if "search.semantic" in r.url.params]
    assert by_meaning and all(r.url.params["per_page"] == "50" for r in by_meaning)
    # One only: the limit of one deep round is a second one, beside the documents.
    assert len(by_meaning) == 1 and result.budget_usage.deep_search_rounds == 1


async def test_only_text_searches_take_the_set_size() -> None:
    """A search by meaning, citing works and references keep their own, also below it."""
    references = [f"https://openalex.org/W{n}" for n in range(1000, 1150)]

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.openalex.org":
            return library(request)
        if request.url.path != "/works":
            name = "https://openalex.org/" + request.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"id": name, "referenced_works": references})
        asked = request.url.params.get("filter", "")
        if asked.startswith("openalex:"):
            names = asked.removeprefix("openalex:").split(",")[0].split("|")
            rows = [{"id": f"https://openalex.org/{n}", "title": n} for n in names]
            rows = rows[: int(request.url.params["per_page"])]
            return httpx.Response(
                200, json={"meta": {"count": len(names), "next_cursor": None}, "results": rows}
            )
        return library(request)

    result, requests, _ = await deep_run(
        units=UNITS[:1],
        families=FAMILIES[:1],
        respond=respond,
        limits=LIMITS.model_copy(update={"max_deep_search_rounds": 30}),
        deep_search=DeepSearch(results_per_request=5),
    )
    sizes: dict[str, set[str]] = {}
    for request in requests:
        asked = request.url.params
        if request.url.host == "api.openalex.org" and "per_page" in asked:
            kind = "text" if "search" in asked else asked.get("filter", "").split(":")[0]
            kind = "meaning" if "search.semantic" in asked else kind
            sizes.setdefault(kind, set()).add(asked["per_page"])
    assert sizes == {"text": {"5"}, "meaning": {"50"}, "cites": {"25"}, "openalex": {"100"}}
    assert result.budget_usage.retrieved_documents == 36


async def test_small_pages_and_few_results_keep_all() -> None:
    result, requests, sink = await deep_run(
        units=UNITS[:1],
        families=FAMILIES[:1],
        limits=LIMITS.model_copy(update={"max_retrieved_documents": 1000}),
        deep_search=DeepSearch(results_per_request=5),
    )
    first = [r for r in requests if "search" in r.url.params or "rows" in r.url.params]
    assert {r.url.params.get("per_page", r.url.params.get("rows")) for r in first} == {"5"}
    (chosen,) = [e for e in sink.events if e.reason_code == "DEEP_SEARCH_SELECTION"]
    record = chosen.data["artifact"]
    assert record["kept_works"] == record["fetched_works"] > 5
    assert result.budget_usage.retrieved_documents == record["kept_works"]


async def test_it_needs_a_document_limit() -> None:
    with pytest.raises(ValueError, match="document limit"):
        await deep_run(limits=LIMITS.model_copy(update={"max_retrieved_documents": None}))
