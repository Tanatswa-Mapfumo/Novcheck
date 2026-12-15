"""ADR-063 fix 2: a critic MATERIAL issue that can only demand what the provider query
contract forbids is recorded as a WARNING (``search-critic-v5``; unchanged for v6, ADR-066).

Policy ``provider-contract-demand-set-aside-v1``. It runs after ADR-058's
unsearchable-scope set-aside, on the model's own MATERIAL issues only (never ``guard_``,
``carried_`` or ``unsearchable_`` issues), and only for a research-plan-v2 plan. An issue
is set aside exactly when one of these two rules says so; every other issue stands
(LIMIT_OR_FILTER included: whether it asks to add a filter or complains about
restricting words cannot be told without its prose, so it is never set aside):

BOOLEAN_OR_PROXIMITY
    every query in its scope is plain keyword text (``plain_keywords``): words of
    letters and digits, joined inside a word only by a hyphen or apostrophe, separated
    by whitespace, with no word ``and``/``or``/``not``/``near`` in any case. So no
    quote, parenthesis, ``*``, ``?``, ``:``, ``/``, ``~``, ``|``, ``+``, leading ``-``
    or other symbol, whether or not a compiler refuses it. Nothing operator-like is left
    to correct, so the issue can only ask to add operators.
FAMILY_OMISSION
    it names no evidence family and cites no query, and within its scope (its MCU, or
    every MCU): at least one plausible branch is unsearchable, every searchable family's
    branch is plausible (none NOT_APPLICABLE: that may be the planner's defect), every
    searchable branch has a query, and no query family is omitted (so it cannot be about
    a query-family omission). The only families it can mean have no provider.

The scope of the queries is the issue's cited queries, else its MCU's queries, else
every query of the plan; an empty scope never sets an issue aside. The decision reads
only the issue's ``category``, ``severity``, ``mcu_id``, ``evidence_family`` and
``query_ids`` and the plan; the issue's prose is never read. The critic's v5 retry
guard pins the decision itself, so a retry can never turn a standing MATERIAL issue
into a set-aside one.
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
# search-critic-v5 and v6 (ADR-066): the critic may not use this prefix either.
RESERVED_PREFIXES_V5 = (*RESERVED_PREFIXES, CONTRACT_PREFIX)

DemandReason = Literal["operators_or_proximity", "unsearchable_family"]

# Review finding 1: plain keyword text only. A word is letters/digits (no underscore),
# optionally joined by single internal hyphens or apostrophes; words are separated by
# whitespace. Anything else (quotes, parentheses, wildcards, field tags, |, +, leading
# -, ~, /) is operator-like syntax a critic could fairly ask to correct.
_WORD = r"[^\W_]+(?:['\u2019-][^\W_]+)*"
_PLAIN = re.compile(rf"\s*{_WORD}(?:\s+{_WORD})*\s*")
_OPERATOR_WORDS = frozenset({"and", "or", "not", "near"})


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


def plain_keywords(text: str) -> bool:
    """Plain keyword text with no operator-like syntax of any kind (any case)."""
    return _PLAIN.fullmatch(text) is not None and not (
        {w.casefold() for w in text.split()} & _OPERATOR_WORDS
    )


def _plain(intent: SearchIntent, contract: ProviderQueryContract) -> bool:
    return contract.violation(intent) is None and plain_keywords(intent.text)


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
    if (
        issue.category == Category.FAMILY_OMISSION
        and issue.evidence_family is None
        and not issue.query_ids
    ):
        searchable = set(plan.searchable_families)
        rows = [
            a for a in plan.family_assessments if issue.mcu_id is None or a.mcu_id == issue.mcu_id
        ]
        plausible = [a for a in rows if a.applicability != FamilyApplicability.NOT_APPLICABLE]
        searchable_rows = [a for a in rows if a.evidence_family in searchable]
        queried = {(q.mcu_id, q.evidence_family) for q in plan.intents}
        if (
            any((a.mcu_id, a.evidence_family) in plan.unsearchable for a in plausible)
            and searchable_rows
            and all(a.applicability != FamilyApplicability.NOT_APPLICABLE for a in searchable_rows)
            and all((a.mcu_id, a.evidence_family) in queried for a in searchable_rows)
            and not any(issue.mcu_id is None or o.mcu_id == issue.mcu_id for o in plan.omissions)
        ):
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
