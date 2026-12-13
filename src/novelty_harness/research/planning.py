from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from novelty_harness.domain.base import ContractModel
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
)
from novelty_harness.research.prompts import (
    STRATEGIST,
    STRATEGIST_BATCH,
    STRATEGIST_BATCH_VERSION,
    STRATEGIST_VERSION,
)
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


def validate_strategy(
    plan: ResearchPlan, idea: CanonicalIdeaRepresentation, *, mcus: Sequence[MCU] | None = None
) -> None:
    by_id = validate_mcu_context(plan, mcus) if mcus is not None else {}
    for branch in plan.family_assessments:
        if branch.applicability == FamilyApplicability.NOT_APPLICABLE:
            continue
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
    def __init__(self, runner: SemanticRunner, *, per_mcu_batches: bool = False) -> None:
        # ADR-054: per_mcu_batches is opt-in; the default single call is unchanged.
        self.runner = runner
        self.per_mcu_batches = per_mcu_batches

    async def build_plan(
        self,
        *,
        assessment_id: AssessmentId,
        as_of: date,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        combinations: Sequence[MCUCombination],
        applicability: Sequence[EvidenceFamilyAssessment],
    ) -> ResearchPlan:
        if self.per_mcu_batches:
            intents, omissions = await self._plan_batches(idea, mcus, combinations, applicability)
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
        )
        validate_strategy(plan, idea, mcus=mcus)
        return plan

    async def _plan_batches(
        self,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        combinations: Sequence[MCUCombination],
        applicability: Sequence[EvidenceFamilyAssessment],
    ) -> tuple[tuple[SearchIntent, ...], tuple[QueryOmission, ...]]:
        intents: list[SearchIntent] = []
        omissions: list[QueryOmission] = []
        for batch in planning_batches(mcus, combinations, applicability):
            if not batch.plausible:
                continue  # every branch is excluded: nothing to account for
            context = [
                *planning_context(idea, [batch.mcu], batch.combinations, batch.applicability),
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
            proposal = await self.runner.run(
                SemanticTaskSpec("plan_research", STRATEGIST_BATCH_VERSION, BatchPlanProposal),
                STRATEGIST_BATCH,
                context,
            )
            require_single_mcu_output(
                proposal.intents,
                proposal.omissions,
                batch.mcu.mcu_id,
                [c.combination_id for c in batch.combinations],
            )
            intents.extend(rekey_query(q, batch.index) for q in proposal.intents)
            omissions.extend(proposal.omissions)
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
