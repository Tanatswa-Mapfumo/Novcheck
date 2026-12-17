from collections.abc import Sequence
from typing import Literal

from pydantic import JsonValue

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCU, MCUCombination
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.contract_demands import CONTRACT_PREFIX
from novelty_harness.research.critique import (
    CRITIC_SCOPED_V5_VERSION,
    CRITIC_SCOPED_V6_VERSION,
    CRITIC_V5_VERSION,
    CRITIC_V6_VERSION,
    SearchPlanCritic,
    bind_review,
)
from novelty_harness.research.models import (
    FamilyApplicability,
    QueryOmission,
    ResearchPlan,
    SearchIntent,
    SearchPlanIssue,
    SearchPlanReview,
)
from novelty_harness.research.plan_faults import describe, unit_faults
from novelty_harness.research.plan_reask import (
    PLAN_CHECK_NOTES,
    PLAN_WIDE_FOREIGN_MCU_NOTE,
    PLAN_WIDE_SLICES_CATEGORY,
    PLAN_WIDE_SLICES_MESSAGE,
    PLAN_WIDE_SLICES_NOTE,
    PLAN_WIDE_UNIT,
    PROVIDER_SYNTAX_MESSAGE,
    UNADDRESSED_CATEGORY,
    UNADDRESSED_MESSAGE,
    ContractKeptRecovery,
    KeptReason,
    KeptRecovery,
    PlanRecovery,
    reask_unit,
    unaddressed_note,
    unaddressed_note_plan_wide,
)
from novelty_harness.research.planning import (
    check_unit,
    validate_strategy,
)
from novelty_harness.research.prompts import (
    REVISER,
    REVISER_PLAN_WIDE,
    REVISER_PLAN_WIDE_V2,
    REVISER_PLAN_WIDE_V2_VERSION,
    REVISER_PLAN_WIDE_VERSION,
    REVISER_SLICE,
    REVISER_SLICE_V2,
    REVISER_SLICE_V2_VERSION,
    REVISER_SLICE_V3,
    REVISER_SLICE_V3_VERSION,
    REVISER_SLICE_V4,
    REVISER_SLICE_V4_VERSION,
    REVISER_SLICE_VERSION,
    REVISER_VERSION,
)
from novelty_harness.research.provider_queries import ProviderQueryContract
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from novelty_harness.runtime.tracing.hashing import canonical_json


class RevisionProposal(ContractModel):
    prompt_version: Literal["search-reviser-v2"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class SliceRevisionProposal(ContractModel):
    prompt_version: Literal["search-reviser-mcu-slice-v1"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class SliceRevisionProposalV2(ContractModel):
    prompt_version: Literal["search-reviser-mcu-slice-v2"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class SliceRevisionProposalV3(ContractModel):
    prompt_version: Literal["search-reviser-mcu-slice-v3"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class SliceRevisionProposalV4(ContractModel):
    prompt_version: Literal["search-reviser-mcu-slice-v4"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class RevisedSlice(ContractModel):
    mcu_id: MCUId
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class PlanWideRevisionProposal(ContractModel):
    """ADR-063 fix 3: the slices a plan-wide revision changes (others are kept)."""

    prompt_version: Literal["search-reviser-plan-wide-v1"]
    slices: tuple[RevisedSlice, ...]


class PlanWideRevisionProposalV2(ContractModel):
    """ADR-066: plan-wide v1 plus the idea-context rule; same shape."""

    prompt_version: Literal["search-reviser-plan-wide-v2"]
    slices: tuple[RevisedSlice, ...]


Slice = tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]


def issue_scope(plan: ResearchPlan, issue: SearchPlanIssue) -> set[str]:
    """MCUs an issue names directly or through its query IDs; empty means plan-wide."""
    owner = {q.query_id: q.mcu_id for q in plan.intents}
    scope = {owner[q] for q in issue.query_ids if q in owner}
    if issue.mcu_id is not None:
        scope.add(issue.mcu_id)
    return scope


def routes_revision(review: SearchPlanReview, issue: SearchPlanIssue) -> bool:
    """Whether a non-INFO issue widens what is revised and re-critiqued. ADR-063 review
    finding 4: a v5 ``contract_`` WARNING asks only for what the services cannot take,
    so no revision can act on it; it is recorded but routes nothing. ADR-066: the same
    for v6, which keeps v5's set-aside unchanged."""
    return issue.severity != "INFO" and not (
        review.critic_prompt_version
        in (
            CRITIC_V5_VERSION,
            CRITIC_SCOPED_V5_VERSION,
            CRITIC_V6_VERSION,
            CRITIC_SCOPED_V6_VERSION,
        )
        and issue.issue_id.startswith(CONTRACT_PREFIX)
    )


def plausible_mcus(plan: ResearchPlan) -> tuple[str, ...]:
    """MCUs with a plausible branch to search (ADR-058 part 2: a searchable one)."""
    unsearchable = plan.unsearchable
    return tuple(
        m
        for m in plan.mcu_ids
        if any(
            a.mcu_id == m
            and a.applicability != FamilyApplicability.NOT_APPLICABLE
            and (a.mcu_id, a.evidence_family) not in unsearchable
            for a in plan.family_assessments
        )
    )


def mcu_slice(
    plan: ResearchPlan, mcu_id: str
) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
    """One MCU's slice: its intents and omissions, in plan order."""
    return (
        tuple(q for q in plan.intents if q.mcu_id == mcu_id),
        tuple(o for o in plan.omissions if o.mcu_id == mcu_id),
    )


def changed_mcus(before: ResearchPlan, after: ResearchPlan) -> tuple[str, ...]:
    """MCUs whose slice (intents and omissions, in order) differs between two plans."""
    return tuple(m for m in after.mcu_ids if mcu_slice(before, m) != mcu_slice(after, m))


def open_material_categories(
    plan: ResearchPlan, review: SearchPlanReview, mcu_id: str
) -> tuple[str, ...]:
    """ADR-057 part A: categories of the review's MATERIAL issues (model, guard_ or
    carried_) scoped to this MCU by mcu_id or query_ids. Plan-wide issues are not
    counted: another slice may resolve them."""
    return tuple(
        sorted(
            {
                i.category.value
                for i in review.issues
                if i.severity == "MATERIAL" and mcu_id in issue_scope(plan, i)
            }
        )
    )


def scoped_recritique(
    before: ResearchPlan, review: SearchPlanReview, after: ResearchPlan
) -> tuple[str, ...] | None:
    """ADR-055 part B: the MCUs to re-critique alone, or None for a full critique.

    Scoped only when some, but not every, plausible MCU changed and the prior review
    had no plan-wide non-INFO issue (that issue needs the whole plan re-judged). ADR-060:
    an unlisted MATERIAL or WARNING problem has no scope, so it counts as plan-wide.
    """
    changed = changed_mcus(before, after)
    if (
        review.has_unlisted
        or not changed
        or before.mcu_ids != after.mcu_ids
        or before.family_assessments != after.family_assessments
        or set(plausible_mcus(after)) <= set(changed)
        or any(routes_revision(review, i) and not issue_scope(before, i) for i in review.issues)
    ):
        return None
    return changed


def affected_mcus(plan: ResearchPlan, review: SearchPlanReview) -> tuple[str, ...]:
    """Slices to revise: plausible MCUs with non-INFO issues; all plausible MCUs when an
    issue is plan-wide or none is scoped. An MCU whose branches are all NOT_APPLICABLE has
    nothing to account for and is never revised. ADR-060: unlisted problems are
    plan-wide."""
    plausible = plausible_mcus(plan)
    if review.has_unlisted:
        return plausible
    affected: set[str] = set()
    for issue in review.issues:
        if not routes_revision(review, issue):
            continue
        scope = issue_scope(plan, issue)
        if not scope:
            return plausible
        affected |= scope
    return tuple(m for m in plausible if m in affected) or plausible


def plan_wide_mcus(plan: ResearchPlan, review: SearchPlanReview) -> tuple[str, ...]:
    """ADR-063 fix 3: the plausible MCUs revised together in one plan-wide call.

    A plan-wide issue is a MATERIAL issue (model, guard_ or carried_) that names no
    mcu_id and either cites no query of the plan (it covers every plausible MCU) or
    cites queries of at least two plausible MCUs and of at least half of them (it covers
    those MCUs). An unlisted MATERIAL problem (ADR-060) has no scope and covers every
    plausible MCU. The result is the union of the covered MCUs, in plan order, or empty
    when it holds fewer than two MCUs (then nothing is saved and every MCU is revised on
    its own as before). Issues with an mcu_id, WARNING and INFO issues never make a
    call plan-wide.
    """
    plausible = plausible_mcus(plan)
    covered: set[str] = set(plausible) if review.unlisted_material else set()
    for issue in review.issues:
        if issue.severity != "MATERIAL" or issue.mcu_id is not None:
            continue
        scope = issue_scope(plan, issue)
        if not scope:
            covered |= set(plausible)
            continue
        scope &= set(plausible)
        if len(scope) >= 2 and 2 * len(scope) >= len(plausible):
            covered |= scope
    if len(covered) < 2:
        return ()
    return tuple(m for m in plausible if m in covered)


def _allowed_combinations(
    plan: ResearchPlan, mcu_id: str, combinations: Sequence[MCUCombination] | None
) -> list[str]:
    # Only the combinations this MCU belongs to; without the graph, only those the
    # slice already references (a slice can never gain a foreign one).
    if combinations is not None:
        return [c.combination_id for c in combinations if mcu_id in c.member_ids]
    return sorted(
        {
            q.combination_id
            for q in plan.intents
            if q.mcu_id == mcu_id and q.combination_id is not None
        }
    )


def _slice_piece(plan: ResearchPlan, mcu_id: str, allowed: Sequence[str]) -> dict[str, JsonValue]:
    # ADR-058 part 2: a research-plan-v2 slice shows only searchable families.
    searchable = plan.searchable_families
    return {
        "mcu_id": mcu_id,
        "combination_ids": list(allowed),
        "family_assessments": [
            a.model_dump(mode="json")
            for a in plan.family_assessments
            if a.mcu_id == mcu_id and (searchable is None or a.evidence_family in searchable)
        ],
        "intents": [q.model_dump(mode="json") for q in plan.intents if q.mcu_id == mcu_id],
        "omissions": [o.model_dump(mode="json") for o in plan.omissions if o.mcu_id == mcu_id],
    }


def _review_view(review: SearchPlanReview, issues: list[JsonValue]) -> str:
    return canonical_json(
        {
            "review_id": review.review_id,
            "status": review.status,
            "issues": issues,
            # ADR-060: v4 reviews only; earlier bytes unchanged.
            **(
                {
                    "unlisted_material_count": review.unlisted_material_count,
                    "unlisted_warning_count": review.unlisted_warning_count,
                }
                if review.unlisted_material_count is not None
                else {}
            ),
        }
    )


class SearchPlanReviser:
    def __init__(
        self,
        runner: SemanticRunner,
        *,
        per_mcu_batches: bool = False,
        query_contract: ProviderQueryContract | None = None,
        plan_wide: bool = False,
        context_rule: bool = False,
    ) -> None:
        # ADR-054: per_mcu_batches is opt-in; the default whole-plan call is unchanged.
        if query_contract is not None and not per_mcu_batches:
            raise ValueError("the provider query contract requires per-MCU revision")
        # ADR-063 fix 3 (reference profile): one call for plan-wide issues.
        if plan_wide and query_contract is None:
            raise ValueError("plan-wide revision requires the provider query contract")
        # ADR-066 (reference profile): slice v4 and plan-wide v2 state the context rule.
        if context_rule and query_contract is None:
            raise ValueError("the context rule requires the provider query contract")
        self.context_rule = context_rule
        self.plan_wide = plan_wide
        self.runner = runner
        self.per_mcu_batches = per_mcu_batches
        # ADR-061 (reference profile): slice v3 prompt and the contract check.
        self.query_contract = query_contract
        # ADR-055: noted rejections of slice calls (each re-ask is a real call).
        self.recoveries: list[PlanRecovery] = []

    async def revise(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        plan: ResearchPlan,
        review: SearchPlanReview,
        mcus: Sequence[MCU] | None = None,
        combinations: Sequence[MCUCombination] | None = None,
    ) -> ResearchPlan:
        if review.plan_hash != plan.content_hash() or review.status != "REVISE":
            raise ValueError("revision requires this plan's REVISE review")
        if self.per_mcu_batches:
            return await self._revise_slices(
                idea=idea, plan=plan, review=review, mcus=mcus, combinations=combinations
            )
        proposal = await self.runner.run(
            SemanticTaskSpec("revise_search", REVISER_VERSION, RevisionProposal),
            REVISER,
            [
                ContextBlock(label="idea", text=idea.model_dump_json()),
                ContextBlock(label="plan", text=plan.model_dump_json()),
                ContextBlock(label="review", text=review.model_dump_json()),
                *(
                    [
                        ContextBlock(
                            label="mcus",
                            text="[" + ",".join(m.model_dump_json() for m in mcus) + "]",
                        )
                    ]
                    if mcus is not None
                    else []
                ),
            ],
        )
        revised = ResearchPlan.model_validate(
            {
                **plan.model_dump(),
                "intents": proposal.intents,
                "omissions": proposal.omissions,
                "reviewed": False,
                "review_id": None,
                "review": None,
            }
        )
        validate_strategy(revised, idea, mcus=mcus)
        return revised

    async def _revise_slices(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        plan: ResearchPlan,
        review: SearchPlanReview,
        mcus: Sequence[MCU] | None,
        combinations: Sequence[MCUCombination] | None,
    ) -> ResearchPlan:
        by_id = {m.mcu_id: m for m in mcus} if mcus is not None else {}
        # ADR-058 part 2: a research-plan-v2 slice shows only searchable families.
        searchable = plan.searchable_families
        contract = self.query_contract
        if contract is not None and searchable is None:
            raise ValueError("the provider query contract requires a research-plan-v2")
        replaced: dict[str, Slice] = {}
        # ADR-063 fix 3: MCUs under a plan-wide issue are revised in one call first.
        together = plan_wide_mcus(plan, review) if self.plan_wide else ()
        if together:
            replaced.update(
                await self._revise_plan_wide(
                    idea=idea,
                    plan=plan,
                    review=review,
                    together=together,
                    by_id=by_id,
                    combinations=combinations,
                )
            )
        for mcu_id in affected_mcus(plan, review):
            if mcu_id in together:
                continue
            index = plan.mcu_ids.index(mcu_id)
            allowed = _allowed_combinations(plan, mcu_id, combinations)
            piece = _slice_piece(plan, mcu_id, allowed)
            issues: list[JsonValue] = [
                i.model_dump(mode="json")
                for i in review.issues
                if not issue_scope(plan, i) or mcu_id in issue_scope(plan, i)
            ]
            mcu = by_id.get(mcu_id)
            # ADR-057 part A: an unchanged slice under an open MATERIAL issue is
            # re-asked once (first attempt only; it shares ADR-055's two calls).
            material = open_material_categories(plan, review, mcu_id)
            before = mcu_slice(plan, mcu_id)
            start = len(self.recoveries)
            # Set when the must-act note was sent; flags a plan-check rejection of the
            # re-ask's answer (that answer is never used).
            reasked: list[bool] = []

            def check(
                proposal: SliceRevisionProposal
                | SliceRevisionProposalV2
                | SliceRevisionProposalV3
                | SliceRevisionProposalV4,
                mcu_id: str = mcu_id,
                index: int = index,
                mcu: MCU | None = mcu,
                allowed: list[str] = allowed,
                material: tuple[str, ...] = material,
                before: tuple[object, ...] = before,
                start: int = start,
                reasked: list[bool] = reasked,
            ) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
                try:
                    result = check_unit(
                        proposal.intents,
                        proposal.omissions,
                        assessment_id=plan.assessment_id,
                        as_of=plan.as_of,
                        idea=idea,
                        index=index,
                        mcu_id=mcu_id,
                        mcu=mcu,
                        combination_ids=allowed,
                        applicability=[a for a in plan.family_assessments if a.mcu_id == mcu_id],
                        keep_prefixed=True,
                        searchable_families=searchable,
                        query_contract=contract,
                    )
                except ValueError:
                    if reasked:
                        reasked.append(False)  # the must-act re-ask failed the check
                    raise
                # A noted rejection means this is the last attempt: keep its result.
                if material and result == before and len(self.recoveries) == start:
                    reasked.append(True)
                    raise ValueError(UNADDRESSED_MESSAGE)
                return result

            def slice_detail(
                proposal: SliceRevisionProposal
                | SliceRevisionProposalV2
                | SliceRevisionProposalV3
                | SliceRevisionProposalV4,
                message: str,
                mcu_id: str = mcu_id,
                index: int = index,
                mcu: MCU | None = mcu,
                allowed: list[str] = allowed,
            ) -> str:
                """ADR-074: the items at fault in this slice (positions and enums only)."""
                return describe(
                    unit_faults(
                        message,
                        proposal.intents,
                        proposal.omissions,
                        idea=idea,
                        index=index,
                        mcu_id=mcu_id,
                        mcu=mcu,
                        combination_ids=allowed,
                        applicability=[a for a in plan.family_assessments if a.mcu_id == mcu_id],
                        keep_prefixed=True,
                        searchable_families=searchable,
                        query_contract=contract,
                    )
                )

            # ADR-055: at most one fixed-note re-ask of this slice's call.
            reason: KeptReason | None = None
            contract_kept = False
            spec: (
                SemanticTaskSpec[SliceRevisionProposal]
                | SemanticTaskSpec[SliceRevisionProposalV2]
                | SemanticTaskSpec[SliceRevisionProposalV3]
                | SemanticTaskSpec[SliceRevisionProposalV4]
            )
            if searchable is None:
                spec = SemanticTaskSpec(
                    "revise_search", REVISER_SLICE_VERSION, SliceRevisionProposal
                )
                prompt = REVISER_SLICE
            elif contract is None:
                spec = SemanticTaskSpec(
                    "revise_search", REVISER_SLICE_V2_VERSION, SliceRevisionProposalV2
                )
                prompt = REVISER_SLICE_V2
            elif not self.context_rule:
                spec = SemanticTaskSpec(
                    "revise_search", REVISER_SLICE_V3_VERSION, SliceRevisionProposalV3
                )
                prompt = REVISER_SLICE_V3
            else:
                spec = SemanticTaskSpec(
                    "revise_search", REVISER_SLICE_V4_VERSION, SliceRevisionProposalV4
                )
                prompt = REVISER_SLICE_V4
            try:
                _, replaced[mcu_id] = await reask_unit(
                    self.runner,
                    spec,
                    prompt,
                    [
                        ContextBlock(label="idea", text=idea.model_dump_json()),
                        ContextBlock(
                            label="planning_scope",
                            text=canonical_json(
                                {
                                    "mcu_index": index,
                                    "mcu_id": mcu_id,
                                    "mcu_count": len(plan.mcu_ids),
                                }
                            ),
                        ),
                        ContextBlock(label="plan", text=canonical_json(piece)),
                        ContextBlock(label="review", text=_review_view(review, issues)),
                        *(
                            [ContextBlock(label="mcus", text="[" + mcu.model_dump_json() + "]")]
                            if mcu is not None
                            else []
                        ),
                    ],
                    check=check,
                    mcu_id=mcu_id,
                    recoveries=self.recoveries,
                    detail=slice_detail,
                    extra_notes=(
                        {
                            UNADDRESSED_MESSAGE: (
                                UNADDRESSED_CATEGORY,
                                unaddressed_note(material, contract=contract is not None),
                            )
                        }
                        if material
                        else None
                    ),
                )
            except SemanticOutputValidationError as error:
                # The must-act re-ask's answer failed the schema: keep the valid first
                # slice (as ADR-055 would have). Provider failures stay terminal.
                if not reasked or error.audit.validation_state != "INVALID":
                    raise
                replaced[mcu_id], reason = before, "reask_rejected"
            except ValueError as error:
                # The must-act re-ask's answer failed the plan check: same fallback.
                if reasked[-1:] == [False]:
                    replaced[mcu_id], reason = before, "reask_rejected"
                # ADR-061: the last answer still broke the provider query contract. The
                # slice under review passed the contract, so it is kept (the contract
                # wins over any open issue, which stays open for the critic).
                elif (
                    contract is not None
                    and type(error) is ValueError
                    and str(error) == PROVIDER_SYNTAX_MESSAGE
                    and all(contract.violation(q) is None for q in before[0])
                ):
                    replaced[mcu_id], contract_kept = before, True
                else:
                    raise
            else:
                if material and replaced[mcu_id] == before and len(self.recoveries) > start:
                    reason = "unchanged_after_reask" if reasked else "note_not_sent"
            if contract_kept:
                self.recoveries.append(ContractKeptRecovery(task="revise_search", mcu_id=mcu_id))
            if reason is not None:
                # Kept unchanged under an open MATERIAL issue; the critic carries it.
                self.recoveries.append(
                    KeptRecovery(task="revise_search", mcu_id=mcu_id, reason=reason)
                )
        intents: list[SearchIntent] = []
        omissions: list[QueryOmission] = []
        for mcu_id in plan.mcu_ids:
            if mcu_id in replaced:
                intents.extend(replaced[mcu_id][0])
                omissions.extend(replaced[mcu_id][1])
            else:
                intents.extend(q for q in plan.intents if q.mcu_id == mcu_id)
                omissions.extend(o for o in plan.omissions if o.mcu_id == mcu_id)
        revised = ResearchPlan.model_validate(
            {
                **plan.model_dump(),
                "intents": tuple(intents),
                "omissions": tuple(omissions),
                "reviewed": False,
                "review_id": None,
                "review": None,
            }
        )
        validate_strategy(revised, idea, mcus=mcus)
        return revised

    async def _revise_plan_wide(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        plan: ResearchPlan,
        review: SearchPlanReview,
        together: Sequence[str],
        by_id: dict[str, MCU],
        combinations: Sequence[MCUCombination] | None,
    ) -> dict[str, Slice]:
        """ADR-063 fix 3: one revise_search call for the MCUs of plan-wide issues.

        It shares ADR-055's two attempts (schema, plan-check, provider-contract,
        ADR-060 truncation and ADR-057 must-act rejections), so it makes at most 2 calls
        where the per-MCU path makes between len(together) >= 2 and 2 * len(together).
        Each returned slice is checked exactly as a slice revision (check_unit with its
        own MCU index, applicability rows and combinations); an MCU left out keeps its
        slice. ADR-057 must-act is applied once for the call: if any slice with an open
        MATERIAL issue is unchanged, the call is re-asked once with one note.
        """
        searchable = plan.searchable_families
        contract = self.query_contract
        if searchable is None or contract is None:
            raise ValueError("plan-wide revision requires a research-plan-v2 and the contract")
        members = set(together)
        allowed = {m: _allowed_combinations(plan, m, combinations) for m in together}
        before: dict[str, Slice] = {m: mcu_slice(plan, m) for m in together}
        material = {m: open_material_categories(plan, review, m) for m in together}
        start = len(self.recoveries)
        reasked: list[bool] = []
        first: list[dict[str, Slice]] = []

        def stuck(result: dict[str, Slice]) -> list[str]:
            return [m for m in together if material[m] and result[m] == before[m]]

        def check(
            proposal: PlanWideRevisionProposal | PlanWideRevisionProposalV2,
        ) -> dict[str, Slice]:
            try:
                ids = [s.mcu_id for s in proposal.slices]
                if len(set(ids)) != len(ids) or not set(ids) <= members:
                    raise ValueError(PLAN_WIDE_SLICES_MESSAGE)
                result = dict(before)
                for piece in proposal.slices:
                    m = piece.mcu_id
                    result[m] = check_unit(
                        piece.intents,
                        piece.omissions,
                        assessment_id=plan.assessment_id,
                        as_of=plan.as_of,
                        idea=idea,
                        index=plan.mcu_ids.index(m),
                        mcu_id=m,
                        mcu=by_id.get(m),
                        combination_ids=allowed[m],
                        applicability=[a for a in plan.family_assessments if a.mcu_id == m],
                        keep_prefixed=True,
                        searchable_families=searchable,
                        query_contract=contract,
                    )
            except ValueError:
                if reasked:
                    reasked.append(False)  # the must-act re-ask failed the check
                raise
            # A noted rejection means this is the last attempt: keep its result.
            if stuck(result) and len(self.recoveries) == start:
                first[:] = [result]
                reasked.append(True)
                raise ValueError(UNADDRESSED_MESSAGE)
            return result

        categories = sorted({c for m in together for c in material[m]})
        notes: dict[str, tuple[str, str]] = {
            PLAN_WIDE_SLICES_MESSAGE: (PLAN_WIDE_SLICES_CATEGORY, PLAN_WIDE_SLICES_NOTE),
            "an MCU batch may plan only for its supplied MCU": (
                PLAN_CHECK_NOTES["an MCU batch may plan only for its supplied MCU"][0],
                PLAN_WIDE_FOREIGN_MCU_NOTE,
            ),
        }
        if categories:
            notes[UNADDRESSED_MESSAGE] = (
                UNADDRESSED_CATEGORY,
                unaddressed_note_plan_wide(categories, contract=True),
            )
        issues: list[JsonValue] = [
            i.model_dump(mode="json")
            for i in review.issues
            if not issue_scope(plan, i) or issue_scope(plan, i) & members
        ]
        mcus = [by_id[m] for m in together if m in by_id]
        reason: KeptReason | None = None
        contract_kept = False
        result: dict[str, Slice]
        spec: (
            SemanticTaskSpec[PlanWideRevisionProposal]
            | SemanticTaskSpec[PlanWideRevisionProposalV2]
        ) = (
            SemanticTaskSpec(
                "revise_search", REVISER_PLAN_WIDE_V2_VERSION, PlanWideRevisionProposalV2
            )
            if self.context_rule
            else SemanticTaskSpec(
                "revise_search", REVISER_PLAN_WIDE_VERSION, PlanWideRevisionProposal
            )
        )
        try:
            _, result = await reask_unit(
                self.runner,
                spec,
                REVISER_PLAN_WIDE_V2 if self.context_rule else REVISER_PLAN_WIDE,
                [
                    ContextBlock(label="idea", text=idea.model_dump_json()),
                    ContextBlock(
                        label="planning_scope",
                        text=canonical_json(
                            {
                                "mcu_count": len(plan.mcu_ids),
                                "slices": [
                                    {"mcu_index": plan.mcu_ids.index(m), "mcu_id": m}
                                    for m in together
                                ],
                            }
                        ),
                    ),
                    ContextBlock(
                        label="plan",
                        text=canonical_json(
                            {"slices": [_slice_piece(plan, m, allowed[m]) for m in together]}
                        ),
                    ),
                    ContextBlock(label="review", text=_review_view(review, issues)),
                    *(
                        [
                            ContextBlock(
                                label="mcus",
                                text="[" + ",".join(m.model_dump_json() for m in mcus) + "]",
                            )
                        ]
                        if mcus
                        else []
                    ),
                ],
                check=check,
                mcu_id=PLAN_WIDE_UNIT,
                recoveries=self.recoveries,
                extra_notes=notes,
                detail=lambda proposal, message: _plan_wide_detail(
                    proposal, message, plan, idea, members, by_id, allowed, searchable, contract
                ),
            )
        except SemanticOutputValidationError as error:
            # The must-act re-ask's answer failed the schema: keep the valid first answer.
            if not reasked or error.audit.validation_state != "INVALID":
                raise
            result, reason = first[0], "reask_rejected"
        except ValueError as error:
            if reasked[-1:] == [False]:
                result, reason = first[0], "reask_rejected"
            # ADR-061: the last answer still broke the contract; every slice under review
            # passed it, so all are kept and the open issues stay open for the critic.
            elif (
                type(error) is ValueError
                and str(error) == PROVIDER_SYNTAX_MESSAGE
                and all(contract.violation(q) is None for m in together for q in before[m][0])
            ):
                result, contract_kept = dict(before), True
            else:
                raise
        else:
            if stuck(result) and len(self.recoveries) > start:
                reason = "unchanged_after_reask" if reasked else "note_not_sent"
        if contract_kept:
            self.recoveries.extend(
                ContractKeptRecovery(task="revise_search", mcu_id=m) for m in together
            )
        if reason is not None:
            self.recoveries.extend(
                KeptRecovery(task="revise_search", mcu_id=m, reason=reason) for m in stuck(result)
            )
        return result


async def review_and_revise(
    *,
    plan: ResearchPlan,
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    critic: SearchPlanCritic,
    reviser: SearchPlanReviser,
    max_revisions: int = 2,
    combinations: Sequence[MCUCombination] | None = None,
) -> tuple[ResearchPlan, tuple[SearchPlanReview, ...]]:
    if max_revisions < 0:
        raise ValueError("revision limit must be nonnegative")
    reviews: list[SearchPlanReview] = []
    prior: tuple[ResearchPlan, SearchPlanReview] | None = None
    for attempt in range(max_revisions + 1):
        # ADR-055 part B (per-MCU path only): round 0 is always a full critique; later
        # rounds re-critique only the changed MCUs when that is safe.
        scope = (
            scoped_recritique(prior[0], prior[1], plan)
            if prior is not None and reviser.per_mcu_batches
            else None
        )
        if prior is not None and scope is not None:
            review = await critic.review_changed(
                idea=idea,
                mcus=mcus,
                applicability=plan.family_assessments,
                plan=plan,
                changed=scope,
                prior_plan=prior[0],
                prior_review=prior[1],
            )
        else:
            review = await critic.review(
                idea=idea, mcus=mcus, applicability=plan.family_assessments, plan=plan
            )
        reviews.append(review)
        if review.status == "PASS":
            return bind_review(plan, review), tuple(reviews)
        if review.status == "BLOCKED" or attempt == max_revisions:
            reviews[-1] = SearchPlanReview.model_validate(
                {**review.model_dump(), "status": "BLOCKED"}
            )
            return plan, tuple(reviews)
        prior = (plan, review)
        plan = await reviser.revise(
            idea=idea, plan=plan, review=review, mcus=mcus, combinations=combinations
        )
    raise AssertionError("bounded review loop must return")


def _plan_wide_detail(
    proposal: PlanWideRevisionProposal | PlanWideRevisionProposalV2,
    message: str,
    plan: ResearchPlan,
    idea: CanonicalIdeaRepresentation,
    members: set[str],
    by_id: dict[str, MCU],
    allowed: dict[str, list[str]],
    searchable: Sequence[EvidenceFamily] | None,
    contract: ProviderQueryContract | None,
) -> str:
    """ADR-074: the items at fault in a plan-wide revision, by slice position."""
    ids = [s.mcu_id for s in proposal.slices]
    if message == PLAN_WIDE_SLICES_MESSAGE:
        return describe(
            tuple(
                f"slices[{k}]: its mcu_id is not in planning_scope or repeats another slice's"
                for k, m in enumerate(ids)
                if m not in members or ids.count(m) > 1
            ),
            rule=" Return each listed slice at most once, or leave it out to keep it.",
        )
    items: list[str] = []
    for k, piece in enumerate(proposal.slices):
        m = piece.mcu_id
        if m not in members or m not in plan.mcu_ids:
            continue
        items += [
            f"slices[{k}].{item}"
            for item in unit_faults(
                message,
                piece.intents,
                piece.omissions,
                idea=idea,
                index=plan.mcu_ids.index(m),
                mcu_id=m,
                mcu=by_id.get(m),
                combination_ids=allowed[m],
                applicability=[a for a in plan.family_assessments if a.mcu_id == m],
                keep_prefixed=True,
                searchable_families=searchable,
                query_contract=contract,
            )
        ]
    return describe(items)
