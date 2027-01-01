"""ADR-159 (Proposed): the same number of searches for every part, sent first.

Every part gets ``k`` searches and every combination one, before anything else is sent.
Whatever the plan holds beyond that share is an extra. ``SealedShare`` is part of the
research result; ``share_record`` works out from the sealed plan, result and limits alone
what became of each target's share. No gate, finding or verdict reads the record.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal, NamedTuple, Self

from pydantic import ConfigDict, Field, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import QueryId
from novelty_harness.ports.retrieval_audit import RetrievalRequestEvent
from novelty_harness.research.adaptive.models import ResearchAction
from novelty_harness.research.adaptive.scheduling import round_robin_actions
from novelty_harness.research.models import ResearchPlan, SearchIntent
from novelty_harness.research.provider_queries import CompiledProviderQuery
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.retrieval.executor import strategy_for
from novelty_harness.research.retrieval.models import RetrievalBatch
from novelty_harness.runtime.budgets.controller import BudgetUsage
from novelty_harness.runtime.config.models import BudgetLimits

MIN_PART_SEARCHES: Final = 2  # the coverage rule's own minimum of different query kinds
MAX_PART_SEARCHES: Final = 4
REQUESTS_KEPT_BACK: Final = 4  # for retries and for a second source
SHARE_ORDER: Final = (
    "turn n holds the n-th search of every part in plan order, each part's searches ranked as "
    "in unit-round-robin; then the first planned search of every combination; then the extras"
)
RECORD_PATH: Final = "phase4/guaranteed_share.json"

PAGE_SIZE_KEYS: Final = ("per_page", "rows", "limit")  # of the sources that have a page size

SearchKind = Literal["WORDS"]  # a search by meaning can later be a kind of its own
# INCOMPLETE: an answer came, but not the whole of it, with or without results.
SearchState = Literal["ANSWERED", "EMPTY", "INCOMPLETE", "FAILED", "NOT_SENT"]
NotSentReason = Literal["DOCUMENTS", "REQUESTS", "TIME", "NOT_ACCEPTED"]


class KindShare(ContractModel):
    model_config = ConfigDict(frozen=True)
    kind: SearchKind
    searches: int = Field(ge=1)


class ShareRule(ContractModel):
    """What fixes the share before the first request. The judges see it, so its name says
    nothing that could read as an assurance."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["equal-share-v1"] = "equal-share-v1"
    part: tuple[KindShare, ...]
    combination: tuple[KindShare, ...]
    order: NonBlankText = SHARE_ORDER
    requests_kept_back: int = Field(ge=0)
    first_source: NonBlankText
    # The families a source was set up for: a query of any other one cannot be sent.
    searched_families: tuple[EvidenceFamily, ...]


class Tally(ContractModel):
    """``sent`` counts the failed ones too, and those include the incomplete ones."""

    model_config = ConfigDict(frozen=True)
    sent: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    not_run: int = Field(default=0, ge=0)


class SealedShare(ContractModel):
    """The share's part of the research result."""

    model_config = ConfigDict(frozen=True)
    rule: ShareRule
    # More pages, searches by meaning and citations, of the whole run. Nothing else sealed
    # tells how many were queued, so their counts are sealed here.
    later_steps: Tally
    # Guaranteed queries no source could take as a request: nothing else sealed tells them
    # from those a limit stopped.
    not_accepted: tuple[QueryId, ...] = ()


class GuaranteedSearch(ContractModel):
    model_config = ConfigDict(frozen=True)
    kind: SearchKind
    query_id: QueryId
    sent: bool
    state: SearchState
    not_sent_reason: NotSentReason | None = None
    # The depth of its best answer, or of its tries: how many results were asked for (None
    # when the request does not say) and how many the run took over, after the source guard.
    results_asked: int | None = Field(default=None, ge=1)
    results_kept: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.state == "NOT_SENT") != (self.not_sent_reason is not None) or self.sent == (
            self.state == "NOT_SENT"
        ):
            raise ValueError("a search that was not sent, and only that, has a reason")
        if (self.state == "ANSWERED" and not self.results_kept) or (
            self.state in {"EMPTY", "FAILED", "NOT_SENT"} and self.results_kept
        ):
            raise ValueError("a search's results do not agree with its state")
        return self


class TargetShare(ContractModel):
    model_config = ConfigDict(frozen=True)
    target_id: NonBlankText
    target_kind: Literal["PART", "COMBINATION"]
    required: int = Field(ge=1)
    guaranteed: tuple[GuaranteedSearch, ...]
    extras: Tally
    cut_short: bool
    nothing_found: bool

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.cut_short, self.nothing_found) != share_state(self.guaranteed, self.required):
            raise ValueError("a target's share does not agree with its searches")
        return self


class ShareRecord(ContractModel):
    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["equal-share-record-v1"] = "equal-share-record-v1"
    rule: ShareRule
    # Whether the share and the requests kept back fit the run's limits. Where they do not,
    # the run goes on, but no target's share counts as safe.
    fits: bool
    later_steps: Tally
    targets: tuple[TargetShare, ...]

    @model_validator(mode="after")
    def one_row_a_target(self) -> Self:
        if len({t.target_id for t in self.targets}) != len(self.targets) or any(
            t.required != required(self.rule, combination=t.target_kind == "COMBINATION")
            for t in self.targets
        ):
            raise ValueError("the targets do not agree with the rule")
        return self


def share_state(searches: Sequence[GuaranteedSearch], needed: int) -> tuple[bool, bool]:
    """(cut short, nothing found) of one target."""
    states = {s.state for s in searches}
    return (
        len(searches) < needed or bool(states & {"INCOMPLETE", "FAILED", "NOT_SENT"}),
        "EMPTY" in states and not any(s.results_kept for s in searches),
    )


class Answer(NamedTuple):
    """One answer to a query's own search; the best of several is the largest. One that kept
    results goes before one that did not, so an empty one never hides results."""

    any_kept: bool
    complete: bool
    kept: int
    asked: int  # 0 when the request does not say


def results_asked(compiled: CompiledProviderQuery) -> int:
    """How many results a request asked its source for, 0 when it does not say."""
    sizes = [v for k in PAGE_SIZE_KEYS if type(v := compiled.params.get(k)) is int and v > 0]
    return min(sizes, default=0)


class PlannedShare(NamedTuple):
    target_id: str
    combination: bool
    guaranteed: tuple[str, ...]
    extras: tuple[str, ...]


def share_rule(k: int, first_source: str, sources: Mapping[EvidenceFamily, Any]) -> ShareRule:
    if type(k) is not int or not MIN_PART_SEARCHES <= k <= MAX_PART_SEARCHES:
        raise ValueError(
            f"A guaranteed share is {MIN_PART_SEARCHES} to {MAX_PART_SEARCHES} searches a part"
        )
    return ShareRule(
        part=(KindShare(kind="WORDS", searches=k),),
        combination=(KindShare(kind="WORDS", searches=1),),
        requests_kept_back=REQUESTS_KEPT_BACK,
        first_source=first_source,
        searched_families=tuple(f for f in EvidenceFamily if sources.get(f)),
    )


def required(rule: ShareRule, *, combination: bool) -> int:
    return sum(s.searches for s in (rule.combination if combination else rule.part))


def planned_shares(plan: ResearchPlan, rule: ShareRule) -> tuple[PlannedShare, ...]:
    """Each target's guaranteed queries and extras, from the plan and the rule alone."""
    searchable = [q for q in plan.intents if q.evidence_family in rule.searched_families]
    ranked = [
        a.query_id
        for a in round_robin_actions(
            plan, [_probe(q) for q in searchable if q.query_family != QueryFamily.COMBINATION]
        )
    ]
    part_of = {q.query_id: q.mcu_id for q in searchable}
    rows = [
        (part, False, tuple(i for i in ranked if i is not None and part_of[i] == part))
        for part in plan.mcu_ids
    ] + [
        (
            c,
            True,
            tuple(
                q.query_id
                for q in searchable
                if q.query_family == QueryFamily.COMBINATION and q.combination_id == c
            ),
        )
        for c in plan.combination_ids
    ]
    return tuple(
        PlannedShare(target, combination, ids[:n], ids[n:])
        for target, combination, ids in rows
        for n in (required(rule, combination=combination),)
    )


def _probe(query: SearchIntent) -> ResearchAction:
    return ResearchAction(
        action_type="RETRIEVE",
        mcu_id=query.mcu_id,
        evidence_family=query.evidence_family,
        strategy=strategy_for(query),
        provider_name="any",
        query_id=query.query_id,
        rationale=query.rationale,
    )


def guaranteed_order(shares: Sequence[PlannedShare]) -> tuple[str, ...]:
    """The guaranteed queries in the order they are sent: turn by turn, combinations last."""
    parts = [s.guaranteed for s in shares if not s.combination]
    turns = max((len(ids) for ids in parts), default=0)
    return (
        *(ids[turn] for turn in range(turns) for ids in parts if turn < len(ids)),
        *(i for s in shares if s.combination for i in s.guaranteed),
    )


def share_fits(rule: ShareRule, guaranteed: int, limits: BudgetLimits) -> bool:
    calls, documents = limits.max_provider_calls, limits.max_retrieved_documents
    return (calls is None or guaranteed + rule.requests_kept_back <= calls) and (
        documents is None or guaranteed <= documents
    )


def share_record(
    *,
    share: SealedShare,
    plan: ResearchPlan,
    batches: Sequence[RetrievalBatch],
    request_events: Sequence[RetrievalRequestEvent],
    usage: BudgetUsage,
    limits: BudgetLimits,
) -> ShareRecord:
    """What became of every target's share, from sealed things alone."""
    rule = share.rule
    intents = {q.query_id: q for q in plan.intents}
    sent: dict[str, list[int]] = {}  # with what each request asked for
    for event in request_events:
        compiled = event.compiled_query
        if event.attempts and "search.semantic" not in compiled.params:
            sent.setdefault(compiled.query_id, []).append(results_asked(compiled))
    answers: dict[str, list[Answer]] = {}  # to a query's own search
    first: set[tuple[str, str]] = set()  # later ones are further pages
    for batch in batches:
        for compiled in batch.compiled_queries:
            query = intents.get(compiled.query_id)
            if (
                query is not None
                and batch.strategy == strategy_for(query)
                and (batch.provider_name, query.query_id) not in first
            ):
                first.add((batch.provider_name, query.query_id))
                answers.setdefault(query.query_id, []).append(
                    Answer(
                        bool(batch.candidates),
                        batch.complete,
                        len(batch.candidates),
                        results_asked(compiled),
                    )
                )
    reason = _reason(usage, limits)

    def state(query_id: str) -> SearchState:
        best = max(answers.get(query_id, ()), default=None)
        if best is not None:
            return "INCOMPLETE" if not best.complete else "ANSWERED" if best.kept else "EMPTY"
        return "FAILED" if query_id in sent else "NOT_SENT"

    def depth(query_id: str) -> tuple[int | None, int]:
        """(results asked for, results kept) of the best answer; of a search without one,
        the smallest request."""
        best = max(answers.get(query_id, ()), default=None)
        if best is not None:
            return best.asked or None, best.kept
        return min(sent.get(query_id, ()), default=0) or None, 0

    def target(planned: PlannedShare) -> TargetShare:
        searches = tuple(
            GuaranteedSearch(
                kind="WORDS",
                query_id=i,
                sent=i in sent,
                state=state(i),
                not_sent_reason=None
                if state(i) != "NOT_SENT"
                else "NOT_ACCEPTED"
                if i in share.not_accepted
                else reason,
                results_asked=depth(i)[0],
                results_kept=depth(i)[1],
            )
            for i in planned.guaranteed
        )
        extras = [state(i) for i in planned.extras]
        needed = required(rule, combination=planned.combination)
        cut_short, nothing_found = share_state(searches, needed)
        return TargetShare(
            target_id=planned.target_id,
            target_kind="COMBINATION" if planned.combination else "PART",
            required=needed,
            guaranteed=searches,
            extras=Tally(
                sent=len(extras) - extras.count("NOT_SENT"),
                failed=extras.count("FAILED") + extras.count("INCOMPLETE"),
                not_run=extras.count("NOT_SENT"),
            ),
            cut_short=cut_short,
            nothing_found=nothing_found,
        )

    shares = planned_shares(plan, rule)
    return ShareRecord(
        rule=rule,
        fits=share_fits(rule, len(guaranteed_order(shares)), limits),
        later_steps=share.later_steps,
        targets=tuple(target(s) for s in shares),
    )


def _reason(usage: BudgetUsage, limits: BudgetLimits) -> NotSentReason:
    """Why a query never left. The limits only fill up, so the end of the run tells."""
    documents, calls = limits.max_retrieved_documents, limits.max_provider_calls
    if documents is not None and usage.retrieved_documents >= documents:
        return "DOCUMENTS"
    if calls is not None and usage.provider_calls >= calls:
        return "REQUESTS"
    return "TIME"  # also a wait that would have passed the deadline
