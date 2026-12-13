from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any, Literal, cast

from pydantic import JsonValue, ValidationError

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.claim_check import (
    CLAIM_INCOMPLETE,
    RESERVED_ID,
    RESERVED_PREFIXES,
    ClaimCheck,
    CriticIssueV3,
    check_claims,
    claim_complete,
    scope_complete,
)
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
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.query_validation import (
    distinct_query_texts,
    terms_add_perspective,
    validate_mcu_context,
)
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepVerdictChanged,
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


# ADR-058 part 1 (reference profile only): two design rules and the structured absence
# claim that the application checks against the plan (research/claim_check.py).
CRITIC_V3_VERSION = "search-critic-v3"
_V3_RULES = """
Design rules. DIRECT_CANONICAL queries keep the user's own wording by design; other query
families translate it. Do not raise a MATERIAL issue because a DIRECT_CANONICAL query uses
the user's terms. When the idea's unknowns declare an ambiguity (for example several
readings of a relationship), that is an input limitation, not a plan defect: if every
stated reading is searched, do not raise a MATERIAL issue about the ambiguity. Evidence
families absent from the applicability block have no search provider in this run; they
are recorded as coverage limitations outside the plan and are not plan defects.
Absence claims. When a MATERIAL issue claims that something is absent from the plan, also
give absence_claim, scoped by the issue's own mcu_id and evidence_family: EVIDENCE_FAMILY
(set evidence_family; mcu_id optional), BRANCH (set mcu_id and evidence_family), UNIT (set
mcu_id only), QUERY_FAMILY (set mcu_id and query_family; evidence_family optional) or
READING (set mcu_id and reading_terms, the exact words a query must contain to search each
missing reading; evidence_family optional). Use FAMILY_OMISSION only for an evidence family
or branch with no queries; a missing query family is a QUERY_FAMILY_GAP. The application
checks every absence claim against the plan; a claim the plan disproves is recorded as a
rejected claim. Issue IDs must not start with guard_, carried_ or rejected_claim_."""
CRITIC_V3 = CRITIC + _V3_RULES

_SCOPED_SUFFIX = CRITIC_SCOPED.removeprefix(CRITIC)
CRITIC_SCOPED_V3_VERSION = "search-critic-changed-mcus-v3"
CRITIC_SCOPED_V3 = CRITIC_V3 + _SCOPED_SUFFIX

CriticVersion = Literal["search-critic-v2", "search-critic-v3"]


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


class CriticProposalV3(ContractModel):
    prompt_version: Literal["search-critic-v3"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[CriticIssueV3, ...]
    checked_categories: tuple[Category, ...]


class ScopedCriticProposalV3(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v3"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[CriticIssueV3, ...]
    checked_categories: tuple[Category, ...]


AnyCriticProposal = (
    CriticProposal | ScopedCriticProposal | CriticProposalV3 | ScopedCriticProposalV3
)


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
    CLAIM_INCOMPLETE: (
        "CRITIC_ABSENCE_CLAIM",
        "An absence_claim is scoped by its issue's mcu_id and evidence_family: "
        "EVIDENCE_FAMILY needs evidence_family; BRANCH needs mcu_id and evidence_family; "
        "UNIT needs mcu_id and no evidence_family; QUERY_FAMILY needs mcu_id and "
        "query_family; READING needs mcu_id and nonempty reading_terms with words. Only "
        "QUERY_FAMILY sets query_family and only READING sets reading_terms. Remove each "
        "absence_claim that breaks these rules and keep its issue; do not complete or "
        "change it." + _KEEP,
    ),
    RESERVED_ID: (
        "CRITIC_RESERVED_ID",
        "No issue_id may start with guard_, carried_ or rejected_claim_; rename only the "
        "issue_id." + _KEEP,
    ),
}
# Unreachable here: _review downgrades PASS with a MATERIAL issue before validation.
CRITIC_TERMINAL = frozenset({"material issues prohibit PASS"})
_STATUS_RANK = {"PASS": 0, "REVISE": 1, "BLOCKED": 2}


# (category, severity, mcu_id, evidence_family, absence claim); the claim is read only
# for v3 (ADR-058) and is None for v2.
Finding = tuple[str, str, str | None, str | None, str | None]
CriticFacts = tuple[str | None, list[Finding] | None]


def _claim_fact(row: Mapping[str, Any], claims: bool) -> str | None:
    """ADR-058: the absence claim as a canonical key, so the guard pins it. An
    incomplete claim reads as no claim: its answer is rejected, and the retry may only
    drop it (the issue then stands), never complete or change it."""
    if not claims or row.get("absence_claim") is None:
        return None
    claim = row["absence_claim"]
    if not isinstance(claim, dict):
        raise FactsUnreadable()
    record = cast(dict[str, Any], claim)
    terms = record.get("reading_terms", [])
    if not isinstance(terms, list) or not all(isinstance(t, str) for t in cast(list[Any], terms)):
        raise FactsUnreadable()
    kind = json_text(record, "kind")
    query_family = json_text(record, "query_family", optional=True)
    if not scope_complete(
        kind or "",
        json_text(row, "mcu_id", optional=True),
        json_text(row, "evidence_family", optional=True),
        query_family,
        cast(list[str], terms),
    ):
        return None
    key: list[JsonValue] = [
        kind,
        query_family,
        cast(
            list[JsonValue],
            sorted(" ".join(t.casefold().split()) for t in cast(list[str], terms)),
        ),
    ]
    return canonical_json(key)


def _critic_facts(data: Any, claims: bool = False) -> CriticFacts | None:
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
                _claim_fact(row, claims),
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


_keep_findings: StepGuard[CriticFacts] = StepGuard(_critic_facts, _keep_critic)
# ADR-058: v3 also pins each non-INFO issue's absence claim, the only input of the
# claim check besides the pinned category, severity and scope and the plan.
_keep_findings_v3: StepGuard[CriticFacts] = StepGuard(
    lambda data: _critic_facts(data, claims=True), _keep_critic
)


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
        # and the absence-claim check; the v2 default is unchanged.
        self.runner = runner
        self.reask = reask
        self.critic_version = critic_version
        self.claim_checks: list[ClaimCheck] = []
        self._rounds = 0

    @property
    def v3(self) -> bool:
        return self.critic_version == "search-critic-v3"

    def _model_issues(
        self,
        plan: ResearchPlan,
        issues: Sequence[SearchPlanIssue],
        version: str,
        log: list[ClaimCheck],
    ) -> tuple[SearchPlanIssue, ...]:
        """ADR-058: v3 checks the model's MATERIAL absence claims; v2 is unchanged."""
        if not self.v3:
            return tuple(issues)
        recorded, rows = check_claims(plan, issues, review_round=self._rounds, version=version)
        log[:] = rows
        return recorded

    async def _run[P: AnyCriticProposal](
        self,
        spec: SemanticTaskSpec[P],
        instruction: str,
        context: list[ContextBlock],
        finish: Callable[[P], SearchPlanReview],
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
            notes=CRITIC_NOTES,
            judge="search-plan review check",
            scope="plan",
            guard=_keep_findings_v3 if self.v3 else _keep_findings,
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
        version = CRITIC_V3_VERSION if self.v3 else CRITIC_VERSION
        accepted: list[ClaimCheck] = []

        def finish(proposal: CriticProposal | CriticProposalV3) -> SearchPlanReview:
            _check_proposal(plan, proposal.checked_categories, proposal.issues, v3=self.v3)
            rows: list[ClaimCheck] = []
            issues = (
                *self._model_issues(plan, proposal.issues, version, rows),
                *deterministic_issues(plan, idea, mcus, applicability),
            )
            review = _review(plan, proposal.status, issues, version)
            accepted[:] = rows
            return review

        review = await self._run(
            SemanticTaskSpec("criticize_search", CRITIC_V3_VERSION, CriticProposalV3)
            if self.v3
            else SemanticTaskSpec("criticize_search", CRITIC_VERSION, CriticProposal),
            CRITIC_V3 if self.v3 else CRITIC,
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
            ],
            finish,
        )
        self.claim_checks.extend(accepted)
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
        scope = set(changed)
        if not scope or not scope <= set(plan.mcu_ids) or prior_plan.mcu_ids != plan.mcu_ids:
            raise ValueError("scoped re-critique requires changed MCUs of the same plan")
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

        version = CRITIC_SCOPED_V3_VERSION if self.v3 else CRITIC_SCOPED_VERSION
        accepted: list[ClaimCheck] = []

        def finish(proposal: ScopedCriticProposal | ScopedCriticProposalV3) -> SearchPlanReview:
            _check_proposal(plan, proposal.checked_categories, proposal.issues, v3=self.v3)
            rows: list[ClaimCheck] = []
            model_issues = self._model_issues(plan, proposal.issues, version, rows)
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
            review = _review(plan, proposal.status, issues, version)
            accepted[:] = rows
            return review

        review = await self._run(
            SemanticTaskSpec("criticize_search", CRITIC_SCOPED_V3_VERSION, ScopedCriticProposalV3)
            if self.v3
            else SemanticTaskSpec("criticize_search", CRITIC_SCOPED_VERSION, ScopedCriticProposal),
            CRITIC_SCOPED_V3 if self.v3 else CRITIC_SCOPED,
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
            ],
            finish,
        )
        self.claim_checks.extend(accepted)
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
) -> None:
    if set(checked_categories) != set(Category) or len(checked_categories) != len(Category):
        raise ValueError("critic must examine the complete checklist")
    if v3 and any(i.issue_id.startswith(RESERVED_PREFIXES) for i in issues):
        raise ValueError("critic issue ID uses a reserved prefix")
    if v3 and not all(claim_complete(i) for i in issues if isinstance(i, CriticIssueV3)):
        raise ValueError("critic absence claim is incomplete")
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
) -> SearchPlanReview:
    # Status rule: MATERIAL issues (model, carried or guard) decide PASS versus REVISE;
    # WARNING and INFO issues stay recorded. A model BLOCKED is kept.
    material = any(i.severity == "MATERIAL" for i in issues)
    if status == "PASS" and material:
        status = "REVISE"
    elif status == "REVISE" and not material:
        status = "PASS"
    return SearchPlanReview(
        review_id="review_"
        + canonical_hash(
            [plan.content_hash(), [i.model_dump(mode="json") for i in issues], status]
        ),
        plan_hash=plan.content_hash(),
        status=status,
        issues=issues,
        critic_prompt_version=version,
    )


def bind_review(plan: ResearchPlan, review: SearchPlanReview) -> ResearchPlan:
    if review.status != "PASS":
        raise ValueError("only PASS can authorize screening")
    return ResearchPlan.model_validate(
        {**plan.model_dump(), "reviewed": True, "review_id": review.review_id, "review": review}
    )
