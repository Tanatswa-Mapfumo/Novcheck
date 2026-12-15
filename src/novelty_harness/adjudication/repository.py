"""Provider-neutral Phase 7 persistence and authority protocol."""

from typing import Protocol

from novelty_harness.adjudication.batch_frozen import AnyFrozenAdjudication
from novelty_harness.adjudication.batch_models import (
    AnyPhase7Artifact,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
    RoleBatchClosureV1,
    RoleBatchConfigurationV1,
)
from novelty_harness.adjudication.context import Phase7InputManifest, SealedAssessmentContext
from novelty_harness.adjudication.models import (
    Phase7Artifact,
    Phase7RunRecord,
    Phase7RunState,
    Phase7RunTransition,
    TargetRef,
)
from novelty_harness.adjudication.needs import ResearchContinuation, ResearchEscalationOutcome
from novelty_harness.adjudication.qualifications import DomainQualification, RobustnessQualification
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.evidence.graph.assessment_view import Phase6AssessmentView
from novelty_harness.ports.execution_budget import BatchDispatchJournalPort


class Phase7AuthorityError(ValueError):
    """A Phase 7 artifact cannot be treated as authoritative."""


class Phase7AdjudicationRepository(Protocol):
    def register_role_batch_configuration(
        self, run_id: str, config: RoleBatchConfigurationV1
    ) -> str: ...

    def begin_role_batch_attempt(
        self, run_id: str, configuration_id: str
    ) -> RoleBatchAttemptV1: ...

    def record_role_batch_outcome(self, run_id: str, outcome: RoleBatchAttemptOutcomeV1) -> str: ...

    def record_batch_role_pair(
        self, run_id: str, prosecution_attempt_id: str, defense_attempt_id: str
    ) -> tuple[str, ...]: ...

    def load_role_batch_closure(
        self, run_id: str, *, frozen: bool = False
    ) -> RoleBatchClosureV1: ...

    def role_batch_dispatch_journal(self, run_id: str) -> BatchDispatchJournalPort: ...

    def freeze_phase7_adjudication(self, run_id: str, proposed: AnyFrozenAdjudication) -> str: ...

    def load_frozen_adjudication(
        self, assessment_id: AssessmentId, *, adjudication_id: str
    ) -> AnyFrozenAdjudication: ...

    def load_phase6_assessment(
        self, assessment_id: AssessmentId, *, snapshot_id: str
    ) -> Phase6AssessmentView: ...

    def seal_phase7_context(
        self,
        assessment_id: AssessmentId,
        *,
        snapshot_id: str,
        manifest: Phase7InputManifest,
        parent_context_id: str | None = None,
    ) -> SealedAssessmentContext: ...

    def load_phase7_context(
        self, assessment_id: AssessmentId, *, context_id: str
    ) -> SealedAssessmentContext: ...

    def load_phase7_superseded_contexts(
        self, assessment_id: AssessmentId, *, context_id: str
    ) -> tuple[str, ...]: ...

    def begin_phase7_run(
        self, context_id: str, *, attempt_token: str | None = None
    ) -> Phase7RunRecord: ...

    def load_phase7_run(self, run_id: str) -> Phase7RunRecord: ...

    def load_phase7_artifacts(self, run_id: str) -> tuple[AnyPhase7Artifact, ...]: ...

    def record_phase7_artifact(self, run_id: str, artifact: Phase7Artifact) -> str: ...

    def transition_phase7_run(
        self,
        run_id: str,
        *,
        expected_state: Phase7RunState,
        next_state: Phase7RunState,
    ) -> Phase7RunTransition: ...

    def complete_phase7_research(
        self, run_id: str, outcome: ResearchEscalationOutcome
    ) -> ResearchContinuation: ...

    def load_phase7_qualifications(
        self, context_id: str, target: TargetRef, *, method_version: str | None = None
    ) -> tuple[RobustnessQualification, DomainQualification]: ...
