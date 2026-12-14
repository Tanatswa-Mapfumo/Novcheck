"""ADR-063 fix 2: a critic MATERIAL issue that only demands what the provider query
contract forbids is recorded as a WARNING (``search-critic-v5``, reference profile only).

Policy ``provider-contract-demand-set-aside-v1``. It runs after ADR-058's
unsearchable-scope set-aside, on the model's own MATERIAL issues only (never ``guard_``,
``carried_`` or ``unsearchable_`` issues), and only for a research-plan-v2 plan. An issue
is set aside exactly when one row of this table says so; every other issue stands:

=====================  ==========================================================
category               set aside (recorded ``contract_<id>``, WARNING) only when
=====================  ==========================================================
BOOLEAN_OR_PROXIMITY   every query in its scope is plain keyword text: passes the
                       contract and has no parenthesis, no ``~``, no ``near/`` and
                       no word ``or``/``not`` in any case. Nothing Boolean-looking is
                       left to correct, so the issue can only ask to add operators.
LIMIT_OR_FILTER        every query in its scope has empty filters. Nothing is
                       restricted by a filter, so the issue can only ask to add
                       filters or date/language/type limits (the cutoff is applied
                       by the system).
FAMILY_OMISSION        it names no evidence family and cites no query, the plan has
                       unsearchable branches, and every searchable plausible branch
                       in its scope already has a query: the only families it can
                       be about are ones with no search provider.
=====================  ==========================================================

The scope of the queries is the issue's cited queries, else its MCU's queries, else
every query of the plan; an empty scope never sets an issue aside. The decision reads
only the issue's ``category``, ``severity``, ``mcu_id``, ``evidence_family`` and
``query_ids`` and the plan (its query texts, filters and searchable branches); the
issue's prose is never read. The critic's v5 retry guard pins the decision itself, so a
retry can never turn a standing MATERIAL issue into a set-aside one.
"""

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.research.models import (
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanIssue,
)
from novelty_harness.research.models import (
    SearchPlanIssueCategory as Category,
)
from novelty_harness.research.provider_queries import (
    PROVIDER_QUERY_CONTRACT,
    ProviderQueryContract,
)
from novelty_harness.research.scope_set_aside import RESERVED_PREFIXES

CONTRACT_DEMAND_POLICY = "provider-contract-demand-set-aside-v1"
CONTRACT_PREFIX = "contract_"
# search-critic-v5: the critic may not use this prefix either.
RESERVED_PREFIXES_V5 = (*RESERVED_PREFIXES, CONTRACT_PREFIX)

DemandReason = Literal["operators_or_proximity", "filters_or_limits", "unsearchable_family"]

# Plain-word structure the contract allows but a critic could fairly call Boolean or
# proximity syntax: a BOOLEAN_OR_PROXIMITY issue over such a query may name a real,
# fixable defect (for example split "a or b" into two queries), so it stands.
_BOOLEAN_LOOKING = re.compile(r"[()~]|\bnear/|\b(?:or|not)\b", re.IGNORECASE)


class ContractDemandSetAside(ContractModel):
    """One set-aside model issue (``phase3/critic_set_asides.jsonl``)."""

    model_config = ConfigDict(frozen=True)
    policy: Literal["provider-contract-demand-set-aside-v1"] = (
        "provider-contract-demand-set-aside-v1"
    )
    review_round: int
    critic_prompt_version: str
    query_contract: str
    issue_id: str
    recorded_issue_id: str
    category: Category
    reason: DemandReason
    mcu_id: str | None
    query_ids: tuple[str, ...]
    # Set after the review is built.
    review_id: str | None = None


def _plain(intent: SearchIntent, contract: ProviderQueryContract) -> bool:
    return contract.violation(intent) is None and not _BOOLEAN_LOOKING.search(intent.text)


def _scope_queries(plan: ResearchPlan, issue: SearchPlanIssue) -> list[SearchIntent]:
    if issue.query_ids:
        cited = set(issue.query_ids)
        return [q for q in plan.intents if q.query_id in cited]
    if issue.mcu_id is not None:
        return [q for q in plan.intents if q.mcu_id == issue.mcu_id]
    return list(plan.intents)


def contract_demand(
    plan: ResearchPlan,
    issue: SearchPlanIssue,
    contract: ProviderQueryContract = PROVIDER_QUERY_CONTRACT,
) -> DemandReason | None:
    """Why this MATERIAL issue can only demand what the contract forbids, or None."""
    if (
        issue.severity != "MATERIAL"
        or issue.issue_id.startswith(RESERVED_PREFIXES)
        or plan.searchable_families is None
    ):
        return None
    if issue.category == Category.BOOLEAN_OR_PROXIMITY:
        queries = _scope_queries(plan, issue)
        if queries and all(_plain(q, contract) for q in queries):
            return "operators_or_proximity"
        return None
    if issue.category == Category.LIMIT_OR_FILTER:
        queries = _scope_queries(plan, issue)
        if queries and all(not q.filters for q in queries):
            return "filters_or_limits"
        return None
    if (
        issue.category == Category.FAMILY_OMISSION
        and issue.evidence_family is None
        and not issue.query_ids
        and plan.unsearchable
    ):
        branches = [
            (a.mcu_id, a.evidence_family)
            for a in plan.family_assessments
            if a.applicability != FamilyApplicability.NOT_APPLICABLE
            and (a.mcu_id, a.evidence_family) not in plan.unsearchable
            and (issue.mcu_id is None or a.mcu_id == issue.mcu_id)
        ]
        queried = {(q.mcu_id, q.evidence_family) for q in plan.intents}
        if branches and all(b in queried for b in branches):
            return "unsearchable_family"
    return None


def set_aside_contract_demands(
    plan: ResearchPlan,
    issues: Sequence[SearchPlanIssue],
    *,
    review_round: int,
    version: str,
    contract: ProviderQueryContract = PROVIDER_QUERY_CONTRACT,
) -> tuple[tuple[SearchPlanIssue, ...], tuple[ContractDemandSetAside, ...]]:
    """The model issues as recorded, and a log row per set-aside issue."""
    recorded: list[SearchPlanIssue] = []
    log: list[ContractDemandSetAside] = []
    for issue in issues:
        reason = contract_demand(plan, issue, contract)
        if reason is None:
            recorded.append(issue)
            continue
        kept = issue.model_copy(
            update={"issue_id": CONTRACT_PREFIX + issue.issue_id, "severity": "WARNING"}
        )
        recorded.append(kept)
        log.append(
            ContractDemandSetAside(
                review_round=review_round,
                critic_prompt_version=version,
                query_contract=contract.version,
                issue_id=issue.issue_id,
                recorded_issue_id=kept.issue_id,
                category=issue.category,
                reason=reason,
                mcu_id=issue.mcu_id,
                query_ids=tuple(issue.query_ids),
            )
        )
    return tuple(recorded), tuple(log)
