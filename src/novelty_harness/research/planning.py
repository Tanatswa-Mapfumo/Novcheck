from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import ValidationError

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCU, MCUCombination
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    QueryOmission,
    ResearchPlan,
    SearchIntent,
    searchable_scope,
)
from novelty_harness.research.plan_faults import describe, unit_faults
from novelty_harness.research.plan_reask import PlanRecovery, native_value_error, reask_unit
from novelty_harness.research.prompts import (
    STRATEGIST,
    STRATEGIST_BATCH,
    STRATEGIST_BATCH_V2,
    STRATEGIST_BATCH_V2_VERSION,
    STRATEGIST_BATCH_V3,
    STRATEGIST_BATCH_V3_VERSION,
    STRATEGIST_BATCH_V4,
    STRATEGIST_BATCH_V4_VERSION,
    STRATEGIST_BATCH_VERSION,
    STRATEGIST_VERSION,
)
from novelty_harness.research.provider_queries import ProviderQueryContract
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.query_validation import (
    distinct_query_texts,
    terms_add_perspective,
    validate_mcu_context,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec
from novelty_harness.runtime.tracing.hashing import canonical_json


class PlanProposal(ContractModel):
    prompt_version: Literal["search-strategist-v1"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class BatchPlanProposal(ContractModel):
    prompt_version: Literal["search-strategist-mcu-batch-v1"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class BatchPlanProposalV2(ContractModel):
    prompt_version: Literal["search-strategist-mcu-batch-v2"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class BatchPlanProposalV3(ContractModel):
    prompt_version: Literal["search-strategist-mcu-batch-v3"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


class BatchPlanProposalV4(ContractModel):
    prompt_version: Literal["search-strategist-mcu-batch-v4"]
    intents: tuple[SearchIntent, ...]
    omissions: tuple[QueryOmission, ...]


@dataclass(frozen=True, slots=True)
class PlanningBatch:
    """One MCU's share of the research plan (ADR-054)."""

    index: int
    mcu: MCU
    combinations: tuple[MCUCombination, ...]
    applicability: tuple[EvidenceFamilyAssessment, ...]

    @property
    def plausible(self) -> bool:
        return any(
            a.applicability != FamilyApplicability.NOT_APPLICABLE for a in self.applicability
        )


def planning_batches(
    mcus: Sequence[MCU],
    combinations: Sequence[MCUCombination],
    applicability: Sequence[EvidenceFamilyAssessment],
) -> tuple[PlanningBatch, ...]:
    return tuple(
        PlanningBatch(
            index=index,
            mcu=mcu,
            combinations=tuple(c for c in combinations if mcu.mcu_id in c.member_ids),
            applicability=tuple(a for a in applicability if a.mcu_id == mcu.mcu_id),
        )
        for index, mcu in enumerate(mcus)
    )


def batch_query_prefix(index: int) -> str:
    return f"qry_m{index}_"


def rekey_query(intent: SearchIntent, index: int, *, keep_prefixed: bool = False) -> SearchIntent:
    """Make a batch-local query ID globally unique by prefixing its MCU index.

    Every ID of batch i starts with qry_m{i}_, so batches never collide. A fresh plan
    always prefixes (a bijection inside the batch); a revised slice keeps IDs that
    already carry its prefix so unchanged intents keep their identity.
    """
    prefix = batch_query_prefix(index)
    if keep_prefixed and intent.query_id.startswith(prefix):
        return intent
    return intent.model_copy(update={"query_id": prefix + intent.query_id.removeprefix("qry_")})


def require_single_mcu_output(
    intents: Sequence[SearchIntent],
    omissions: Sequence[QueryOmission],
    mcu_id: str,
    combination_ids: Sequence[str] | None = None,
) -> None:
    if any(item.mcu_id != mcu_id for item in (*intents, *omissions)):
        raise ValueError("an MCU batch may plan only for its supplied MCU")
    if combination_ids is not None and any(
        q.combination_id is not None and q.combination_id not in combination_ids for q in intents
    ):
        raise ValueError("an MCU batch may reference only its supplied combinations")


def require_provider_contract(
    intents: Sequence[SearchIntent], contract: ProviderQueryContract | None
) -> None:
    """ADR-061 (reference profile): every intent obeys the provider query contract."""
    if contract is not None and any(contract.violation(q) is not None for q in intents):
        raise ValueError("query text or filters break the provider query contract")


def check_unit(
    intents: Sequence[SearchIntent],
    omissions: Sequence[QueryOmission],
    *,
    assessment_id: AssessmentId,
    as_of: date,
    idea: CanonicalIdeaRepresentation,
    index: int,
    mcu_id: str,
    mcu: MCU | None,
    combination_ids: Sequence[str],
    applicability: Sequence[EvidenceFamilyAssessment],
    keep_prefixed: bool,
    searchable_families: Sequence[EvidenceFamily] | None = None,
    query_contract: ProviderQueryContract | None = None,
) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
    """ADR-055: run the unchanged checks on one MCU's output alone.

    Every ResearchPlan and validate_strategy rule is per branch or per intent, and the
    qry_m{i}_ prefixes keep units' IDs apart, so a unit that passes here cannot make the
    merged plan fail; the merged plan is still validated unchanged afterwards. Returns
    the re-keyed intents and the omissions.
    """
    require_single_mcu_output(intents, omissions, mcu_id, combination_ids)
    rekeyed = tuple(rekey_query(q, index, keep_prefixed=keep_prefixed) for q in intents)
    try:
        unit = ResearchPlan(
            assessment_id=assessment_id,
            as_of=as_of,
            mcu_ids=(mcu_id,),
            combination_ids=tuple(combination_ids),
            family_assessments=tuple(applicability),
            intents=rekeyed,
            omissions=tuple(omissions),
            **(
                searchable_scope(applicability, searchable_families)
                if searchable_families is not None
                else {}
            ),
        )
    except ValidationError as error:
        native = native_value_error(error)
        if native is error:
            raise
        raise native from error
    validate_strategy(unit, idea, mcus=None if mcu is None else (mcu,))
    # ADR-061: last, so a contract error appears only when every other check passes
    # (it never masks another error, and the reviser's keep path sees pure breaks only).
    require_provider_contract(intents, query_contract)
    return rekeyed, tuple(omissions)


def validate_strategy(
    plan: ResearchPlan, idea: CanonicalIdeaRepresentation, *, mcus: Sequence[MCU] | None = None
) -> None:
    by_id = validate_mcu_context(plan, mcus) if mcus is not None else {}
    unsearchable = plan.unsearchable
    for branch in plan.family_assessments:
        if branch.applicability == FamilyApplicability.NOT_APPLICABLE:
            continue
        if (branch.mcu_id, branch.evidence_family) in unsearchable:
            continue  # ADR-058 part 2: no provider; the plan validator forbids queries
        queries = [
            q
            for q in plan.intents
            if (q.mcu_id, q.evidence_family) == (branch.mcu_id, branch.evidence_family)
        ]
        omissions = [
            o
            for o in plan.omissions
            if (o.mcu_id, o.evidence_family) == (branch.mcu_id, branch.evidence_family)
        ]
        queried = {q.query_family for q in queries}
        omitted = {o.query_family for o in omissions}
        if (
            len(queried) < 2
            or len(distinct_query_texts(queries)) < 2
            or queried & omitted
            or queried | omitted != set(QueryFamily)
        ):
            raise ValueError("every plausible branch needs diverse queries and explicit omissions")
        if len(omitted) != len(omissions):
            raise ValueError("duplicate query-family omission")
    for q in plan.intents:
        canonical = [
            c
            for c in plan.intents
            if c.query_family == QueryFamily.DIRECT_CANONICAL
            and (c.mcu_id, c.evidence_family) == (q.mcu_id, q.evidence_family)
        ]
        if q.query_family == QueryFamily.RELATIONSHIP and not terms_add_perspective(
            q, canonical, mcu=by_id.get(str(q.mcu_id))
        ):
            raise ValueError("relationship search must include the relation, not only nouns")
        if q.query_family == QueryFamily.HISTORICAL_TERMINOLOGY and not terms_add_perspective(
            q, canonical
        ):
            raise ValueError("historical queries require changed terminology")
        if q.query_family == QueryFamily.COMBINATION and q.combination_id is None:
            raise ValueError("combination queries require a separate combination reference")
        if q.filters and not all(str(v) in idea.constraints for v in q.filters.values()):
            raise ValueError("filters need explicit CIR constraints; cutoff belongs to compilation")


class SearchStrategist:
    def __init__(
        self,
        runner: SemanticRunner,
        *,
        per_mcu_batches: bool = False,
        query_contract: ProviderQueryContract | None = None,
        context_rule: bool = False,
    ) -> None:
        # ADR-054: per_mcu_batches is opt-in; the default single call is unchanged.
        self.runner = runner
        self.per_mcu_batches = per_mcu_batches
        # ADR-061 (reference profile): batch v3 prompt and the contract check.
        self.query_contract = query_contract
        # ADR-066 (reference profile): batch v4 states the idea-context rule.
        if context_rule and query_contract is None:
            raise ValueError("the context rule requires the provider query contract")
        self.context_rule = context_rule
        # ADR-055: noted rejections of per-MCU calls (each re-ask is a real call).
        self.recoveries: list[PlanRecovery] = []

    async def build_plan(
        self,
        *,
        assessment_id: AssessmentId,
        as_of: date,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        combinations: Sequence[MCUCombination],
        applicability: Sequence[EvidenceFamilyAssessment],
        searchable_families: Sequence[EvidenceFamily] | None = None,
    ) -> ResearchPlan:
        # ADR-058 part 2: ``searchable_families`` (reference profile, per-MCU path only)
        # makes a research-plan-v2 that plans only branches with a wired provider.
        if searchable_families is not None and not self.per_mcu_batches:
            raise ValueError("searchable-branch planning requires per-MCU batches")
        if self.query_contract is not None and searchable_families is None:
            raise ValueError("the provider query contract requires searchable-branch planning")
        if self.per_mcu_batches:
            intents, omissions = await self._plan_batches(
                assessment_id,
                as_of,
                idea,
                mcus,
                combinations,
                applicability,
                searchable_families,
            )
        else:
            context = planning_context(idea, mcus, combinations, applicability)
            proposal = await self.runner.run(
                SemanticTaskSpec("plan_research", STRATEGIST_VERSION, PlanProposal),
                STRATEGIST,
                context,
            )
            intents, omissions = proposal.intents, proposal.omissions
        plan = ResearchPlan(
            assessment_id=assessment_id,
            as_of=as_of,
            mcu_ids=tuple(m.mcu_id for m in mcus),
            combination_ids=tuple(c.combination_id for c in combinations),
            family_assessments=tuple(applicability),
            intents=intents,
            omissions=omissions,
            **(
                searchable_scope(applicability, searchable_families)
                if searchable_families is not None
                else {}
            ),
        )
        validate_strategy(plan, idea, mcus=mcus)
        return plan

    async def _plan_batches(
        self,
        assessment_id: AssessmentId,
        as_of: date,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        combinations: Sequence[MCUCombination],
        applicability: Sequence[EvidenceFamilyAssessment],
        searchable_families: Sequence[EvidenceFamily] | None = None,
    ) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
        intents: list[SearchIntent] = []
        omissions: list[QueryOmission] = []
        for batch in planning_batches(mcus, combinations, applicability):
            # ADR-058 part 2: the model sees only the searchable families' rows.
            shown = (
                batch.applicability
                if searchable_families is None
                else tuple(
                    a for a in batch.applicability if a.evidence_family in searchable_families
                )
            )
            if not any(a.applicability != FamilyApplicability.NOT_APPLICABLE for a in shown):
                continue  # nothing searchable to account for
            context = [
                *planning_context(idea, [batch.mcu], batch.combinations, shown),
                ContextBlock(
                    label="planning_scope",
                    text=canonical_json(
                        {
                            "mcu_index": batch.index,
                            "mcu_id": batch.mcu.mcu_id,
                            "mcu_count": len(mcus),
                        }
                    ),
                ),
            ]

            def check(
                proposal: BatchPlanProposal
                | BatchPlanProposalV2
                | BatchPlanProposalV3
                | BatchPlanProposalV4,
                batch: PlanningBatch = batch,
            ) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
                return check_unit(
                    proposal.intents,
                    proposal.omissions,
                    assessment_id=assessment_id,
                    as_of=as_of,
                    idea=idea,
                    index=batch.index,
                    mcu_id=batch.mcu.mcu_id,
                    mcu=batch.mcu,
                    combination_ids=[c.combination_id for c in batch.combinations],
                    applicability=batch.applicability,
                    keep_prefixed=False,
                    searchable_families=searchable_families,
                    query_contract=self.query_contract,
                )

            # ADR-055: at most one fixed-note re-ask of this MCU's call.
            spec: (
                SemanticTaskSpec[BatchPlanProposal]
                | SemanticTaskSpec[BatchPlanProposalV2]
                | SemanticTaskSpec[BatchPlanProposalV3]
                | SemanticTaskSpec[BatchPlanProposalV4]
            )
            if searchable_families is None:
                spec = SemanticTaskSpec(
                    "plan_research", STRATEGIST_BATCH_VERSION, BatchPlanProposal
                )
                prompt = STRATEGIST_BATCH
            elif self.query_contract is None:
                spec = SemanticTaskSpec(
                    "plan_research", STRATEGIST_BATCH_V2_VERSION, BatchPlanProposalV2
                )
                prompt = STRATEGIST_BATCH_V2
            elif not self.context_rule:
                spec = SemanticTaskSpec(
                    "plan_research", STRATEGIST_BATCH_V3_VERSION, BatchPlanProposalV3
                )
                prompt = STRATEGIST_BATCH_V3
            else:
                spec = SemanticTaskSpec(
                    "plan_research", STRATEGIST_BATCH_V4_VERSION, BatchPlanProposalV4
                )
                prompt = STRATEGIST_BATCH_V4
            _, (unit_intents, unit_omissions) = await reask_unit(
                self.runner,
                spec,
                prompt,
                context,
                check=check,
                mcu_id=batch.mcu.mcu_id,
                recoveries=self.recoveries,
                detail=lambda proposal, message, batch=batch: describe(
                    unit_faults(
                        message,
                        proposal.intents,
                        proposal.omissions,
                        idea=idea,
                        index=batch.index,
                        mcu_id=batch.mcu.mcu_id,
                        mcu=batch.mcu,
                        combination_ids=[c.combination_id for c in batch.combinations],
                        applicability=batch.applicability,
                        keep_prefixed=False,
                        searchable_families=searchable_families,
                        query_contract=self.query_contract,
                    )
                ),
            )
            intents.extend(unit_intents)
            omissions.extend(unit_omissions)
        return tuple(intents), tuple(omissions)


def planning_context(
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    combinations: Sequence[MCUCombination],
    applicability: Sequence[EvidenceFamilyAssessment],
) -> list[ContextBlock]:
    return [
        ContextBlock(label="idea", text=idea.model_dump_json()),
        ContextBlock(label="mcus", text=canonical_json([m.model_dump(mode="json") for m in mcus])),
        ContextBlock(
            label="combinations",
            text=canonical_json([c.model_dump(mode="json") for c in combinations]),
        ),
        ContextBlock(
            label="applicability",
            text=canonical_json([a.model_dump(mode="json") for a in applicability]),
        ),
    ]
