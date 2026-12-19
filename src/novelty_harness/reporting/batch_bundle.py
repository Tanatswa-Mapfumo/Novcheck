"""Batch-only projections; native authority still comes from transaction-local joins."""

import json
from collections.abc import Iterator

from pydantic import BaseModel

from novelty_harness.adjudication.batch_models import (
    BatchCitationPatchV1,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
    RoleBatchClosureV1,
    RoleBatchItemExecutionV1,
    outcome_answer,
)
from novelty_harness.adjudication.batch_prompts import apply_citation_patch, is_patch_attempt
from novelty_harness.reporting.bundle import ReportInputBundleV3, SharedGenerationProjectionV1
from novelty_harness.reporting.models import AuthorityKind, validate_authority_refs
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json


def _applied_answer_holds(
    parents: RoleBatchClosureV1, attempt: RoleBatchAttemptV1, outcome: RoleBatchAttemptOutcomeV1
) -> bool:
    """ADR-087: an applied answer stands only on a patch attempt, exactly as the stored
    attempt-1 answer with the observed patch applied (re-derived here too). The
    validators are not re-run here: the batch store judged the applied answer when it
    recorded the outcome, and the item selector binds it through the outcome ID. The
    selector's ``response_hash`` is the patch's (the audited wire response)."""
    configuration = next(
        (c for c in parents.configurations if c.configuration_id == attempt.configuration_id),
        None,
    )
    if configuration is None or not is_patch_attempt(
        configuration, attempt.attempt_number, attempt.recovery_rule, attempt.recovery_items
    ):
        return outcome.applied_response is None
    first = next(
        (
            a
            for a in parents.attempts
            if a.configuration_id == attempt.configuration_id and a.attempt_number == 1
        ),
        None,
    )
    stored = next(
        (
            o
            for o in parents.outcomes
            if first is not None and o.invocation_id == first.invocation_id
        ),
        None,
    )
    if stored is None or stored.status != "REJECTED" or attempt.recovery_items is None:
        return False
    try:
        patch = BatchCitationPatchV1.model_validate_json(
            canonical_json(outcome.response), strict=True
        )
        applied = apply_citation_patch(attempt.recovery_items, stored.response, patch)
    except ValueError:
        return False
    return outcome.applied_response == applied


def shared_generations(parents: RoleBatchClosureV1) -> tuple[SharedGenerationProjectionV1, ...]:
    configurations = {c.configuration_id: c for c in parents.configurations}
    outcomes = {o.invocation_id: o for o in parents.outcomes}
    projections: list[SharedGenerationProjectionV1] = []
    for attempt in sorted(parents.attempts, key=lambda a: a.invocation_id):
        configuration = configurations.get(attempt.configuration_id)
        outcome = outcomes.get(attempt.invocation_id)
        if (
            configuration is None
            or outcome is None
            or outcome.status == "UNKNOWN"
            or outcome.response_hash is None
            or outcome.reservation_id is None
        ):
            raise ValueError("shared generation has a missing or unobserved actual parent")
        projections.append(
            SharedGenerationProjectionV1(
                configuration_id=configuration.configuration_id,
                invocation_id=attempt.invocation_id,
                outcome_id=outcome.outcome_id,
                reservation_id=outcome.reservation_id,
                role=configuration.role,
                status=outcome.status,
                response_hash=outcome.response_hash,
                target_ids=configuration.target_ids,
                item_artifact_ids=tuple(
                    sorted(
                        item.artifact_id
                        for item in parents.items
                        if isinstance(item.execution, RoleBatchItemExecutionV1)
                        and item.execution.invocation_id == attempt.invocation_id
                    )
                ),
            )
        )
    return tuple(projections)


def batch_parent_documents(
    parents: RoleBatchClosureV1,
) -> Iterator[tuple[AuthorityKind, str, BaseModel]]:
    for collection, kind, field in (
        (parents.configurations, AuthorityKind.BATCH_CONFIGURATION, "configuration_id"),
        (parents.attempts, AuthorityKind.BATCH_ATTEMPT, "invocation_id"),
        (parents.outcomes, AuthorityKind.BATCH_OUTCOME, "outcome_id"),
        (parents.reservations, AuthorityKind.WIRE_RESERVATION, "reservation_id"),
        (parents.checkpoints, AuthorityKind.WIRE_CHECKPOINT, "checkpoint_id"),
    ):
        for document in collection:
            yield kind, str(getattr(document, field)), document
    for generation in shared_generations(parents):
        yield AuthorityKind.SHARED_GENERATION, generation.invocation_id, generation


def validate_batch_bundle(bundle: ReportInputBundleV3) -> None:
    frozen = bundle.frozen_adjudication
    scope = bundle.scope
    expected_scope = (scope.assessment_id, scope.assessment_context_id, scope.phase6_snapshot_id)
    closure = bundle.judge_resolutions_and_limitations
    parents = closure.batch_parents
    if (
        (frozen.assessment_id, frozen.assessment_context_id, frozen.phase6_snapshot_id)
        != expected_scope
        or frozen.adjudication_id != scope.adjudication_id
        or closure.scope != scope
        or (parents.assessment_id, parents.assessment_context_id, parents.phase6_snapshot_id)
        != expected_scope
        or parents.run_id != frozen.run_id
        or parents.case_id != frozen.case_id
        or bundle.target_findings != frozen.target_findings
        or bundle.overall_finding != frozen.overall_finding
        or bundle.as_of != frozen.as_of
        or bundle.cir != bundle.research_state.cir
        or bundle.graph_or_version != bundle.research_state.mcu_graph
        or {(p.target_kind, p.target_id) for p in bundle.target_profiles}
        != {(t.kind, t.id) for t in frozen.expected_targets}
    ):
        raise ValueError("batch report scope/input/findings differ from frozen authority")
    for collection, field, identifiers in (
        (parents.configurations, "configuration_id", frozen.batch_configuration_ids),
        (parents.attempts, "invocation_id", frozen.batch_attempt_ids),
        (parents.outcomes, "outcome_id", frozen.batch_outcome_ids),
        (parents.reservations, "reservation_id", frozen.wire_reservation_ids),
        (parents.checkpoints, "checkpoint_id", (frozen.wire_ledger_checkpoint_id,)),
    ):
        actual = tuple(str(getattr(v, field)) for v in collection)
        if len(actual) != len(set(actual)) or set(actual) != set(identifiers):
            raise ValueError("batch report has a missing, duplicated or foreign parent")
    upstream = closure.upstream_artifacts
    if len(upstream) != len(frozen.dependency_ids) or {a.artifact_id for a in upstream} != set(
        frozen.dependency_ids
    ):
        raise ValueError("batch report artifact closure differs from frozen dependencies")
    items = {
        a.artifact_id: a for a in upstream if isinstance(a.execution, RoleBatchItemExecutionV1)
    }
    if len(parents.items) != len(items) or {a.artifact_id: a for a in parents.items} != items:
        raise ValueError("batch report child items differ from the exact upstream artifacts")
    attempts = {a.invocation_id: a for a in parents.attempts}
    outcomes = {o.outcome_id: o for o in parents.outcomes}
    reservations = {r.reservation_id: r for r in parents.reservations}
    configurations = {c.configuration_id: c for c in parents.configurations}
    for item in parents.items:
        execution = item.execution
        if not isinstance(execution, RoleBatchItemExecutionV1):
            raise ValueError("batch child has no shared parent selector")
        attempt = attempts.get(execution.invocation_id)
        outcome = outcomes.get(execution.outcome_id)
        reservation = reservations.get(execution.reservation_id)
        configuration = configurations.get(execution.configuration_id)
        if (
            attempt is None
            or outcome is None
            or reservation is None
            or configuration is None
            or outcome.status != "ACCEPTED"
            or attempt.configuration_id != configuration.configuration_id
            or reservation.invocation_id != attempt.invocation_id
            or reservation.configuration_id != configuration.configuration_id
            or outcome.invocation_id != attempt.invocation_id
            or outcome.reservation_id != reservation.reservation_id
            or execution.response_hash != outcome.response_hash
            or execution.packet_digest != parents.packet_digest
            or configuration.packet_digest != parents.packet_digest
            or execution.target_id != item.target_id
            or not _applied_answer_holds(parents, attempt, outcome)
        ):
            raise ValueError("batch item selector does not join its actual complete generation")
        answer = outcome_answer(outcome)
        if not isinstance(answer, dict) or not isinstance(answer.get("items"), list):
            raise ValueError("batch item selector does not join its actual complete generation")
        raw_items = answer["items"]
        assert isinstance(raw_items, list)
        if execution.item_index >= len(raw_items):
            raise ValueError("batch item selector is outside its parent response")
        selected = raw_items[execution.item_index]
        if (
            execution.item_hash != canonical_hash(selected)
            or json.loads(item.document_json) != selected
        ):
            raise ValueError("batch item hash/document is not the actual selected parent item")
    if closure.shared_generations != shared_generations(parents):
        raise ValueError("shared generation projection invents or duplicates observations")
    refs = tuple(d.authority_ref for d in bundle.dependency_manifest if d.authority_ref is not None)
    if len(refs) != len(bundle.dependency_manifest):
        raise ValueError("report input dependencies must all be upstream")
    validate_authority_refs(refs, scope)
    expected = {
        (kind, identifier): canonical_hash(value)
        for kind, identifier, value in batch_parent_documents(parents)
    }
    kinds = {kind for kind, _ in expected}
    actual = {(ref.kind, ref.native_id): ref.digest for ref in refs if ref.kind in kinds}
    if actual != expected or len([r for r in refs if r.kind in kinds]) != len(expected):
        raise ValueError("batch parent source dependencies are missing or inconsistent")


def batch_bundle_digest(bundle: ReportInputBundleV3) -> str:
    return canonical_hash(bundle.model_dump(mode="python", exclude={"bundle_digest"}))
