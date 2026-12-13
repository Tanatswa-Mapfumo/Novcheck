"""Opt-in initial screening schedule ``unit-round-robin-v1``.

Plan order runs every query of the first unit before the second unit gets one, so a
small document budget can be spent on one unit. This schedule interleaves units and
caps each request's page at a fair share of the documents that remain.
"""

from collections.abc import Sequence
from typing import Final, Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.ids import MCUId
from novelty_harness.research.adaptive.models import ResearchAction
from novelty_harness.research.models import ResearchPlan

UNIT_ROUND_ROBIN_V1: Final = "unit-round-robin-v1"
InitialScheduling = Literal["unit-round-robin-v1"]

PAGE_RULE: Final = "page = max(1, remaining_documents // remaining_initial_actions)"


class InitialScreeningSchedule(ContractModel):
    """Trace record that makes a round-robin run distinguishable from plan order."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["initial-screening-schedule-v1"] = "initial-screening-schedule-v1"
    scheduling: InitialScheduling
    page_rule: str = PAGE_RULE
    unit_order: tuple[MCUId, ...]
    initial_actions: int = Field(ge=0)


def schedule_limitation(scheduling: InitialScheduling) -> str:
    return (
        f"Initial screening scheduling {scheduling}: units interleaved round-robin "
        f"by query; fair document share {PAGE_RULE}"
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


def fair_page_size(remaining_documents: int | None, remaining_actions: int) -> int | None:
    """Largest page one initial request may ask for.

    ``max(1, D // A)`` for D remaining documents and A initial actions not yet run
    (this one included). Guarantee: at least ``min(D, A)`` initial requests run
    (counting from the start of initial screening), and no request takes more than
    ``max(1, D_remaining // A_remaining)``. While D >= A each request takes at most
    D/A, so D/A never falls and all A can run; while D < A each takes at most one
    document, so at least D more run. Once D_remaining < A_remaining a request may
    take the last document; the cap is relative to what remains, not to the start.
    """
    if remaining_documents is None or remaining_actions <= 0:
        return remaining_documents
    if remaining_documents == 0:
        return 0
    return max(1, remaining_documents // remaining_actions)
