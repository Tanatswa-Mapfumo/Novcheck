"""Real Phase 7 coordination over repository-owned assessment state."""

import json
from typing import cast

from pydantic import JsonValue

from novelty_harness.adjudication.batch_frozen import (
    AnyFrozenAdjudication,
    FrozenAdjudicationV2,
    phase7_batch_frozen_id,
)
from novelty_harness.adjudication.batch_models import AnyPhase7Artifact, RoleBatchItemExecutionV1
from novelty_harness.adjudication.frozen import (
    FrozenAdjudication,
    LanguagePermissionClass,
    TargetFinding,
    compose_assessment,
    phase7_frozen_id,
)
from novelty_harness.adjudication.gates import (
    evaluate_gate_a,
    evaluate_gate_a_with_needs,
    evaluate_gate_b,
    evaluate_gate_b_with_gaps,
    evaluate_gate_c,
    evaluate_gate_d,
    gate_d_research_gap,
)
from novelty_harness.adjudication.judge import (
    CounterbalanceComparison,
    CounterbalanceRun,
    GateFacts,
    JudgeFinding,
    JudgeResolution,
    JudgeStability,
    compare_counterbalance,
    resolve_judge_comparisons,
)
from novelty_harness.adjudication.judge_no_decision import (
    JUDGE_NO_DECISION_KIND,
    JudgeNoDecision,
    with_no_judge_decisions,
)
from novelty_harness.adjudication.method_registry import (
    NO_JUDGE_RUBRIC_LABELS,
    VALIDATORS_V1,
    require_registered_method,
)
from novelty_harness.adjudication.models import (
    Phase7RunState,
    SemanticConfiguration,
    SemanticExecutionRecord,
    TargetRef,
    TargetScoped,
)
from novelty_harness.adjudication.needs import (
    ResearchContinuation,
    ResearchEscalationBudget,
    ResearchGapDisposition,
    ResearchGapRequest,
    artifact_proposed_needs,
    clarify_unproved_gate_d,
)
from novelty_harness.adjudication.packet import build_adjudication_case
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.adjudication.repository import (
    Phase7AdjudicationRepository,
    Phase7AuthorityError,
)
from novelty_harness.adjudication.roles import (
    DefenseCase,
    ProsecutionCase,
    material_disputes,
    neutral_review_issues,
)
from novelty_harness.application.phase7_batches import run_independent_batched_first_passes
from novelty_harness.application.phase7_budget import check_phase7_budget
from novelty_harness.application.phase7_model_adapter import (
    Phase7ModelCallRecord,
    Phase7ModelOutputError,
)
from novelty_harness.application.phase7_research import dispatch_research_gap
from novelty_harness.application.phase7_roles import (
    make_phase7_artifact,
    run_independent_first_passes,
    run_neutral_judging,
    run_rebuttals,
)
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import AssessmentStage, TraceStatus, VerdictState
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.ports.adjudication import Phase7BatchRoles, Phase7Ports
from novelty_harness.ports.execution_budget import MandatorySemanticCall
from novelty_harness.runtime.budgets.controller import DIMENSIONS, BudgetUsage
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.runtime.tracing.models import TraceEvent
from novelty_harness.runtime.tracing.sinks import TraceSink


def _resolved_witness(
    comparisons: tuple[CounterbalanceComparison, ...],
    resolutions: tuple[JudgeResolution, ...],
) -> tuple[JudgeFinding | None, JudgeStability]:
    witnesses: list[JudgeFinding] = []
    for resolution in resolutions:
        if resolution.resolved_semantics is None:
            return None, JudgeStability.MATERIAL_ORDER_INSTABILITY
        primary = next(
            c for c in comparisons if c.comparison_id == resolution.primary_comparison_id
        )
        stable = (
            primary
            if primary.resolution_if_stable is not None
            else next(
                c for c in comparisons if c.comparison_id == resolution.alternate_comparison_id
            )
        )
        witnesses.append(stable.first_finding)
    if not witnesses:
        return None, JudgeStability.STABLE
    if len({(w.proposed_gate_c, w.proposed_gate_d) for w in witnesses}) != 1:
        return None, JudgeStability.MATERIAL_ORDER_INSTABILITY
    if len(witnesses) == 1:
        return witnesses[0], JudgeStability.STABLE
    return witnesses[0].model_copy(
        update={
            "finding_id": "p7judge_"
            + canonical_hash(
                {
                    "resolved_witness_ids": cast(
                        JsonValue, sorted(w.finding_id for w in witnesses)
                    ),
                }
            ),
            "accepted_challenge_ids": tuple(
                sorted({arg for w in witnesses for arg in w.accepted_challenge_ids})
            ),
            "phase6_basis_ids": tuple(
                sorted({ref for w in witnesses for ref in w.phase6_basis_ids})
            ),
        }
    ), JudgeStability.STABLE


async def run_phase7(
    assessment_id: AssessmentId,
    *,
    context_id: str,
    repository: Phase7AdjudicationRepository,
    ports: Phase7Ports,
) -> AnyFrozenAdjudication:
    return await _run_phase7_attempt(
        assessment_id, context_id=context_id, repository=repository, ports=ports
    )


async def _run_phase7_attempt(
    assessment_id: AssessmentId,
    *,
    context_id: str,
    repository: Phase7AdjudicationRepository,
    ports: Phase7Ports,
    existing_run_id: str | None = None,
    prior_issued: tuple[str, ...] = (),
) -> AnyFrozenAdjudication:
    """Build independent cases, resolve semantics, freeze and reload authority."""
    context = repository.load_phase7_context(assessment_id, context_id=context_id)
    packet = build_adjudication_case(
        context,
        repository.load_phase6_assessment(
            assessment_id,
            snapshot_id=context.snapshot_id,
        ),
    )
    run = (
        repository.load_phase7_run(existing_run_id)
        if existing_run_id is not None
        else repository.begin_phase7_run(context.context_id)
    )
    run_id: str = run.run_id
    targets = tuple(
        TargetRef(kind=p.target_kind, id=p.target_id)
        for p in sorted(packet.target_profiles, key=lambda p: p.target_id)
    )
    try:
        issued: list[str] = list(prior_issued)
        while True:
            batch_roles = ports.batch_roles
            if ports.batch_roles_factory is not None:
                bound = cast(
                    object, ports.batch_roles_factory.bind(repository=repository, packet=packet)
                )
                if not isinstance(bound, Phase7BatchRoles):
                    raise Phase7AuthorityError("Batch factory binding must return Phase7BatchRoles")
                batch_roles = bound

            def before_work(work: tuple[MandatorySemanticCall, ...]) -> None:
                if ports.execution_budget is None:
                    return
                if batch_roles is None:
                    raise Phase7AuthorityError("Execution budget callback requires batch binding")
                check_phase7_budget(
                    run_id=run_id,
                    packet=packet,
                    repository=repository,
                    partition=batch_roles.partition,
                    budget=batch_roles.budget,
                    sink=ports.execution_budget,
                    mandatory_work=work,
                )

            before_work(())
            if ports.target_roles and frozenset(ports.target_roles) != packet.target_ids:
                raise Phase7AuthorityError(
                    "Configured role target universe differs from repository case"
                )
            if batch_roles is not None:
                batch = batch_roles
                await run_independent_batched_first_passes(
                    run_id,
                    packet,
                    prosecutor=batch.prosecutor,
                    defender=batch.defender,
                    repository=repository,
                    budget=batch.budget,
                    partition=batch.partition,
                    sink=ports.execution_budget,
                )
            else:
                for target in targets:
                    role_ports = ports.target_roles.get(target.id)
                    prosecution, defense = await run_independent_first_passes(
                        run_id,
                        packet,
                        role_ports.prosecutor if role_ports else ports.prosecutor,
                        role_ports.defender if role_ports else ports.defender,
                        repository,
                    )
                    if role_ports is not None and (
                        prosecution.target_id != target.id or defense.target_id != target.id
                    ):
                        raise Phase7AuthorityError("Role output differs from the configured target")
            committed = repository.load_phase7_artifacts(run_id)
            current_prosecution = {
                a.target_id: clarify_unproved_gate_d(
                    ProsecutionCase.model_validate_json(a.document_json), packet
                )
                for a in committed
                if a.kind == "PROSECUTION_CASE"
            }
            current_defense = {
                a.target_id: clarify_unproved_gate_d(
                    DefenseCase.model_validate_json(a.document_json), packet
                )
                for a in committed
                if a.kind == "DEFENSE_CASE"
            }
            disputed_targets = {
                target.id
                for target in targets
                if material_disputes(
                    current_prosecution[target.id], current_defense[target.id], packet
                )
            }
            request: ResearchGapRequest | None = None
            if ports.research_escalation is not None:
                for target in targets:
                    role_needs, role_gaps = artifact_proposed_needs(
                        committed, target.id, packet=packet
                    )
                    gate_a, input_needs = evaluate_gate_a_with_needs(packet, target, role_needs)
                    gate_c = evaluate_gate_c(packet, target, None)
                    if (
                        gate_a.state == "INSUFFICIENT"
                        or input_needs
                        or (
                            gate_c.state == "DIRECT_ESTABLISHED"
                            and target.id not in disputed_targets
                            and not role_gaps
                        )
                    ):
                        continue
                    request = (
                        role_gaps[0]
                        if role_gaps
                        else gate_d_research_gap(
                            packet,
                            target,
                            # ADR-144 (n1): the research-gap loop reads Gate D as
                            # without the element rule.
                            evaluate_gate_d(packet, target, None, None, element_rule=False),
                        )
                    )
                    if request is None and packet.manifest.remaining_gaps:
                        reason = packet.manifest.remaining_gaps[0]
                        request = ResearchGapRequest(
                            assessment_id=assessment_id,
                            assessment_context_id=context.context_id,
                            phase6_snapshot_id=context.snapshot_id,
                            target_id=target.id,
                            request_id="p7gap_"
                            + canonical_hash(
                                {"case_id": packet.case_id, "target": target.id, "gap": reason}
                            ),
                            requesting_stage="ADJUDICATION",
                            gap_type="COVERAGE",
                            reason=reason,
                            research_hypothesis=(
                                "A remaining reviewed research branch may change "
                                "the claim comparison"
                            ),
                            material_gate="B",
                            priority="HIGH",
                            stop_condition="Screen the remaining branch or record its limit",
                            provenance="SEALED_RESEARCH_GAP",
                        )
                    if request is not None:
                        break
            if request is None or ports.research_escalation is None:
                break
            configured_budget = ports.research_budget
            budget = ResearchEscalationBudget(
                limits=configured_budget.limits
                if configured_budget
                else context.manifest.budget_limits or BudgetLimits(),
                usage=BudgetUsage.model_validate(
                    {
                        dimension: max(
                            getattr(context.manifest.budget_usage or BudgetUsage(), dimension),
                            getattr(
                                configured_budget.usage if configured_budget else BudgetUsage(),
                                dimension,
                            ),
                        )
                        for dimension in DIMENSIONS
                    }
                ),
                max_requests=configured_budget.max_requests if configured_budget else 1,
                issued_request_ids=tuple(
                    dict.fromkeys(
                        (
                            *(configured_budget.issued_request_ids if configured_budget else ()),
                            *issued,
                        )
                    )
                ),
            )
            before_work(())
            continuation = await dispatch_research_gap(
                run_id, request, packet, budget, ports.research_escalation, repository
            )
            if not isinstance(continuation, ResearchContinuation):
                break
            issued.append(request.request_id)
            if not continuation.restarted:
                break
            context = continuation.context
            run_id = str(continuation.run_id)
            packet = build_adjudication_case(
                context,
                repository.load_phase6_assessment(assessment_id, snapshot_id=context.snapshot_id),
            )
            targets = tuple(
                TargetRef(kind=p.target_kind, id=p.target_id)
                for p in sorted(packet.target_profiles, key=lambda p: p.target_id)
            )
        artifacts = repository.load_phase7_artifacts(run_id)
        prosecutions = {
            a.target_id: clarify_unproved_gate_d(
                ProsecutionCase.model_validate_json(a.document_json), packet
            )
            for a in artifacts
            if a.kind == "PROSECUTION_CASE"
        }
        defenses = {
            a.target_id: clarify_unproved_gate_d(
                DefenseCase.model_validate_json(a.document_json), packet
            )
            for a in artifacts
            if a.kind == "DEFENSE_CASE"
        }
        disputes = tuple(
            d
            for target in targets
            for d in material_disputes(
                prosecutions[target.id],
                defenses[target.id],
                packet,
            )
        )
        rebuttals = await run_rebuttals(
            run_id,
            packet,
            disputes,
            ports.prosecutor_rebuttal,
            ports.defender_rebuttal,
            repository,
            before_dispatch=before_work if ports.execution_budget is not None else None,
        )
        disputes = tuple(
            d
            for target in targets
            for d in neutral_review_issues(
                prosecutions[target.id],
                defenses[target.id],
                packet,
                rebuttals=tuple(
                    sorted(
                        (r for r in rebuttals if r.target_id == target.id),
                        key=lambda r: r.rebuttal_id,
                    )
                ),
            )
        )
        facts: dict[str, GateFacts] = {}
        for target in targets:
            robustness, domain = (
                repository.load_phase7_qualifications(
                    context.context_id, target, method_version="phase7-adjudication-v2"
                )
                if batch_roles is not None
                else repository.load_phase7_qualifications(context.context_id, target)
            )
            facts[target.id] = GateFacts(
                gate_a=evaluate_gate_a(packet, target)[0],
                gate_b=evaluate_gate_b(packet, target),
                undisputed_c=evaluate_gate_c(packet, target, None),
                # ADR-144: the debate's impact check never sees the element rule.
                undisputed_d=evaluate_gate_d(packet, target, None, None, element_rule=False),
                robustness=robustness,
                domain=domain,
            )
        judge_runs = await run_neutral_judging(
            run_id,
            packet,
            disputes,
            facts,
            ports.judge,
            repository,
            before_dispatch=before_work if ports.execution_budget is not None else None,
            future_judge_config_ids=(ports.alternate_judge.model_config_id,)
            if ports.alternate_judge is not None
            else (),
        )
        alternate_runs: tuple[CounterbalanceRun, ...] = ()
        if disputes and ports.alternate_judge is not None:
            alternate_runs = await run_neutral_judging(
                run_id,
                packet,
                disputes,
                facts,
                ports.alternate_judge,
                repository,
                before_dispatch=before_work if ports.execution_budget is not None else None,
            )
        comparisons: list[CounterbalanceComparison] = []
        resolutions: list[JudgeResolution] = []
        # ADR-099: refused judge answers recorded under record-v1. A dispute holding one
        # gets no comparison and no resolution; its target is order-unstable below.
        no_decisions = tuple(
            JudgeNoDecision.model_validate_json(a.document_json)
            for a in repository.load_phase7_artifacts(run_id)
            if a.kind == JUDGE_NO_DECISION_KIND
        )
        undecided = {r.dispute_id for r in no_decisions}
        for dispute in disputes:
            if dispute.dispute_id in undecided:
                continue
            primary_pair = tuple(r for r in judge_runs if r.dispute_id == dispute.dispute_id)
            primary = compare_counterbalance(*primary_pair)
            alternate_pair = tuple(r for r in alternate_runs if r.dispute_id == dispute.dispute_id)
            alternate = compare_counterbalance(*alternate_pair) if alternate_pair else None
            comparisons.extend((primary, *((alternate,) if alternate else ())))
            resolution = resolve_judge_comparisons(primary, alternate)
            repository.record_phase7_artifact(
                run_id, make_phase7_artifact(run_id, "JUDGE_RESOLUTION", resolution)
            )
            resolutions.append(resolution)
        semantic_artifacts = repository.load_phase7_artifacts(run_id)
        recorded_request_ids = {
            ResearchGapRequest.model_validate_json(a.document_json).request_id
            for a in semantic_artifacts
            if a.kind == "RESEARCH_GAP"
        }
        for target in targets:
            proposed_needs, proposed_gaps = artifact_proposed_needs(
                semantic_artifacts, target.id, packet=packet
            )
            _, unresolved_input = evaluate_gate_a_with_needs(packet, target, proposed_needs)
            for request in proposed_gaps:
                if request.request_id in recorded_request_ids:
                    continue
                if ports.research_escalation is None or unresolved_input:
                    repository.record_phase7_artifact(
                        run_id, make_phase7_artifact(run_id, "RESEARCH_GAP", request)
                    )
                    disposition = ResearchGapDisposition(
                        assessment_id=request.assessment_id,
                        assessment_context_id=request.assessment_context_id,
                        phase6_snapshot_id=request.phase6_snapshot_id,
                        target_id=request.target_id,
                        request_id=request.request_id,
                        status="UNAVAILABLE",
                        reason="Input clarification takes precedence"
                        if unresolved_input
                        else "Research escalation port is unavailable",
                    )
                    repository.record_phase7_artifact(
                        run_id,
                        make_phase7_artifact(run_id, "RESEARCH_GAP_DISPOSITION", disposition),
                    )
                    continue
                configured = ports.research_budget
                budget = ResearchEscalationBudget(
                    limits=configured.limits
                    if configured
                    else context.manifest.budget_limits or BudgetLimits(),
                    usage=configured.usage
                    if configured
                    else context.manifest.budget_usage or BudgetUsage(),
                    max_requests=configured.max_requests if configured else 1,
                    issued_request_ids=tuple(
                        dict.fromkeys(
                            (*(configured.issued_request_ids if configured else ()), *issued)
                        )
                    ),
                )
                before_work(())
                continuation = await dispatch_research_gap(
                    run_id, request, packet, budget, ports.research_escalation, repository
                )
                if isinstance(continuation, ResearchContinuation):
                    issued.append(request.request_id)
                    if continuation.restarted:
                        return await _run_phase7_attempt(
                            assessment_id,
                            context_id=continuation.context.context_id,
                            repository=repository,
                            ports=ports,
                            existing_run_id=continuation.run_id,
                            prior_issued=tuple(issued),
                        )
        semantic_artifacts = repository.load_phase7_artifacts(run_id)
        findings: list[TargetFinding] = []
        questions = {*packet.manifest.remaining_gaps, *packet.manifest.cir.unknowns}
        for target in targets:
            witness, stability = _resolved_witness(
                tuple(c for c in comparisons if c.target_id == target.id),
                tuple(r for r in resolutions if r.target_id == target.id),
            )
            target_no_decisions = tuple(r for r in no_decisions if r.target_id == target.id)
            if target_no_decisions:
                # ADR-099: as a judge pair whose orders disagree; nothing is used.
                witness, stability = None, JudgeStability.MATERIAL_ORDER_INSTABILITY
            proposed_needs, proposed_gaps = artifact_proposed_needs(
                semantic_artifacts, target.id, packet=packet
            )
            gate_a, needs = evaluate_gate_a_with_needs(packet, target, proposed_needs)
            localization = witness.counterfactual if witness is not None else None
            gates = (
                gate_a,
                evaluate_gate_b_with_gaps(packet, target, proposed_gaps),
                evaluate_gate_c(packet, target, witness),
                evaluate_gate_d(
                    packet, target, witness, localization, proposed_needs=proposed_needs
                ),
            )

            def record(kind: str, document: TargetScoped) -> None:
                repository.record_phase7_artifact(
                    run_id, make_phase7_artifact(run_id, kind, document)
                )

            for kind, gate in zip(("GATE_A", "GATE_B", "GATE_C", "GATE_D"), gates, strict=True):
                record(kind, gate)
                questions.update(gate.unresolved_questions)
            for need in needs:
                record("INPUT_NEED", need)
            if localization is not None:
                record("COUNTERFACTUAL", localization)
            robustness, domain = (
                repository.load_phase7_qualifications(
                    context.context_id, target, method_version="phase7-adjudication-v2"
                )
                if batch_roles is not None
                else repository.load_phase7_qualifications(context.context_id, target)
            )
            record("ROBUSTNESS_QUALIFICATION", robustness)
            record("DOMAIN_QUALIFICATION", domain)
            findings.append(
                with_no_judge_decisions(
                    VerdictPermissionPolicy().evaluate(
                        packet=packet,
                        gate_a=gates[0],
                        gate_b=gates[1],
                        gate_c=gates[2],
                        gate_d=gates[3],
                        stability=stability,
                        robustness=robustness,
                        domain=domain,
                    ),
                    target_no_decisions,
                )
            )
        overall = compose_assessment(tuple(findings), targets)
        permitted = {permission for f in findings for permission in f.language_permission}
        if overall.verdict == VerdictState.MIXED_CONTRIBUTION_SPECIFIC:
            permitted.add(LanguagePermissionClass.MIXED_BY_TARGET)
        if overall.verdict == VerdictState.UNASSESSABLE:
            permitted.add(LanguagePermissionClass.ABSTENTION)
        limits = {
            *overall.limiting_factors,
            *(limit for case in prosecutions.values() for limit in case.limitations),
            *(limit for case in defenses.values() for limit in case.limitations),
            *(limit for rebuttal in rebuttals for limit in rebuttal.limitations),
            *(limit for r in resolutions for limit in r.limiting_factors),
            *(limit for r in (*judge_runs, *alternate_runs) for limit in r.finding.limitations),
            *(
                limit
                for case in prosecutions.values()
                for argument in case.challenges
                for limit in argument.limitations
            ),
            *(
                limit
                for case in defenses.values()
                for point in case.points
                for limit in point.limitations
            ),
        }
        artifacts = repository.load_phase7_artifacts(run_id)

        def inner_ids(kind: str, field: str) -> tuple[str, ...]:
            import json

            return tuple(
                sorted(str(json.loads(a.document_json)[field]) for a in artifacts if a.kind == kind)
            )

        proposed = FrozenAdjudication(
            assessment_id=assessment_id,
            assessment_context_id=context.context_id,
            phase6_snapshot_id=context.snapshot_id,
            adjudication_id="pending",
            run_id=run_id,
            case_id=packet.case_id,
            superseded_context_ids=repository.load_phase7_superseded_contexts(
                assessment_id, context_id=context.context_id
            ),
            as_of=packet.as_of,
            frozen_at=utc_now(),
            target_findings=tuple(findings),
            expected_targets=targets,
            overall_finding=overall,
            dependency_ids=tuple(sorted(a.artifact_id for a in artifacts)),
            role_case_ids=tuple(
                sorted(
                    a.artifact_id
                    for a in artifacts
                    if a.kind in {"PROSECUTION_CASE", "DEFENSE_CASE"}
                )
            ),
            rebuttal_ids=inner_ids("REBUTTAL", "rebuttal_id"),
            input_need_ids=inner_ids("INPUT_NEED", "need_id"),
            research_gap_ids=inner_ids("RESEARCH_GAP", "request_id"),
            counterfactual_ids=inner_ids("COUNTERFACTUAL", "localization_id"),
            qualification_ids=tuple(
                sorted(
                    (
                        *inner_ids("ROBUSTNESS_QUALIFICATION", "qualification_id"),
                        *inner_ids("DOMAIN_QUALIFICATION", "qualification_id"),
                    )
                )
            ),
            judge_run_ids=tuple(sorted(r.run_id for r in (*judge_runs, *alternate_runs))),
            counterbalance_comparison_ids=tuple(sorted(c.comparison_id for c in comparisons)),
            judge_resolution_ids=tuple(sorted(r.resolution_id for r in resolutions)),
            permitted_language=tuple(sorted(permitted)),
            limiting_factors=tuple(sorted(limits)),
            unresolved_questions=tuple(sorted(questions)),
        )
        if batch_roles is not None:
            closure = repository.load_role_batch_closure(run_id)
            checkpoint = batch_roles.budget.checkpoint(
                repository.role_batch_dispatch_journal(run_id)
            )
            values = proposed.model_dump(mode="json")
            values.update(
                {
                    "contract_kind": "phase7-frozen-adjudication-v2",
                    "method_version": "phase7-adjudication-v2",
                    "batch_configuration_ids": sorted(
                        c.configuration_id for c in closure.configurations
                    ),
                    "batch_attempt_ids": sorted(a.invocation_id for a in closure.attempts),
                    "batch_outcome_ids": sorted(o.outcome_id for o in closure.outcomes),
                    "wire_reservation_ids": sorted(r.reservation_id for r in closure.reservations),
                    "wire_ledger_checkpoint_id": checkpoint.checkpoint_id,
                }
            )
            batch_frozen = FrozenAdjudicationV2.model_validate(values)
            batch_frozen = batch_frozen.model_copy(
                update={"adjudication_id": phase7_batch_frozen_id(batch_frozen)}
            )
            selected_frozen: AnyFrozenAdjudication = batch_frozen
        else:
            selected_frozen = proposed.model_copy(
                update={"adjudication_id": phase7_frozen_id(proposed)}
            )
        adjudication_id = repository.freeze_phase7_adjudication(run_id, selected_frozen)
        frozen = repository.load_frozen_adjudication(assessment_id, adjudication_id=adjudication_id)
        if ports.trace_sink is not None:
            publish_frozen_phase7_trace(
                assessment_id,
                adjudication_id=adjudication_id,
                repository=repository,
                sink=ports.trace_sink,
                call_records=_model_call_records(ports),
            )
        return frozen
    except Exception as error:
        state = repository.load_phase7_run(run_id).state
        if state not in {
            Phase7RunState.FAILED,
            Phase7RunState.FROZEN,
            Phase7RunState.ABSTAINED,
            Phase7RunState.SUPERSEDED_BY_NEW_ASSESSMENT_STATE,
        }:
            repository.transition_phase7_run(
                run_id, expected_state=state, next_state=Phase7RunState.FAILED
            )
        if (
            repository.load_phase7_run(run_id).state == Phase7RunState.FAILED
            and ports.trace_sink is not None
        ):
            failure = TraceEvent(
                event_id="trace_"
                + canonical_hash({"run_id": run_id, "failure": type(error).__name__}),
                assessment_id=assessment_id,
                occurred_at=utc_now(),
                stage=AssessmentStage.PRELIMINARY_ADJUDICATION,
                component="phase7",
                status=TraceStatus.FAILURE,
                reason_code="PHASE7_MODEL_OUTPUT_INVALID"
                if isinstance(error, Phase7ModelOutputError)
                else "PHASE7_EXECUTION_FAILED",
                data={
                    "run_id": run_id,
                    "context_id": context.context_id,
                    "snapshot_id": context.snapshot_id,
                    "error_code": type(error).__name__,
                },
            )
            try:
                ports.trace_sink.emit(failure)
            except Exception:
                pass  # Preserve the original operational error; no verdict exists.
        raise


class Phase7TraceDeliveryError(RuntimeError):
    """Delivery failed after commit; these frozen locators can be retried."""

    def __init__(
        self, adjudication_id: str, call_records: tuple[Phase7ModelCallRecord, ...]
    ) -> None:
        super().__init__("Phase 7 trace delivery failed after authoritative freeze")
        self.adjudication_id = adjudication_id
        self.call_records = call_records


def _model_call_records(ports: Phase7Ports) -> tuple[Phase7ModelCallRecord, ...]:
    components = (
        ports.prosecutor,
        ports.defender,
        ports.prosecutor_rebuttal,
        ports.defender_rebuttal,
        ports.judge,
        ports.alternate_judge,
        *(p for roles in ports.target_roles.values() for p in (roles.prosecutor, roles.defender)),
    )
    records: dict[str, Phase7ModelCallRecord] = {}
    for component in components:
        values: object = getattr(component, "call_records", ())
        if isinstance(values, tuple):
            for record in cast(tuple[object, ...], values):
                if isinstance(record, Phase7ModelCallRecord):
                    records[canonical_hash(record)] = record
    return tuple(records[key] for key in sorted(records))


def _no_judge_rubric_label(
    repository: Phase7AdjudicationRepository,
    frozen: AnyFrozenAdjudication,
    artifacts: tuple[AnyPhase7Artifact, ...],
) -> str:
    rule_sets = {
        require_registered_method(config.semantic_kind, config.prompt_version).rule_set_id
        for config in (
            SemanticConfiguration.model_validate_json(a.document_json)
            for a in artifacts
            if a.kind == "SEMANTIC_CONFIGURATION"
        )
    }
    if isinstance(frozen, FrozenAdjudicationV2):
        rule_sets |= {
            require_registered_method(
                "BATCH_PROSECUTION" if c.role == "PROSECUTION" else "BATCH_DEFENSE",
                c.prompt_version,
            ).rule_set_id
            for c in repository.load_role_batch_closure(frozen.run_id, frozen=True).configurations
        }
    if len(rule_sets) > 1:
        raise ValueError("Frozen run mixes method sets across roles")
    return NO_JUDGE_RUBRIC_LABELS[next(iter(rule_sets), VALIDATORS_V1)]


def publish_frozen_phase7_trace(
    assessment_id: AssessmentId,
    *,
    adjudication_id: str,
    repository: Phase7AdjudicationRepository,
    sink: TraceSink,
    call_records: tuple[Phase7ModelCallRecord, ...] = (),
) -> tuple[TraceEvent, ...]:
    """Revalidate committed authority before delivery; traces carry no authority."""
    frozen = repository.load_frozen_adjudication(assessment_id, adjudication_id=adjudication_id)
    artifacts = repository.load_phase7_artifacts(frozen.run_id)
    # Label the record's own judge rubric. A run with no judge call is labelled by
    # the fixed label of its own configurations' rule set (ADR-065), never by the
    # current rubric; a run with no configuration keeps p7-judge-rubric-v3, the
    # label such runs always had.
    rubrics = {
        str(json.loads(a.document_json)["rubric_version"])
        for a in artifacts
        if a.kind == "JUDGE_RUN"
    }
    if len(rubrics) > 1:
        raise ValueError("Frozen run judge rubrics differ")
    rubric_label = (
        next(iter(rubrics)) if rubrics else _no_judge_rubric_label(repository, frozen, artifacts)
    )
    shared: dict[str, JsonValue] = {
        "run_id": frozen.run_id,
        "context_id": frozen.assessment_context_id,
        "snapshot_id": frozen.phase6_snapshot_id,
        "adjudication_id": frozen.adjudication_id,
        "packet_id": frozen.case_id,
        "rubric_version": rubric_label,
        "policy_version": frozen.policy_version,
    }
    input_hash = canonical_hash(
        {"context_id": frozen.assessment_context_id, "packet_id": frozen.case_id}
    )
    events: list[TraceEvent] = []
    for artifact in artifacts:
        execution = (
            artifact.execution if isinstance(artifact.execution, SemanticExecutionRecord) else None
        )
        batch_item = (
            artifact.execution if isinstance(artifact.execution, RoleBatchItemExecutionV1) else None
        )
        document = cast(JsonValue, json.loads(artifact.document_json))
        events.append(
            TraceEvent(
                event_id="trace_"
                + canonical_hash({"run_id": frozen.run_id, "artifact_id": artifact.artifact_id}),
                assessment_id=assessment_id,
                occurred_at=frozen.frozen_at,
                stage=AssessmentStage.FINDINGS_FROZEN,
                component="phase7",
                status=TraceStatus.SUCCESS,
                reason_code="PHASE7_BATCH_ITEM_COMMITTED"
                if batch_item is not None
                else "PHASE7_ARTIFACT_COMMITTED",
                provider_name=execution.provider_name if execution else None,
                provider_version=execution.provider_version if execution else None,
                latency_ms=execution.latency_ms if execution else None,
                request_hash=execution.request_hash if execution else input_hash,
                response_hash=execution.response_hash if execution else canonical_hash(document),
                data={
                    **shared,
                    "artifact_ids": [artifact.artifact_id],
                    "artifact_kind": artifact.kind,
                    "prompt_version": execution.prompt_version if execution else None,
                    "model_config_id": execution.model_config_id if execution else None,
                    "prompt_hash": execution.prompt_hash if execution else None,
                    "invocation_prompt_hash": execution.invocation_prompt_hash
                    if execution
                    else None,
                    "provider_name": execution.provider_name if execution else None,
                    "execution_mode": execution.execution_mode if execution else None,
                    "execution_configuration_id": execution.configuration_id if execution else None,
                    "usage_state": "PARENT_REFERENCE_ONLY" if batch_item is not None else "UNKNOWN",
                    **(
                        {"batch_parent": batch_item.model_dump(mode="json")}
                        if batch_item is not None
                        else {}
                    ),
                },
            )
        )
    if isinstance(frozen, FrozenAdjudicationV2):
        closure = repository.load_role_batch_closure(frozen.run_id, frozen=True)
        configurations = {c.configuration_id: c for c in closure.configurations}
        attempts = {a.invocation_id: a for a in closure.attempts}
        for outcome in closure.outcomes:
            audit = outcome.audit
            if audit is None:
                raise Phase7AuthorityError("Frozen batch trace lacks its native observed audit")
            configuration = configurations[attempts[outcome.invocation_id].configuration_id]
            bound = [
                a.artifact_id
                for a in closure.items
                if isinstance(a.execution, RoleBatchItemExecutionV1)
                and a.execution.invocation_id == outcome.invocation_id
            ]
            events.append(
                TraceEvent(
                    event_id="trace_"
                    + canonical_hash(
                        {"run_id": frozen.run_id, "batch_invocation_id": outcome.invocation_id}
                    ),
                    assessment_id=assessment_id,
                    occurred_at=frozen.frozen_at,
                    stage=AssessmentStage.FINDINGS_FROZEN,
                    component="phase7_model",
                    status=TraceStatus.SUCCESS
                    if outcome.status == "ACCEPTED"
                    else TraceStatus.FAILURE,
                    reason_code="PHASE7_BATCH_CALL_AUDITED",
                    provider_name=audit.call.provider_name,
                    provider_version=audit.call.provider_version,
                    request_hash=outcome.semantic_request_hash,
                    response_hash=outcome.response_hash,
                    latency_ms=max(
                        0.0, (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000
                    ),
                    input_tokens=outcome.input_tokens,
                    output_tokens=outcome.output_tokens,
                    estimated_cost=outcome.cost_usd,
                    data={
                        **shared,
                        "invocation_id": outcome.invocation_id,
                        "configuration_id": configuration.configuration_id,
                        "outcome_id": outcome.outcome_id,
                        "reservation_id": outcome.reservation_id,
                        "wire_request_digest": outcome.wire_request_digest,
                        "target_ids": cast(JsonValue, list(configuration.target_ids)),
                        "role": configuration.role,
                        "outcome": outcome.status,
                        "failure_code": outcome.failure_code,
                        "artifact_ids": cast(JsonValue, bound),
                        "validation_state": audit.validation_state,
                        "execution_binding": "NATIVE_BATCH_PARENT",
                        "call_started_at": audit.call.started_at.isoformat(),
                        "call_finished_at": audit.call.finished_at.isoformat(),
                    },
                )
            )
    for record in call_records:
        record = Phase7ModelCallRecord.model_validate_json(record.model_dump_json())
        bound = tuple(
            a
            for a in artifacts
            if isinstance(a.execution, SemanticExecutionRecord)
            and a.execution.request_hash == record.request_hash
        )
        if any(
            isinstance(a.execution, SemanticExecutionRecord)
            and (
                a.execution.prompt_version != record.prompt_version
                or a.execution.response_hash != record.response_hash
                or a.execution.provider_name != record.provider_name
                or a.execution.model_name != record.model_name
                or a.execution.provider_version != record.provider_version
            )
            for a in bound
        ):
            raise Phase7AuthorityError("Trace provenance differs from repository execution")
        events.append(
            TraceEvent(
                event_id="trace_"
                + canonical_hash({"run_id": frozen.run_id, "call": record.model_dump(mode="json")}),
                assessment_id=assessment_id,
                occurred_at=frozen.frozen_at,
                stage=AssessmentStage.FINDINGS_FROZEN,
                component="phase7_model",
                status=TraceStatus.SUCCESS
                if record.validation_state == "VALIDATED"
                else TraceStatus.FAILURE,
                reason_code="PHASE7_MODEL_CALL_AUDITED",
                provider_name=record.provider_name,
                provider_version=record.provider_version,
                request_hash=record.request_hash,
                response_hash=record.response_hash,
                latency_ms=record.latency_ms,
                input_tokens=record.input_tokens,
                output_tokens=record.output_tokens,
                estimated_cost=record.cost_usd,
                data={
                    **shared,
                    "artifact_ids": [a.artifact_id for a in bound],
                    "execution_binding": "REPOSITORY_EXECUTION"
                    if bound
                    else "UNBOUND_OPERATIONAL_AUDIT",
                    "prompt_version": record.prompt_version,
                    "model_name": record.model_name,
                    "validation_state": record.validation_state,
                },
            )
        )
    events.append(
        TraceEvent(
            event_id="trace_"
            + canonical_hash(
                {"adjudication_id": frozen.adjudication_id, "event": "FROZEN_COMMITTED"}
            ),
            assessment_id=assessment_id,
            occurred_at=frozen.frozen_at,
            stage=AssessmentStage.FINDINGS_FROZEN,
            component="phase7",
            status=TraceStatus.SUCCESS,
            reason_code="PHASE7_FROZEN_COMMITTED",
            request_hash=input_hash,
            response_hash=canonical_hash(frozen),
            data={**shared, "artifact_ids": list(frozen.dependency_ids)},
        )
    )
    try:
        for event in events:
            sink.emit(event)
    except Exception as error:
        raise Phase7TraceDeliveryError(adjudication_id, call_records) from error
    return tuple(events)
