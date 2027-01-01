"""ADR-159 (Proposed): the same number of searches for every part, sent first. Offline."""

import itertools
import json
from datetime import date, timedelta

import httpx
import pytest

from novelty_harness.adjudication import gates
from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.errors import FailureCategory, provider_error
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.research.adaptive.guaranteed_share import (
    ShareRecord,
    guaranteed_order,
    planned_shares,
    share_record,
    share_rule,
)
from novelty_harness.research.adaptive.pipeline import ResearchResult
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V2
from novelty_harness.research.adaptive.stopping import StopReason
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.critique import bind_review
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanReview,
)
from novelty_harness.research.query_taxonomy import QueryFamily as Q
from novelty_harness.research.retrieval.models import RetrievalStrategy
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, stop_policy
from tests.integration.test_phase4_unit_round_robin import FIXED, REFERENCE_LIMITS
from tests.unit.providers.test_openalex import no_sleep

KINDS = (Q.DIRECT_CANONICAL, Q.FUNCTIONAL, Q.MECHANISM, Q.SYNONYM_ACRONYM, Q.RELATIONSHIP)


def make_plan(per_part, combinations=()) -> ResearchPlan:
    """``per_part`` queries for p1, p2, …; ``combinations`` as (id, number of queries)."""
    parts = tuple(f"mcu_p{n}" for n in range(1, len(per_part) + 1))

    def intent(query_id, part, family, combination=None):
        return SearchIntent(
            query_id=query_id,
            mcu_id=part,
            evidence_family=EvidenceFamily.SCHOLARLY,
            query_family=family,
            text=f"{query_id} thermal relay",
            rationale="Screen it",
            concepts=("thermal relay",),
            combination_id=combination,
        )

    plan = ResearchPlan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        mcu_ids=parts,
        combination_ids=tuple(c for c, _ in combinations),
        family_assessments=tuple(
            EvidenceFamilyAssessment(
                mcu_id=p,
                evidence_family=EvidenceFamily.SCHOLARLY,
                applicability=FamilyApplicability.APPLICABLE,
                rationale="Plausible",
            )
            for p in parts
        ),
        intents=(
            # A combination's queries are filed under a member part, here ahead of its own.
            *(
                intent(f"qry_{c}_{i}", parts[0], Q.COMBINATION, c)
                for c, count in combinations
                for i in range(count)
            ),
            *(
                intent(f"qry_p{n}_{i}", p, KINDS[i % len(KINDS)])
                for n, (p, count) in enumerate(zip(parts, per_part, strict=True), 1)
                for i in range(count)
            ),
        ),
    )
    review = SearchPlanReview(
        review_id="review_share",
        plan_hash=plan.content_hash(),
        status="PASS",
        issues=(),
        critic_prompt_version="fixture",
    )
    return bind_review(plan, review)


async def search(
    folder,
    plan,
    *,
    k=2,
    requests=24,
    documents=36,
    attempts=3,
    empty=(),
    down=(),
    fail_first=(),
    titles_only=(),
    needs_text=False,
    first="openalex",
):
    """``empty``, ``down`` and ``fail_first`` hold (source, query or ""); the last one
    answers 503 to the first try of each query only."""
    sent: list[tuple[str, str, int]] = []
    tried: set[tuple[str, str]] = set()
    serial, ticks = itertools.count(1), itertools.count()

    def respond(request: httpx.Request) -> httpx.Response:
        text = str(request.url.params)
        query = next((q.query_id for q in plan.intents if q.query_id in text), "?")
        source = "crossref" if request.url.host == "api.crossref.org" else "openalex"
        size = int(request.url.params["rows" if source == "crossref" else "per_page"])
        if "search.semantic" in request.url.params:
            query = "meaning"
        sent.append((source, query, size))

        def chosen(rule) -> bool:
            return (source, query) in rule or (source, "") in rule

        again = (source, query) in tried
        tried.add((source, query))
        if chosen(down) or (chosen(fail_first) and not again):
            return httpx.Response(503)
        if chosen(empty):
            size = 0
        if source == "crossref":
            items = [
                {
                    "DOI": f"10.5555/x{next(serial)}",
                    "title": ["Prior work"],
                    "type": "journal-article",
                    "published": {"date-parts": [[2020, 1, 2]]},
                    "URL": "https://doi.org/10.5555/x",
                    "score": 5.0,
                    "abstract": "<jats:p>A relay opens the gate.</jats:p>",
                }
                for _ in range(size)
            ]
            return httpx.Response(200, json={"status": "ok", "message": {"items": items}})
        works = [
            {
                "id": f"https://openalex.org/W{next(serial)}",
                "title": "Prior work",
                "publication_date": "2020-01-02",
                "publication_year": 2020,
                "relevance_score": 10.0,
                "authorships": [],
            }
            | ({} if chosen(titles_only) else {"abstract_inverted_index": {"Relay": [0]}})
            for _ in range(size)
        ]
        return httpx.Response(
            200, json={"meta": {"count": 500, "next_cursor": None}, "results": works}
        )

    base = make_fixture().graph.mcus[0]
    limits = REFERENCE_LIMITS.model_copy(
        update={"max_provider_calls": requests, "max_retrieved_documents": documents}
    )
    sink = InMemoryTraceSink()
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
        result = await Phase4ResearchComponents(
            registry,
            CoveragePolicy.standard(),
            limits,
            stop_policy(),
            initial_scheduling=UNIT_ROUND_ROBIN_V2,
            initial_page_floor=3,
            first_source=first,
            first_source_needs_text=needs_text,
            guaranteed_searches=k,
        ).execute(
            assessment=assessment(),
            mcus=[base.model_copy(update={"mcu_id": p}) for p in plan.mcu_ids],
            plan=plan,
            trace_sink=sink,
            writer=RunArtifactWriter(folder),
            clock=lambda: FIXED,
        )
    files = list(folder.rglob("guaranteed_share.json"))
    if k is None:
        assert files == [] and not any("SHARE" in e.reason_code for e in sink.events)
        return result, None, sent
    record = ShareRecord.model_validate_json(files[0].read_text())
    # A later reader gets the same record from what the run sealed, after a round trip.
    sealed = ResearchResult.model_validate_json(result.model_dump_json())
    again = share_record(
        share=sealed.equal_share,
        plan=ResearchPlan.model_validate_json(plan.model_dump_json()),
        batches=sealed.batches,
        request_events=sealed.request_events,
        usage=sealed.budget_usage,
        limits=limits,
    )
    assert again == record
    for s in (s for t in record.targets for s in t.guaranteed):
        sizes = [size for _, query, size in sent if query == s.query_id]
        assert s.results_asked in sizes if sizes else s.results_asked is None
        assert s.results_kept <= (s.results_asked or 0)
    assert "guarant" not in json.dumps(result.model_dump(mode="json")["equal_share"])
    assert result.budget_usage.provider_calls == len(sent) <= requests
    return result, record, sent


def by_id(record):
    return {t.target_id: t for t in record.targets}


def states(target):
    return [s.state for s in target.guaranteed]


def asked(sent):
    return [(source, query) for source, query, _ in sent]


@pytest.mark.parametrize(
    "parts, each, documents", [(5, 10, 36), (5, 2, 36), (5, 2, 500), (8, 3, 500), (8, 2, 36)]
)
async def test_the_record_is_complete_where_the_run_says_budget_stopped(
    tmp_path, parts, each, documents
) -> None:
    result, record, sent = await search(tmp_path, make_plan([each] * parts), documents=documents)
    turns = [f"qry_p{n}_{i}" for i in range(2) for n in range(1, parts + 1)]
    assert asked(sent)[: 2 * parts] == [("openalex", q) for q in turns]
    assert record.fits and len(record.targets) == parts
    for target in record.targets:
        assert states(target) == ["ANSWERED", "ANSWERED"]
        assert not target.cut_short and not target.nothing_found
        assert target.extras.sent + target.extras.not_run == each - 2
    # Today's mark still says cut short, and it still decides: no verdict reads the record.
    assert any(s.reason == StopReason.BUDGET_STOPPED for s in result.stop_assessments)
    assert record.later_steps.not_run


def test_no_gate_knows_the_record() -> None:
    assert "share" not in open(gates.__file__, encoding="utf-8").read()


async def test_the_documents_are_shared_among_the_guaranteed_searches_alone(tmp_path) -> None:
    _, record, sent = await search(tmp_path, make_plan([4] * 8))
    assert [size for _, _, size in sent] == [2] * 12 + [3] * 4  # no floor of 3: 16 searches run
    assert all(t.extras.not_run == 2 and not t.cut_short for t in record.targets)


async def test_a_combination_gets_one_search_after_the_parts(tmp_path) -> None:
    plan = make_plan([3, 3], [("combo_a", 2), ("combo_b", 0)])
    _, record, sent = await search(tmp_path, plan, documents=500)
    assert [q for _, q in asked(sent)][:5] == [
        *("qry_p1_0", "qry_p2_0", "qry_p1_1", "qry_p2_1"),
        "qry_combo_a_0",
    ]
    rows = by_id(record)
    assert [s.query_id for s in rows["mcu_p1"].guaranteed] == ["qry_p1_0", "qry_p1_1"]
    assert states(rows["combo_a"]) == ["ANSWERED"] and not rows["combo_a"].cut_short
    assert rows["combo_a"].extras.sent == 1
    # The planner wrote none for this one, so its search is cut short.
    assert rows["combo_b"].guaranteed == () and rows["combo_b"].cut_short
    assert not rows["combo_b"].nothing_found


async def test_a_part_with_too_few_queries_is_cut_short(tmp_path) -> None:
    _, record, _ = await search(tmp_path, make_plan([1, 2]))
    assert [t.cut_short for t in record.targets] == [True, False]


async def test_a_query_answered_on_its_retry_is_answered(tmp_path) -> None:
    result, record, sent = await search(
        tmp_path, make_plan([2] * 5), fail_first=[("openalex", "qry_p3_0")]
    )
    assert asked(sent).count(("openalex", "qry_p3_0")) == 2
    assert states(by_id(record)["mcu_p3"]) == ["ANSWERED", "ANSWERED"]
    assert not any(t.cut_short for t in record.targets)
    # Today's run-wide list keeps the repaired failure.
    assert any("failed attempts" in f for s in result.branch_states for f in s.access_failures)


async def test_a_target_with_only_empty_answers(tmp_path) -> None:
    none = [(s, f"qry_p2_{i}") for s in ("openalex", "crossref") for i in range(2)]
    _, record, sent = await search(tmp_path, make_plan([2] * 5), empty=none)
    row = by_id(record)["mcu_p2"]
    assert states(row) == ["EMPTY", "EMPTY"]
    assert row.nothing_found and not row.cut_short
    assert {("crossref", "qry_p2_0"), ("crossref", "qry_p2_1")} <= set(asked(sent))
    assert not any(t.nothing_found for t in record.targets if t is not row)


async def test_a_second_source_replaces_an_empty_answer_at_once(tmp_path) -> None:
    _, record, sent = await search(
        tmp_path, make_plan([2] * 3), empty=[("openalex", "qry_p1_0"), ("openalex", "qry_p2_1")]
    )
    assert asked(sent)[:2] == [("openalex", "qry_p1_0"), ("crossref", "qry_p1_0")]
    # Part 2 has a result already, so its empty answer stands and costs nothing.
    assert ("crossref", "qry_p2_1") not in asked(sent)
    assert states(by_id(record)["mcu_p1"]) == ["ANSWERED", "ANSWERED"]
    assert states(by_id(record)["mcu_p2"]) == ["ANSWERED", "EMPTY"]


async def test_no_retry_or_second_source_takes_another_targets_first_search(tmp_path) -> None:
    """Every second try of one source is needed; only four requests may pay for them."""
    plan = make_plan([2] * 8)
    _, record, sent = await search(
        tmp_path, plan, requests=20, documents=500, fail_first=[("openalex", "")]
    )
    guaranteed = guaranteed_order(planned_shares(plan, record.rule))
    assert record.fits and {q for _, q in asked(sent)} == set(guaranteed)
    assert len(sent) == 20
    assert not any(s.state == "NOT_SENT" for t in record.targets for s in t.guaranteed)


@pytest.mark.parametrize("parts", [3, 5, 8])
async def test_an_outage_moves_the_share_to_the_other_source(tmp_path, parts) -> None:
    result, record, sent = await search(tmp_path, make_plan([2] * parts), down=[("openalex", "")])
    assert {c.mcu_id for b in result.batches for c in b.candidates} == {
        f"mcu_p{n}" for n in range(1, parts + 1)
    }
    # One retry, then the other source, twice: that is what the four requests pay for.
    assert asked(sent)[:7] == [
        *[("openalex", "qry_p1_0")] * 2,
        ("crossref", "qry_p1_0"),
        *[("openalex", "qry_p2_0")] * 2,
        ("crossref", "qry_p2_0"),
        ("crossref", "qry_p3_0"),
    ]
    lost = [s for t in record.targets for s in t.guaranteed if s.state != "ANSWERED"]
    assert lost == []


async def test_both_sources_down_is_a_failure_and_no_empty_answer(tmp_path) -> None:
    result, record, _ = await search(
        tmp_path, make_plan([2] * 5), down=[("openalex", ""), ("crossref", "")]
    )
    rows = [s for t in record.targets for s in t.guaranteed]
    assert {s.state for s in rows} == {"FAILED"} and all(s.sent for s in rows)
    assert all(t.cut_short and not t.nothing_found for t in record.targets)
    # A retry refused to keep the others safe still names the source's own failure.
    for state in result.branch_states:
        assert "openalex:SERVER_FAILURE" in state.access_failures or (
            "crossref:SERVER_FAILURE" in state.access_failures
        )
    assert not any("UNKNOWN" in f for s in result.branch_states for f in s.access_failures)


async def test_a_search_lost_during_the_share_is_repaired_right_after_it(tmp_path) -> None:
    lost = [("openalex", f"qry_p{n}_0") for n in (1, 3, 5)]
    _, record, sent = await search(tmp_path, make_plan([2] * 5), down=lost)
    first = asked(sent)
    assert first.count(("openalex", "qry_p5_0")) == 1  # nothing kept back was left for it
    assert first[14] == ("crossref", "qry_p5_0")  # after 10 searches and the four kept back
    assert not any(t.cut_short for t in record.targets)


@pytest.mark.parametrize(
    "limits, reason", [({"requests": 7}, "REQUESTS"), ({"documents": 7}, "DOCUMENTS")]
)
async def test_a_share_that_does_not_fit_is_said_and_the_run_goes_on(
    tmp_path, limits, reason
) -> None:
    result, record, sent = await search(tmp_path, make_plan([2] * 5), **limits)
    assert not record.fits and len(sent) == 7 and result.batches
    missing = [s for t in record.targets for s in t.guaranteed if s.state == "NOT_SENT"]
    assert len(missing) == 3 and {s.not_sent_reason for s in missing} == {reason}
    assert [t.cut_short for t in record.targets] == [False, False, True, True, True]


async def test_the_requests_kept_back_count_for_the_fit(tmp_path) -> None:
    _, tight, _ = await search(tmp_path / "a", make_plan([2] * 8), requests=20)
    _, short, _ = await search(tmp_path / "b", make_plan([2] * 8), requests=19)
    assert tight.fits and not short.fits
    assert not any(t.cut_short for t in short.targets)


async def test_titles_alone_are_repaired_after_the_share(tmp_path) -> None:
    _, record, sent = await search(
        tmp_path,
        make_plan([3] * 3),
        documents=200,
        needs_text=True,
        titles_only=[("openalex", f"qry_p2_{i}") for i in range(3)],
    )
    order = asked(sent)
    assert order[6] == ("crossref", "qry_p2_0")
    assert states(by_id(record)["mcu_p2"]) == ["ANSWERED", "ANSWERED"]


async def test_without_the_setting_nothing_is_written_or_sealed(tmp_path) -> None:
    plan = make_plan([3] * 3)
    off, _, _ = await search(tmp_path / "off", plan, k=None)
    assert "equal_share" not in off.model_dump()
    assert "equal_share" not in json.loads(off.model_dump_json())
    on, record, _ = await search(tmp_path / "on", plan, k=3)
    (kinds,) = json.loads(on.model_dump_json())["equal_share"]["rule"]["part"]
    assert (kinds["kind"], kinds["searches"]) == ("WORDS", 3)
    assert all(t.required == 3 and not t.cut_short for t in record.targets)


async def test_a_search_that_could_read_one_result_says_so(tmp_path) -> None:
    _, record, sent = await search(tmp_path, make_plan([2] * 8), documents=17)
    assert record.fits and all(not t.cut_short for t in record.targets)
    allowed = [s.results_asked for t in record.targets for s in t.guaranteed]
    assert sorted(allowed) == sorted(size for _, query, size in sent if query != "meaning")
    assert min(allowed) == 1
    assert all(s.results_kept == s.results_asked for t in record.targets for s in t.guaranteed)


async def test_the_depth_is_that_of_the_answer_not_of_a_failed_or_empty_try(tmp_path) -> None:
    _, record, sent = await search(
        tmp_path,
        make_plan([2] * 3),
        empty=[("openalex", "qry_p1_0"), ("openalex", "qry_p1_1")],
        down=[("openalex", "qry_p2_0"), ("crossref", "qry_p2_0")],
    )
    of = {s.query_id: s for t in record.targets for s in t.guaranteed}
    size = {(source, query): n for source, query, n in sent}
    assert of["qry_p1_0"].state == "ANSWERED"
    assert of["qry_p1_0"].results_asked == size["crossref", "qry_p1_0"]
    assert of["qry_p2_0"].state == "FAILED" and of["qry_p2_0"].results_kept == 0
    assert of["qry_p2_0"].results_asked == min(n for _, query, n in sent if query == "qry_p2_0")


async def test_two_runs_are_the_same(tmp_path) -> None:
    plan = make_plan([4] * 4, [("combo_a", 1)])
    runs = [await search(tmp_path / n, plan, fail_first=[("openalex", "")]) for n in "ab"]
    assert runs[0][1:] == runs[1][1:]


async def test_it_needs_a_first_source_and_two_to_four_searches(tmp_path) -> None:
    with pytest.raises(ValueError, match="first source"):
        await search(tmp_path, make_plan([2]), first=None)
    for k in (0, 1, 5, True):
        with pytest.raises(ValueError, match="2 to 4"):
            share_rule(k, "openalex", {})


def test_queries_no_source_serves_are_no_part_of_the_share() -> None:
    plan = make_plan([2])
    rule = share_rule(2, "openalex", {EvidenceFamily.PATENT: ("x",), EvidenceFamily.PRODUCT: ()})
    assert rule.searched_families == (EvidenceFamily.PATENT,)
    assert planned_shares(plan, rule)[0].guaranteed == ()


async def test_a_part_without_a_result_keeps_its_place_among_the_documents(tmp_path) -> None:
    """Five empty answers, four requests kept back: the fifth part is served after the share,
    although the other searches could have taken every document."""
    empty = [("openalex", f"qry_p{n}_{i}") for n in range(1, 6) for i in range(2)]
    result, record, sent = await search(tmp_path, make_plan([2] * 8), empty=empty)
    assert {c.mcu_id for b in result.batches for c in b.candidates} == set(record_ids(record))
    assert asked(sent)[20] == ("crossref", "qry_p5_0")
    # Its second empty search has nothing left to repair: one answer was missing, not two.
    assert ("crossref", "qry_p5_1") not in asked(sent)
    assert not any(t.nothing_found for t in record.targets)


def record_ids(record):
    return [t.target_id for t in record.targets]


async def test_a_refused_retry_is_no_budget_stop_in_the_request_events(tmp_path) -> None:
    lost = [("openalex", f"qry_p{n}_0") for n in (1, 3, 5)]
    result, _, _ = await search(tmp_path, make_plan([2] * 5), down=lost)
    (event,) = [e for e in result.request_events if e.compiled_query.query_id == "qry_p5_0"][:1]
    assert event.failure_code == "SERVER_FAILURE" and len(event.attempts) == 1
    state = next(s for s in result.branch_states if s.mcu_id == "mcu_p5")
    assert "openalex:SERVER_FAILURE" in state.access_failures


async def test_a_later_step_lost_at_the_last_request_counts_as_failed(tmp_path) -> None:
    for requests in (11, 12):
        _, record, sent = await search(
            tmp_path / str(requests),
            make_plan([2] * 5),
            requests=requests,
            documents=500,
            down=[("openalex", "meaning")],
        )
        assert {q for _, q in asked(sent)[10:]} == {"meaning"}
        assert (record.later_steps.sent, record.later_steps.failed) == (1, 1)


async def test_incomplete_extras_and_later_steps_count_as_failed(tmp_path, monkeypatch) -> None:
    for cls in (OpenAlexRetrievalProvider, CrossrefRetrievalProvider):
        whole = cls.retrieve

        async def partly(self, *args, whole=whole, **kwargs):
            return (await whole(self, *args, **kwargs)).model_copy(update={"complete": False})

        monkeypatch.setattr(cls, "retrieve", partly)
    _, record, _ = await search(tmp_path, make_plan([3] * 2), documents=500)
    for target in record.targets:
        assert {s.state for s in target.guaranteed} == {"INCOMPLETE"}
        assert target.extras.sent == target.extras.failed > 0
    assert record.later_steps.sent == record.later_steps.failed > 0


async def test_a_query_no_source_takes_is_not_blamed_on_a_limit(tmp_path, monkeypatch) -> None:
    for cls in (OpenAlexRetrievalProvider, CrossrefRetrievalProvider):
        real = cls.text_retrieve

        async def refuse(self, *, intent, real=real, **options):
            if intent.query_id == "qry_p3_1":
                raise provider_error(
                    self.name, FailureCategory.CAPABILITY_MISMATCH, "cannot", intent.query_id
                )
            return await real(self, intent=intent, **options)

        monkeypatch.setattr(cls, "text_retrieve", refuse)
    _, record, _ = await search(tmp_path, make_plan([2] * 5))  # all 36 documents get used
    row = by_id(record)["mcu_p3"].guaranteed[1]
    assert (row.state, row.not_sent_reason) == ("NOT_SENT", "NOT_ACCEPTED")


async def test_an_ordinary_query_naming_a_combination_stays_with_its_part(tmp_path) -> None:
    plan = make_plan([3], [("combo_a", 1)])
    intents = tuple(
        q.model_copy(update={"combination_id": "combo_a"}) if q.query_id == "qry_p1_0" else q
        for q in plan.intents
    )
    shares = planned_shares(
        plan.model_copy(update={"intents": intents}),
        share_rule(2, "openalex", {EvidenceFamily.SCHOLARLY: ("openalex",)}),
    )
    assert [s.guaranteed for s in shares] == [("qry_p1_0", "qry_p1_1"), ("qry_combo_a_0",)]


async def test_what_counts_as_the_answer_of_a_search(tmp_path) -> None:
    plan = make_plan([2])
    result, _, _ = await search(tmp_path, plan)
    query = "qry_p1_0"
    own = next(b for b in result.batches if b.compiled_queries[0].query_id == query)
    rest = [b for b in result.batches if b.compiled_queries[0].query_id != query]
    events = [e for e in result.request_events if e.compiled_query.query_id == query]
    others = [e for e in result.request_events if e.compiled_query.query_id != query]

    def first(*batches, events=tuple(events)):
        target = share_record(
            share=result.equal_share,
            plan=plan,
            batches=[*rest, *batches],
            request_events=[*others, *events],
            usage=result.budget_usage,
            limits=REFERENCE_LIMITS,
        ).targets[0]
        return target, target.guaranteed[0]

    def state(*batches, events=tuple(events)) -> str:
        return first(*batches, events=events)[1].state

    empty = own.model_copy(update={"candidates": ()})
    partial = own.model_copy(update={"complete": False})
    elsewhere = {"provider_name": "crossref"}
    assert (state(own), state(empty), state(partial), state()) == (
        *("ANSWERED", "EMPTY", "INCOMPLETE", "FAILED"),
    )
    # Only the first answer of a source counts; what follows is a further page.
    assert state(empty, own) == "EMPTY" and state(partial, own) == "INCOMPLETE"
    # One good answer of any source is enough, whatever the other one said.
    assert state(own, empty.model_copy(update=elsewhere)) == "ANSWERED"
    assert state(empty, own.model_copy(update=elsewhere)) == "ANSWERED"
    assert state(partial, own.model_copy(update=elsewhere)) == "ANSWERED"
    # A whole answer without results never hides the results of an incomplete one.
    for answers in ((empty, partial), (partial, empty)):
        a, b = answers[0], answers[1].model_copy(update=elsewhere)
        _, found = first(a, b)
        assert (found.state, found.results_kept) == ("INCOMPLETE", len(own.candidates))
    nothing = partial.model_copy(update={"candidates": ()})
    assert state(nothing) == "INCOMPLETE" and first(nothing)[0].cut_short
    assert state(nothing, empty.model_copy(update=elsewhere)) == "EMPTY"
    # Nor does a target found nothing where another of its searches kept something.
    empties = [b.model_copy(update={"candidates": ()}) for b in rest]
    for other, found_nothing in ((partial, False), (nothing, True)):
        target = share_record(
            share=result.equal_share,
            plan=plan,
            batches=[*empties, other],
            request_events=result.request_events,
            usage=result.budget_usage,
            limits=REFERENCE_LIMITS,
        ).targets[0]
        assert (target.cut_short, target.nothing_found) == (True, found_nothing)
    # A search by meaning made from the same query is a later step.
    meaning = own.model_copy(update={"strategy": RetrievalStrategy.SEMANTIC})
    compiled = events[0].compiled_query
    sent = events[0].model_copy(
        update={
            "compiled_query": compiled.model_copy(
                update={"params": {**compiled.params, "search.semantic": "x"}}
            )
        }
    )
    assert state(meaning) == "FAILED" and state(meaning, events=(sent,)) == "NOT_SENT"


async def test_a_part_without_a_result_is_repaired_before_titles_alone(tmp_path) -> None:
    """One request is left after the share: it goes to the part that has nothing."""
    empty = [("openalex", f"qry_p{n}_{i}") for n in range(2, 7) for i in range(2)]
    result, record, sent = await search(
        tmp_path,
        make_plan([2] * 8),
        requests=21,
        needs_text=True,
        empty=empty,
        titles_only=[("openalex", "qry_p1_0"), ("openalex", "qry_p1_1")],
    )
    assert record.fits and asked(sent)[20] == ("crossref", "qry_p6_0")
    assert {c.mcu_id for b in result.batches for c in b.candidates} == set(record_ids(record))


async def test_a_refusal_of_one_source_alone_is_not_the_reason(tmp_path, monkeypatch) -> None:
    """The other source was never asked, because the requests were used up."""
    real = OpenAlexRetrievalProvider.text_retrieve

    async def refuse(self, *, intent, **options):
        if intent.query_id == "qry_p8_1":
            raise provider_error(
                self.name, FailureCategory.CAPABILITY_MISMATCH, "cannot", intent.query_id
            )
        return await real(self, intent=intent, **options)

    monkeypatch.setattr(OpenAlexRetrievalProvider, "text_retrieve", refuse)
    for requests, state in ((15, ("NOT_SENT", "REQUESTS")), (24, ("ANSWERED", None))):
        result, record, _ = await search(
            tmp_path / str(requests), make_plan([2] * 8), requests=requests, documents=500
        )
        last = record.targets[7].guaranteed[1]
        assert (last.state, last.not_sent_reason) == state
        assert result.equal_share.not_accepted == ()
