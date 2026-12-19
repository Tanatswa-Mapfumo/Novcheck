"""Separate, immutable batch contracts; legacy documents retain their exact schema."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, TypeAdapter, model_validator

from novelty_harness.adjudication.models import (
    Phase7Artifact,
    Phase7Scoped,
    SemanticExecutionRecord,
    TargetScoped,
)
from novelty_harness.adjudication.roles import (
    DefenseCase,
    DefenseCaseV4,
    DefenseCaseV5,
    ProsecutionCase,
    ProsecutionCaseV4,
    ProsecutionCaseV5,
)
from novelty_harness.domain.base import UTCDateTime
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.ports.execution_budget import (
    BatchPartitionPolicyV1,
    BudgetRecord,
    Count,
    Digest,
    Positive,
    Role,
)
from novelty_harness.runtime.semantic.structured import SemanticCallAudit


class BatchProsecutionResponseV1(BudgetRecord):
    items: tuple[ProsecutionCase, ...]


class BatchDefenseResponseV1(BudgetRecord):
    items: tuple[DefenseCase, ...]


# p7-batch-*-v3 (ADR-065): items default to the v4 role version. No docstring: it
# would enter the JSON schema sent to the model.
class BatchProsecutionResponseV3(BudgetRecord):
    items: tuple[ProsecutionCaseV4, ...]


class BatchDefenseResponseV3(BudgetRecord):
    items: tuple[DefenseCaseV4, ...]


# p7-batch-*-v4: items default to the v5 role version.
class BatchProsecutionResponseV4(BudgetRecord):
    items: tuple[ProsecutionCaseV5, ...]


class BatchDefenseResponseV4(BudgetRecord):
    items: tuple[DefenseCaseV5, ...]


class RoleBatchConfigurationV1(Phase7Scoped):
    contract_kind: Literal["phase7-role-batch-configuration-v1"] = (
        "phase7-role-batch-configuration-v1"
    )
    configuration_id: NonBlankText = "pending"
    run_id: NonBlankText
    case_id: NonBlankText
    role: Role
    target_ids: tuple[NonBlankText, ...]
    partition: BatchPartitionPolicyV1
    prompt_version: NonBlankText
    prompt_hash: Digest
    output_schema_hash: Digest
    model_config_id: NonBlankText
    provider_name: NonBlankText
    configuration: dict[str, JsonValue]
    packet_digest: Digest


class RecoveryItemsRejected(ValueError):
    """ADR-080: persisted recovery items failed a system check. Never model-facing (no
    model answer is judged by it), so it is kept apart from the Phase 7 rule messages."""


class RecoveryCitationItemV1(BudgetRecord):
    """ADR-080: one finding attempt 1 rejected under the role passage rule, named by
    position and by app-generated IDs only (no model text). ``passage_ids`` are the
    finding's passage IDs the packet holds but its comparisons do not allow (empty
    when none of the rejected IDs is a packet passage); ``unknown_positions`` are the
    positions in the finding's passage_ids of IDs the packet does not hold at all;
    ``allowed_passage_ids`` is the exact set its cited comparisons allow (may be
    empty)."""

    item_index: Annotated[int, Field(ge=0)]
    finding_field: Literal["challenges", "points"]
    finding_index: Annotated[int, Field(ge=0)]
    comparison_ids: tuple[NonBlankText, ...] = Field(min_length=1)
    passage_ids: tuple[NonBlankText, ...] = ()
    unknown_positions: tuple[Annotated[int, Field(ge=0)], ...] = ()
    allowed_passage_ids: tuple[NonBlankText, ...] = ()

    @model_validator(mode="after")
    def _names_something(self) -> "RecoveryCitationItemV1":
        if not self.passage_ids and not self.unknown_positions:
            raise RecoveryItemsRejected("A recovery citation item must name a rejected passage")
        for values in (self.comparison_ids, self.passage_ids, self.allowed_passage_ids):
            if tuple(sorted(set(values))) != values:
                raise RecoveryItemsRejected("Recovery citation IDs must be sorted and unique")
        if tuple(sorted(set(self.unknown_positions))) != self.unknown_positions:
            raise RecoveryItemsRejected("Recovery citation positions must be sorted and unique")
        if set(self.passage_ids) & set(self.allowed_passage_ids):
            raise RecoveryItemsRejected("A rejected passage cannot be an allowed passage")
        return self


# ADR-087 (option P): the patch answer of a patch-v1 attempt 2 under the role passage
# rule. Only the corrected passage_ids list of each named finding; the application
# applies it to the stored attempt-1 answer. No docstring: it would enter the schema.
class BatchCitationPatchEntryV1(BudgetRecord):
    item_index: Annotated[int, Field(ge=0)]
    finding_index: Annotated[int, Field(ge=0)]
    passage_ids: tuple[NonBlankText, ...]


class BatchCitationPatchV1(BudgetRecord):
    patches: tuple[BatchCitationPatchEntryV1, ...] = Field(min_length=1)


class RoleBatchAttemptV1(Phase7Scoped):
    contract_kind: Literal["phase7-role-batch-attempt-v1"] = "phase7-role-batch-attempt-v1"
    invocation_id: NonBlankText
    configuration_id: NonBlankText
    run_id: NonBlankText
    case_id: NonBlankText
    attempt_number: Annotated[Positive, Field(le=2)]
    status: Literal["INTENT"] = "INTENT"
    semantic_request_hash: Digest
    created_at: UTCDateTime
    # named-rule-v1 attempt 2 only: the rule chosen once at creation. Omitted from
    # serialization when absent, so legacy and attempt-1 records keep their bytes.
    recovery_rule: NonBlankText | None = Field(default=None, exclude_if=lambda v: v is None)
    # ADR-080, named-rule-v1 attempt 2 of the stated-rules (v4) batch methods under
    # the role passage rule only: the rejected findings, derived once at creation.
    # Omitted when absent, so every earlier record keeps its bytes and request hash.
    recovery_items: tuple[RecoveryCitationItemV1, ...] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class RoleBatchGuardDifferenceV1(BudgetRecord):
    """The first verdict fact the ADR-056 batch guard finds changed by attempt 2.

    Plain JSON (sets as sorted lists). Stored only on a ``GUARD_REJECTED`` outcome,
    and only as the batch store's own re-derivation (ADR-056 run 11 amendment)."""

    target_id: NonBlankText
    fact: NonBlankText
    before: JsonValue
    after: JsonValue


class RoleBatchAttemptOutcomeV1(BudgetRecord):
    contract_kind: Literal["phase7-role-batch-attempt-outcome-v1"] = (
        "phase7-role-batch-attempt-outcome-v1"
    )
    outcome_id: NonBlankText = "pending"
    invocation_id: NonBlankText
    status: Literal["ACCEPTED", "REJECTED", "UNKNOWN"]
    reservation_id: NonBlankText | None = None
    semantic_request_hash: Digest
    wire_request_digest: Digest | None = None
    response: JsonValue = None
    response_hash: Digest | None = None
    audit: SemanticCallAudit | None = None
    failure_code: (
        Literal[
            "SCHEMA_REJECTED",
            "NATIVE_REJECTED",
            "GUARD_REJECTED",
            "PROVIDER_FAILURE",
            "CANCELLED",
            "UNOBSERVED",
        ]
        | None
    ) = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    cost_usd: Annotated[float, Field(ge=0)] | None = None
    # ADR-056 run 11 amendment: GUARD_REJECTED only, with the guard's first difference.
    # Omitted from serialization when absent, so every earlier outcome keeps its bytes
    # and its content-derived outcome ID.
    guard_difference: RoleBatchGuardDifferenceV1 | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # ADR-087 (option P), patch-v1 attempt 2 only: ``response`` is the model's patch
    # exactly as observed (its hash is the audited response hash); this is the stored
    # attempt-1 answer with the patch applied, which the batch store re-derives from
    # those two and refuses if it differs. Omitted when absent, so every earlier
    # outcome keeps its bytes and its content-derived outcome ID.
    applied_response: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def guard_difference_only_on_guard_rejection(self) -> "RoleBatchAttemptOutcomeV1":
        guarded = self.status == "REJECTED" and self.failure_code == "GUARD_REJECTED"
        if guarded != (self.guard_difference is not None) or (
            self.failure_code == "GUARD_REJECTED" and not guarded
        ):
            raise ValueError("GUARD_REJECTED requires a rejected outcome and its difference")
        return self


def outcome_answer(outcome: RoleBatchAttemptOutcomeV1) -> JsonValue:
    """The role answer an outcome stands for: the applied answer of an ADR-087 patch
    attempt, otherwise the observed response itself."""
    return outcome.response if outcome.applied_response is None else outcome.applied_response


class RoleBatchItemExecutionV1(BudgetRecord):
    contract_kind: Literal["phase7-role-batch-item-execution-v1"] = (
        "phase7-role-batch-item-execution-v1"
    )
    configuration_id: NonBlankText
    invocation_id: NonBlankText
    reservation_id: NonBlankText
    outcome_id: NonBlankText
    target_id: NonBlankText
    item_index: Count
    item_hash: Digest
    response_hash: Digest
    packet_digest: Digest


BatchExecution = Annotated[
    SemanticExecutionRecord | RoleBatchItemExecutionV1, Field(discriminator="contract_kind")
]


class Phase7ArtifactV3(TargetScoped):
    contract_kind: Literal["phase7-artifact-v3"] = "phase7-artifact-v3"
    artifact_id: NonBlankText
    run_id: NonBlankText
    kind: NonBlankText
    document_json: str
    execution: BatchExecution | None = None


AnyPhase7Artifact = Annotated[
    Phase7Artifact | Phase7ArtifactV3, Field(discriminator="contract_kind")
]


def parse_phase7_artifact(document: str) -> Phase7Artifact | Phase7ArtifactV3:
    adapter: TypeAdapter[Phase7Artifact | Phase7ArtifactV3] = TypeAdapter(AnyPhase7Artifact)
    return adapter.validate_json(document, strict=True)


class WireReservationV2(Phase7Scoped):
    contract_kind: Literal["wire-reservation-v2"] = "wire-reservation-v2"
    journal_id: NonBlankText
    journal_scope: NonBlankText
    attempt: Positive
    reservation_id: NonBlankText
    invocation_id: NonBlankText
    configuration_id: NonBlankText
    run_id: NonBlankText
    category: Literal["model"] = "model"
    host: NonBlankText = "api.deepseek.com"
    reserved_at: UTCDateTime
    outcome: Literal["DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED"] = (
        "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED"
    )
    wire_request_digest: Digest


class WireLedgerCheckpointV1(Phase7Scoped):
    contract_kind: Literal["wire-ledger-checkpoint-v1"] = "wire-ledger-checkpoint-v1"
    checkpoint_id: NonBlankText = "pending"
    run_id: NonBlankText
    journal_id: NonBlankText
    journal_scope: NonBlankText
    last_ordinal: Count
    reserved_count: Count
    prefix_digest: Digest
    rows: tuple[dict[str, JsonValue], ...]

    @model_validator(mode="after")
    def exact_prefix_size(self) -> "WireLedgerCheckpointV1":
        if self.last_ordinal != self.reserved_count or self.reserved_count != len(self.rows):
            raise ValueError("checkpoint requires the complete ordered reservation prefix")
        return self


class RoleBatchClosureV1(Phase7Scoped):
    contract_kind: Literal["phase7-role-batch-closure-v1"] = "phase7-role-batch-closure-v1"
    run_id: NonBlankText
    case_id: NonBlankText
    packet_digest: Digest
    configurations: tuple[RoleBatchConfigurationV1, ...]
    attempts: tuple[RoleBatchAttemptV1, ...]
    outcomes: tuple[RoleBatchAttemptOutcomeV1, ...]
    reservations: tuple[WireReservationV2, ...]
    items: tuple[Phase7ArtifactV3, ...]
    checkpoints: tuple[WireLedgerCheckpointV1, ...] = ()
