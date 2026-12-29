"""ADR-150 (Proposed): the follow-up search round, through the real Phase 4 pipeline and
native providers. Offline: made-up works, a scripted model answer."""

import asyncio
import itertools
import json
from datetime import timedelta

import httpx
import pytest

from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.mcu import MCUCombination
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research import follow_up
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.follow_up import (
    MAX_NEW_DOCUMENTS,
    PAGE_SIZE,
    PROTECTED_PER_UNIT,
    RECORD_PATH,
    SEARCH_SECONDS,
    FollowUpAnswer,
    FollowUpLoop,
)
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, stop_policy
from tests.integration.test_phase4_unit_round_robin import (
    FIXED,
    REFERENCE_LIMITS,
    five_unit_plan,
)
from tests.unit.providers.test_openalex import no_sleep

UNITS = ("mcu_unit1", "mcu_unit2")
LIMITS = REFERENCE_LIMITS.model_copy(update={"max_retrieved_documents": 36})
NEW = "bimetal strip latch"


def index(text: str) -> dict[str, list[int]]:
    places: dict[str, list[int]] = {}
    for at, word in enumerate(text.split()):
        places.setdefault(word, []).append(at)
    return places


def live_index(*, fail_new=False, same_again=False, new_text=True, cooldown=False):
    serial, new = itertools.count(1), itertools.count(9001)

    def work(number: int, text: str | None) -> dict[str, object]:
        row: dict[str, object] = {
            "id": f"https://openalex.org/W{number}",
            "title": f"Prior work {number}",
            "publication_date": "2020-01-02",
            "publication_year": 2020,
            "relevance_score": 10.0,
            "authorships": [],
        }
        return row | ({"abstract_inverted_index": index(text)} if text else {})

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            items = [
                {
                    "DOI": f"10.5555/x{next(serial)}",
                    "title": ["Prior work"],
                    "type": "journal-article",
                    "published": {"date-parts": [[2020, 1, 2]]},
                    "URL": "https://doi.org/10.5555/x",
                    "score": 5.0,
                }
                for _ in range(int(request.url.params["rows"]))
            ]
            return httpx.Response(200, json={"status": "ok", "message": {"items": items}})
        size = int(request.url.params["per_page"])
        if "bimetal" in str(request.url.params):
            if fail_new:
                return httpx.Response(500)
            numbers = [n + 1 if same_again else next(new) for n in range(size)]
            works = [
                work(n, "a bimetal strip opens the latch" if new_text else None) for n in numbers
            ]
        else:
            works = [work(next(serial), "a thermal relay senses heat") for _ in range(size)]
        return httpx.Response(
            200,
            json={"meta": {"count": 500, "next_cursor": None}, "results": works},
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "40000"}
            if cooldown and "bimetal" in str(request.url.params)
            else {},
        )

    return respond


class Script:
    """Answers in order; each entry is an answer builder, or an exception to raise."""

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    async def run(self, spec, instruction, context):
        self.calls.append((spec, instruction, {c.label: json.loads(c.text) for c in context}))
        step = self.steps[len(self.calls) - 1]
        if isinstance(step, Exception):
            raise step
        return FollowUpAnswer.model_validate(step(self.calls[-1][2]))


def two_each(blocks):
    return {
        "prompt_version": "search-follow-up-v1",
        "targets": [
            {
                "target_id": t["target_id"],
                "uncovered_feature_ids": list(t["features"])[:1],
                "field_terms": [{"term": "Thermal relay", "result_id": t["result_ids"][0]}],
                "queries": [f"{NEW} {t['target_id'][-1]}{n}" for n in "ab"],
            }
            for t in blocks["targets"]
        ],
    }


async def execute(
    tmp_path,
    runner,
    *,
    respond=None,
    spare=9,
    requests=16,
    combinations=True,
    time_left=True,
    sleeper=no_sleep,
    attempts=1,
):
    seen: list[httpx.Request] = []
    respond = respond or live_index()

    def handler(request):
        seen.append(request)
        return respond(request)

    ticks = itertools.count()
    base = make_fixture().graph.mcus[0]
    mcus = [base.model_copy(update={"mcu_id": u}) for u in UNITS]
    combination = MCUCombination.model_construct(
        combination_id="mcu_comb", statement="Both together", member_ids=UNITS, features=()
    )
    loop = runner and FollowUpLoop(
        runner,
        combinations=(combination,) if combinations else (),
        max_requests=requests,
        calls_to_spare=spare if callable(spare) else lambda: spare,
        time_to_spare=lambda: time_left,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        runtime = HTTPRuntime(
            client,
            policy=RetryPolicy(max_attempts=attempts),
            sleeper=sleeper,
            clock=lambda: FIXED + timedelta(milliseconds=next(ticks)),
        )
        registry = ProviderRegistry()
        for cls in (OpenAlexRetrievalProvider, CrossrefRetrievalProvider):
            p = cls(runtime)
            registry.register(p, p.descriptor, compiler=p.compiler)
        phase4 = Phase4ResearchComponents(
            registry,
            CoveragePolicy.standard(),
            LIMITS,
            stop_policy(),
            initial_scheduling=UNIT_ROUND_ROBIN_V2,
            initial_page_floor=3,
            follow_up=loop or None,
        )
        result = await phase4.execute(
            assessment=assessment(),
            mcus=mcus,
            plan=five_unit_plan(UNITS),
            trace_sink=InMemoryTraceSink(),
            writer=RunArtifactWriter(tmp_path),
            clock=lambda: FIXED,
        )
    path = next(iter(tmp_path.rglob(RECORD_PATH.rsplit("/", 1)[-1])), None)
    return result, seen, path and json.loads(path.read_text()), phase4


def count(result) -> int:
    return sum(len(b.candidates) for b in result.batches)


def ids(result) -> set[str]:
    return {c.source.provider_source_id for b in result.batches for c in b.candidates}


def room(result, phase4) -> dict[str, object]:
    """What a Phase 7 research request could still use (elapsed time apart)."""
    limits = phase4.budget_limits if phase4 else LIMITS
    left = {
        name: getattr(limits, "max_" + name) - getattr(result.budget_usage, name)
        for name in ("provider_calls", "retrieved_documents", "full_text_fetches")
    }
    return left | {"stops": BudgetController().check(result.budget_usage, limits)}


async def test_a_round_that_asks_nothing_leaves_the_sealed_limits_alone(tmp_path):
    before, _, _, _ = await today(tmp_path)
    after, _, record, phase4 = await execute(tmp_path / "on", Script(two_each), spare=0)
    assert record["status"] == "SKIPPED"
    assert phase4.budget_limits == LIMITS and room(after, phase4) == room(before, None)


async def today(tmp_path):
    return await execute(tmp_path / "off", None)


async def test_new_documents_replace_only_what_phase6_would_not_compare(tmp_path):
    before, first_requests, _, _ = await today(tmp_path)
    script = Script(two_each)
    after, requests, record, phase4 = await execute(tmp_path / "on", script)
    # The first round's own requests are unchanged; the six new ones follow.
    assert [str(r.url) for r in requests[: len(first_requests)]] == [
        str(r.url) for r in first_requests
    ]
    assert len(requests) - len(first_requests) == 6 == record["requests"]
    assert len(script.calls) == 1 == record["model_calls"]
    assert record["status"] == "RAN" and record["provider_failures"] == []
    assert count(after) == count(before) == record["documents_after"]
    assert len(record["added_sources"]) == len(record["set_aside_sources"]) == MAX_NEW_DOCUMENTS
    assert set(record["added_sources"]) <= ids(after)
    assert not set(record["set_aside_sources"]) & ids(after)
    # Each unit keeps its best sources with text.
    for unit in UNITS:
        ranked = [
            c.source.provider_source_id
            for row in before.fused_candidates
            if row.discoveries[0].mcu_id == unit
            for c in row.discoveries
            if c.raw_metadata.get("abstract")
        ]
        assert set(ranked[:PROTECTED_PER_UNIT]) <= ids(after)
    # Usage counts everything sent and returned, within the sealed limits.
    assert after.budget_usage.provider_calls == len(requests)
    assert after.budget_usage.retrieved_documents == count(before) + 6 * PAGE_SIZE
    # The sealed limits rise by what was used, so a Phase 7 request has the first round's room.
    assert room(after, phase4) == room(before, None)
    assert phase4.budget_limits.max_provider_calls == LIMITS.max_provider_calls + 6
    assert len(after.request_events) == len(requests)
    assert "not seen by the search-plan critic" in after.limitations[-1]
    # Coverage still speaks of the reviewed plan alone.
    assert after.coverage_matrix == before.coverage_matrix


async def test_a_combination_is_asked_with_every_members_features(tmp_path):
    script = Script(two_each)
    _, _, record, _ = await execute(tmp_path, script)
    shown = script.calls[0][2]
    assert [t["target_id"] for t in shown["targets"]] == [*UNITS, "mcu_comb"]
    assert all(r["abstract"] for r in shown["results"])
    combined = [q for q in record["queries"] if q["combination_id"] == "mcu_comb"]
    # Its queries are shared among its members, and it sees what was already asked.
    assert {q["mcu_id"] for q in combined} == set(UNITS)
    assert shown["targets"][2]["queries_sent"]


@pytest.mark.parametrize(
    ("steps", "options", "status", "reason"),
    [
        ((), {"spare": 1}, "SKIPPED", "MODEL_CALLS_NEEDED_TO_FINISH"),
        ((), {"time_left": False}, "SKIPPED", "TIME_NEEDED_TO_FINISH"),
        ((SemanticOutputValidationError("x", None),) * 2, {}, "FAILED", "ANSWER_REFUSED_TWICE"),
        ((RuntimeError("model down"),), {}, "FAILED", "RuntimeError"),
        ((two_each,), {"respond": "fail"}, "RAN", None),
        ((two_each,), {"respond": "same"}, "RAN", None),
        ((two_each,), {"respond": "textless"}, "RAN", None),
    ],
)
async def test_a_round_that_adds_nothing_leaves_the_first_round_whole(
    tmp_path, steps, options, status, reason
):
    before, _, _, _ = await today(tmp_path)
    kinds = {
        "fail": {"fail_new": True},
        "same": {"same_again": True},
        "textless": {"new_text": False},
    }
    if "respond" in options:
        options = {"respond": live_index(**kinds[options["respond"]])}
    after, requests, record, _ = await execute(tmp_path / "on", Script(*steps), **options)
    assert (record["status"], record["reason"]) == (status, reason)
    if options.get("respond") is None or not record["added_sources"]:
        assert after.batches[: len(before.batches)] == before.batches
        assert after.fused_candidates == before.fused_candidates
    assert count(after) == count(before)
    assert after.budget_usage.provider_calls == len(requests)


async def test_a_wrong_target_list_gets_one_reask(tmp_path):
    def short(blocks):
        answer = two_each(blocks)
        return answer | {"targets": answer["targets"][:1]}

    script = Script(short, two_each)
    _, _, record, _ = await execute(tmp_path, script)
    assert record["status"] == "RAN" and record["model_calls"] == 2
    assert "previous answer was not accepted" in script.calls[1][1]
    assert "previous answer was not accepted" not in script.calls[0][1]


async def test_the_reask_also_leaves_the_calls_the_finish_needs(tmp_path):
    left = iter((2, 1))
    script = Script(SemanticOutputValidationError("x", None))
    _, _, record, _ = await execute(tmp_path, script, spare=lambda: next(left))
    assert record["reason"] == "NO_CALL_LEFT_FOR_THE_REASK" and len(script.calls) == 1


async def test_bad_items_are_dropped_and_named(tmp_path):
    def mixed(blocks):
        answer = two_each(blocks)
        answer["targets"][0] |= {
            "uncovered_feature_ids": ["feature_unknown"],
            "field_terms": [{"term": "invented phrase", "result_id": "R1"}],
            "queries": ["  ", "Unit1 THERMAL relay variant 0", NEW, NEW + " x", NEW + " y"],
        }
        return answer

    _, _, record, _ = await execute(tmp_path, Script(mixed), combinations=False)
    assert [d["reason"] for d in record["dropped"]] == [
        "UNKNOWN_FEATURE",
        "TERM_NOT_IN_RESULT",
        "BLANK_QUERY",
        "QUERY_REPEATED",
        "OVER_LIMIT",
    ]
    assert record["targets"][0]["queries"] == [NEW, NEW + " x"]


async def test_the_request_limit_serves_every_target_before_a_second_query(tmp_path):
    _, requests, record, _ = await execute(tmp_path, Script(two_each), requests=3)
    assert record["requests"] == 3 and len(record["queries_not_sent"]) == 3
    assert [str(r.url.params).count("bimetal") for r in requests[-3:]] == [1, 1, 1]
    sent = record["queries"][:3]
    assert {q["combination_id"] or q["mcu_id"] for q in sent} == {*UNITS, "mcu_comb"}


@pytest.mark.parametrize("requests", [0, 17, True])
def test_the_request_limit_is_bounded(requests):
    with pytest.raises(ValueError, match="within"):
        FollowUpLoop(Script(), combinations=(), max_requests=requests, calls_to_spare=lambda: 9)


def test_family_is_scholarly_by_default():
    loop = FollowUpLoop(Script(), combinations=(), max_requests=1, calls_to_spare=lambda: 9)
    assert loop.family is EvidenceFamily.SCHOLARLY and loop.providers == ("openalex",)


async def test_a_long_provider_cooldown_cannot_hold_the_run(tmp_path):
    waits: list[float] = []

    async def sleeper(seconds):
        waits.append(seconds)

    _, _, record, _ = await execute(
        tmp_path, Script(two_each), respond=live_index(cooldown=True), sleeper=sleeper
    )
    assert record["status"] == "RAN" and record["requests"] == 1
    assert record["provider_failures"] == []
    assert record["added_sources"] and max(waits) <= SEARCH_SECONDS
    # What was never sent is listed as that, not as a provider failure.
    assert len(record["queries_not_sent"]) == 5


async def test_the_whole_round_has_a_time_box_and_an_outer_stop_still_stops(tmp_path, monkeypatch):
    class Slow:
        async def run(self, spec, instruction, context):
            await asyncio.sleep(30)

    monkeypatch.setattr(follow_up, "ROUND_SECONDS", 0.05)
    after, _, record, _ = await execute(tmp_path / "box", Slow())
    assert (record["status"], record["reason"]) == ("FAILED", "TimeoutError")
    assert count(after) == record["documents_before"]
    monkeypatch.setattr(follow_up, "ROUND_SECONDS", 30)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            await execute(tmp_path / "outer", Slow())


async def test_a_query_sent_and_then_stopped_is_a_failure_not_unsent(tmp_path):
    """Three tries a query, as in a live run: two queries use up the four requests."""
    _, _, record, _ = await execute(
        tmp_path, Script(two_each), respond=live_index(fail_new=True), requests=4, attempts=3
    )
    assert record["requests"] == 4 and len(record["queries_not_sent"]) == 4
    assert [f.rsplit(":", 1)[-1] for f in record["provider_failures"]] == [
        "ProviderError",
        "STOPPED_AT_LIMIT",
    ]


async def test_the_model_sees_text_found_for_another_part(tmp_path):
    script = Script(two_each)
    before, _, _, _ = await today(tmp_path)
    unit = {c.mcu_id for b in before.batches for c in b.candidates}
    assert unit == set(UNITS)
    await execute(tmp_path / "on", script, respond=shared_index())
    shown = {t["target_id"]: t["result_ids"] for t in script.calls[0][2]["targets"]}
    assert shown[UNITS[1]] and set(shown[UNITS[1]]) <= set(shown[UNITS[0]])


def shared_index():
    """Unit 1 finds works on OpenAlex with text; unit 2 finds the same ones on Crossref."""

    def respond(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.host == "api.crossref.org":
            items = [
                {
                    "DOI": f"10.5555/s{n}",
                    "title": ["Shared"],
                    "type": "journal-article",
                    "published": {"date-parts": [[2020, 1, 2]]},
                    "URL": f"https://doi.org/10.5555/s{n}",
                    "score": 5.0,
                }
                for n in range(int(params["rows"]))
            ]
            return httpx.Response(200, json={"status": "ok", "message": {"items": items}})
        works = [
            {
                "id": f"https://openalex.org/W{n + 1}",
                "doi": f"http://dx.doi.org/10.5555/S{n}",
                "title": "Shared",
                "publication_date": "2020-01-02",
                "publication_year": 2020,
                "relevance_score": 1.0,
                "authorships": [],
                "abstract_inverted_index": index("a thermal relay senses heat"),
            }
            for n in range(int(params["per_page"]) if "unit1" in str(params) else 0)
        ]
        return httpx.Response(
            200, json={"meta": {"count": 9, "next_cursor": None}, "results": works}
        )

    return respond
