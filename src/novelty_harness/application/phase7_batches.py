"""Native same-role first passes with bounded observed-rejection recovery."""

import asyncio

from novelty_harness.adjudication.batch_models import (
    Phase7ArtifactV3,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
    RoleBatchClosureV1,
    RoleBatchConfigurationV1,
    RoleBatchItemExecutionV1,
)
from novelty_harness.adjudication.batch_prompts import make_role_batch_configuration
from novelty_harness.adjudication.models import Phase7RunState
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.adjudication.repository import (
    Phase7AdjudicationRepository,
    Phase7AuthorityError,
)
from novelty_harness.application.execution_budget import (
    make_call_obligation,
    plan_execution_budget,
    require_budget_feasible,
)
from novelty_harness.application.phase7_batch_model_adapter import RoleBatchModelOutputError
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.ports.adjudication_batch import BatchDefensePort, BatchProsecutionPort
from novelty_harness.ports.execution_budget import (
    BatchPartitionPolicyV1,
    ExecutionBudgetPlanSink,
    ExecutionBudgetPort,
    ExecutionCallObligationV1,
    ExecutionWorkReceiptV1,
    ExecutionWorkScopeV1,
    PendingWorkV1,
    Role,
)
from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1
from novelty_harness.runtime.semantic.reask import FactsUnreadable, StepVerdictChanged
from novelty_harness.runtime.tracing.hashing import canonical_hash


def phase7_budget_graph(packet: AdjudicationCasePacket) -> MCUGraph:
    graph = packet.manifest.mcu_graph
    if isinstance(graph, MCUGraph):
        return graph
    return MCUGraph(
        idea_id=packet.manifest.cir.idea_id,
        mcus=graph.mcus,
        combinations=graph.combinations,
        provenance=packet.manifest.cir.provenance,
    )


def partition_role_targets(
    target_ids: tuple[str, ...], policy: BatchPartitionPolicyV1
) -> tuple[tuple[str, ...], ...]:
    policy = BatchPartitionPolicyV1.model_validate_json(policy.model_dump_json(), strict=True)
    if (
        len(target_ids) != len(set(target_ids))
        or tuple(sorted(target_ids)) != policy.target_ids
        or policy.profile != "phase7-role-batch-v1"
    ):
        raise Phase7AuthorityError("Batch partition differs from the complete target universe")
    return policy.groups


def derive_role_work_obligations(
    run_id: str,
    packet: AdjudicationCasePacket,
    closure: RoleBatchClosureV1,
    partition: BatchPartitionPolicyV1,
) -> tuple[ExecutionCallObligationV1, ...]:
    groups = partition_role_targets(tuple(packet.target_ids), partition)
    if (
        closure.run_id != run_id
        or closure.case_id != packet.case_id
        or closure.packet_digest != packet.digest
        or closure.assessment_id != packet.assessment_id
        or closure.assessment_context_id != packet.assessment_context_id
        or closure.phase6_snapshot_id != packet.phase6_snapshot_id
    ):
        raise Phase7AuthorityError("Role work closure belongs to a foreign or resealed case")
    graph = phase7_budget_graph(packet)
    scope = ExecutionWorkScopeV1(
        graph_digest=canonical_hash(graph),
        partition_digest=canonical_hash(partition),
        mcu_version_digest=canonical_hash(packet.manifest.mcu_graph),
        case_id=packet.case_id,
        context_id=packet.assessment_context_id,
    )
    configurations: dict[tuple[str, int], RoleBatchConfigurationV1] = {}
    for config in closure.configurations:
        if (
            config.run_id != run_id
            or config.case_id != packet.case_id
            or config.packet_digest != packet.digest
            or config.partition != partition
            or config.target_ids not in groups
        ):
            raise Phase7AuthorityError("Role configuration differs from current case/partition")
        key = (config.role, groups.index(config.target_ids))
        if key in configurations:
            raise Phase7AuthorityError("Duplicate native role/group configuration")
        configurations[key] = config
    if any(
        a.configuration_id not in {c.configuration_id for c in configurations.values()}
        for a in closure.attempts
    ):
        raise Phase7AuthorityError("Attempt belongs to an unrecognized role configuration")
    if any(
        o.invocation_id not in {a.invocation_id for a in closure.attempts} for o in closure.outcomes
    ):
        raise Phase7AuthorityError("Outcome lacks its native attempt")
    result: list[ExecutionCallObligationV1] = []
    for index, group in enumerate(groups):
        for role in ("PROSECUTION", "DEFENSE"):
            selected_role: Role = role
            configuration = configurations.get((role, index))
            attempts = sorted(
                (
                    a
                    for a in closure.attempts
                    if configuration is not None
                    and a.configuration_id == configuration.configuration_id
                ),
                key=lambda a: a.attempt_number,
            )
            refs: list[ExecutionWorkReceiptV1] = []
            last: RoleBatchAttemptOutcomeV1 | None = None
            for number, attempt in enumerate(attempts, 1):
                if attempt.attempt_number != number or number > 2:
                    raise Phase7AuthorityError("Role attempts exceed their bounded sequence")
                outcomes = [o for o in closure.outcomes if o.invocation_id == attempt.invocation_id]
                if len(outcomes) > 1:
                    raise Phase7AuthorityError("Conflicting native role outcomes")
                last = outcomes[0] if outcomes else None
                refs.append(
                    ExecutionWorkReceiptV1(
                        native_id=last.outcome_id if last else attempt.invocation_id,
                        digest=canonical_hash(last if last else attempt),
                        scope=scope,
                        stage="FIRST_PASS",
                        operation_key=f"firstpass:{index}:{role}",
                        role=selected_role,
                        group_index=index,
                        target_ids=group,
                        attempt_number=number,
                        outcome="VALIDATED"
                        if last and last.status == "ACCEPTED"
                        else "REJECTED"
                        if last and last.status == "REJECTED"
                        else "UNKNOWN",
                    )
                )
            if attempts and any(receipt.outcome == "UNKNOWN" for receipt in refs):
                status = "UNKNOWN_OUTCOME"
                number = len(attempts)
            elif last is not None and last.status == "ACCEPTED":
                published = [
                    a
                    for a in closure.items
                    if isinstance(a.execution, RoleBatchItemExecutionV1)
                    and a.execution.invocation_id == last.invocation_id
                ]
                if published and {a.target_id for a in published} != set(group):
                    raise Phase7AuthorityError("Partial native role publication")
                status = "COMPLETED" if published else "SATISFIED_SEALED"
                number = len(attempts)
            else:
                if len(attempts) >= 2:
                    raise Phase7AuthorityError("Observed role recovery exhausted")
                status = "REQUIRED"
                number = len(attempts) + 1
            obligation = make_call_obligation(
                scope,
                stage="FIRST_PASS",
                operation_key=f"firstpass:{index}:{role}",
                target_ids=group,
                role=selected_role,
                group_index=index,
                attempt_number=number,
                receipt_refs=tuple(refs),
            )
            result.append(obligation.model_copy(update={"status": status}))
    return tuple(result)


async def run_independent_batched_first_passes(
    run_id: str,
    packet: AdjudicationCasePacket,
    *,
    prosecutor: BatchProsecutionPort,
    defender: BatchDefensePort,
    repository: Phase7AdjudicationRepository,
    budget: ExecutionBudgetPort,
    partition: BatchPartitionPolicyV1,
    sink: ExecutionBudgetPlanSink | None = None,
) -> tuple[Phase7ArtifactV3, ...]:
    run = repository.load_phase7_run(run_id)
    context = repository.load_phase7_context(
        run.assessment_id, context_id=run.assessment_context_id
    )
    authoritative = build_adjudication_case(
        context,
        repository.load_phase6_assessment(run.assessment_id, snapshot_id=run.phase6_snapshot_id),
    )
    if run.state != Phase7RunState.CASE_BUILT or packet.digest != authoritative.digest:
        raise Phase7AuthorityError("Batched first passes require the exact active native case")
    groups = partition_role_targets(tuple(packet.target_ids), partition)
    role_ports: tuple[tuple[Role, BatchProsecutionPort | BatchDefensePort], ...] = (
        ("PROSECUTION", prosecutor),
        ("DEFENSE", defender),
    )
    for group in groups:
        for role, port in role_ports:
            configuration = make_role_batch_configuration(
                run,
                authoritative,
                role=role,
                target_ids=group,
                partition=partition,
                configuration=port.execution_configuration,
            )
            repository.register_role_batch_configuration(run_id, configuration)

    def replan() -> tuple[ExecutionCallObligationV1, ...]:
        closure = repository.load_role_batch_closure(run_id)
        work = derive_role_work_obligations(run_id, authoritative, closure, partition)
        pending = PendingWorkV1(
            scope=work[0].scope,
            current_stage="BEFORE_PHASE7",
            obligations=work,
            unknown_contingencies=(
                "emerging disputes and mandatory neutral/counterbalanced judging",
                "research escalation",
            ),
        )
        plan = plan_execution_budget(
            graph=phase7_budget_graph(authoritative),
            snapshot=budget.snapshot(),
            partition=partition,
            pending=pending,
        )
        if sink is not None:
            # An observer retains the plan; only the deterministic gate permits work.
            sink.record(plan)
        require_budget_feasible(plan)
        return work

    replan()
    for index, group in enumerate(groups):
        # Each invocation receives only a fresh exact packet copy and selected IDs.
        # Sequential transport does not expose a completed sibling to model context.
        for _round in range(2):
            for role, port in role_ports:
                work = replan()
                obligation = next(w for w in work if w.role == role and w.group_index == index)
                if obligation.status != "REQUIRED":
                    continue
                closure = repository.load_role_batch_closure(run_id)
                configuration = next(
                    c for c in closure.configurations if c.role == role and c.target_ids == group
                )
                attempt = repository.begin_role_batch_attempt(
                    run_id, configuration.configuration_id
                )
                try:
                    completed = await port.propose(
                        authoritative.model_copy(deep=True), target_ids=group, attempt=attempt
                    )
                    repository.record_role_batch_outcome(run_id, completed.outcome)
                except RoleBatchModelOutputError as error:
                    repository.record_role_batch_outcome(run_id, error.outcome)
                    if error.outcome.status != "REJECTED":
                        raise
                    if isinstance(error.__cause__, (StepVerdictChanged, FactsUnreadable)):
                        # ADR-056: a re-ask that changed a verdict, or a first answer
                        # whose verdicts cannot be read, is terminal.
                        raise error.__cause__ from error
                except BaseException as error:
                    journal = repository.role_batch_dispatch_journal(run_id)
                    reservation = journal.reservation_for(
                        ModelDispatchIntentV1.from_attempt(attempt)
                    )
                    repository.record_role_batch_outcome(
                        run_id,
                        RoleBatchAttemptOutcomeV1(
                            invocation_id=attempt.invocation_id,
                            status="UNKNOWN",
                            reservation_id=reservation.reservation_id if reservation else None,
                            semantic_request_hash=attempt.semantic_request_hash,
                            wire_request_digest=reservation.wire_request_digest
                            if reservation
                            else None,
                            failure_code="CANCELLED"
                            if isinstance(error, asyncio.CancelledError)
                            else "UNOBSERVED",
                        ),
                    )
                    raise
            work = replan()
            if all(
                w.status in {"SATISFIED_SEALED", "COMPLETED"}
                for w in work
                if w.group_index == index
            ):
                break
        closure = repository.load_role_batch_closure(run_id)
        attempts: list[RoleBatchAttemptV1] = []
        for role in ("PROSECUTION", "DEFENSE"):
            config = next(
                c for c in closure.configurations if c.role == role and c.target_ids == group
            )
            attempts.append(
                next(
                    a
                    for a in closure.attempts
                    if a.configuration_id == config.configuration_id
                    and any(
                        o.invocation_id == a.invocation_id and o.status == "ACCEPTED"
                        for o in closure.outcomes
                    )
                )
            )
        repository.record_batch_role_pair(
            run_id, attempts[0].invocation_id, attempts[1].invocation_id
        )
    return repository.load_role_batch_closure(run_id).items
