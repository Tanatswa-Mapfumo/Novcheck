"""ADR-152 (Proposed): one patent search step beside the paper search, ``patent-step-v1``.

It runs after the paper search and sends the queries already written for papers to the
patent source: the first query of every part before the second of any. At most one patent
a part goes on to be compared.

What it must never do is make a finding of novelty firmer. So:

- when no patent is found, the research result handed on is the very object it was given;
- it never touches the coverage entries: the patent entry stays "no provider", because a
  few searches of titles and abstracts are not coverage;
- a search that fails, is refused or runs out of time stops the step, keeps the patents
  already found, and leaves ``complete`` false in ``phase4/patents.json``.

Nothing here raises.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Final, Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel, utc_now
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCU
from novelty_harness.ports.retrieval_audit import BudgetExhausted, RetrievalRequestEvent
from novelty_harness.providers.epo_ops import EpoOpsProvider, has_fewer_words
from novelty_harness.providers.errors import FailureCategory, ProviderError
from novelty_harness.research.adaptive.pipeline import ResearchResult
from novelty_harness.research.expansion.chronology import assess_temporal, capture_chronology
from novelty_harness.research.fusion.clustering import cluster_candidates, rekey_lists
from novelty_harness.research.fusion.rrf import RRF_K, reciprocal_rank_fusion
from novelty_harness.research.models import ResearchPlan, SearchIntent
from novelty_harness.research.retrieval.executor import strategy_for
from novelty_harness.research.retrieval.models import RetrievalBatch, RetrievalCandidate
from novelty_harness.research.source_guard import SourceGuard
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.budgets.controller import BudgetUsage
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.tracing.hashing import canonical_hash

RULE: Final = "patent-step-v1"
RECORD_PATH: Final = "phase4/patents.json"
MAX_REQUESTS: Final = 16  # its own, the access token's request included
STEP_SECONDS: Final = 240.0
# After one of these the service will refuse the next query too.
_FINAL_FAILURES: Final = frozenset(
    {
        FailureCategory.RATE_LIMITED,
        FailureCategory.AUTHENTICATION_FAILURE,
        FailureCategory.AUTHORIZATION_FAILURE,
    }
)
Words = Literal["all", "fewer"]


class PatentQuery(ContractModel):
    """One query sent for one part, and what came of it."""

    model_config = ConfigDict(frozen=True)
    part: str
    query_id: str
    from_query_id: str
    text: str
    words: Words
    outcome: Literal["ANSWERED", "FAILED", "STOPPED"]
    failure: str | None = None
    patents: int = Field(default=0, ge=0)


class PatentPart(ContractModel):
    model_config = ConfigDict(frozen=True)
    part: str
    searched: bool
    families_found: int = Field(ge=0)
    compared_family: str | None = None
    compared_patent: str | None = None  # the publication handed on
    published: str | None = None
    found_as: str | None = None  # the family's publication this part's own query returned
    families_not_compared: tuple[str, ...] = ()


class PatentRecord(ContractModel):
    """``phase4/patents.json``."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["patent-step-v1"] = "patent-step-v1"
    status: Literal["RAN", "SKIPPED", "FAILED"]
    # True only when every part had a first search that was answered and nothing stopped
    # the step. It never means that patents are covered.
    complete: bool = False
    reason: str | None = None
    max_requests: int = MAX_REQUESTS
    requests: int = Field(default=0, ge=0)
    queries: tuple[PatentQuery, ...] = ()
    parts: tuple[PatentPart, ...] = ()
    queries_not_searchable: tuple[str, ...] = ()
    excluded_families: tuple[str, ...] = ()
    families_without_usable_text: tuple[str, ...] = ()
    limits: tuple[str, ...] = (
        "Titles and abstracts only, and only those in English; no claims, no full text",
        "At most one patent a part is compared; the others found are listed, not compared",
        "A few searches, not coverage: that nothing was found says nothing about patents",
    )


def _published(candidate: RetrievalCandidate) -> date | None:
    value = candidate.raw_metadata.get("patent_publication_date")
    return date.fromisoformat(value) if isinstance(value, str) else None


class _State:
    def __init__(self) -> None:
        self.requests = 0
        self.reason: str | None = None
        self.queries: list[PatentQuery] = []
        self.unsearchable: list[str] = []
        # Every answered search, with the part it was for.
        self.answers: list[tuple[str, RetrievalBatch]] = []


def limits_after_patents(
    limits: BudgetLimits, before: BudgetUsage, after: BudgetUsage
) -> BudgetLimits:
    """The paper search's limits plus what the patent step used, so that the room left for a
    Phase 7 request is exactly the paper search's."""
    requests = after.provider_calls - before.provider_calls
    returned = after.retrieved_documents - before.retrieved_documents
    calls, documents = limits.max_provider_calls, limits.max_retrieved_documents
    return limits.model_copy(
        update={
            "max_provider_calls": None if calls is None else calls + requests,
            "max_retrieved_documents": None if documents is None else documents + returned,
        }
    )


class PatentStep:
    """One patent search step (reference profile, opt-in)."""

    def __init__(
        self,
        provider: EpoOpsProvider,
        *,
        max_requests: int,
        guard: SourceGuard | None = None,
        time_to_spare: Callable[[], bool] = lambda: True,
    ) -> None:
        if type(max_requests) is not int or not 1 <= max_requests <= MAX_REQUESTS:
            raise ValueError(f"patent search requests must be within 1..{MAX_REQUESTS}")
        self.provider, self.max_requests = provider, max_requests
        self.guard, self.time_to_spare = guard, time_to_spare

    async def run(
        self,
        *,
        assessment_id: AssessmentId,
        first: ResearchResult,
        mcus: Sequence[MCU],
        plan: ResearchPlan,
        writer: RunArtifactWriter,
        clock: Callable[[], datetime] = utc_now,
    ) -> ResearchResult:
        """``first`` itself when no patent is handed on."""
        state, started = _State(), clock()
        parts = tuple(str(m.mcu_id) for m in mcus)
        offset = len(self.provider.retrieval_request_events())
        result = first
        if not self.time_to_spare():
            record = PatentRecord(status="SKIPPED", reason="TIME_NEEDED_TO_FINISH")
        else:
            try:
                queries = self._queries(state, parts, plan)
                await self._search(state, queries, plan.as_of)
                result, record = self._hand_on(state, first, parts, plan.as_of)
            except Exception as error:  # noqa: BLE001 - the step must never stop the run
                result = first
                record = PatentRecord(
                    status="FAILED",
                    reason=type(error).__name__,
                    requests=state.requests,
                    queries=tuple(state.queries),
                )
        record = record.model_copy(update={"max_requests": self.max_requests})
        if result is not first:
            # Used, and allowed on top (research_phase4): the room left stays the same.
            events: tuple[RetrievalRequestEvent, ...] = self.provider.retrieval_request_events()
            usage = first.budget_usage
            result = result.model_copy(
                update={
                    "request_events": (*first.request_events, *events[offset:]),
                    "budget_usage": usage.model_copy(
                        update={
                            "provider_calls": usage.provider_calls + state.requests,
                            "retrieved_documents": usage.retrieved_documents
                            + sum(len(b.candidates) for _, b in state.answers),
                            "elapsed_seconds": usage.elapsed_seconds
                            + max(0.0, (clock() - started).total_seconds()),
                        }
                    ),
                }
            )
        writer.write_json(assessment_id, RECORD_PATH, record)
        return result

    def _queries(
        self,
        state: _State,
        parts: Sequence[str],
        plan: ResearchPlan,
    ) -> dict[str, list[SearchIntent]]:
        """Each part's queries in the order they are sent: those written for patents, if
        any, then those for papers; a part's own before those for a combination. One the source
        cannot search is left out here, so that it does not use up its part's turn."""
        wanted = (EvidenceFamily.PATENT, EvidenceFamily.SCHOLARLY)
        rows = [
            ((i.combination_id is not None, wanted.index(i.evidence_family)), i)
            for i in plan.intents
            if i.evidence_family in wanted and i.mcu_id in parts
        ]
        for _, intent in rows:
            try:
                self.provider.compiler.compile(_for_patents(intent), as_of=plan.as_of)
            except ProviderError:
                state.unsearchable.append(intent.query_id)
        rows = [row for row in rows if row[1].query_id not in state.unsearchable]
        rows.sort(key=lambda row: row[0])  # stable
        return {part: [i for _, i in rows if i.mcu_id == part] for part in parts}

    async def _search(
        self, state: _State, queries: dict[str, list[SearchIntent]], as_of: date
    ) -> None:
        provider = self.provider

        def count() -> None:
            if state.requests >= self.max_requests:
                raise BudgetExhausted("Patent request limit reached")
            state.requests += 1

        ends = time.monotonic() + STEP_SECONDS
        provider.set_request_guard(count)
        provider.set_time_limit(lambda: ends - time.monotonic())
        sent: set[tuple[str, str]] = set()
        try:
            async with asyncio.timeout(STEP_SECONDS + 5):
                for turn in range(max((len(rows) for rows in queries.values()), default=0)):
                    for words in ("all", "fewer"):
                        for part, rows in queries.items():
                            if turn >= len(rows) or (
                                words == "fewer"
                                and (
                                    not has_fewer_words(rows[turn].text)
                                    or self._usable(state, part, as_of)
                                )
                            ):
                                continue
                            await self._send(state, part, rows[turn], words, as_of, sent)
                            if state.reason is not None:
                                return
        except TimeoutError:
            state.reason = "TIME_LIMIT"
        finally:
            provider.words = "all, then fewer"
            provider.set_request_guard(None)
            provider.set_time_limit(None)

    async def _send(
        self,
        state: _State,
        part: str,
        source: SearchIntent,
        words: Words,
        as_of: date,
        sent: set[tuple[str, str]],
    ) -> None:
        provider = self.provider
        intent = _for_patents(source)
        provider.words = words
        compiled = provider.compiler.compile(intent, as_of=as_of)
        key = (part, f"{words}:{compiled.params['q']}")
        if key in sent:  # two of the part's queries with the same six words
            return
        sent.add(key)
        before = state.requests
        outcome: Literal["ANSWERED", "FAILED", "STOPPED"] = "ANSWERED"
        failure: str | None = None
        found = 0
        try:
            raw = await provider.retrieve(intent=intent, strategy=strategy_for(intent), as_of=as_of)
            batch = RetrievalBatch.model_validate(raw.model_dump())
            found = len(batch.candidates)
            state.answers.append((part, batch))
        except BudgetExhausted:  # the step's own time or request limit
            outcome, failure = "STOPPED", "LIMIT_REACHED"
            state.reason = "REQUEST_LIMIT" if state.requests >= self.max_requests else "TIME_LIMIT"
            if state.requests == before:
                return  # never sent
        except ProviderError as error:
            outcome, failure = "FAILED", error.failure.category.value
            if error.failure.category in _FINAL_FAILURES:
                state.reason = failure
        except asyncio.CancelledError:
            state.queries.append(_row(part, intent, source, words, "STOPPED", "TIME_LIMIT", 0))
            raise
        except Exception as error:  # noqa: BLE001 - one query, not the step
            outcome, failure = "FAILED", type(error).__name__
        state.queries.append(_row(part, intent, source, words, outcome, failure, found))

    def _family(self, candidate: RetrievalCandidate) -> str:
        """The family any page gave for this patent, or its own number."""
        number = candidate.source.provider_source_id
        return self.provider.families_seen.get(number) or number

    def _excluded(self, family: str) -> bool:
        if self.guard is None:
            return False
        seen = self.provider.families_seen
        members = [n for n, f in seen.items() if (f or n) == family]
        return self.guard.excludes_family(family, members)

    def _members(self, state: _State, as_of: date) -> dict[str, RetrievalCandidate]:
        """Each family's publication to compare: the earliest one, by its own date, that
        any search returned with an English abstract."""
        best: dict[str, tuple[date, str, RetrievalCandidate]] = {}
        for _, batch in state.answers:
            for c in batch.candidates:
                day = _published(c)
                if day is None or day > as_of or not c.raw_metadata.get("abstract"):
                    continue
                row = (day, c.source.provider_source_id, c)
                known = best.get(self._family(c))
                if known is None or row[:2] < known[:2]:
                    best[self._family(c)] = row
        return {f: row[2] for f, row in best.items() if not self._excluded(f)}

    def _ranked(
        self, state: _State, part: str, usable: dict[str, RetrievalCandidate]
    ) -> list[tuple[str, RetrievalBatch, RetrievalCandidate]]:
        """The part's usable families, best first, each with its best-placed discovery."""
        places: dict[str, list[tuple[int, RetrievalBatch, RetrievalCandidate]]] = {}
        for owner, batch in state.answers:
            if owner != part:
                continue
            once: set[str] = set()
            for c in sorted(batch.candidates, key=lambda c: c.local_rank):
                family = self._family(c)
                if family in usable and family not in once:
                    once.add(family)
                    places.setdefault(family, []).append((c.local_rank, batch, c))

        def order(family: str) -> tuple[float, int, float, str]:
            rows = places[family]
            words = max(c.provider_score or 0.0 for _, _, c in rows)
            score = math.fsum(1 / (RRF_K + rank) for rank, _, _ in rows)
            return -score, min(rank for rank, _, _ in rows), -words, family

        best = {f: min(rows, key=lambda row: row[0]) for f, rows in places.items()}
        return [(f, best[f][1], best[f][2]) for f in sorted(places, key=order)]

    def _usable(self, state: _State, part: str, as_of: date) -> bool:
        return bool(self._ranked(state, part, self._members(state, as_of)))

    def _hand_on(
        self, state: _State, first: ResearchResult, parts: Sequence[str], as_of: date
    ) -> tuple[ResearchResult, PatentRecord]:
        usable = self._members(state, as_of)
        everything = {self._family(c) for _, b in state.answers for c in b.candidates} | {
            f or n for n, f in self.provider.families_seen.items()
        }
        excluded = {f for f in everything if self._excluded(f)}
        answered = {q.part for q in state.queries if q.outcome == "ANSWERED"}
        rows: list[PatentPart] = []
        batches: list[RetrievalBatch] = []
        for part in parts:
            ranked = self._ranked(state, part, usable)
            if not ranked:
                rows.append(PatentPart(part=part, searched=part in answered, families_found=0))
                continue
            family, batch, found = ranked[0]
            chosen = usable[family]
            # The family's earliest publication, on the path this part's own query opened.
            handed = found.model_copy(
                update={
                    "candidate_key": chosen.candidate_key,
                    "source": chosen.source,
                    "raw_metadata": chosen.raw_metadata,
                }
            )
            batches.append(batch.model_copy(update={"candidates": (handed,)}))
            rows.append(
                PatentPart(
                    part=part,
                    searched=True,
                    families_found=len(ranked),
                    compared_family=family,
                    compared_patent=chosen.source.provider_source_id,
                    published=str(_published(chosen)),
                    found_as=found.source.provider_source_id,
                    families_not_compared=tuple(f for f, _, _ in ranked[1:]),
                )
            )
        # Reaching the request limit once every part was searched is the plan, not a stop.
        limit = state.reason in (None, "REQUEST_LIMIT")
        record = PatentRecord(
            status="RAN",
            complete=limit and bool(parts) and answered >= set(parts),
            reason=state.reason,
            requests=state.requests,
            queries=tuple(state.queries),
            parts=tuple(rows),
            queries_not_searchable=tuple(dict.fromkeys(state.unsearchable)),
            excluded_families=tuple(sorted(excluded)),
            families_without_usable_text=tuple(
                sorted(
                    {self._family(c) for _, b in state.answers for c in b.candidates}
                    - set(usable)
                    - excluded
                )
            ),
        )
        return (_with(first, batches, as_of) if batches else first), record


def _for_patents(source: SearchIntent) -> SearchIntent:
    return source.model_copy(
        update={
            "query_id": "qry_patent_" + canonical_hash([source.query_id, source.mcu_id])[:20],
            "evidence_family": EvidenceFamily.PATENT,
            "filters": {},
        }
    )


def _row(
    part: str,
    intent: SearchIntent,
    source: SearchIntent,
    words: Words,
    outcome: Literal["ANSWERED", "FAILED", "STOPPED"],
    failure: str | None,
    patents: int,
) -> PatentQuery:
    return PatentQuery(
        part=part,
        query_id=intent.query_id,
        from_query_id=source.query_id,
        text=source.text,
        words=words,
        outcome=outcome,
        failure=failure,
        patents=patents,
    )


def _with(first: ResearchResult, batches: Sequence[RetrievalBatch], as_of: date) -> ResearchResult:
    """The paper search's result with one patent a part added. Everything that describes
    what was searched (branches, stops, coverage, limitations) stays as it was."""
    fused, clusters = list(first.fused_candidates), list(first.candidate_clusters)
    chronology, temporal = dict(first.chronology), dict(first.temporal_assessments)
    for batch in batches:
        groups = cluster_candidates(list(batch.candidates))
        clusters += groups
        fused += reciprocal_rank_fusion(rekey_lists({"0": list(batch.candidates)}, groups))
        for c in batch.candidates:
            key = canonical_hash(c.model_dump(mode="json"))
            chronology[key] = capture_chronology(c)
            temporal[key] = assess_temporal(chronology[key], as_of=as_of)
    result = first.model_copy(
        update={
            "batches": (*first.batches, *batches),
            "fused_candidates": tuple(fused),
            "candidate_clusters": tuple(clusters),
            "chronology": chronology,
            "temporal_assessments": temporal,
        }
    )
    return ResearchResult.model_validate(result.model_dump())


__all__ = [
    "MAX_REQUESTS",
    "RECORD_PATH",
    "RULE",
    "PatentPart",
    "PatentQuery",
    "PatentRecord",
    "PatentStep",
    "limits_after_patents",
]
