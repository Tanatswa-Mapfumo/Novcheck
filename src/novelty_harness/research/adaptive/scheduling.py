"""Opt-in initial screening schedules ``unit-round-robin-v1`` and ``-v2``.

Plan order runs every query of the first unit before the second unit gets one, so a
small document budget can be spent on one unit. These schedules interleave units and
cap each request's page at a fair share of the documents that remain. v2 (ADR-068)
adds a page floor k: a request may take up to k documents even when the fair share is
smaller, so each query reaches past its first hit.
"""

from collections.abc import Sequence
from typing import Final, Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.ids import MCUId
from novelty_harness.research.adaptive.models import ResearchAction
from novelty_harness.research.models import ResearchPlan

UNIT_ROUND_ROBIN_V1: Final = "unit-round-robin-v1"
UNIT_ROUND_ROBIN_V2: Final = "unit-round-robin-v2"
InitialScheduling = Literal["unit-round-robin-v1", "unit-round-robin-v2"]

PAGE_RULE: Final = "page = max(1, remaining_documents // remaining_initial_actions)"
# ADR-068: v2's floor k is a run setting (2..3); the rule text names its value.
MAX_PAGE_FLOOR: Final = 3


def page_rule_text(scheduling: InitialScheduling, page_floor: int | None = None) -> str:
    """The recorded page rule of a schedule; v1's text is unchanged."""

    validate_page_floor(scheduling, page_floor)
    if scheduling == UNIT_ROUND_ROBIN_V1:
        return PAGE_RULE
    return (
        f"page = min(remaining_documents, max({page_floor}, "
        "remaining_documents // remaining_initial_actions))"
    )


def validate_page_floor(scheduling: InitialScheduling, page_floor: int | None) -> None:
    """v1 has no floor; v2 needs one in 2..MAX_PAGE_FLOOR."""

    if scheduling == UNIT_ROUND_ROBIN_V1:
        if page_floor is not None:
            raise ValueError("unit-round-robin-v1 has no page floor")
        return
    if scheduling != UNIT_ROUND_ROBIN_V2:
        raise ValueError("Unknown initial screening schedule")
    if type(page_floor) is not int or not 2 <= page_floor <= MAX_PAGE_FLOOR:
        raise ValueError(f"unit-round-robin-v2 needs a page floor from 2 to {MAX_PAGE_FLOOR}")


class InitialScreeningSchedule(ContractModel):
    """Trace record that makes a round-robin run distinguishable from plan order."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["initial-screening-schedule-v1"] = "initial-screening-schedule-v1"
    scheduling: InitialScheduling
    page_rule: str = PAGE_RULE
    unit_order: tuple[MCUId, ...]
    initial_actions: int = Field(ge=0)


def schedule_limitation(scheduling: InitialScheduling, page_floor: int | None = None) -> str:
    return (
        f"Initial screening scheduling {scheduling}: units interleaved round-robin "
        f"by query; fair document share {page_rule_text(scheduling, page_floor)}"
    )


def round_robin_actions(
    plan: ResearchPlan, actions: Sequence[ResearchAction]
) -> tuple[ResearchAction, ...]:
    """Order initial RETRIEVE actions round-robin across the plan's units (MCUs).

    Within a unit, queries are ranked by (repeat index within their
    (evidence family, query family), plan index), so the first query of each query
    family comes before any repeat. Round r holds the r-th ranked query of every unit
    that has one, units in the plan's ``mcu_ids`` order. A query's actions keep their
    given provider order. The sort key is total, so the order is deterministic.
    """
    unit_index = {mcu: i for i, mcu in enumerate(plan.mcu_ids)}
    plan_index = {q.query_id: i for i, q in enumerate(plan.intents)}
    provider_index: dict[tuple[str, str], int] = {}
    for action in actions:
        assert action.query_id is not None and action.provider_name is not None
        provider_index.setdefault((action.query_id, action.provider_name), len(provider_index))
    scheduled = {a.query_id for a in actions}
    repeats: dict[tuple[str, str, str], int] = {}
    within: dict[str, list[tuple[tuple[int, int], str]]] = {}
    for query in plan.intents:
        if query.query_id not in scheduled:
            continue
        group = (query.mcu_id, query.evidence_family.value, query.query_family.value)
        repeat = repeats.get(group, 0)
        repeats[group] = repeat + 1
        within.setdefault(query.mcu_id, []).append(
            ((repeat, plan_index[query.query_id]), query.query_id)
        )
    round_of: dict[str, int] = {}
    for rows in within.values():
        for position, (_, query_id) in enumerate(sorted(rows)):
            round_of[query_id] = position

    def key(action: ResearchAction) -> tuple[int, int, int, int]:
        assert action.query_id is not None and action.provider_name is not None
        return (
            round_of[action.query_id],
            unit_index[action.mcu_id],
            plan_index[action.query_id],
            provider_index[(action.query_id, action.provider_name)],
        )

    return tuple(sorted(actions, key=key))


def fair_page_size(
    remaining_documents: int | None, remaining_actions: int, *, floor: int = 1
) -> int | None:
    """Largest page one initial request may ask for.

    ``max(1, D // A)`` for D remaining documents and A initial actions not yet run
    (this one included). Guarantee: at least ``min(D, A)`` initial requests run
    (counting from the start of initial screening), and no request takes more than
    ``max(1, D_remaining // A_remaining)``. While D >= A each request takes at most
    D/A, so D/A never falls and all A can run; while D < A each takes at most one
    document, so at least D more run. Once D_remaining < A_remaining a request may
    take the last document; the cap is relative to what remains, not to the start.

    ADR-068 (v2): ``min(D, max(floor, D // A))``. With floor k a request may take up
    to k documents, so at least ``ceil(min(D, k*A) / k)`` initial requests run; with
    floor 1 this is exactly the v1 rule.
    """
    if floor < 1:
        raise ValueError("page floor must be at least 1")
    if remaining_documents is None or remaining_actions <= 0:
        return remaining_documents
    if remaining_documents == 0:
        return 0
    return min(remaining_documents, max(floor, remaining_documents // remaining_actions))


# ADR-155: after so many failed first-source queries in a row the other sources go first.
FAILURES_BEFORE_SOURCES_SWAP: Final = 2
# Failure categories that speak of the source and not of one query.
SOURCE_IS_DOWN: Final = frozenset(
    {
        "AUTHENTICATION_FAILURE",
        "AUTHORIZATION_FAILURE",
        "RATE_LIMITED",
        "QUOTA_EXHAUSTED",
        "TIMEOUT",
        "TRANSPORT_FAILURE",
        "SERVER_FAILURE",
        "PROVIDER_UNAVAILABLE",
    }
)


def split_first_source(
    actions: Sequence[ResearchAction], first_source: str | None
) -> tuple[list[ResearchAction], list[ResearchAction]]:
    """The actions to run first, and those held back for branches it finds nothing for.

    A family the first source does not serve keeps all its actions."""
    if first_source is None:
        return list(actions), []
    served = {a.evidence_family for a in actions if a.provider_name == first_source}
    first = [
        a for a in actions if a.provider_name == first_source or a.evidence_family not in served
    ]
    return first, [a for a in actions if a not in first]


def first_source_limitation(first_source: str, not_sent: int, needs_text: bool = False) -> str:
    result = "result with an abstract" if needs_text else "result"
    return (
        f"First-source rule: initial queries went to {first_source} first; other sources of the "
        f"same family were asked only for a target without any {result}, or when it failed; "
        f"{not_sent} planned queries were not sent to them"
    )
