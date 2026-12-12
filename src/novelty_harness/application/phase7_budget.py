"""Mandatory-call feasibility from the current native case and actual wire counter."""

from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.repository import Phase7AdjudicationRepository
from novelty_harness.application.execution_budget import (
    make_call_obligation,
    plan_execution_budget,
    require_budget_feasible,
)
from novelty_harness.application.phase7_batches import (
    derive_role_work_obligations,
    phase7_budget_graph,
)
from novelty_harness.ports.execution_budget import (
    BatchPartitionPolicyV1,
    ExecutionBudgetPlanSink,
    ExecutionBudgetPlanV1,
    ExecutionBudgetPort,
    MandatorySemanticCall,
    PendingWorkV1,
)


def check_phase7_budget(
    *,
    run_id: str,
    packet: AdjudicationCasePacket,
    repository: Phase7AdjudicationRepository,
    partition: BatchPartitionPolicyV1,
    budget: ExecutionBudgetPort,
    sink: ExecutionBudgetPlanSink,
    mandatory_work: tuple[MandatorySemanticCall, ...],
) -> ExecutionBudgetPlanV1:
    closure = repository.load_role_batch_closure(run_id)
    first_passes = derive_role_work_obligations(run_id, packet, closure, partition)
    scope = first_passes[0].scope
    pending = PendingWorkV1(
        scope=scope,
        current_stage="BEFORE_MANDATORY_WORK",
        obligations=(
            *first_passes,
            *(
                make_call_obligation(scope, stage=stage, operation_key=key, target_ids=targets)
                for stage, key, targets in mandatory_work
            ),
        ),
        unknown_contingencies=(
            "new disputes or rebuttal outcomes may change later mandatory work",
            "research escalation semantic work is unknown until its actual schedule is known",
            "provider protocol capacity and semantic recovery remain separate qualifications",
        ),
    )
    plan = plan_execution_budget(
        graph=phase7_budget_graph(packet),
        snapshot=budget.snapshot(),
        partition=partition,
        pending=pending,
    )
    sink.record(plan)
    # An observer can retain a plan; only this deterministic gate permits work.
    require_budget_feasible(plan)
    return plan
