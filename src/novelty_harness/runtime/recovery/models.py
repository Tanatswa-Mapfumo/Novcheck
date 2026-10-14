"""Recovery manifests are immutable locators, not native evidence authority."""

from typing import Literal

from pydantic import field_validator, model_validator

from novelty_harness.domain.base import UTCDateTime
from novelty_harness.domain.enums import AssessmentStage
from novelty_harness.robustness.models import (
    ArtifactReference,
    Digest,
    Identifier,
    Phase9Contract,
    ScopeBinding,
    require_unique,
)
from novelty_harness.runtime.budgets.controller import BudgetUsage


class ResumeCheckpoint(Phase9Contract):
    contract_kind: Literal["phase9-resume-checkpoint-v1"] = "phase9-resume-checkpoint-v1"
    checkpoint_id: Identifier
    scope: ScopeBinding
    stage: AssessmentStage
    operation_id: Identifier
    parent_checkpoint_id: Identifier | None
    contract_version: Identifier
    policy_version: Identifier
    source_digest: Digest
    evidence_digest: Digest
    context_digest: Digest
    committed_artifacts: tuple[ArtifactReference, ...]
    known_usage: BudgetUsage
    unknown_call_ids: tuple[Identifier, ...]
    pending_trace_delivery_ids: tuple[Identifier, ...]
    pending_export_delivery_ids: tuple[Identifier, ...]
    terminal_state: Literal["FAILED", "COMPLETED"] | None
    recorded_at: UTCDateTime

    @field_validator("known_usage")
    @classmethod
    def validate_observed_usage(cls, value: BudgetUsage) -> BudgetUsage:
        # BudgetUsage predates instance revalidation. A copied immutable DTO is
        # still a proposal, so reconstruct every measured field at this boundary.
        return BudgetUsage.model_validate(value.model_dump())

    @model_validator(mode="after")
    def validate_manifest(self) -> "ResumeCheckpoint":
        if self.parent_checkpoint_id == self.checkpoint_id:
            raise ValueError("checkpoint cannot be its own parent")
        require_unique(
            tuple(a.artifact_id for a in self.committed_artifacts), label="artifact locators"
        )
        for values in (
            self.unknown_call_ids,
            self.pending_trace_delivery_ids,
            self.pending_export_delivery_ids,
        ):
            require_unique(values, label="call/delivery locators")
        return self
