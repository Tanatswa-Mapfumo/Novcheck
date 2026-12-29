"""Pure lower-bound planning from exact targets and actual outstanding work."""

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import cast

from pydantic import JsonValue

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


# ADR-113: the finish check. The size of a Phase 7 request at EXPECTED item sizes,
# measured on run 15's first Phase 7 request (220,727 characters, 89,563 input tokens:
# 6 targets, 6 comparisons, 12 documents; FRESH-RUN-COST.md). Every Phase 7 request
# carries the whole case packet, so it grows with every target, not with its group.
PHASE7_EXPECTED_FIXED_CHARS = 35_400
PHASE7_EXPECTED_TARGET_CHARS = 9_400
PHASE7_EXPECTED_COMPARISON_CHARS = 14_700
PHASE7_EXPECTED_DOCUMENT_CHARS = 4_850
PHASE7_EXPECTED_TOKENS_PER_CHAR = 0.376
DEFAULT_MAX_TARGETS = 8
# Planning re-asks seen live: 7 for 24 parts in run 16. Counted at that rate, rounded up,
# so run 16 itself counts 7 (Mac review of 10e789ca, minor 1: one in four counted 6).
PLANNING_REVISIONS_SEEN = 7
PLANNING_PARTS_SEEN = 24


def expected_phase7_input_tokens(targets: int, sources_per_part: int, documents: int) -> int:
    chars = (
        PHASE7_EXPECTED_FIXED_CHARS
        + targets * PHASE7_EXPECTED_TARGET_CHARS
        + targets * sources_per_part * PHASE7_EXPECTED_COMPARISON_CHARS
        + documents * PHASE7_EXPECTED_DOCUMENT_CHARS
    )
    return math.ceil(chars * PHASE7_EXPECTED_TOKENS_PER_CHAR)


@dataclass(frozen=True, slots=True)
class FinishCheck:
    """ADR-113: whether a run can be expected to reach the freeze, counted right after
    decomposition. The floor adds to the known calls what every run that finishes also
    needs: planning re-asks, Phase 6 for every part at its source limit, the two
    rebuttals and the judges at two in three targets judged (run 15: 4 of 6).

    Report calls are not in the floor: a live smoke run allows none (its
    ``MAX_REPORT_CALLS`` is 0) and the report's full fallback needs none, so the least a
    finishing run spends on its report is 0 (Mac review of 10e789ca, minor 2)."""

    parts: int
    targets: int
    max_targets: int
    known_calls: int
    planning_revisions: int
    phase6_calls: int
    rebuttal_calls: int
    judge_calls: int
    finish_floor: int
    remaining_calls: int
    expected_phase7_input_tokens: int
    assumed_input_tokens_per_call: int | None
    refusals: tuple[str, ...]

    def as_json(self) -> dict[str, JsonValue]:
        values = cast(dict[str, JsonValue], asdict(self))
        values["refusals"] = list(self.refusals)
        return {"contract_kind": "finish-check-v1", **values}


def finish_check(
    plan: ExecutionBudgetPlanV1,
    *,
    parts: int,
    sources_per_part: int,
    documents: int,
    max_targets: int,
    assumed_input_tokens_per_call: int | None,
    full_run_calls: int | None = None,
    every_target_judged: bool = False,
) -> FinishCheck:
    """``full_run_calls`` (a probe only): count the calls left against the cap of the
    full run the probe stands in for, not the probe's own small cap.

    ``every_target_judged`` (ADR-121, scoped disagreement rule): a target freed from the
    disagreement check can open a neutral review even where both roles agree, so the
    floor counts the judges' two calls for every target, not two in three. Stricter
    only."""
    if parts < 1 or sources_per_part < 1 or documents < 1 or max_targets < 1:
        raise ValueError("finish check needs positive parts, sources, documents and maximum")
    targets = len(plan.partition.target_ids)
    revisions = -(-parts * PLANNING_REVISIONS_SEEN // PLANNING_PARTS_SEEN)
    phase6 = 2 * parts * sources_per_part
    rebuttals = 2
    judges = 2 * targets if every_target_judged else 2 * (-(-2 * targets // 3))
    floor = plan.known_mandatory_calls + revisions + phase6 + rebuttals + judges
    remaining = (
        plan.snapshot.remaining
        if full_run_calls is None
        else max(0, full_run_calls - plan.snapshot.reserved_count)
    )
    expected = expected_phase7_input_tokens(targets, sources_per_part, documents)
    refusals: list[str] = []
    if targets > max_targets:
        refusals.append("TARGETS_ABOVE_MAXIMUM")
    if floor > remaining:
        refusals.append("FINISH_FLOOR_ABOVE_CALLS_LEFT")
    if assumed_input_tokens_per_call is not None and expected > assumed_input_tokens_per_call:
        refusals.append("PHASE7_REQUEST_ABOVE_ASSUMED_INPUT")
    return FinishCheck(
        parts=parts,
        targets=targets,
        max_targets=max_targets,
        known_calls=plan.known_mandatory_calls,
        planning_revisions=revisions,
        phase6_calls=phase6,
        rebuttal_calls=rebuttals,
        judge_calls=judges,
        finish_floor=floor,
        remaining_calls=remaining,
        expected_phase7_input_tokens=expected,
        assumed_input_tokens_per_call=assumed_input_tokens_per_call,
        refusals=tuple(refusals),
    )


def calls_to_spare(
    check: FinishCheck, *, groups: int, combinations: int, snapshot: WireCallSnapshotV1
) -> int:
    """ADR-150: the model calls left, once research has ended, beyond those the steps still
    to come need: Phase 6 for every part and every combination (the finish check counts
    the parts alone), both first passes of every batch group, the rebuttals and the
    judges, and one more in five for re-asks and resends. Read-only: the finish check
    itself is unchanged."""
    phase6 = check.phase6_calls * (check.parts + combinations) // check.parts
    ahead = phase6 + 2 * groups + check.rebuttal_calls + check.judge_calls
    return snapshot.remaining - ahead - -(-ahead // 5)


class AssessmentCannotFinish(AssessmentBudgetInfeasible):
    """ADR-113: refused right after decomposition; reported as budget infeasible."""

    def __init__(self, plan: ExecutionBudgetPlanV1, check: FinishCheck) -> None:
        super().__init__(plan)
        self.check = check


class AssessmentStoppedAfterDecomposition(RuntimeError):
    """ADR-113: the owner's probe ends the run after decomposition and its checks."""

    code = "ASSESSMENT_STOPPED_AFTER_DECOMPOSITION"

    def __init__(self, check: FinishCheck) -> None:
        super().__init__(self.code)
        self.check = check


def require_finishable(plan: ExecutionBudgetPlanV1, check: FinishCheck) -> None:
    if check.refusals:
        raise AssessmentCannotFinish(plan, check)


def require_budget_feasible(plan: ExecutionBudgetPlanV1) -> None:
    if plan.disposition == "KNOWN_INFEASIBLE":
        raise AssessmentBudgetInfeasible(plan)
