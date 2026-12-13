from dataclasses import dataclass
from typing import Any, Literal, Protocol

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.evidence import SourcePassage, SourceRecord
from novelty_harness.domain.idea import ArtifactProvenance, CanonicalIdeaRepresentation
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.domain.research import (
    EvidenceFamilyDecision,
    PlannedQuery,
    SearchPlan,
    SearchPlanReview,
)
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.coverage import evaluate_coverage, searchable_families
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.models import SEARCH_SCOPE_POLICY, ResearchPlan
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.revision import SearchPlanReviser, review_and_revise
from novelty_harness.research.screening import ScreeningExecutor, ScreeningRunResult
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.semantic.structured import SemanticCallAudit
from novelty_harness.runtime.tracing.hashing import canonical_hash


class DeferredFixtureContinuation(Protocol):
    async def materialize(
        self, screening: ScreeningRunResult, graph: MCUGraph
    ) -> tuple[tuple[SourceRecord, ...], tuple[SourcePassage, ...]]: ...


@dataclass(frozen=True)
class ResearchPreparation:
    plan: ResearchPlan
    legacy_plan: SearchPlan
    legacy_review: SearchPlanReview


class Phase3ResearchComponents:
    def __init__(
        self,
        assessor: EvidenceFamilyApplicabilityAssessor,
        strategist: SearchStrategist,
        critic: SearchPlanCritic,
        reviser: SearchPlanReviser,
        executor: ScreeningExecutor,
        *,
        max_revisions: int = 2,
        search_scope: Literal["all-families-v1", "searchable-branches-v1"] = "all-families-v1",
    ) -> None:
        self.assessor, self.strategist, self.critic, self.reviser = (
            assessor,
            strategist,
            critic,
            reviser,
        )
        self.executor, self.max_revisions = executor, max_revisions
        # ADR-058 part 2: "searchable-branches-v1" (reference profile only) plans only
        # branches whose evidence family has a provider in the executor's registry.
        self.search_scope = search_scope
        self._offsets: dict[int, int] = {}

    def drain_research_audits(self) -> tuple[SemanticCallAudit, ...]:
        calls: list[SemanticCallAudit] = []
        for component in (self.assessor, self.strategist, self.critic, self.reviser):
            runner = component.runner
            identity = id(runner)
            calls.extend(runner.audits[self._offsets.get(identity, 0) :])
            self._offsets[identity] = len(runner.audits)
        return tuple(calls)

    async def prepare(
        self,
        *,
        assessment_id: AssessmentId,
        idea: CanonicalIdeaRepresentation,
        graph: MCUGraph,
        writer: RunArtifactWriter,
    ) -> ResearchPreparation:
        applicability = await self.assessor.assess(idea=idea, mcus=graph.mcus)
        writer.write_json(
            assessment_id,
            "phase3/family_applicability.json",
            [a.model_dump(mode="json") for a in applicability],
        )
        scope: dict[str, Any] = {}
        searchable: tuple[EvidenceFamily, ...] | None = None
        if self.search_scope == SEARCH_SCOPE_POLICY:
            searchable = searchable_families(self.executor.registry, self.executor.policy)
            scope["searchable_families"] = searchable
        try:
            plan = await self.strategist.build_plan(
                assessment_id=assessment_id,
                as_of=idea.context.temporal_cutoff,
                idea=idea,
                mcus=graph.mcus,
                combinations=graph.combinations,
                applicability=applicability,
                **scope,
            )
            plan, reviews = await review_and_revise(
                plan=plan,
                idea=idea,
                mcus=graph.mcus,
                critic=self.critic,
                reviser=self.reviser,
                max_revisions=self.max_revisions,
                combinations=graph.combinations,
            )
        finally:
            # ADR-055: noted per-MCU rejections, also when the run stops here. Only
            # the per-MCU path records any, so the legacy artifacts are unchanged.
            recoveries = (*self.strategist.recoveries, *self.reviser.recoveries)
            if recoveries:
                writer.write_jsonl(assessment_id, "phase3/plan_recoveries.jsonl", recoveries)
            # ADR-058: every model issue set aside because its whole scope is
            # unsearchable (critic v3 only), also when the run stops here.
            set_asides = tuple(getattr(self.critic, "set_asides", ()))
            if set_asides:
                writer.write_jsonl(assessment_id, "phase3/critic_set_asides.jsonl", set_asides)
        if searchable is not None:
            if plan.searchable_families != searchable:
                raise ValueError("Phase 3 plan scope differs from the provider registry")
            # ADR-058 part 2: the scope policy and its registry-derived inputs.
            writer.write_json(
                assessment_id,
                "phase3/search_scope.json",
                {
                    "policy": SEARCH_SCOPE_POLICY,
                    "plan_hash": plan.content_hash(),
                    "searchable_families": [f.value for f in searchable],
                    "unsearchable_branches": [
                        b.model_dump(mode="json") for b in plan.unsearchable_branches or ()
                    ],
                },
            )
        writer.write_json(assessment_id, "phase3/search_plan.json", plan)
        writer.write_jsonl(assessment_id, "phase3/search_plan_reviews.jsonl", reviews)
        writer.write_json(assessment_id, "phase3/search_plan_review.json", reviews[-1])
        preflight = evaluate_coverage(
            plan,
            self.executor.policy,
            {
                a.evidence_family: tuple(
                    p.descriptor.name
                    for p in self.executor.registry.providers_for(a.evidence_family)
                )
                for a in applicability
            },
        )
        writer.write_json(
            assessment_id,
            "phase3/preflight_coverage.json",
            [c.model_dump(mode="json") for c in preflight],
        )
        if not plan.reviewed:
            raise ValueError("Phase 3 search-plan review blocked; see persisted reviews")
        origin = ArtifactProvenance(
            kind="implemented",
            component="phase3_research",
            detail="Real neutral planning and independent PASS criticism; later semantics deferred",
        )
        legacy = SearchPlan(
            idea_id=idea.idea_id,
            queries=tuple(
                PlannedQuery(
                    query_id=q.query_id,
                    mcu_id=q.mcu_id,
                    family=q.query_family.value,
                    evidence_family=q.evidence_family,
                    text=q.text,
                    rationale=q.rationale,
                    generated_by="search-strategist-v1",
                    filters=q.filters,
                    provenance=origin,
                )
                for q in plan.intents
            ),
            family_decisions=tuple(
                EvidenceFamilyDecision(
                    mcu_id=a.mcu_id,
                    family=a.evidence_family,
                    applicability=a.applicability.value,
                    exclusion_reason=a.exclusion_reason,
                )
                for a in applicability
            ),
            provenance=origin,
        )
        review = SearchPlanReview(
            plan_hash=canonical_hash(legacy), approved=True, provenance=origin
        )
        return ResearchPreparation(plan, legacy, review)
