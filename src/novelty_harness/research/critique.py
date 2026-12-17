from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, cast

from pydantic import Field, JsonValue, ValidationError

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, NonBlankText
from novelty_harness.domain.mcu import MCU
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.contract_demands import (
    RESERVED_PREFIXES_V5,
    ContractDemandSetAside,
    contract_demand,
    set_aside_contract_demands,
)
from novelty_harness.research.critique_faults import RULE as CRITIQUE_FAULT_RULE
from novelty_harness.research.critique_faults import critique_faults
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchPlanIssue,
    SearchPlanReview,
)
from novelty_harness.research.models import (
    SearchPlanIssueCategory as Category,
)
from novelty_harness.research.prompts import CONTEXT_RULE
from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.query_validation import (
    distinct_query_texts,
    terms_add_perspective,
    validate_mcu_context,
)
from novelty_harness.research.scope_set_aside import (
    RESERVED_ID,
    RESERVED_PREFIXES,
    ScopeSetAside,
    set_aside,
    unsearchable_scope,
)
from novelty_harness.runtime.semantic.fault_text import describe as describe_faults
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepVerdictChanged,
    TruncationRetry,
    json_rows,
    json_text,
    native_value_error,
    run_step_reask,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

CRITIC_VERSION = "search-critic-v2"
CRITIC = """Independently critique this persisted plan using every checklist category.
Examine translation, concepts, synonyms/acronyms/spelling, functional/mechanistic coverage,
relationships, historical terminology, adjacent disciplines, overly broad/narrow terms,
Boolean/proximity assumptions and syntax, date/language/filter overrestriction, family omissions,
and overreliance on user terminology (including renamed established concepts).
Record structured issues and actionable corrections. Do not reason about novelty.
You receive no strategist private context or call history.
Status rule: return PASS when no MATERIAL issue remains, and still record every WARNING
and INFO issue in full with faithful severity. Return REVISE when any MATERIAL issue exists.
Return BLOCKED only when revising queries cannot correct the plan, for example because a
required input or access is unavailable."""

# ADR-055 part B: re-critique of only the MCUs a slice revision changed. The first
# critique of every plan is always the full CRITIC call above.
CRITIC_SCOPED_VERSION = "search-critic-changed-mcus-v2"
CRITIC_SCOPED = (
    CRITIC
    + """
This is a re-critique after a revision changed only some MCUs, listed in critique_scope.
The plan block holds the complete current slices of those changed MCUs; critique them
against every checklist category. The plan_context block lists the current queries of
every other MCU. Those MCUs did not change, were already critiqued, and keep their open
issues. Use plan_context to find problems that involve a changed MCU together with
another MCU, such as duplicated, conflicting or inconsistent queries, and cite the
affected query IDs from both blocks. Do not repeat problems that concern only unchanged
MCUs."""
)


# ADR-058 (reference profile only): two design rules, and model issues whose whole
# scope is unsearchable are set aside (research/scope_set_aside.py).
CRITIC_V3_VERSION = "search-critic-v3"
_V3_RULES = """
Design rules. DIRECT_CANONICAL queries keep the user's own wording by design; other query
families translate it. Do not raise a MATERIAL issue because a DIRECT_CANONICAL query uses
the user's terms. When the idea's unknowns declare an ambiguity (for example several
readings of a relationship), that is an input limitation, not a plan defect: if every
stated reading is searched, do not raise a MATERIAL issue about the ambiguity. Evidence
families absent from the applicability block have no search provider in this run; they
are recorded as coverage limitations outside the plan and are not plan defects.
Issue IDs must not start with guard_, carried_ or unsearchable_."""
CRITIC_V3 = CRITIC + _V3_RULES

_SCOPED_SUFFIX = CRITIC_SCOPED.removeprefix(CRITIC)
CRITIC_SCOPED_V3_VERSION = "search-critic-changed-mcus-v3"
CRITIC_SCOPED_V3 = CRITIC_V3 + _SCOPED_SUFFIX

# ADR-060 (reference profile only): v3 plus a bounded answer. At most MAX_ISSUES issues
# are listed, MATERIAL first; each free-text field is at most MAX_ISSUE_TEXT characters;
# further problems are counted by severity and the status reflects them.
CRITIC_V4_VERSION = "search-critic-v4"
MAX_ISSUES = 12
MAX_ISSUE_TEXT = 600
_V4_RULES = f"""
Answer bounds. List at most {MAX_ISSUES} issues. List every MATERIAL issue before any
WARNING issue and every WARNING issue before any INFO issue, so the list holds the most
severe problems found. Each issue's explanation and required_correction is at most
{MAX_ISSUE_TEXT} characters: state the problem and the correction once, without restating
the plan or its queries. Group genuinely identical problems into one issue that cites
every affected query instead of repeating it per query, branch or category. When more
problems are found than can be listed, count the rest: unlisted_material_count is the
number of MATERIAL problems found but not listed, unlisted_warning_count the number of
WARNING problems found but not listed; INFO problems that do not fit are left out. Both
counts are 0 when every MATERIAL and WARNING problem found is listed. The status must
reflect every problem found, listed or not: a MATERIAL problem counted in
unlisted_material_count is a MATERIAL issue for the status rule, so the status cannot be
PASS. These bounds replace the instruction to record every WARNING and INFO issue in
full; a counted problem is reported, not suppressed."""
CRITIC_V4 = CRITIC_V3 + _V4_RULES
CRITIC_SCOPED_V4_VERSION = "search-critic-changed-mcus-v4"
CRITIC_SCOPED_V4 = CRITIC_V4 + _SCOPED_SUFFIX

# ADR-063 fix 2 (reference profile only): v4 plus the provider query contract (stated
# from research/provider_queries.py) and the plan's searchable families. A model MATERIAL
# issue that can only demand what the contract forbids is recorded as a WARNING
# (research/contract_demands.py); the prompt says so, the code enforces it.
CRITIC_V5_VERSION = "search-critic-v5"
_V5_RULES = (
    """
Provider query contract. The planner and reviser received the contract below, and the
application checked every query of the plan against it; the plan cannot change it. The
search_scope block names the contract version and the evidence families that have a
search provider in this run (searchable_families).
"""
    + PROVIDER_QUERY_CONTRACT.statement
    + """
Under this contract, do not mark as MATERIAL: (1) a demand to add Boolean operators
(AND, OR, NOT), proximity operators (NEAR/n, ~n) or grouping parentheses; (2) a demand
to add filters or date, language, document-type or venue restrictions (the system
applies the date cutoff itself); (3) a demand to search evidence families or source
types absent from the applicability block (no provider can search them in this run).
Use BOOLEAN_OR_PROXIMITY only for operator or proximity syntax and LIMIT_OR_FILTER only
for filters and date, language or document-type limits; a restricting word in a query
text is OVERCONSTRAINT. A FAMILY_OMISSION issue about a family in searchable_families
names that evidence_family. Problems the contract allows fixing keep their faithful
severity: wording, spelling, quoting a fixed multi-word term, alternatives joined in one
query that should be separate queries, missing concepts, terminology, relationships or
query families. The application records a MATERIAL issue of kind (1) or (3) as a
WARNING only when the plan shows it can mean nothing else. Issue IDs must not start
with contract_ either."""
)
CRITIC_V5 = CRITIC_V4 + _V5_RULES
CRITIC_SCOPED_V5_VERSION = "search-critic-changed-mcus-v5"
CRITIC_SCOPED_V5 = CRITIC_V5 + _SCOPED_SUFFIX

# ADR-066 (reference profile only): v5 plus the idea-context rule the planner and
# revisers received (research/prompts.py). A required context term is not
# OVERCONSTRAINT; a query without one is a recall/terminology problem. Everything else
# is v5's: the contract statement and search_scope block, the contract-demand set-aside
# (which never sets aside OVERCONSTRAINT), the reserved prefixes and the v5 retry guard.
CRITIC_V6_VERSION = "search-critic-v6"
_V5_OVERCONSTRAINT = "a restricting word in a query\ntext is OVERCONSTRAINT."
# v6 qualifies v5's OVERCONSTRAINT sentence in place, so the carve-out sits next to it.
if _V5_RULES.count(_V5_OVERCONSTRAINT) != 1:
    raise RuntimeError("search-critic-v6 must qualify v5's OVERCONSTRAINT sentence once")
_V5_RULES_FOR_V6 = _V5_RULES.replace(
    _V5_OVERCONSTRAINT,
    "a restricting word in a query\ntext is OVERCONSTRAINT, except a context term the "
    "idea context rule below requires.",
)
_V6_RULES = (
    """
The planner and reviser received the rule below; it is part of the plan's design."""
    + CONTEXT_RULE
    + """
A context term this rule requires is not OVERCONSTRAINT and not a defect: do not raise
an issue asking to remove it or count it as a restricting word. When you ask for a
query to be split into separate queries, ask to keep the context term in each of them.
OVERCONSTRAINT still applies to restricting words the rule does not require, such as a
term that is not in the idea, or several context terms that narrow one query further
than the idea does. A query that lacks any term tying it to the idea is a recall and
terminology problem: you may raise it as TERMINOLOGY_GAP, cite the query and ask for a
context term from the idea."""
)
CRITIC_V6 = CRITIC_V4 + _V5_RULES_FOR_V6 + _V6_RULES
CRITIC_SCOPED_V6_VERSION = "search-critic-changed-mcus-v6"
CRITIC_SCOPED_V6 = CRITIC_V6 + _SCOPED_SUFFIX

CriticVersion = Literal[
    "search-critic-v2",
    "search-critic-v3",
    "search-critic-v4",
    "search-critic-v5",
    "search-critic-v6",
]


class CriticProposal(ContractModel):
    prompt_version: Literal["search-critic-v2"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


class ScopedCriticProposal(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v2"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


# ADR-058: v3 answers the v2 proposal schema; only the prompt version differs.
class CriticProposalV3(ContractModel):
    prompt_version: Literal["search-critic-v3"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


class ScopedCriticProposalV3(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v3"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


class SearchPlanIssueV4(SearchPlanIssue):
    """The v4 answer's issue: v2 fields; the schema states the text bounds, which
    ``_check_proposal`` enforces with exact messages (ADR-060)."""

    explanation: NonBlankText = Field(json_schema_extra={"maxLength": MAX_ISSUE_TEXT})
    required_correction: NonBlankText | None = Field(
        default=None, json_schema_extra={"maxLength": MAX_ISSUE_TEXT}
    )


class CriticProposalV4(ContractModel):
    prompt_version: Literal["search-critic-v4"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


class ScopedCriticProposalV4(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v4"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


class CriticProposalV5(ContractModel):
    prompt_version: Literal["search-critic-v5"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


class ScopedCriticProposalV5(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v5"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


class CriticProposalV6(ContractModel):
    prompt_version: Literal["search-critic-v6"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


class ScopedCriticProposalV6(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v6"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssueV4, ...] = Field(json_schema_extra={"maxItems": MAX_ISSUES})
    unlisted_material_count: int = Field(ge=0)
    unlisted_warning_count: int = Field(ge=0)
    checked_categories: tuple[Category, ...]


AnyCriticProposal = (
    CriticProposal
    | ScopedCriticProposal
    | CriticProposalV3
    | ScopedCriticProposalV3
    | CriticProposalV4
    | ScopedCriticProposalV4
    | CriticProposalV5
    | ScopedCriticProposalV5
    | CriticProposalV6
    | ScopedCriticProposalV6
)


def _base_issues(issues: Sequence[SearchPlanIssue]) -> tuple[SearchPlanIssue, ...]:
    """Recorded issues are plain ``SearchPlanIssue`` values (v4 answers included)."""
    return tuple(
        i
        if type(i) is SearchPlanIssue
        else SearchPlanIssue.model_validate(i.model_dump(mode="json"))
        for i in issues
    )


def _unlisted(proposal: AnyCriticProposal) -> tuple[int, int] | None:
    if isinstance(
        proposal,
        CriticProposalV4
        | ScopedCriticProposalV4
        | CriticProposalV5
        | ScopedCriticProposalV5
        | CriticProposalV6
        | ScopedCriticProposalV6,
    ):
        return proposal.unlisted_material_count, proposal.unlisted_warning_count
    return None


def deterministic_issues(
    plan: ResearchPlan,
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    applicability: Sequence[EvidenceFamilyAssessment],
) -> list[SearchPlanIssue]:
    validate_mcu_context(plan, mcus)
    issues: list[SearchPlanIssue] = []

    def add(
        category: Category,
        explanation: str,
        mcu: MCU | None = None,
        family: EvidenceFamily | None = None,
    ) -> None:
        issues.append(
            SearchPlanIssue(
                issue_id=f"guard_{len(issues)}",
                category=category,
                severity="MATERIAL",
                mcu_id=mcu.mcu_id if mcu else None,
                evidence_family=family,
                explanation=explanation,
                required_correction=explanation,
            )
        )

    expected = {(m.mcu_id, f) for m in mcus for f in EvidenceFamily}
    actual = {(a.mcu_id, a.evidence_family) for a in applicability}
    if actual != expected or len(actual) != len(applicability):
        add(Category.FAMILY_OMISSION, "Assess every evidence family per MCU")
    if tuple(applicability) != plan.family_assessments:
        add(Category.FAMILY_OMISSION, "Plan applicability must match the assessed matrix")
    for mcu in mcus:
        for a in applicability:
            if a.mcu_id != mcu.mcu_id or a.applicability == FamilyApplicability.NOT_APPLICABLE:
                continue
            if (a.mcu_id, a.evidence_family) in plan.unsearchable:
                continue  # ADR-058 part 2: no provider; reported as BLOCKED_NO_PROVIDER
            queries = [
                q
                for q in plan.intents
                if (q.mcu_id, q.evidence_family) == (a.mcu_id, a.evidence_family)
            ]
            families = {q.query_family for q in queries}
            omitted = {
                o.query_family
                for o in plan.omissions
                if (o.mcu_id, o.evidence_family) == (a.mcu_id, a.evidence_family)
            }
            if not queries:
                add(
                    Category.FAMILY_OMISSION,
                    "Search this plausible evidence branch",
                    mcu,
                    a.evidence_family,
                )
            if (
                len(families) < 2
                or len(distinct_query_texts(queries)) < 2
                or families | omitted != set(QueryFamily)
            ):
                add(
                    Category.QUERY_FAMILY_GAP,
                    "Diversify queries and explain omissions",
                    mcu,
                    a.evidence_family,
                )
            for query_family, category in (
                (QueryFamily.HISTORICAL_TERMINOLOGY, Category.HISTORICAL_GAP),
                (QueryFamily.ADJACENT_DOMAIN, Category.ADJACENT_DOMAIN_GAP),
            ):
                if query_family not in families | omitted:
                    add(
                        category,
                        "Search this perspective or justify its omission",
                        mcu,
                        a.evidence_family,
                    )
            canonical = [q for q in queries if q.query_family == QueryFamily.DIRECT_CANONICAL]
            for q in queries:
                if (
                    q.query_family == QueryFamily.HISTORICAL_TERMINOLOGY
                    and not terms_add_perspective(q, canonical)
                ):
                    add(
                        Category.HISTORICAL_GAP,
                        "Use changed historical terminology",
                        mcu,
                        a.evidence_family,
                    )
            if mcu.relationships and not any(
                q.query_family == QueryFamily.RELATIONSHIP
                and terms_add_perspective(q, canonical, mcu=mcu)
                for q in queries
            ):
                add(
                    Category.RELATIONSHIP_GAP,
                    "Search contribution-bearing relationships",
                    mcu,
                    a.evidence_family,
                )
    for q in plan.intents:
        for key, value in q.filters.items():
            invalid = str(value) not in idea.constraints
            if key in {"to_date", "from_date"}:
                try:
                    invalid |= date.fromisoformat(str(value)) > plan.as_of
                except ValueError:
                    invalid = True
            if invalid:
                add(Category.LIMIT_OR_FILTER, "Remove or justify restrictive filters")
    return issues


# ADR-056: exact native message -> fixed (category, note). The checks are unchanged.
_KEEP = (
    " Keep status and every issue's category, severity, mcu_id and evidence_family "
    "exactly as in the rejected proposal."
)
CRITIC_NOTES: Mapping[str, tuple[str, str]] = {
    "critic must examine the complete checklist": (
        "CRITIC_CHECKLIST",
        "checked_categories lists every one of the thirteen checklist categories exactly "
        "once." + _KEEP,
    ),
    "critic issue has unknown references": (
        "CRITIC_REFERENCES",
        "Each issue's mcu_id must be an MCU ID of the plan and its query_ids must be query "
        "IDs present in the plan or plan_context; correct only the query_ids." + _KEEP,
    ),
    "duplicate review issue IDs": (
        "CRITIC_ISSUE_IDS",
        "Every issue_id must be unique and must not start with guard_ or carried_." + _KEEP,
    ),
    # ADR-058 (v3 only).
    RESERVED_ID: (
        "CRITIC_RESERVED_ID",
        "No issue_id may start with guard_, carried_ or unsearchable_; rename only the "
        "issue_id." + _KEEP,
    ),
}
# ADR-060 (v4 only): the answer bounds. Each exact message has a fixed note.
TOO_MANY_ISSUES = "critic listed more issues than the cap"
ISSUE_TEXT_TOO_LONG = "critic issue text exceeds the length limit"
SEVERITY_ORDER = "critic listed a MATERIAL issue after a lesser one"
_KEEP_V4 = (
    _KEEP + " Never lower unlisted_material_count or unlisted_warning_count; an issue "
    "removed from the list is added to the unlisted count of its severity."
)
CRITIC_NOTES_V4: Mapping[str, tuple[str, str]] = {
    **{
        message: (category, note.removesuffix(_KEEP) + _KEEP_V4)
        for message, (category, note) in CRITIC_NOTES.items()
    },
    TOO_MANY_ISSUES: (
        "CRITIC_ISSUE_CAP",
        f"List at most {MAX_ISSUES} issues: every MATERIAL issue first, then WARNING, then "
        "INFO. Remove the issues that do not fit and add each removed MATERIAL or WARNING "
        "issue to unlisted_material_count or unlisted_warning_count by its severity; INFO "
        "issues that do not fit are left out. Keep status; the status must still reflect "
        "every listed and unlisted problem." + _KEEP_V4,
    ),
    ISSUE_TEXT_TOO_LONG: (
        "CRITIC_ISSUE_TEXT",
        f"Shorten every explanation and required_correction to at most {MAX_ISSUE_TEXT} "
        "characters, stating the problem and the correction once. Change only that text."
        + _KEEP_V4,
    ),
    SEVERITY_ORDER: (
        "CRITIC_SEVERITY_ORDER",
        "List every MATERIAL issue before any WARNING or INFO issue, and every WARNING "
        "issue before any INFO issue. Change only the order." + _KEEP_V4,
    ),
}
# ADR-063 (v5 only): the contract_ prefix is reserved too.
CRITIC_NOTES_V5: Mapping[str, tuple[str, str]] = {
    **CRITIC_NOTES_V4,
    RESERVED_ID: (
        "CRITIC_RESERVED_ID",
        "No issue_id may start with guard_, carried_, unsearchable_ or contract_; rename "
        "only the issue_id." + _KEEP_V4,
    ),
}
# Unreachable here: _review downgrades PASS with a MATERIAL issue (listed or unlisted)
# before validation, and always records both unlisted counts together.
CRITIC_TERMINAL = frozenset(
    {
        "material issues prohibit PASS",
        "unlisted material problems prohibit PASS",
        "unlisted counts are recorded together",
    }
)
_STATUS_RANK = {"PASS": 0, "REVISE": 1, "BLOCKED": 2}
_SEVERITY_RANK = {"MATERIAL": 0, "WARNING": 1, "INFO": 2}


# (category, severity, mcu_id, evidence_family). ADR-058: these pinned facts and the
# plan are the only inputs of the unsearchable-scope set-aside, so v3 uses this guard.
Finding = tuple[str, str, str | None, str | None]
CriticFacts = tuple[str | None, list[Finding] | None]


def _critic_facts(data: Any) -> CriticFacts | None:
    """Status and non-INFO issue keys, each kept whenever it can be read (second
    review): a readable status is guarded even if the issues are missing or not a
    list, and readable issues are guarded even if the status is missing."""
    if not isinstance(data, dict):
        return None
    record = cast(dict[str, Any], data)
    status = json_text(record, "status", optional=True)
    if status is not None and status not in _STATUS_RANK:
        raise FactsUnreadable()
    rows = json_rows(record, "issues")
    findings: list[Finding] | None = None
    if rows is not None:
        findings = [
            (
                json_text(row, "category") or "",
                json_text(row, "severity") or "",
                json_text(row, "mcu_id", optional=True),
                json_text(row, "evidence_family", optional=True),
            )
            for row in rows
        ]
        if any(item[1] not in ("INFO", "WARNING", "MATERIAL") for item in findings):
            raise FactsUnreadable()
    if status is None and findings is None:
        return None
    return status, findings


def _keep_critic(first: CriticFacts, retry: CriticFacts) -> None:
    """ADR-056 guard: status never moves toward PASS; no non-INFO issue is dropped or
    changes category, severity or scope (only IDs/query_ids may change). If the first
    answer's status or issues could not be read, the retry may not be PASS. A first
    REVISE whose readable issues hold no MATERIAL one counts as PASS (status rule)."""
    status, findings = first
    after_status, after = retry
    if after_status is None or after is None:
        raise StepVerdictChanged()
    if (status is None or findings is None) and after_status == "PASS":
        raise StepVerdictChanged()
    # v2 has no set-aside, so every MATERIAL issue counts here (cites all True).
    if (status is None or findings is None) and _derives_pass(
        after_status, after, [True] * len(after), 0
    ):
        # ADR-060 review F1: nor may it reach PASS through the status rule.
        raise StepVerdictChanged()
    # Status rule (option B): _review turns a REVISE without MATERIAL issues into PASS,
    # so a retry PASS on such a first answer does not move toward PASS.
    if status == "REVISE" and findings is not None and all(f[1] != "MATERIAL" for f in findings):
        status = "PASS"
    if status is not None and _STATUS_RANK[after_status] < _STATUS_RANK[status]:
        raise StepVerdictChanged()
    remaining = list(after)
    for key in findings or ():
        if key[1] == "INFO":
            continue
        if key not in remaining:
            raise StepVerdictChanged()
        remaining.remove(key)


def _derives_pass(
    status: str, findings: Sequence[Finding], cites: Sequence[bool] | None, unlisted: int
) -> bool:
    """ADR-060 review F1: whether an answer may derive a PASS review in ``_review``.

    True unless it is BLOCKED, counts an unlisted MATERIAL problem, or lists a MATERIAL
    issue the ADR-058 set-aside can never touch (one that cites a query or names no
    evidence family). Without citations, only a MATERIAL issue naming no family counts.
    """
    if status == "BLOCKED" or unlisted > 0:
        return False
    return not any(
        f[1] == "MATERIAL" and (f[3] is None or (cites is not None and cites[i]))
        for i, f in enumerate(findings)
    )


_keep_findings: StepGuard[CriticFacts] = StepGuard(_critic_facts, _keep_critic)


# ADR-058 v3: each non-INFO finding also pins whether it cites any query, because the
# unsearchable-scope set-aside never applies to an issue that cites one.
CitedFacts = tuple[CriticFacts, list[bool] | None]


def _cited_facts(data: Any) -> CitedFacts | None:
    """The v2 facts plus, per issue in the same order, whether it cites any query.
    Citations that cannot be read leave the per-issue list unreadable (``None``)."""
    base = _critic_facts(data)
    if base is None:
        return None
    rows = json_rows(data, "issues") if base[1] is not None else None
    cites: list[bool] | None = None
    if rows is not None:
        cites = []
        for row in rows:
            raw: Any = row.get("query_ids", [])
            if raw is None:
                raw = []
            if not isinstance(raw, list):
                cites = None
                break
            ids = cast(list[Any], raw)
            if not all(isinstance(i, str) for i in ids):
                cites = None
                break
            cites.append(len(ids) > 0)
    return base, cites


def _keep_cited(first: CitedFacts, retry: CitedFacts) -> None:
    """The v2 guard, and a first-answer non-INFO issue that cites a query is matched only
    by a retry issue that still cites one, so a retry cannot shed a citation to have its
    issue set aside. Adding or changing a citation is allowed. If the first answer's
    citations cannot be read, the retry may not be PASS."""
    (status, findings), cites = first
    (after_status, after), after_cites = retry
    _keep_critic((status, findings), (after_status, after))
    assert after is not None and after_status is not None
    if (status is None or findings is None or cites is None) and _derives_pass(
        after_status, after, after_cites, 0
    ):
        # ADR-060 review F1: an unread first verdict may not reach PASS after the
        # status rule or the set-aside either.
        raise StepVerdictChanged()
    if findings is None:
        return
    if cites is None:
        if after_status == "PASS":
            raise StepVerdictChanged()
        return
    if after_cites is None:
        raise StepVerdictChanged()
    remaining = list(zip(after, after_cites, strict=True))
    # Cited first findings first, so an uncited one never takes the only cited match.
    order = sorted(range(len(findings)), key=lambda i: not cites[i])
    for index in order:
        key, cited = findings[index], cites[index]
        if key[1] == "INFO":
            continue
        candidates = [r for r in remaining if r[0] == key and (r[1] or not cited)]
        if not candidates:
            raise StepVerdictChanged()
        # Prefer an uncited match for an uncited finding, keeping cited ones for others.
        pick = next((r for r in candidates if r[1] == cited), candidates[0])
        remaining.remove(pick)


_keep_findings_v3: StepGuard[CitedFacts] = StepGuard(_cited_facts, _keep_cited)


@dataclass(frozen=True, slots=True)
class V4Facts:
    """ADR-060: the v3 facts plus the unlisted counts (``None`` when unreadable).

    ``complete`` is False for facts read from the prefix of a cut-off answer whose
    issue list was not read whole: its issues are only those completely present, so a
    REVISE never counts as PASS and the prefix never shows PASS."""

    cited: CitedFacts
    unlisted: tuple[int, int] | None
    complete: bool = True


def _count(record: Mapping[str, Any], key: str) -> int | None:
    value = record.get(key)
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise FactsUnreadable()
    return value


def _v4_facts(data: Any, *, complete: bool = True) -> V4Facts | None:
    cited = _cited_facts(data)
    if cited is None:
        return None
    record = cast(dict[str, Any], data)
    material = _count(record, "unlisted_material_count")
    warning = _count(record, "unlisted_warning_count")
    unlisted = None if material is None or warning is None else (material, warning)
    return V4Facts(cited, unlisted, complete)


def _keep_v4(first: V4Facts, retry: V4Facts) -> None:
    """The v3 guard with unlisted counts: status never moves toward PASS; a first
    non-INFO issue is kept (category, severity, scope, citing) or moved into the
    unlisted count of its severity; an unlisted count never falls. A first REVISE counts
    as PASS only if complete with no MATERIAL issue, listed or unlisted. If the first
    status, issues, citations or counts cannot be read, the retry may not be PASS."""
    (status, findings), cites = first.cited
    (after_status, after), after_cites = retry.cited
    if after_status is None or after is None or after_cites is None or retry.unlisted is None:
        raise StepVerdictChanged()
    unknown = status is None or findings is None or cites is None or first.unlisted is None
    if unknown and (
        after_status == "PASS" or _derives_pass(after_status, after, after_cites, retry.unlisted[0])
    ):
        # Review F1: judged by the outcome _review and the set-aside could derive, not
        # by the model's raw status.
        raise StepVerdictChanged()
    before_unlisted = first.unlisted or (0, 0)
    if (
        first.complete
        and status == "REVISE"
        and findings is not None
        and all(f[1] != "MATERIAL" for f in findings)
        and first.unlisted is not None
        and first.unlisted[0] == 0
    ):
        status = "PASS"
    if status is not None and _STATUS_RANK[after_status] < _STATUS_RANK[status]:
        raise StepVerdictChanged()
    if findings is None:
        return
    remaining = list(zip(after, after_cites, strict=True))
    marks = cites if cites is not None else [False] * len(findings)
    dropped = {"MATERIAL": 0, "WARNING": 0}
    order = sorted(range(len(findings)), key=lambda i: not marks[i])
    for index in order:
        key, cited = findings[index], marks[index]
        if key[1] == "INFO":
            continue
        candidates = [r for r in remaining if r[0] == key and (r[1] or not cited)]
        if not candidates:
            dropped[key[1]] += 1
            continue
        pick = next((r for r in candidates if r[1] == cited), candidates[0])
        remaining.remove(pick)
    after_material, after_warning = retry.unlisted
    if (
        after_material < before_unlisted[0] + dropped["MATERIAL"]
        or after_warning < before_unlisted[1] + dropped["WARNING"]
    ):
        raise StepVerdictChanged()


def _v4_prefix_facts(data: Any, cut: str | None) -> V4Facts | None:
    """Facts of a cut-off v4 answer. Review F2: complete only if the whole issues list
    was read (present and not the member that was cut)."""
    return _v4_facts(data, complete=isinstance(data, dict) and "issues" in data and cut != "issues")


_keep_findings_v4: StepGuard[V4Facts] = StepGuard(_v4_facts, _keep_v4, prefix=_v4_prefix_facts)


def _prefix_shows_pass(facts: Any) -> bool:
    """ADR-060: a cut-off v4 answer's prefix shows PASS only if its status is PASS, no
    complete listed issue is MATERIAL and both counts were read with none MATERIAL."""
    if not isinstance(facts, V4Facts) or not facts.complete:
        return False  # review F2: a cut issue list never shows PASS
    (status, findings), _ = facts.cited
    return (
        status == "PASS"
        and findings is not None
        and all(f[1] != "MATERIAL" for f in findings)
        and facts.unlisted is not None
        and facts.unlisted[0] == 0
    )


# ADR-060: the critic's favourable outcome is a PASS review (the code-derived status,
# after the status rule and the set-aside). After an unreadable first answer it is
# refused unless the answer's readable prefix already showed PASS.
CRITIC_TRUNCATION: TruncationRetry[SearchPlanReview] = TruncationRetry(
    favourable=lambda review: review.status == "PASS",
    prefix_favourable=_prefix_shows_pass,
)


@dataclass(frozen=True, slots=True)
class V5Facts(V4Facts):
    """ADR-063: the v4 facts plus, per issue in the same order, whether it is a MATERIAL
    issue that stays MATERIAL after both set-asides (ADR-058 unsearchable scope and the
    provider-contract demand rule). ``None`` when the issues cannot be read as issues."""

    stands: list[bool] | None = None


def _issue_stands(plan: ResearchPlan, issue: SearchPlanIssue) -> bool:
    return (
        issue.severity == "MATERIAL"
        and not unsearchable_scope(plan, issue)
        and contract_demand(plan, issue) is None
    )


def _v5_facts(plan: ResearchPlan, data: Any, *, complete: bool = True) -> V5Facts | None:
    base = _v4_facts(data, complete=complete)
    if base is None:
        return None
    stands: list[bool] | None = None
    rows = json_rows(data, "issues") if base.cited[0][1] is not None else None
    if rows is not None:
        try:
            stands = [_issue_stands(plan, SearchPlanIssue.model_validate(row)) for row in rows]
        except ValidationError:
            stands = None
    return V5Facts(base.cited, base.unlisted, base.complete, stands)


def _keep_v5(first: V4Facts, retry: V4Facts) -> None:
    """The v4 guard, and the set-aside decision is pinned like v3 pins citing: a first
    non-INFO issue that stands (stays MATERIAL after both set-asides) is matched only by
    a retry issue that also stands, or is absorbed by the unlisted MATERIAL count. If the
    first answer's facts cannot be read, the retry may not derive PASS through either
    set-aside. ``stands`` that cannot be read count as standing for the first answer
    and refuse the retry."""
    _keep_v4(first, retry)
    assert isinstance(first, V5Facts) and isinstance(retry, V5Facts)
    (status, findings), cites = first.cited
    (after_status, after), after_cites = retry.cited
    assert after_status is not None and after is not None and after_cites is not None
    assert retry.unlisted is not None
    if retry.stands is None:
        raise StepVerdictChanged()
    unknown = (
        status is None
        or findings is None
        or cites is None
        or first.unlisted is None
        or first.stands is None
    )
    if (
        unknown
        and after_status != "BLOCKED"
        and retry.unlisted[0] == 0
        and not any(f[1] == "MATERIAL" and retry.stands[i] for i, f in enumerate(after))
    ):
        raise StepVerdictChanged()
    if findings is None:
        return
    first_cites = cites if cites is not None else [False] * len(findings)
    first_stands = (
        first.stands if first.stands is not None else [f[1] == "MATERIAL" for f in findings]
    )
    marks = list(zip(first_cites, first_stands, strict=True))
    remaining = list(zip(after, zip(after_cites, retry.stands, strict=True), strict=True))
    dropped = {"MATERIAL": 0, "WARNING": 0}
    for index in sorted(range(len(findings)), key=lambda i: -sum(marks[i])):
        key, mark = findings[index], marks[index]
        if key[1] == "INFO":
            continue
        candidates = [
            r for r in remaining if r[0] == key and r[1][0] >= mark[0] and r[1][1] >= mark[1]
        ]
        if not candidates:
            dropped[key[1]] += 1
            continue
        remaining.remove(next((r for r in candidates if r[1] == mark), candidates[0]))
    before = first.unlisted or (0, 0)
    if (
        retry.unlisted[0] < before[0] + dropped["MATERIAL"]
        or retry.unlisted[1] < before[1] + dropped["WARNING"]
    ):
        raise StepVerdictChanged()


def _findings_v5(plan: ResearchPlan) -> StepGuard[V4Facts]:
    """The v5 guard reads the plan: the set-aside decision depends on its queries."""

    def facts(data: Any) -> V4Facts | None:
        return _v5_facts(plan, data)

    def prefix(data: Any, cut: str | None) -> V4Facts | None:
        whole = isinstance(data, dict) and "issues" in data and cut != "issues"
        return _v5_facts(plan, data, complete=whole)

    return StepGuard(facts, _keep_v5, prefix=prefix)


def _unwrapped[T](build: Callable[[], T]) -> T:
    try:
        return build()
    except ValidationError as error:
        raise native_value_error(error) from error


class SearchPlanCritic:
    def __init__(
        self,
        runner: SemanticRunner,
        *,
        reask: StepReask | None = None,
        critic_version: CriticVersion = "search-critic-v2",
    ) -> None:
        # ADR-056: ``reask`` is set only by the reference profile; None is unchanged.
        # ADR-058: ``search-critic-v3`` (reference profile only) adds the design rules
        # and the unsearchable-scope set-aside; the v2 default is unchanged.
        self.runner = runner
        self.reask = reask
        self.critic_version = critic_version
        self.set_asides: list[ScopeSetAside | ContractDemandSetAside] = []
        self._rounds = 0

    @property
    def v3(self) -> bool:
        """v3 or later: design rules, reserved IDs and the set-aside (ADR-058)."""
        return self.critic_version in (
            "search-critic-v3",
            "search-critic-v4",
            "search-critic-v5",
            "search-critic-v6",
        )

    @property
    def v4(self) -> bool:
        """ADR-060: the bounded answer with unlisted counts (v4 and later)."""
        return self.critic_version in ("search-critic-v4", "search-critic-v5", "search-critic-v6")

    @property
    def v5(self) -> bool:
        """ADR-063: the provider query contract and its demand set-aside (v5 and v6)."""
        return self.critic_version in ("search-critic-v5", "search-critic-v6")

    @property
    def v6(self) -> bool:
        """ADR-066: v5 plus the idea-context rule (prompt text and version only)."""
        return self.critic_version == "search-critic-v6"

    def _model_issues(
        self,
        plan: ResearchPlan,
        issues: Sequence[SearchPlanIssue],
        version: str,
        log: list[ScopeSetAside | ContractDemandSetAside],
    ) -> tuple[SearchPlanIssue, ...]:
        """ADR-058: v3 sets aside model issues whose whole scope is unsearchable. ADR-063:
        v5 then records contract-only demands as WARNING."""
        if not self.v3:
            return tuple(issues)
        recorded, rows = set_aside(plan, issues, review_round=self._rounds, version=version)
        log[:] = rows
        if self.v5:
            recorded, demands = set_aside_contract_demands(
                plan, recorded, review_round=self._rounds, version=version
            )
            log.extend(demands)
        return recorded

    def _require_scope(self, plan: ResearchPlan) -> None:
        if self.v5 and plan.searchable_families is None:
            raise ValueError(f"{self.critic_version} requires a research-plan-v2")

    def _scope_block(self, plan: ResearchPlan) -> list[ContextBlock]:
        """ADR-063 (v5 only): the contract version and the searchable families."""
        if not self.v5:
            return []
        return [
            ContextBlock(
                label="search_scope",
                text=canonical_json(
                    {
                        "query_contract": PROVIDER_QUERY_CONTRACT.version,
                        "searchable_families": [f.value for f in plan.searchable_families or ()],
                    }
                ),
            )
        ]

    async def _run[P: AnyCriticProposal](
        self,
        spec: SemanticTaskSpec[P],
        instruction: str,
        context: list[ContextBlock],
        finish: Callable[[P], SearchPlanReview],
        plan: ResearchPlan,
    ) -> SearchPlanReview:
        if self.reask is None:
            review = finish(await self.runner.run(spec, instruction, context))
            self._rounds += 1
            return review
        _, review = await run_step_reask(
            self.reask,
            self.runner,
            spec,
            instruction,
            context,
            check=lambda proposal: _unwrapped(lambda: finish(proposal)),
            notes=CRITIC_NOTES_V5 if self.v5 else CRITIC_NOTES_V4 if self.v4 else CRITIC_NOTES,
            judge="search-plan review check",
            scope="plan",
            guard=_findings_v5(plan)
            if self.v5
            else _keep_findings_v4
            if self.v4
            else _keep_findings_v3
            if self.v3
            else _keep_findings,
            truncation=CRITIC_TRUNCATION,
            # ADR-075: name the issues at fault (positions, enums, fixed phrases only).
            detail=lambda proposal, message: describe_faults(
                critique_faults(
                    message,
                    proposal.checked_categories,
                    proposal.issues,
                    plan,
                    max_issues=MAX_ISSUES,
                    max_text=MAX_ISSUE_TEXT,
                    v5=self.v5,
                ),
                CRITIQUE_FAULT_RULE,
            ),
        )
        self._rounds += 1
        return review

    async def review(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        applicability: Sequence[EvidenceFamilyAssessment],
        plan: ResearchPlan,
    ) -> SearchPlanReview:
        validate_mcu_context(plan, mcus)
        self._require_scope(plan)
        version = (
            CRITIC_V6_VERSION
            if self.v6
            else CRITIC_V5_VERSION
            if self.v5
            else CRITIC_V4_VERSION
            if self.v4
            else CRITIC_V3_VERSION
            if self.v3
            else CRITIC_VERSION
        )
        accepted: list[ScopeSetAside | ContractDemandSetAside] = []

        def finish(
            proposal: CriticProposal
            | CriticProposalV3
            | CriticProposalV4
            | CriticProposalV5
            | CriticProposalV6,
        ) -> SearchPlanReview:
            _check_proposal(
                plan,
                proposal.checked_categories,
                proposal.issues,
                v3=self.v3,
                v4=self.v4,
                v5=self.v5,
            )
            rows: list[ScopeSetAside | ContractDemandSetAside] = []
            issues = (
                *self._model_issues(plan, _base_issues(proposal.issues), version, rows),
                *deterministic_issues(plan, idea, mcus, applicability),
            )
            review = _review(plan, proposal.status, issues, version, _unlisted(proposal))
            accepted[:] = [r.model_copy(update={"review_id": review.review_id}) for r in rows]
            return review

        spec: (
            SemanticTaskSpec[CriticProposal]
            | SemanticTaskSpec[CriticProposalV3]
            | SemanticTaskSpec[CriticProposalV4]
            | SemanticTaskSpec[CriticProposalV5]
            | SemanticTaskSpec[CriticProposalV6]
        ) = (
            SemanticTaskSpec("criticize_search", CRITIC_V6_VERSION, CriticProposalV6)
            if self.v6
            else SemanticTaskSpec("criticize_search", CRITIC_V5_VERSION, CriticProposalV5)
            if self.v5
            else SemanticTaskSpec("criticize_search", CRITIC_V4_VERSION, CriticProposalV4)
            if self.v4
            else SemanticTaskSpec("criticize_search", CRITIC_V3_VERSION, CriticProposalV3)
            if self.v3
            else SemanticTaskSpec("criticize_search", CRITIC_VERSION, CriticProposal)
        )
        review = await self._run(
            spec,
            CRITIC_V6
            if self.v6
            else CRITIC_V5
            if self.v5
            else CRITIC_V4
            if self.v4
            else CRITIC_V3
            if self.v3
            else CRITIC,
            [
                ContextBlock(label="idea", text=idea.model_dump_json()),
                ContextBlock(
                    label="mcus", text=canonical_json([m.model_dump(mode="json") for m in mcus])
                ),
                ContextBlock(
                    label="applicability",
                    text=canonical_json(
                        [a.model_dump(mode="json") for a in _shown(plan, applicability)]
                    ),
                ),
                ContextBlock(label="plan", text=_plan_view(plan)),
                *self._scope_block(plan),
            ],
            finish,
            plan,
        )
        self.set_asides.extend(accepted)
        return review

    async def review_changed(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        applicability: Sequence[EvidenceFamilyAssessment],
        plan: ResearchPlan,
        changed: Sequence[str],
        prior_plan: ResearchPlan,
        prior_review: SearchPlanReview,
    ) -> SearchPlanReview:
        """ADR-055 part B: critique only the changed MCUs' slices.

        The critic sees the changed slices in full and every other MCU's queries as
        ``plan_context``. Issues may reference any MCU or query of the whole plan. The
        prior review's issues scoped only to unchanged MCUs are carried forward with
        their severity; the deterministic guards run on the whole plan; the same
        MATERIAL rule decides the status.
        """
        validate_mcu_context(plan, mcus)
        self._require_scope(plan)
        scope = set(changed)
        if not scope or not scope <= set(plan.mcu_ids) or prior_plan.mcu_ids != plan.mcu_ids:
            raise ValueError("scoped re-critique requires changed MCUs of the same plan")
        if prior_review.has_unlisted:
            # ADR-060: unlisted problems have no scope; only a full critique judges them.
            raise ValueError("scoped re-critique cannot carry unlisted problems")
        piece = plan.model_dump(
            mode="json", exclude={"reviewed", "review_id", "review", "unsearchable_branches"}
        )
        changed_ids: list[JsonValue] = [m for m in plan.mcu_ids if m in scope]
        piece["mcu_ids"] = changed_ids
        for key in ("family_assessments", "intents", "omissions"):
            piece[key] = [item for item in piece[key] if item["mcu_id"] in scope]
        piece["family_assessments"] = [
            a.model_dump(mode="json")
            for a in _shown(plan, plan.family_assessments)
            if a.mcu_id in scope
        ]
        others: list[JsonValue] = [
            {
                "query_id": q.query_id,
                "mcu_id": q.mcu_id,
                "evidence_family": q.evidence_family.value,
                "query_family": q.query_family.value,
                "text": q.text,
            }
            for q in plan.intents
            if q.mcu_id not in scope
        ]

        version = (
            CRITIC_SCOPED_V6_VERSION
            if self.v6
            else CRITIC_SCOPED_V5_VERSION
            if self.v5
            else CRITIC_SCOPED_V4_VERSION
            if self.v4
            else CRITIC_SCOPED_V3_VERSION
            if self.v3
            else CRITIC_SCOPED_VERSION
        )
        accepted: list[ScopeSetAside | ContractDemandSetAside] = []

        def finish(
            proposal: ScopedCriticProposal
            | ScopedCriticProposalV3
            | ScopedCriticProposalV4
            | ScopedCriticProposalV5
            | ScopedCriticProposalV6,
        ) -> SearchPlanReview:
            _check_proposal(
                plan,
                proposal.checked_categories,
                proposal.issues,
                v3=self.v3,
                v4=self.v4,
                v5=self.v5,
            )
            rows: list[ScopeSetAside | ContractDemandSetAside] = []
            model_issues = self._model_issues(plan, _base_issues(proposal.issues), version, rows)
            prior_guards = deterministic_issues(prior_plan, idea, mcus, applicability)
            owner = {q.query_id: q.mcu_id for q in prior_plan.intents}
            carried: list[SearchPlanIssue] = []
            for issue in prior_review.issues:
                if issue in prior_guards:
                    continue  # recomputed on the whole current plan below
                touched = {owner[q] for q in issue.query_ids if q in owner}
                if issue.mcu_id is not None:
                    touched.add(issue.mcu_id)
                if touched and not touched & scope:
                    carried.append(
                        issue.model_copy(update={"issue_id": "carried_" + issue.issue_id})
                    )
            issues = (
                *model_issues,
                *carried,
                *deterministic_issues(plan, idea, mcus, applicability),
            )
            review = _review(plan, proposal.status, issues, version, _unlisted(proposal))
            accepted[:] = [r.model_copy(update={"review_id": review.review_id}) for r in rows]
            return review

        spec: (
            SemanticTaskSpec[ScopedCriticProposal]
            | SemanticTaskSpec[ScopedCriticProposalV3]
            | SemanticTaskSpec[ScopedCriticProposalV4]
            | SemanticTaskSpec[ScopedCriticProposalV5]
            | SemanticTaskSpec[ScopedCriticProposalV6]
        ) = (
            SemanticTaskSpec("criticize_search", CRITIC_SCOPED_V6_VERSION, ScopedCriticProposalV6)
            if self.v6
            else SemanticTaskSpec(
                "criticize_search", CRITIC_SCOPED_V5_VERSION, ScopedCriticProposalV5
            )
            if self.v5
            else SemanticTaskSpec(
                "criticize_search", CRITIC_SCOPED_V4_VERSION, ScopedCriticProposalV4
            )
            if self.v4
            else SemanticTaskSpec(
                "criticize_search", CRITIC_SCOPED_V3_VERSION, ScopedCriticProposalV3
            )
            if self.v3
            else SemanticTaskSpec("criticize_search", CRITIC_SCOPED_VERSION, ScopedCriticProposal)
        )
        review = await self._run(
            spec,
            CRITIC_SCOPED_V6
            if self.v6
            else CRITIC_SCOPED_V5
            if self.v5
            else CRITIC_SCOPED_V4
            if self.v4
            else CRITIC_SCOPED_V3
            if self.v3
            else CRITIC_SCOPED,
            [
                ContextBlock(label="idea", text=idea.model_dump_json()),
                ContextBlock(
                    label="critique_scope",
                    text=canonical_json(
                        {
                            "changed_mcu_ids": changed_ids,
                            "mcu_count": len(plan.mcu_ids),
                        }
                    ),
                ),
                ContextBlock(
                    label="mcus",
                    text=canonical_json(
                        [m.model_dump(mode="json") for m in mcus if m.mcu_id in scope]
                    ),
                ),
                ContextBlock(
                    label="applicability",
                    text=canonical_json(
                        [
                            a.model_dump(mode="json")
                            for a in _shown(plan, applicability)
                            if a.mcu_id in scope
                        ]
                    ),
                ),
                ContextBlock(label="plan", text=canonical_json(piece)),
                ContextBlock(label="plan_context", text=canonical_json(others)),
                *self._scope_block(plan),
            ],
            finish,
            plan,
        )
        self.set_asides.extend(accepted)
        return review


def _shown(
    plan: ResearchPlan, applicability: Sequence[EvidenceFamilyAssessment]
) -> list[EvidenceFamilyAssessment]:
    """ADR-058 part 2: a research-plan-v2 critic sees only searchable families' rows."""
    searchable = plan.searchable_families
    return [a for a in applicability if searchable is None or a.evidence_family in searchable]


def _plan_view(plan: ResearchPlan) -> str:
    """The plan block: unchanged for v1; for v2 without unsearchable rows."""
    if plan.searchable_families is None:
        return plan.model_dump_json()
    view = plan.model_dump(mode="json", exclude={"unsearchable_branches"})
    view["family_assessments"] = [
        a.model_dump(mode="json") for a in _shown(plan, plan.family_assessments)
    ]
    return canonical_json(view)


def _check_proposal(
    plan: ResearchPlan,
    checked_categories: Sequence[Category],
    issues: Sequence[SearchPlanIssue],
    *,
    v3: bool = False,
    v4: bool = False,
    v5: bool = False,
) -> None:
    if set(checked_categories) != set(Category) or len(checked_categories) != len(Category):
        raise ValueError("critic must examine the complete checklist")
    if v4:
        # ADR-060: the answer bounds stated in the v4 prompt.
        if len(issues) > MAX_ISSUES:
            raise ValueError("critic listed more issues than the cap")
        if any(
            len(i.explanation) > MAX_ISSUE_TEXT or len(i.required_correction or "") > MAX_ISSUE_TEXT
            for i in issues
        ):
            raise ValueError("critic issue text exceeds the length limit")
        ranks = [_SEVERITY_RANK[i.severity] for i in issues]
        if ranks != sorted(ranks):
            raise ValueError("critic listed a MATERIAL issue after a lesser one")
    reserved = RESERVED_PREFIXES_V5 if v5 else RESERVED_PREFIXES
    if v3 and any(i.issue_id.startswith(reserved) for i in issues):
        raise ValueError("critic issue ID uses a reserved prefix")
    known_queries = {q.query_id for q in plan.intents}
    for issue in issues:
        if (
            issue.mcu_id is not None
            and issue.mcu_id not in plan.mcu_ids
            or issue.evidence_family is not None
            and issue.evidence_family not in EvidenceFamily
            or not set(issue.query_ids) <= known_queries
        ):
            raise ValueError("critic issue has unknown references")


def _review(
    plan: ResearchPlan,
    status: Literal["PASS", "REVISE", "BLOCKED"],
    issues: tuple[SearchPlanIssue, ...],
    version: str,
    unlisted: tuple[int, int] | None = None,
) -> SearchPlanReview:
    # Status rule: MATERIAL issues (model, carried or guard) decide PASS versus REVISE;
    # WARNING and INFO issues stay recorded. A model BLOCKED is kept. ADR-060 (v4): a
    # MATERIAL problem the critic counted but did not list is a MATERIAL issue here; it
    # has no scope, so the set-aside never applies to it.
    material = any(i.severity == "MATERIAL" for i in issues) or bool(unlisted and unlisted[0])
    if status == "PASS" and material:
        status = "REVISE"
    elif status == "REVISE" and not material:
        status = "PASS"
    identity: list[Any] = [plan.content_hash(), [i.model_dump(mode="json") for i in issues], status]
    if unlisted is not None:
        identity.append(list(unlisted))  # v1-v3 review IDs are unchanged
    return SearchPlanReview(
        review_id="review_" + canonical_hash(identity),
        plan_hash=plan.content_hash(),
        status=status,
        issues=issues,
        critic_prompt_version=version,
        unlisted_material_count=unlisted[0] if unlisted else None,
        unlisted_warning_count=unlisted[1] if unlisted else None,
    )


def bind_review(plan: ResearchPlan, review: SearchPlanReview) -> ResearchPlan:
    if review.status != "PASS":
        raise ValueError("only PASS can authorize screening")
    return ResearchPlan.model_validate(
        {**plan.model_dump(), "reviewed": True, "review_id": review.review_id, "review": review}
    )
