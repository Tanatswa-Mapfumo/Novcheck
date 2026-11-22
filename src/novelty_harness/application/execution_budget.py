"""Pure lower-bound planning from exact targets and actual outstanding work."""

from collections.abc import Callable

from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.evidence.mapping.dimensions import build_combination_comparison_profile
from novelty_harness.mcu.decomposition import validate_graph
from novelty_harness.ports.execution_budget import (
    BatchPartitionPolicyV1,
    BudgetProfile,
    ExecutionBudgetPlanV1,
    ExecutionCallObligationV1,
    ExecutionWorkReceiptV1,
    ExecutionWorkScopeV1,
    PendingWorkV1,
    ProtocolCapacityV1,
    ProtocolMeasurementV1,
    Role,
    WireCallSnapshotV1,
    WorkStage,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash


class AssessmentBudgetInfeasible(ValueError):
    code = "ASSESSMENT_BUDGET_INFEASIBLE"

    def __init__(self, plan: ExecutionBudgetPlanV1) -> None:
        super().__init__(self.code)
        self.plan = plan


def graph_target_ids(graph: MCUGraph) -> tuple[str, ...]:
    validate_graph(graph.mcus, graph.combinations)
    targets = [m.mcu_id for m in graph.mcus]
    targets.extend(
        build_combination_comparison_profile(c, graph.mcus).target_id for c in graph.combinations
    )
    if len(set(targets)) != len(targets):
        raise ValueError("native graph has colliding target identities")
    return tuple(sorted(targets))


def partition_targets(
    target_ids: tuple[str, ...],
    *,
    profile: BudgetProfile = "phase7-role-batch-v1",
    max_targets: int = 8,
    capacity: ProtocolCapacityV1 | None = None,
    measure: Callable[[tuple[str, ...]], ProtocolMeasurementV1] | None = None,
) -> BatchPartitionPolicyV1:
    if not target_ids or len(set(target_ids)) != len(target_ids) or not 1 <= max_targets <= 8:
        raise ValueError("nonempty unique targets and max1..8 required")
    target_ids = tuple(sorted(target_ids))
    capacity = capacity or ProtocolCapacityV1()
    bound = 1 if profile == "legacy-v1" else max_targets
    groups: list[tuple[str, ...]] = []
    measurements: list[ProtocolMeasurementV1] = []
    offset = 0
    while offset < len(target_ids):
        size = min(bound, len(target_ids) - offset)
        while True:
            selected = target_ids[offset : offset + size]
            observation = measure(selected) if measure is not None else None
            if observation is not None and observation.target_ids != selected:
                raise ValueError("measurement is not the complete selected request")
            fits = (
                observation is None
                or capacity.status != "REVIEWED"
                or (
                    capacity.max_input is not None
                    and capacity.max_output is not None
                    and observation.input_units <= capacity.max_input
                    and observation.output_units <= capacity.max_output
                )
            )
            if fits:
                break
            if size == 1:
                raise ValueError("complete single-target packet cannot fit qualified protocol")
            size -= 1
        groups.append(selected)
        if observation is not None:
            measurements.append(observation)
        offset += size
    return BatchPartitionPolicyV1(
        profile=profile,
        max_targets=max_targets,
        target_ids=target_ids,
        groups=tuple(groups),
        capacity=capacity,
        measurements=tuple(measurements),
    )


def make_call_obligation(
    scope: ExecutionWorkScopeV1,
    *,
    stage: WorkStage,
    operation_key: str,
    target_ids: tuple[str, ...],
    role: Role | None = None,
    group_index: int | None = None,
    attempt_number: int = 1,
    receipt_refs: tuple[ExecutionWorkReceiptV1, ...] = (),
) -> ExecutionCallObligationV1:
    value = ExecutionCallObligationV1(
        obligation_id="pending",
        scope=scope,
        stage=stage,
        operation_key=operation_key,
        target_ids=target_ids,
        role=role,
        group_index=group_index,
        attempt_number=attempt_number,
        receipt_refs=receipt_refs,
    )
    return value.model_copy(update={"obligation_id": _obligation_id(value)})


def _obligation_id(value: ExecutionCallObligationV1) -> str:
    return "work_" + canonical_hash(
        value.model_dump(mode="json", exclude={"obligation_id", "status", "receipt_refs"})
    )


def initial_pending_work(
    graph: MCUGraph,
    partition: BatchPartitionPolicyV1,
    *,
    known_tail: tuple[tuple[WorkStage, str], ...] = (),
    mcu_version_digest: str | None = None,
) -> PendingWorkV1:
    scope = ExecutionWorkScopeV1(
        graph_digest=canonical_hash(graph),
        partition_digest=canonical_hash(partition),
        mcu_version_digest=mcu_version_digest,
    )
    obligations: list[ExecutionCallObligationV1] = []
    for index, group in enumerate(partition.groups):
        for role in ("PROSECUTION", "DEFENSE"):
            obligations.append(
                make_call_obligation(
                    scope,
                    stage="FIRST_PASS",
                    operation_key=f"firstpass:{index}:{role}",
                    target_ids=group,
                    role=role,
                    group_index=index,
                )
            )
    for stage, key in known_tail:
        obligations.append(
            make_call_obligation(
                scope, stage=stage, operation_key=key, target_ids=partition.target_ids
            )
        )
    return PendingWorkV1(
        scope=scope,
        obligations=tuple(obligations),
        unknown_contingencies=(
            "schema recovery",
            "search-plan revisions",
            "Phase6 evidence verification",
            "emerging disputes and neutral judging",
            "research escalation",
            "optional report-model operations; full fallback can use zero",
        ),
    )


def _validate_work(pending: PendingWorkV1, partition: BatchPartitionPolicyV1) -> None:
    keys: set[tuple[str, str]] = set()
    first: set[tuple[str, int]] = set()
    native_ids: dict[str, str] = {}
    for item in pending.obligations:
        if item.scope != pending.scope or item.obligation_id != _obligation_id(item):
            raise ValueError("pending work has a foreign or stale scope/identity")
        logical = (item.stage, item.operation_key)
        if logical in keys:
            raise ValueError("mandatory operation counted twice")
        keys.add(logical)
        if not set(item.target_ids) <= set(partition.target_ids):
            raise ValueError("work has foreign targets")
        if item.stage == "FIRST_PASS":
            if (
                item.role is None
                or item.group_index is None
                or item.group_index >= len(partition.groups)
                or item.attempt_number > 2
            ):
                raise ValueError("first-pass role/group/recovery bound is invalid")
            if item.target_ids != partition.groups[item.group_index]:
                raise ValueError("role group differs from partition")
            pair = (item.role, item.group_index)
            if pair in first:
                raise ValueError("same role/group counted twice")
            first.add(pair)
        if item.status == "UNKNOWN_OUTCOME":
            raise ValueError("unknown dispatch outcome blocks further work")
        for proof in item.receipt_refs:
            if (
                proof.scope != item.scope
                or proof.stage != item.stage
                or proof.operation_key != item.operation_key
                or proof.role != item.role
                or proof.group_index != item.group_index
                or proof.target_ids != item.target_ids
            ):
                raise ValueError("work completion receipt is foreign or stale")
            previous = native_ids.setdefault(proof.native_id, item.obligation_id)
            if previous != item.obligation_id:
                raise ValueError("one receipt cannot satisfy different operations")
            if proof.outcome == "UNKNOWN":
                raise ValueError("unknown receipt outcome blocks dispatch")
        accepted = [
            p
            for p in item.receipt_refs
            if p.outcome in {"VALIDATED", "COMMITTED"} and p.attempt_number == item.attempt_number
        ]
        if item.status in {"COMPLETED", "SATISFIED_SEALED"}:
            if not accepted:
                raise ValueError("completed work lacks native completion receipt")
        elif accepted:
            raise ValueError("completed operation cannot be charged again as required")
        elif item.attempt_number > 1 and not any(
            p.outcome == "REJECTED" and p.attempt_number == item.attempt_number - 1
            for p in item.receipt_refs
        ):
            raise ValueError("retry lacks its observed rejected prior response")
    expected = {
        (role, index)
        for index in range(len(partition.groups))
        for role in ("PROSECUTION", "DEFENSE")
    }
    if first != expected:
        raise ValueError("pending ledger must retain every role/group obligation")


def plan_execution_budget(
    *,
    graph: MCUGraph,
    snapshot: WireCallSnapshotV1,
    partition: BatchPartitionPolicyV1,
    pending: PendingWorkV1,
) -> ExecutionBudgetPlanV1:
    snapshot = WireCallSnapshotV1.model_validate_json(snapshot.model_dump_json(), strict=True)
    partition = BatchPartitionPolicyV1.model_validate_json(partition.model_dump_json(), strict=True)
    pending = PendingWorkV1.model_validate_json(pending.model_dump_json(), strict=True)
    graph_digest = canonical_hash(graph)
    if (
        partition.target_ids != graph_target_ids(graph)
        or pending.scope.graph_digest != graph_digest
        or pending.scope.partition_digest != canonical_hash(partition)
    ):
        raise ValueError("budget work/partition belongs to a different graph or policy")
    _validate_work(pending, partition)
    outstanding = [item for item in pending.obligations if item.status == "REQUIRED"]
    first = sum(item.stage == "FIRST_PASS" for item in outstanding)
    known = len(outstanding)
    qualified = partition.capacity.status == "REVIEWED" and len(partition.measurements) == len(
        partition.groups
    )
    disposition = (
        "KNOWN_INFEASIBLE"
        if known > snapshot.remaining
        else "NOT_KNOWN_INFEASIBLE"
        if qualified
        else "CAPABILITY_UNCONFIRMED"
    )
    result = ExecutionBudgetPlanV1(
        plan_id="pending",
        graph_digest=graph_digest,
        partition=partition,
        pending=pending,
        snapshot=snapshot,
        first_pass_calls=first,
        known_mandatory_calls=known,
        unknown_contingencies=pending.unknown_contingencies,
        disposition=disposition,
    )
    return result.model_copy(
        update={
            "plan_id": "execbudget_"
            + canonical_hash(result.model_dump(mode="json", exclude={"plan_id"}))
        }
    )


def require_budget_feasible(plan: ExecutionBudgetPlanV1) -> None:
    if plan.disposition == "KNOWN_INFEASIBLE":
        raise AssessmentBudgetInfeasible(plan)
