"""ADR-155 (Proposed): Crossref is asked only where OpenAlex returned nothing. Offline."""

import itertools
from datetime import timedelta

import httpx
import pytest

from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2
from novelty_harness.research.coverage import CoveragePolicy, CoverageState
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, stop_policy
from tests.integration.test_phase4_unit_round_robin import (
    FIXED,
    REFERENCE_LIMITS,
    five_unit_plan,
)
from tests.unit.providers.test_openalex import no_sleep

ALL = tuple(f"mcu_unit{n}" for n in range(1, 9))
UNITS = ALL[:3]


async def search(
    tmp_path,
    *,
    empty=(),
    fail=False,
    fail_once=False,
    fail_from=None,
    fail_at=(),
    refuse_first=0,
    first="openalex",
    requests=24,
    documents=36,
    units=UNITS,
    attempts=1,
    titles_only=(),
    needs_text=False,
):
    """The first round; OpenAlex has nothing for the units named in ``empty``."""
    sent: list[tuple[str, str, int]] = []
    serial, ticks = itertools.count(1), itertools.count()

    def respond(request: httpx.Request) -> httpx.Response:
        text = str(request.url.params)
        unit = next(u for u in units if u.removeprefix("mcu_") in text)
        if request.url.host == "api.crossref.org":
            size = int(request.url.params["rows"])
            sent.append(("crossref", unit, size))
            items = [
                {
                    "DOI": f"10.5555/x{next(serial)}",
                    "title": ["Prior work"],
                    "type": "journal-article",
                    "published": {"date-parts": [[2020, 1, 2]]},
                    "URL": "https://doi.org/10.5555/x",
                    "score": 5.0,
                    "abstract": "<jats:p>A relay opens the gate when it is very hot.</jats:p>",
                }
                for _ in range(size)
            ]
            return httpx.Response(200, json={"status": "ok", "message": {"items": items}})
        size = int(request.url.params["per_page"])
        sent.append(("openalex", unit, size))
        asked = sum(name == "openalex" for name, _, _ in sent)
        if asked <= refuse_first:
            return httpx.Response(400)
        if fail_from is not None and asked >= fail_from:
            return httpx.Response(503)
        if asked in fail_at:
            return httpx.Response(503)
        if fail or (fail_once and len(sent) == 1):
            return httpx.Response(503)
        works = [
            {
                "id": f"https://openalex.org/W{next(serial)}",
                "title": "Prior work",
                "publication_date": "2020-01-02",
                "publication_year": 2020,
                "relevance_score": 10.0,
                "authorships": [],
            }
            | ({} if unit in titles_only else {"abstract_inverted_index": {"Relay": [0]}})
            for _ in range(0 if unit in empty else size)
        ]
        return httpx.Response(
            200, json={"meta": {"count": 500, "next_cursor": None}, "results": works}
        )

    base = make_fixture().graph.mcus[0]
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        runtime = HTTPRuntime(
            client,
            policy=RetryPolicy(max_attempts=attempts),
            sleeper=no_sleep,
            clock=lambda: FIXED + timedelta(milliseconds=next(ticks)),
        )
        registry = ProviderRegistry()
        for cls in (OpenAlexRetrievalProvider, CrossrefRetrievalProvider):
            p = cls(runtime)
            registry.register(p, p.descriptor, compiler=p.compiler)
            if cls is CrossrefRetrievalProvider:
                p.carry_abstracts = needs_text
        options = {} if first is None else {"first_source": first}
        if needs_text:
            options["first_source_needs_text"] = True
        result = await Phase4ResearchComponents(
            registry,
            CoveragePolicy.standard(),
            REFERENCE_LIMITS.model_copy(
                update={"max_provider_calls": requests, "max_retrieved_documents": documents}
            ),
            stop_policy(),
            initial_scheduling=UNIT_ROUND_ROBIN_V2,
            initial_page_floor=3,
            **options,
        ).execute(
            assessment=assessment(),
            mcus=[base.model_copy(update={"mcu_id": u}) for u in units],
            plan=five_unit_plan(units),
            trace_sink=InMemoryTraceSink(),
            writer=RunArtifactWriter(tmp_path),
            clock=lambda: FIXED,
        )
    return result, sent


def sources(sent) -> list[tuple[str, str]]:
    return [(name, unit) for name, unit, _ in sent]


async def test_every_request_goes_to_the_source_with_text(tmp_path) -> None:
    before, both = await search(tmp_path / "off", first=None)
    after, only = await search(tmp_path / "on")
    assert {name for name, _ in sources(both)} == {"openalex", "crossref"}
    assert {name for name, _ in sources(only)} == {"openalex"}
    # The same twelve queries get the 36 documents, three each instead of split in two.
    assert [size for _, _, size in only] == [3] * 12
    kept = [c.provider_name for b in after.batches for c in b.candidates]
    assert kept == ["openalex"] * 36
    assert sum(c.provider_name == "openalex" for b in before.batches for c in b.candidates) == 18
    # It says so, and never claims fuller coverage than before.
    assert any("First-source rule" in line for line in after.limitations)
    assert not any("First-source rule" in line for line in before.limitations)
    assert all(c.screening.state != CoverageState.SCREENED for c in after.coverage_matrix)


async def test_a_part_without_a_result_is_asked_elsewhere_at_once(tmp_path) -> None:
    result, sent = await search(tmp_path, empty=("mcu_unit2",), documents=200)
    asked = [name for name, unit in sources(sent) if unit == "mcu_unit2"][:5]
    assert asked == ["openalex", "crossref", "openalex", "openalex", "openalex"]
    # Unit 2 now has documents, so its other queries stay with OpenAlex.
    assert ("crossref", "mcu_unit1") not in sources(sent)
    found = {c.mcu_id for b in result.batches for c in b.candidates}
    assert found == set(UNITS)
    assert any("11 planned queries were not sent" in line for line in result.limitations)


async def test_titles_alone_count_as_nothing_once_crossref_can_bring_text(tmp_path) -> None:
    """ADR-155 with ADR-156. Alone, the rule leaves such a part with its titles."""
    only = {"titles_only": ("mcu_unit2",), "documents": 200}
    _, alone = await search(tmp_path / "a", **only)
    assert {name for name, _ in sources(alone)} == {"openalex"}
    result, both = await search(tmp_path / "b", needs_text=True, **only)
    asked = [name for name, unit in sources(both) if unit == "mcu_unit2"][:5]
    assert asked == ["openalex", "crossref", "openalex", "openalex", "openalex"]
    assert {unit for name, unit in sources(both) if name == "crossref"} == {"mcu_unit2"}
    assert any("without any result with an abstract" in line for line in result.limitations)
    texts_of = {
        c.provider_name
        for b in result.batches
        for c in b.candidates
        if c.mcu_id == "mcu_unit2" and c.raw_metadata.get("abstract")
    }
    assert texts_of == {"crossref"}
    # Where every part has text, the two behave the same.
    plain, texts = await search(tmp_path / "c"), await search(tmp_path / "d", needs_text=True)
    assert plain[1] == texts[1]


async def test_titles_alone_never_cost_a_later_part_its_first_documents(tmp_path) -> None:
    """8 parts, 36 document slots: five parts with titles only must not use up the slots."""
    result, sent = await search(tmp_path, needs_text=True, units=ALL, titles_only=ALL[:5])
    assert sources(sent)[:8] == [("openalex", unit) for unit in ALL]
    assert sources(sent)[8:12] == [("crossref", unit) for unit in ALL[:4]]
    kept = [c for b in result.batches for c in b.candidates]
    assert {c.mcu_id for c in kept} == set(ALL)
    assert {c.mcu_id for c in kept if c.raw_metadata.get("abstract")} == set(ALL) - {ALL[4]}


@pytest.mark.parametrize(
    ("parts", "trouble"),
    [
        (8, {"empty": ALL[7:]}),
        (7, {"empty": ALL[6:7]}),
        (8, {"fail_at": (8, 9, 10), "attempts": 3}),
        (8, {"fail_from": 6}),
    ],
)
async def test_a_part_with_nothing_goes_before_parts_with_titles(tmp_path, parts, trouble) -> None:
    units, titles = ALL[:parts], ALL[: 6 if parts == 7 else 5]
    result, _ = await search(tmp_path, needs_text=True, units=units, titles_only=titles, **trouble)
    kept = [c for b in result.batches for c in b.candidates]
    assert {c.mcu_id for c in kept} == set(units)
    last = [c for c in kept if c.mcu_id == units[-1]]
    assert any(c.raw_metadata.get("abstract") for c in last)


@pytest.mark.parametrize("parts", [3, 5, 8])
async def test_an_outage_leaves_no_part_worse_off_than_today(tmp_path, parts) -> None:
    """A 503 is tried three times, and every try uses up a request."""
    outage = {"fail": True, "units": ALL[:parts], "attempts": 3}
    before, _ = await search(tmp_path / "off", first=None, **outage)
    after, sent = await search(tmp_path / "on", **outage)

    def reached(result) -> set[str]:
        return {c.mcu_id for b in result.batches for c in b.candidates}

    assert reached(after) == set(ALL[:parts]) >= reached(before)
    # The count is of queries that made no request, whatever kept them back.
    asked = sum(name == "crossref" for name, _ in sources(sent))
    assert any(f"{4 * parts - asked} planned queries were not" in x for x in after.limitations)
    assert len(sent) <= 24


async def test_one_failure_does_not_give_up_on_openalex(tmp_path) -> None:
    _, sent = await search(tmp_path, fail_once=True)
    names = [name for name, _ in sources(sent)]
    assert names[:3] == ["openalex", "crossref", "openalex"] and names.count("crossref") == 1


async def test_a_refused_query_is_not_an_outage(tmp_path) -> None:
    result, sent = await search(tmp_path, refuse_first=2)
    names = [name for name, _ in sources(sent)]
    assert names[:4] == ["openalex", "crossref"] * 2 and names.count("crossref") == 2
    assert sum(c.provider_name == "openalex" for b in result.batches for c in b.candidates) > 18


async def test_a_late_outage_sends_nothing_for_parts_that_have_results(tmp_path) -> None:
    _, sent = await search(tmp_path, fail_from=5)
    assert {name for name, _ in sources(sent)} == {"openalex"}


async def test_the_limits_hold_and_the_choice_is_deterministic(tmp_path) -> None:
    first = await search(tmp_path / "a", empty=UNITS, requests=7)
    again = await search(tmp_path / "b", empty=UNITS, requests=7)
    assert first[1] == again[1] and len(first[1]) == 7
    assert sum(len(b.candidates) for b in first[0].batches) <= 36


async def test_a_first_source_needs_the_round_robin(tmp_path) -> None:
    from novelty_harness.research.adaptive.scheduling import split_first_source

    assert split_first_source((), None) == ([], [])
    with pytest.raises(ValueError, match="not registered"):
        await search(tmp_path, first="openalx")
    with pytest.raises(ValueError, match="first source"):
        await _plan_order(tmp_path)


async def _plan_order(tmp_path):
    async with httpx.AsyncClient() as client:
        registry = ProviderRegistry()
        p = OpenAlexRetrievalProvider(HTTPRuntime(client))
        registry.register(p, p.descriptor, compiler=p.compiler)
        await Phase4ResearchComponents(
            registry,
            CoveragePolicy.standard(),
            REFERENCE_LIMITS,
            stop_policy(),
            first_source="openalex",
        ).execute(
            assessment=assessment(),
            mcus=[],
            plan=five_unit_plan(UNITS),
            trace_sink=InMemoryTraceSink(),
            writer=RunArtifactWriter(tmp_path),
        )
