import logging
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
from novelty_harness.research.context_terms import (
    CONTEXT_DIAGNOSTIC_PATH,
    QueryContextDiagnostic,
    QueryContextDiagnosticError,
    safe_context_diagnostic,
)
from novelty_harness.research.coverage import evaluate_coverage, searchable_families
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.models import SEARCH_SCOPE_POLICY, ResearchPlan
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.review_failure import (
    REVIEW_FAILURE_PATH,
    SearchPlanReviewFailure,
    record_review_failure,
    valid_permission_id,
)
from novelty_harness.research.revision import SearchPlanReviser, review_and_revise
from novelty_harness.research.screening import ScreeningExecutor, ScreeningRunResult
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.semantic.structured import SemanticCallAudit
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_row

_log = logging.getLogger(__name__)


class DeferredFixtureContinuation(Protocol):
    async def materialize(
        self, screening: ScreeningRunResult, graph: MCUGraph
    ) -> tuple[tuple[SourceRecord, ...], tuple[SourcePassage, ...]]: ...


@dataclass(frozen=True)
class ResearchPreparation:
    plan: ResearchPlan
    legacy_plan: SearchPlan
    legacy_review: SearchPlanReview
    # ADR-062: set only when the review ended BLOCKED and the owner's per-run
    # permission let the run continue with the (still unreviewed) plan.
    review_failure: SearchPlanReviewFailure | None = None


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
        review_failure_permission: str | None = None,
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
        # ADR-062: the owner's per-run permission identity (reference profile, marked
        # live smoke run only). None (the default) keeps BLOCKED a hard stop.
        if review_failure_permission is not None and not valid_permission_id(
            review_failure_permission
        ):
            raise ValueError("invalid search-plan review failure permission identity")
        self.review_failure_permission = review_failure_permission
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
        # ADR-066: the idea-context rule's offline diagnostic (reference profile only).
        # Diagnostic only: recorded beside the plan, never a check, gate, finding or
        # limitation; an error computing or writing it never aborts the run.
        context_rule = bool(getattr(self.strategist, "context_rule", False))
        diagnostics: list[QueryContextDiagnostic | QueryContextDiagnosticError] = []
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
            if context_rule:
                diagnostics.append(
                    safe_context_diagnostic(
                        plan, idea, graph.mcus, graph.combinations, stage="strategist"
                    )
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
            if context_rule:
                diagnostics.append(
                    safe_context_diagnostic(
                        plan, idea, graph.mcus, graph.combinations, stage="final"
                    )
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
            if diagnostics:
                try:
                    writer.write_jsonl(assessment_id, CONTEXT_DIAGNOSTIC_PATH, diagnostics)
                except Exception:  # noqa: BLE001 - a diagnostic must never stop the run
                    _log.warning("idea-context diagnostic not written", exc_info=True)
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
            [canonical_row(c) for c in preflight],
        )
        review_failure: SearchPlanReviewFailure | None = None
        if not plan.reviewed:
            if self.review_failure_permission is not None:
                review_failure = record_review_failure(
                    plan,
                    reviews,
                    max_revisions=self.max_revisions,
                    permission_id=self.review_failure_permission,
                )
            if review_failure is None:
                raise ValueError("Phase 3 search-plan review blocked; see persisted reviews")
            # ADR-062: recorded beside the reviews; the plan stays unreviewed.
            writer.write_json(assessment_id, REVIEW_FAILURE_PATH, review_failure)
        origin = ArtifactProvenance(
            kind="implemented",
            component="phase3_research",
            detail="Real neutral planning and independent PASS criticism; later semantics deferred"
            if review_failure is None
            else "Real neutral planning; the independent review FAILED and the run continued "
            "only on the owner's per-run permission (ADR-062); the plan is unreviewed",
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
            plan_hash=canonical_hash(legacy),
            approved=review_failure is None,
            corrections=()
            if review_failure is None
            else tuple(
                f"{i.issue_id}: {i.required_correction or i.explanation}"
                for i in review_failure.open_material_issues
            ),
            provenance=origin,
        )
        return ResearchPreparation(plan, legacy, review, review_failure)
