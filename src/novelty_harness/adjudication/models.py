"""Shared identities and run vocabulary for real Phase 7 artifacts."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, JsonValue, model_validator

from novelty_harness.adjudication.judge_set_aside import StepSetAsideV1
from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.runtime.tracing.hashing import canonical_hash


class Phase7RunState(StrEnum):
    CASE_BUILT = "CASE_BUILT"
    FIRST_PASSES_COMPLETE = "FIRST_PASSES_COMPLETE"
    ESCALATION_PENDING = "ESCALATION_PENDING"
    SUPERSEDED_BY_NEW_ASSESSMENT_STATE = "SUPERSEDED_BY_NEW_ASSESSMENT_STATE"
    JUDGING = "JUDGING"
    FROZEN = "FROZEN"
    ABSTAINED = "ABSTAINED"
    FAILED = "FAILED"


class Phase7Scoped(ContractModel):
    model_config = ConfigDict(frozen=True)
    assessment_id: AssessmentId
    assessment_context_id: str
    phase6_snapshot_id: str


class TargetScoped(Phase7Scoped):
    target_id: str


class TargetRef(ContractModel):
    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["phase7-target-ref-v1"] = "phase7-target-ref-v1"
    kind: Literal["MCU", "COMBINATION"]
    id: str


class Phase7RunRecord(Phase7Scoped):
    contract_kind: Literal["phase7-run-v1"] = "phase7-run-v1"
    run_id: str
    attempt_token: str
    case_id: str
    state: Phase7RunState = Phase7RunState.CASE_BUILT


class Phase7RunTransition(Phase7Scoped):
    contract_kind: Literal["phase7-run-transition-v1"] = "phase7-run-transition-v1"
    transition_id: str
    run_id: str
    predecessor_id: str | None = None
    state: Phase7RunState
    reason: str | None = None


class SemanticConfiguration(TargetScoped):
    """Application configuration sealed before semantic execution."""

    contract_kind: Literal["phase7-semantic-configuration-v1"] = "phase7-semantic-configuration-v1"
    semantic_kind: Literal["PROSECUTION_CASE", "DEFENSE_CASE", "REBUTTAL", "JUDGE_RUN"]
    prompt_version: str
    prompt_hash: str
    model_config_id: str
    provider_name: str
    execution_mode: Literal["SEMANTIC_RUNNER", "PORT_PROTOCOL"]
    configuration: dict[str, JsonValue]


class StepRecoveryItemsRejected(ValueError):
    """ADR-084: stored step recovery items failed a system check. Never model-facing,
    so it is kept apart from the Phase 7 rule messages."""


StepItemField = Literal[
    "comparison_ids",
    "source_ids",
    "source_version_ids",
    "passage_ids",
    "graph_relation_ids",
    "dispute_ids",
    "argument_ids",
    "phase6_basis_ids",
    "accepted_challenge_ids",
    "rejected_challenge_ids",
    "uncertain_challenge_ids",
]
StepItemReason = Literal["NOT_ALLOWED", "REPEATED", "NOT_HELD", "NOT_SUPPLIED", "IN_TWO_GROUPS"]
CITATION_FIELDS = frozenset(
    {"comparison_ids", "source_ids", "source_version_ids", "passage_ids", "graph_relation_ids"}
)
GROUP_FIELDS = frozenset(
    {"accepted_challenge_ids", "rejected_challenge_ids", "uncertain_challenge_ids"}
)
_REASON_FIELDS: dict[str, frozenset[str]] = {
    "NOT_ALLOWED": CITATION_FIELDS,
    "REPEATED": CITATION_FIELDS | {"dispute_ids", "argument_ids"} | GROUP_FIELDS,
    "NOT_HELD": frozenset({"phase6_basis_ids"}),
    "NOT_SUPPLIED": GROUP_FIELDS,
    "IN_TWO_GROUPS": GROUP_FIELDS - {"uncertain_challenge_ids"},
}


def _sorted_unique(values: tuple[object, ...]) -> bool:
    return list(values) == sorted(set(values))  # type: ignore[type-var]


class StepRecoveryItemV1(ContractModel):
    """ADR-084: one list entry set attempt 1 broke, named by position and by packet
    IDs only (never model text). ``named_ids`` are refused entries the packet itself
    holds; ``allowed_ids`` (NOT_ALLOWED only) is the exact set the field allows, which
    for a citation under comparisons is computed from ``comparison_ids``."""

    model_config = ConfigDict(frozen=True)
    field: StepItemField
    reason: StepItemReason
    positions: tuple[Annotated[int, Field(ge=0, le=999)], ...] = Field(min_length=1)
    named_ids: tuple[str, ...] = ()
    comparison_ids: tuple[str, ...] = ()
    allowed_ids: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "StepRecoveryItemV1":
        if self.field not in _REASON_FIELDS[self.reason]:
            raise StepRecoveryItemsRejected("Step recovery item field and reason differ")
        for values in (self.positions, self.named_ids, self.comparison_ids, self.allowed_ids or ()):
            if not _sorted_unique(values):
                raise StepRecoveryItemsRejected("Step recovery item lists must be sorted")
        allowed = self.reason == "NOT_ALLOWED"
        if allowed != (self.allowed_ids is not None):
            raise StepRecoveryItemsRejected("Only a NOT_ALLOWED item names an allowed set")
        if bool(self.comparison_ids) != (allowed and self.field != "comparison_ids"):
            raise StepRecoveryItemsRejected("Only a cited-comparison item names comparisons")
        if self.reason in {"REPEATED", "NOT_SUPPLIED", "IN_TWO_GROUPS"} and self.named_ids:
            raise StepRecoveryItemsRejected("This step recovery item names no IDs")
        if set(self.named_ids) & set(self.allowed_ids or ()):
            raise StepRecoveryItemsRejected("A refused ID cannot be an allowed ID")
        return self


# ADR-089: one corrected top-level ID list of a rebuttal or judge answer. No docstring:
# it would enter the JSON schema sent to the model.
class StepListPatchEntryV1(ContractModel):
    model_config = ConfigDict(frozen=True)
    field: StepItemField
    ids: tuple[Annotated[str, Field(min_length=1, max_length=200)], ...] = Field(max_length=200)


# ADR-089: the patch-items-v1 attempt 2 answer: only the corrected lists, one entry
# per list, which the application writes into attempt 1's answer. No docstring.
class StepListPatchV1(ContractModel):
    model_config = ConfigDict(frozen=True)
    lists: tuple[StepListPatchEntryV1, ...] = Field(min_length=1, max_length=11)

    @model_validator(mode="after")
    def _one_per_field(self) -> "StepListPatchV1":
        fields = [entry.field for entry in self.lists]
        if len(set(fields)) != len(fields):
            raise ValueError("Step list patch names a list twice")
        return self


# ADR-098: the top-level enum fields of a rebuttal or judge answer that a
# patch-fields-v1 retry may ask for (a test checks they are exactly the enum fields
# of RebuttalCase and JudgeFinding).
StepFieldName = Literal["role", "proposed_gate_c", "proposed_gate_d"]


# ADR-098: one corrected top-level field of a rebuttal or judge answer. No docstring:
# it would enter the JSON schema sent to the model.
class StepFieldPatchEntryV1(ContractModel):
    model_config = ConfigDict(frozen=True)
    field: StepFieldName
    value: Annotated[str, Field(min_length=1, max_length=200)] | None


# ADR-098: the patch-fields-v1 attempt 2 answer: only the corrected fields, one entry
# per field, which the application writes into attempt 1's answer. No docstring.
class StepFieldPatchV1(ContractModel):
    model_config = ConfigDict(frozen=True)
    fields: tuple[StepFieldPatchEntryV1, ...] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _one_per_field(self) -> "StepFieldPatchV1":
        names = [entry.field for entry in self.fields]
        if len(set(names)) != len(names):
            raise StepRecoveryItemsRejected("Step field patch names a field twice")
        return self


class SemanticExecutionRecord(ContractModel):
    """Actual invocation and validated output; never model-proposed authority."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["phase7-semantic-execution-v1"] = "phase7-semantic-execution-v1"
    invocation_prompt_hash: str
    configuration_id: str = "unbound"
    prompt_version: str
    prompt_hash: str
    model_config_id: str
    provider_name: str
    execution_mode: Literal["SEMANTIC_RUNNER", "PORT_PROTOCOL"]
    request_hash: str
    response_hash: str
    proposal_hash: str
    model_name: str | None = None
    provider_version: str | None = None
    latency_ms: float | None = None
    # ADR-084: the entries a named-items-v1 attempt 2 named. Omitted when absent, so
    # every earlier record keeps its bytes and artifact ID.
    recovery_items: tuple[StepRecoveryItemV1, ...] | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None
    )
    # ADR-089: the patch a patch-items-v1 attempt 2 returned (the proposal is attempt
    # 1's answer with these lists written in). Omitted when absent.
    recovery_patch: StepListPatchV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    # ADR-089 review (19 Dec, Mac): attempt 1's raw answer, exactly as its call audit
    # hashed it, and that response_hash, so the store can re-derive the proposal from
    # attempt 1 and the patch. Present exactly with a patch; omitted when absent.
    recovery_first_response: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    recovery_first_response_hash: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # ADR-098: the fields a patch-fields-v1 attempt 2 asked for (attempt 1 failed the
    # schema only in these top-level enum fields) and the patch it returned. Present
    # together, never with list items; attempt 1's answer and hash are then stored
    # too. Omitted when absent, so every earlier record keeps its bytes.
    recovery_fields: tuple[StepFieldName, ...] | None = Field(
        default=None, min_length=1, max_length=3, exclude_if=lambda v: v is None
    )
    recovery_field_patch: StepFieldPatchV1 | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # ADR-110: what the application set aside from attempt 1's answer (no retry was
    # made); attempt 1's answer and hash are then stored too. Omitted when absent.
    recovery_set_aside: StepSetAsideV1 | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def _patch_has_items(self) -> "SemanticExecutionRecord":
        if self.recovery_patch is not None and self.recovery_items is None:
            raise StepRecoveryItemsRejected("A step list patch needs its recovery items")
        if (self.recovery_fields is None) != (self.recovery_field_patch is None):
            raise StepRecoveryItemsRejected("A step field patch needs its named fields")
        if self.recovery_field_patch is not None:
            if self.recovery_items is not None or self.recovery_patch is not None:
                raise StepRecoveryItemsRejected("A step field patch carries no list items")
            if tuple(e.field for e in self.recovery_field_patch.fields) != self.recovery_fields:
                raise StepRecoveryItemsRejected("Step field patch differs from its named fields")
        if self.recovery_set_aside is not None and (
            self.recovery_items is not None
            or self.recovery_patch is not None
            or self.recovery_fields is not None
        ):
            raise StepRecoveryItemsRejected("A judge set-aside carries no retry recovery")
        if (
            self.recovery_set_aside is not None
            and self.recovery_first_response_hash != self.response_hash
        ):
            raise StepRecoveryItemsRejected("A judge set-aside keeps this call's own answer")
        patched = (
            self.recovery_patch is not None
            or self.recovery_field_patch is not None
            or self.recovery_set_aside is not None
        )
        if patched != (self.recovery_first_response is not None) or patched != (
            self.recovery_first_response_hash is not None
        ):
            raise StepRecoveryItemsRejected("A step list patch needs attempt 1's answer")
        if self.recovery_first_response is not None and self.recovery_first_response_hash != (
            canonical_hash(self.recovery_first_response)
        ):
            raise StepRecoveryItemsRejected("Stored attempt 1 answer differs from its hash")
        return self


class Phase7Artifact(TargetScoped):
    contract_kind: Literal["phase7-artifact-v2"] = "phase7-artifact-v2"
    artifact_id: str
    run_id: str
    kind: str
    document_json: str
    execution: SemanticExecutionRecord | None = None
