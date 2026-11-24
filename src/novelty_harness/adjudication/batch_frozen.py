"""Explicit batch frozen version; legacy shape and identity algorithms are untouched."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from novelty_harness.adjudication.frozen import (
    FrozenAdjudication,
    LanguagePermissionClass,
    NoveltySignificance,
    OverallFinding,
    TargetFinding,
    ValueFinding,
    compose_assessment,
)
from novelty_harness.adjudication.models import Phase7Scoped, TargetRef
from novelty_harness.domain.base import UTCDateTime
from novelty_harness.domain.enums import VerdictState
from novelty_harness.runtime.tracing.hashing import canonical_hash


class FrozenAdjudicationV2(Phase7Scoped):
    contract_kind: Literal["phase7-frozen-adjudication-v2"] = "phase7-frozen-adjudication-v2"
    adjudication_id: str
    run_id: str
    case_id: str
    as_of: date
    frozen_at: UTCDateTime
    target_findings: tuple[TargetFinding, ...]
    overall_finding: OverallFinding
    expected_targets: tuple[TargetRef, ...]
    dependency_ids: tuple[str, ...]
    role_case_ids: tuple[str, ...] = ()
    rebuttal_ids: tuple[str, ...] = ()
    qualification_ids: tuple[str, ...] = ()
    counterfactual_ids: tuple[str, ...] = ()
    input_need_ids: tuple[str, ...] = ()
    research_gap_ids: tuple[str, ...] = ()
    judge_run_ids: tuple[str, ...] = ()
    counterbalance_comparison_ids: tuple[str, ...] = ()
    judge_resolution_ids: tuple[str, ...] = ()
    superseded_context_ids: tuple[str, ...] = ()
    novelty_significance: tuple[NoveltySignificance, ...] = ()
    value_findings: tuple[ValueFinding, ...] = ()
    permitted_language: tuple[LanguagePermissionClass, ...] = ()
    forbidden_claims: tuple[str, ...] = ("UNIVERSAL_ABSENCE", "CERTAIN_NOVELTY")
    limiting_factors: tuple[str, ...] = ()
    unresolved_questions: tuple[str, ...] = ()
    method_version: Literal["phase7-adjudication-v2"] = "phase7-adjudication-v2"
    batch_configuration_ids: tuple[str, ...]
    batch_attempt_ids: tuple[str, ...]
    batch_outcome_ids: tuple[str, ...]
    wire_reservation_ids: tuple[str, ...]
    wire_ledger_checkpoint_id: str
    policy_version: str = "phase7-verdict-permission-v2"

    @model_validator(mode="after")
    def exact_frozen_shape(self) -> Self:
        scope = (self.assessment_id, self.assessment_context_id, self.phase6_snapshot_id)
        target_by_id = {item.target_id: item for item in self.target_findings}
        if set(target_by_id) != {item.id for item in self.expected_targets}:
            raise ValueError("Frozen shape must retain every expected target finding")
        for finding in (
            *self.target_findings,
            self.overall_finding,
            *self.novelty_significance,
            *self.value_findings,
        ):
            if (
                finding.assessment_id,
                finding.assessment_context_id,
                finding.phase6_snapshot_id,
            ) != scope:
                raise ValueError("Frozen finding has foreign assessment/context/snapshot scope")
        if self.overall_finding != compose_assessment(self.target_findings, self.expected_targets):
            raise ValueError("Frozen overall finding differs from scoped composition")
        for finding in (*self.novelty_significance, *self.value_findings):
            if finding.target_id not in target_by_id:
                raise ValueError("Frozen value or significance has a foreign target")
        for finding in self.novelty_significance:
            if finding.gate_d_id != target_by_id[finding.target_id].gate_d_id:
                raise ValueError("Novelty significance differs from the target's Gate D reference")
        for refs in (
            self.dependency_ids,
            self.role_case_ids,
            self.rebuttal_ids,
            self.qualification_ids,
            self.counterfactual_ids,
            self.input_need_ids,
            self.research_gap_ids,
            self.judge_run_ids,
            self.counterbalance_comparison_ids,
            self.judge_resolution_ids,
            self.superseded_context_ids,
        ):
            if len(refs) != len(set(refs)):
                raise ValueError("Frozen references must be unique")
        if not {"UNIVERSAL_ABSENCE", "CERTAIN_NOVELTY"} <= set(self.forbidden_claims):
            raise ValueError("Frozen shape must forbid universal absence and certain novelty")
        allowed = {
            permission
            for finding in self.target_findings
            for permission in finding.language_permission
        }
        if self.overall_finding.verdict == VerdictState.MIXED_CONTRIBUTION_SPECIFIC:
            allowed.add(LanguagePermissionClass.MIXED_BY_TARGET)
        if self.overall_finding.verdict == VerdictState.UNASSESSABLE:
            allowed.add(LanguagePermissionClass.ABSTENTION)
        if self.value_findings:
            allowed.add(LanguagePermissionClass.SEPARATE_VALUE_FINDING)
        if set(self.permitted_language) - allowed:
            raise ValueError("Frozen language exceeds the scoped target permissions")
        return self

    @model_validator(mode="after")
    def exact_batch_reference_shape(self) -> Self:
        for refs in (
            self.batch_configuration_ids,
            self.batch_attempt_ids,
            self.batch_outcome_ids,
            self.wire_reservation_ids,
        ):
            if not refs or len(set(refs)) != len(refs) or any(not r.strip() for r in refs):
                raise ValueError(
                    "Batch frozen references require nonempty exact unique parent sets"
                )
        if not self.wire_ledger_checkpoint_id.strip():
            raise ValueError("Batch frozen requires its wire checkpoint")
        return self


AnyFrozenAdjudication = Annotated[
    FrozenAdjudication | FrozenAdjudicationV2, Field(discriminator="contract_kind")
]


def parse_frozen_adjudication(document: str) -> FrozenAdjudication | FrozenAdjudicationV2:
    adapter: TypeAdapter[FrozenAdjudication | FrozenAdjudicationV2] = TypeAdapter(
        AnyFrozenAdjudication
    )
    return adapter.validate_json(document, strict=True)


def phase7_batch_frozen_id(proposed: FrozenAdjudicationV2) -> str:
    return "p7frozen_" + canonical_hash(
        proposed.model_dump(mode="json", exclude={"adjudication_id", "frozen_at"})
    )
