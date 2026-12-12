"""Provider-neutral operational planning records; shapes do not grant call authority."""

from typing import TYPE_CHECKING, Annotated, Literal, Protocol

from pydantic import ConfigDict, Field, JsonValue, StrictInt, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText

if TYPE_CHECKING:
    from novelty_harness.adjudication.batch_models import WireLedgerCheckpointV1, WireReservationV2
    from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1

Count = Annotated[StrictInt, Field(ge=0)]
Positive = Annotated[StrictInt, Field(ge=1)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
BudgetProfile = Literal["legacy-v1", "phase7-role-batch-v1"]
WorkStage = Literal[
    "FIRST_PASS",
    "FAMILY",
    "PLANNER",
    "SEARCH_CRITIC",
    "REPORT",
    "VERIFICATION",
    "REBUTTAL",
    "JUDGE",
    "RESEARCH_ESCALATION",
]
MandatorySemanticCall = tuple[WorkStage, str, tuple[str, ...]]
Role = Literal["PROSECUTION", "DEFENSE"]


class BudgetRecord(ContractModel):
    model_config = ConfigDict(frozen=True)


class WireCallSnapshotV1(BudgetRecord):
    contract_kind: Literal["wire-call-snapshot-v1"] = "wire-call-snapshot-v1"
    journal_id: NonBlankText
    prefix_digest: Digest
    last_ordinal: Count
    limit: Count
    reserved_count: Count
    remaining: Count

    @model_validator(mode="after")
    def actual_counts(self) -> "WireCallSnapshotV1":
        if self.last_ordinal != self.reserved_count or self.remaining != max(
            0, self.limit - self.reserved_count
        ):
            raise ValueError("wire snapshot has inconsistent actual reservation counts")
        return self


class ProtocolCapacityV1(BudgetRecord):
    status: Literal["UNKNOWN", "REVIEWED"] = "UNKNOWN"
    unit: Literal["BYTES", "TOKENS"] = "BYTES"
    max_input: Positive | None = None
    max_output: Positive | None = None
    qualification_ref: NonBlankText | None = None

    @model_validator(mode="after")
    def explicit_qualification(self) -> "ProtocolCapacityV1":
        if self.status == "REVIEWED" and (
            self.max_input is None or self.max_output is None or self.qualification_ref is None
        ):
            raise ValueError("reviewed capacity requires explicit limits and qualification source")
        return self


class ProtocolMeasurementV1(BudgetRecord):
    target_ids: tuple[NonBlankText, ...]
    request_digest: Digest
    input_units: Count
    output_units: Count
    measurement_ref: NonBlankText


class BatchPartitionPolicyV1(BudgetRecord):
    contract_kind: Literal["role-partition-policy-v1"] = "role-partition-policy-v1"
    profile: BudgetProfile
    policy_version: Literal["sorted-exact-targets-v1"] = "sorted-exact-targets-v1"
    max_targets: Annotated[StrictInt, Field(ge=1, le=8)] = 8
    target_ids: tuple[NonBlankText, ...]
    groups: tuple[tuple[NonBlankText, ...], ...]
    capacity: ProtocolCapacityV1 = Field(default_factory=ProtocolCapacityV1)
    measurements: tuple[ProtocolMeasurementV1, ...] = ()

    @model_validator(mode="after")
    def exact_partition(self) -> "BatchPartitionPolicyV1":
        flat = tuple(t for group in self.groups for t in group)
        bound = 1 if self.profile == "legacy-v1" else self.max_targets
        if (
            not self.target_ids
            or self.target_ids != tuple(sorted(set(self.target_ids)))
            or flat != self.target_ids
        ):
            raise ValueError("partition must cover each sorted target exactly once")
        if any(not group or len(group) > bound for group in self.groups):
            raise ValueError("partition has empty or oversized group")
        if self.measurements and tuple(m.target_ids for m in self.measurements) != self.groups:
            raise ValueError("protocol measurements differ from actual target groups")
        if self.capacity.status == "REVIEWED" and any(
            self.capacity.max_input is None
            or self.capacity.max_output is None
            or m.input_units > self.capacity.max_input
            or m.output_units > self.capacity.max_output
            for m in self.measurements
        ):
            raise ValueError("complete request measurements exceed reviewed protocol capacity")
        return self


class ExecutionWorkScopeV1(BudgetRecord):
    graph_digest: Digest
    partition_digest: Digest
    mcu_version_digest: Digest | None = None
    case_id: NonBlankText | None = None
    context_id: NonBlankText | None = None

    @model_validator(mode="after")
    def paired_case(self) -> "ExecutionWorkScopeV1":
        if (self.case_id is None) != (self.context_id is None):
            raise ValueError("work scope requires both case and context or neither")
        return self


class ExecutionWorkReceiptV1(BudgetRecord):
    native_id: NonBlankText
    digest: Digest
    scope: ExecutionWorkScopeV1
    stage: WorkStage
    operation_key: NonBlankText
    role: Role | None = None
    group_index: Count | None = None
    target_ids: tuple[NonBlankText, ...]
    attempt_number: Positive = 1
    outcome: Literal["VALIDATED", "COMMITTED", "REJECTED", "UNKNOWN"]


class ExecutionCallObligationV1(BudgetRecord):
    obligation_id: NonBlankText
    scope: ExecutionWorkScopeV1
    stage: WorkStage
    operation_key: NonBlankText
    role: Role | None = None
    group_index: Count | None = None
    target_ids: tuple[NonBlankText, ...]
    attempt_number: Positive = 1
    status: Literal["REQUIRED", "SATISFIED_SEALED", "COMPLETED", "UNKNOWN_OUTCOME"] = "REQUIRED"
    receipt_refs: tuple[ExecutionWorkReceiptV1, ...] = ()


class PendingWorkV1(BudgetRecord):
    contract_kind: Literal["pending-execution-work-v1"] = "pending-execution-work-v1"
    scope: ExecutionWorkScopeV1
    current_stage: Literal["BEFORE_RESEARCH", "BEFORE_PHASE7", "BEFORE_MANDATORY_WORK"] = (
        "BEFORE_RESEARCH"
    )
    obligations: tuple[ExecutionCallObligationV1, ...]
    unknown_contingencies: tuple[NonBlankText, ...]


class ExecutionBudgetPlanV1(BudgetRecord):
    contract_kind: Literal["execution-budget-plan-v1"] = "execution-budget-plan-v1"
    plan_id: NonBlankText
    graph_digest: Digest
    partition: BatchPartitionPolicyV1
    pending: PendingWorkV1
    snapshot: WireCallSnapshotV1
    first_pass_calls: Count
    known_mandatory_calls: Count
    unknown_contingencies: tuple[NonBlankText, ...]
    disposition: Literal["KNOWN_INFEASIBLE", "NOT_KNOWN_INFEASIBLE", "CAPABILITY_UNCONFIRMED"]
    completion_guaranteed: Literal[False] = False


class ExecutionBudgetPort(Protocol):
    def snapshot(self) -> WireCallSnapshotV1: ...


class ExecutionBudgetPlanSink(Protocol):
    def record(self, plan: ExecutionBudgetPlanV1) -> None: ...


class BatchDispatchJournalPort(Protocol):
    """Native journal joins; a model never supplies or implements this authority."""

    def verify_intent(self, intent: "ModelDispatchIntentV1") -> None: ...

    def verify_prefix(
        self, journal_id: str, journal_scope: str, rows: tuple[dict[str, JsonValue], ...]
    ) -> None: ...

    def mirror_reservation(self, reservation: "WireReservationV2") -> None: ...

    def reservation_for(self, intent: "ModelDispatchIntentV1") -> "WireReservationV2 | None": ...

    def checkpoint(
        self, journal_id: str, journal_scope: str, rows: tuple[dict[str, JsonValue], ...]
    ) -> "WireLedgerCheckpointV1": ...


class BatchExecutionBudgetPort(ExecutionBudgetPort, Protocol):
    def checkpoint(self, journal: BatchDispatchJournalPort) -> "WireLedgerCheckpointV1": ...
