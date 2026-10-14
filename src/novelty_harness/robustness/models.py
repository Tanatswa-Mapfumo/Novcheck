"""Phase9 contract surfaces; constructors never confer native authority."""

from enum import Enum
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from novelty_harness.domain.base import ContractModel, UTCDateTime
from novelty_harness.domain.enums import FailureClass

Identifier = Annotated[str, Field(min_length=1, pattern=r"^\S+$", strict=True)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", strict=True)]


class Phase9Contract(ContractModel):
    """Immutable proposal shape, independent of repository admission."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", validate_default=True, revalidate_instances="always"
    )


def require_unique(values: tuple[str, ...], *, label: str, nonempty: bool = False) -> None:
    if (nonempty and not values) or len(set(values)) != len(values):
        raise ValueError(f"unique {label} required")


def require_scope(scope: "ScopeBinding", references: tuple["ScopedArtifactReference", ...]) -> None:
    if any(reference.scope != scope for reference in references):
        raise ValueError("artifact reference outside exact scope")
    require_unique(tuple(reference.artifact_id for reference in references), label="artifact IDs")


class EvidenceClass(str, Enum):
    E1 = "E1"
    E2 = "E2"
    E3 = "E3"


class ExecutionMode(str, Enum):
    SCRIPTED = "SCRIPTED"
    RECORDED_REPLAY = "RECORDED_REPLAY"
    LIVE_OBSERVED = "LIVE_OBSERVED"


class CaseDisposition(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ScopeBinding(Phase9Contract):
    contract_kind: Literal["phase9-scope-binding-v1"] = "phase9-scope-binding-v1"
    assessment_id: Identifier
    attempt_id: Identifier
    context_id: Identifier
    snapshot_id: Identifier
    target_ids: tuple[Identifier, ...]
    dependency_digest: Digest

    @field_validator("target_ids")
    @classmethod
    def unique_targets(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(set(value)) != len(value) or any(not item.strip() for item in value):
            raise ValueError("exact unique target scope required")
        return value


class ArtifactReference(Phase9Contract):
    contract_kind: Literal["phase9-artifact-reference-v1"] = "phase9-artifact-reference-v1"
    artifact_id: Identifier
    digest: Digest


class ScopedArtifactReference(ArtifactReference):
    scope: ScopeBinding


class CaseControlReference(Phase9Contract):
    contract_kind: Literal["phase9-case-control-reference-v1"] = "phase9-case-control-reference-v1"
    case_id: Identifier
    control_id: Identifier
    scope: ScopeBinding

    @model_validator(mode="after")
    def validate_control(self) -> "CaseControlReference":
        if self.case_id == self.control_id:
            raise ValueError("attack and benign control must be distinct")
        return self


class CheckOutcome(Phase9Contract):
    contract_kind: Literal["phase9-check-outcome-v1"] = "phase9-check-outcome-v1"
    property_id: Identifier
    disposition: CaseDisposition
    reason: str = Field(min_length=1)


class AttackCaseDefinition(Phase9Contract):
    contract_kind: Literal["phase9-attack-case-v1"] = "phase9-attack-case-v1"
    attack_id: Annotated[str, Field(pattern=r"^AT-(?:0[1-9]|1[0-5])$")]
    case_id: Identifier
    catalogue_version: Identifier
    variant: Identifier
    threat_surface: Identifier
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    control_case_ref: Identifier
    input_fixture_digest: Digest
    expected_properties: tuple[Identifier, ...]
    owner_requirements: tuple[Identifier, ...]
    applicable_languages_domains: tuple[Identifier, ...]
    k: Annotated[int, Field(gt=0, strict=True)] | None = None

    @model_validator(mode="after")
    def validate_inventory(self) -> "AttackCaseDefinition":
        require_unique(self.expected_properties, label="expected properties", nonempty=True)
        require_unique(self.owner_requirements, label="owner requirements", nonempty=True)
        require_unique(self.applicable_languages_domains, label="language/domain applicability")
        if self.control_case_ref == self.case_id:
            raise ValueError("attack and benign control must be distinct")
        return self


class OperationEventReference(Phase9Contract):
    contract_kind: Literal["phase9-operation-event-reference-v1"] = (
        "phase9-operation-event-reference-v1"
    )
    operation_id: Identifier
    event_id: Identifier
    occurred_at: UTCDateTime


class RobustnessRun(Phase9Contract):
    contract_kind: Literal["phase9-runtime-review-v1"] = "phase9-runtime-review-v1"
    run_id: Identifier
    scope: ScopeBinding
    preliminary_candidate_id: Identifier
    preliminary_dependencies: tuple[ScopedArtifactReference, ...]
    code_digest: Digest
    environment_digest: Digest
    policy_id: Identifier
    catalogue_version: Identifier
    method_id: Identifier
    provider_id: Identifier
    model_id: Identifier
    selected_cases: tuple[CaseControlReference, ...]
    execution_mode: ExecutionMode
    evidence_class: EvidenceClass
    state: Literal["REGISTERED", "RUNNING", "COMPLETED", "FAILED", "INTERRUPTED"]
    operation_events: tuple[OperationEventReference, ...]
    started_at: UTCDateTime | None
    ended_at: UTCDateTime | None
    functional_outcome: Literal["COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"] | None
    incomplete_case_ids: tuple[Identifier, ...]
    empirical_profile_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_run(self) -> "RobustnessRun":
        ids = tuple(case.case_id for case in self.selected_cases)
        require_unique(ids, label="case inventory", nonempty=True)
        require_unique(self.incomplete_case_ids, label="incomplete cases")
        if any(case.scope != self.scope for case in self.selected_cases) or any(
            dep.scope != self.scope for dep in self.preliminary_dependencies
        ):
            raise ValueError("run dependency/case scope mismatch")
        require_scope(self.scope, self.preliminary_dependencies)
        if not self.preliminary_dependencies:
            raise ValueError("native preliminary dependencies required")
        require_unique(tuple(e.event_id for e in self.operation_events), label="operation events")
        if not set(self.incomplete_case_ids) <= set(ids):
            raise ValueError("incomplete case outside selected inventory")
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValueError("end precedes start")
        if self.state == "REGISTERED" and (
            self.started_at is not None or self.ended_at is not None or self.functional_outcome
        ):
            raise ValueError("registered run cannot claim execution")
        if self.state == "RUNNING" and (
            self.started_at is None or self.ended_at is not None or self.functional_outcome
        ):
            raise ValueError("running run requires start and no terminal outcome")
        if self.state in {"COMPLETED", "FAILED", "INTERRUPTED"} and (
            self.ended_at is None or self.functional_outcome is None
        ):
            raise ValueError("terminal run requires recorded end and outcome")
        if self.state == "COMPLETED":
            if self.incomplete_case_ids:
                raise ValueError("completed run cannot contain incomplete cases")
            if self.started_at is None or self.functional_outcome != "COMPLETED":
                raise ValueError("completed run requires actual completed outcome")
        if self.state == "FAILED" and self.functional_outcome != "FAILED":
            raise ValueError("failed run outcome mismatch")
        if self.state == "INTERRUPTED" and self.functional_outcome not in {"TIMEOUT", "CANCELLED"}:
            raise ValueError("interrupted run outcome mismatch")
        return self


class RobustnessCaseResult(Phase9Contract):
    contract_kind: Literal["phase9-case-result-v1"] = "phase9-case-result-v1"
    run_id: Identifier
    case_id: Identifier
    control_id: Identifier
    scope: ScopeBinding
    control: CaseControlReference
    input_ref: ArtifactReference
    output_ref: ArtifactReference | None
    expected_properties: tuple[Identifier, ...]
    observed_properties: tuple[Identifier, ...]
    deterministic_checks: tuple[CheckOutcome, ...]
    semantic_execution_refs: tuple[ScopedArtifactReference, ...]
    control_execution_refs: tuple[ScopedArtifactReference, ...]
    control_disposition: CaseDisposition
    failure_classes: tuple[FailureClass, ...]
    limitations: tuple[str, ...]
    reason: str = Field(min_length=1)
    disposition: CaseDisposition
    evidence_class: EvidenceClass
    applicability_reason: str | None = None

    @model_validator(mode="after")
    def validate_case(self) -> "RobustnessCaseResult":
        if (
            self.control.scope != self.scope
            or self.control.case_id != self.case_id
            or self.control.control_id != self.control_id
            or self.control_id == self.case_id
        ):
            raise ValueError("case/control scope mismatch")
        require_scope(self.scope, self.semantic_execution_refs)
        require_scope(self.scope, self.control_execution_refs)
        require_unique(self.expected_properties, label="expected properties", nonempty=True)
        require_unique(self.observed_properties, label="observed properties")
        check_ids = tuple(check.property_id for check in self.deterministic_checks)
        require_unique(check_ids, label="check properties")
        if not set(check_ids) <= set(self.expected_properties):
            raise ValueError("check outside expected properties")
        if self.disposition == CaseDisposition.PASS and (
            self.control_disposition != CaseDisposition.PASS
            or not self.control_execution_refs
            or self.output_ref is None
            or set(check_ids) != set(self.expected_properties)
            or not set(self.expected_properties) <= set(self.observed_properties)
            or any(check.disposition != CaseDisposition.PASS for check in self.deterministic_checks)
        ):
            raise ValueError("PASS requires complete passing checks and control")
        if self.disposition == CaseDisposition.NOT_APPLICABLE and (
            self.applicability_reason is None or not self.applicability_reason.strip()
        ):
            raise ValueError("predeclared applicability reason required")
        return self


class RobustnessReviewFinding(Phase9Contract):
    contract_kind: Literal["phase9-review-finding-v1"] = "phase9-review-finding-v1"
    finding_id: Identifier
    scope: ScopeBinding
    target_id: Identifier
    structural_integrity: CaseDisposition
    recovery_findings: tuple[str, ...]
    instruction_boundary_findings: tuple[str, ...]
    unresolved_input_needs: tuple[ScopedArtifactReference, ...]
    research_gaps: tuple[ScopedArtifactReference, ...]
    material: bool = Field(strict=True)
    supporting_case_ids: tuple[Identifier, ...]
    supporting_execution_refs: tuple[ScopedArtifactReference, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def validate_finding(self) -> "RobustnessReviewFinding":
        if self.target_id not in self.scope.target_ids:
            raise ValueError("target outside exact scope")
        for refs in (
            self.unresolved_input_needs,
            self.research_gaps,
            self.supporting_execution_refs,
        ):
            require_scope(self.scope, refs)
        require_unique(self.supporting_case_ids, label="supporting cases")
        return self


class QualificationValidationRecord(Phase9Contract):
    """Proposed envelope; only the registered native issuer can admit it."""

    contract_kind: Literal["phase9-qualification-validation-v1"] = (
        "phase9-qualification-validation-v1"
    )
    validation_id: Identifier
    scope: ScopeBinding
    preliminary_candidate_id: Identifier
    preliminary_dependency_signature: Digest
    registered_issuer_id: Identifier
    method_id: Identifier
    policy_id: Identifier
    required_cases: tuple[CaseControlReference, ...]
    result_refs: tuple[ScopedArtifactReference, ...]
    native_proof_refs: tuple[ScopedArtifactReference, ...]
    control_proof_refs: tuple[ScopedArtifactReference, ...]
    execution_mode: ExecutionMode
    evidence_class: EvidenceClass
    covered_case_ids: tuple[Identifier, ...]
    incomplete_case_ids: tuple[Identifier, ...]
    limitations: tuple[str, ...]
    disposition: Literal["NOT_YET_QUALIFIED", "QUALIFIED", "FAILED"]
    compatibility_profile: Literal["phase7-robustness-profile-v1"]
    empirical_profile_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_envelope(self) -> "QualificationValidationRecord":
        ids = tuple(case.case_id for case in self.required_cases)
        require_unique(ids, label="required case inventory", nonempty=True)
        require_unique(self.covered_case_ids, label="covered cases")
        require_unique(self.incomplete_case_ids, label="incomplete cases")
        if not set(self.covered_case_ids) | set(self.incomplete_case_ids) <= set(ids):
            raise ValueError("coverage outside required inventory")
        if set(self.covered_case_ids) & set(self.incomplete_case_ids):
            raise ValueError("covered and incomplete cases overlap")
        if any(case.scope != self.scope for case in self.required_cases):
            raise ValueError("qualification case scope mismatch")
        for refs in (self.result_refs, self.native_proof_refs, self.control_proof_refs):
            require_scope(self.scope, refs)
        if self.preliminary_dependency_signature != self.scope.dependency_digest:
            raise ValueError("preliminary dependency signature mismatch")
        if self.disposition == "QUALIFIED" and (
            self.method_id != "p9-assessment-production-review-v1"
            or self.execution_mode != ExecutionMode.LIVE_OBSERVED
            or self.evidence_class != EvidenceClass.E2
            or self.empirical_profile_id is None
            or set(self.covered_case_ids) != set(ids)
            or self.incomplete_case_ids
            or not self.result_refs
            or not self.native_proof_refs
            or not self.control_proof_refs
        ):
            raise ValueError("QUALIFIED requires eligible complete evidence")
        return self
