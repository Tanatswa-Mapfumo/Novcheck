"""Transaction-local batch freeze closure; persisted hashes never replace native joins."""

import json
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from novelty_harness.adjudication.batch_frozen import FrozenAdjudicationV2
from novelty_harness.adjudication.batch_models import AnyPhase7Artifact, RoleBatchItemExecutionV1
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.evidence.graph.phase7_batch_models import (
    BatchScope,
    FrozenBatchDependencyRow,
    Phase7WireReservationRow,
    RoleBatchAttemptRow,
    RoleBatchConfigurationRow,
    RoleBatchOutcomeRow,
    WireCheckpointPrefixRow,
    WireCheckpointRow,
)
from novelty_harness.evidence.graph.phase7_batch_store import (
    LoadView,
    load_role_batch_closure_in_session,
)
from novelty_harness.evidence.graph.phase7_dispatch_journal import validate_wire_prefix_in_session
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json


def batch_dependency_rows(
    session: Session, proposed: FrozenAdjudicationV2
) -> tuple[FrozenBatchDependencyRow, ...]:
    parents: tuple[tuple[str, tuple[str, ...], type[BatchScope]], ...] = (
        ("configuration_id", proposed.batch_configuration_ids, RoleBatchConfigurationRow),
        ("invocation_id", proposed.batch_attempt_ids, RoleBatchAttemptRow),
        ("outcome_id", proposed.batch_outcome_ids, RoleBatchOutcomeRow),
        ("reservation_id", proposed.wire_reservation_ids, Phase7WireReservationRow),
        ("checkpoint_id", (proposed.wire_ledger_checkpoint_id,), WireCheckpointRow),
    )
    rows: list[FrozenBatchDependencyRow] = []
    for field, identifiers, table in parents:
        for identifier in identifiers:
            parent = session.get(table, identifier)
            if parent is None:
                raise Phase7AuthorityError("Frozen batch parent dependency is missing")
            row = FrozenBatchDependencyRow(
                adjudication_id=proposed.adjudication_id,
                dependency_id=field + ":" + identifier,
                run_id=proposed.run_id,
                context_id=proposed.assessment_context_id,
                assessment_id=proposed.assessment_id,
                snapshot_id=proposed.phase6_snapshot_id,
                digest=canonical_hash(json.loads(parent.document_json)),
            )
            setattr(row, field, identifier)
            rows.append(row)
    return tuple(rows)


def validate_batch_freeze_in_session(
    session: Session,
    load_view: LoadView,
    packet: AdjudicationCasePacket,
    proposed: FrozenAdjudicationV2,
    artifacts: tuple[AnyPhase7Artifact, ...],
    *,
    require_bindings: bool,
) -> None:
    # A reload (its manifest is stored, so bindings are required) reverifies committed
    # records under their own registered methods; a new freeze is new work and accepts
    # only the registry's current methods.
    closure = load_role_batch_closure_in_session(
        session, load_view, proposed.run_id, frozen=require_bindings
    )
    if not closure.configurations or closure.packet_digest != packet.digest:
        raise Phase7AuthorityError("Frozen batch case/configuration closure is missing or foreign")
    partition = closure.configurations[0].partition
    if partition.target_ids != tuple(sorted(packet.target_ids)):
        raise Phase7AuthorityError("Frozen batch partition differs from complete target universe")
    expected_groups = {
        (role, group) for group in partition.groups for role in ("PROSECUTION", "DEFENSE")
    }
    if (
        len(closure.configurations) != len(expected_groups)
        or {(c.role, c.target_ids) for c in closure.configurations} != expected_groups
        or any(c.partition != partition for c in closure.configurations)
    ):
        raise Phase7AuthorityError("Frozen batch configurations do not exactly cover role groups")
    by_attempt = {o.invocation_id: o for o in closure.outcomes}
    if len(by_attempt) != len(closure.attempts):
        raise Phase7AuthorityError("Frozen batch has an unobserved or orphan native outcome")
    for configuration in closure.configurations:
        attempts = sorted(
            (a for a in closure.attempts if a.configuration_id == configuration.configuration_id),
            key=lambda a: a.attempt_number,
        )
        if (
            not attempts
            or len(attempts) > 2
            or tuple(a.attempt_number for a in attempts) != tuple(range(1, len(attempts) + 1))
        ):
            raise Phase7AuthorityError("Frozen batch native attempt sequence is incomplete")
        for index, attempt in enumerate(attempts):
            outcome = by_attempt.get(attempt.invocation_id)
            if outcome is None or outcome.status == "UNKNOWN":
                raise Phase7AuthorityError(
                    "Unknown batch outcomes cannot freeze successful findings"
                )
            expected = "ACCEPTED" if index == len(attempts) - 1 else "REJECTED"
            if outcome.status != expected:
                raise Phase7AuthorityError(
                    "Frozen batch recovery is not one observed rejection then acceptance"
                )
    actual_refs = (
        proposed.batch_configuration_ids,
        proposed.batch_attempt_ids,
        proposed.batch_outcome_ids,
        proposed.wire_reservation_ids,
    )
    expected_refs = (
        tuple(c.configuration_id for c in closure.configurations),
        tuple(a.invocation_id for a in closure.attempts),
        tuple(o.outcome_id for o in closure.outcomes),
        tuple(r.reservation_id for r in closure.reservations),
    )
    if any(set(a) != set(b) for a, b in zip(actual_refs, expected_refs, strict=True)):
        raise Phase7AuthorityError("Frozen batch parent dependency sets differ from native history")
    expected_items = {a.artifact_id: a for a in closure.items}
    actual_items = {
        a.artifact_id: a for a in artifacts if isinstance(a.execution, RoleBatchItemExecutionV1)
    }
    if (
        actual_items != expected_items
        or {(a.kind, a.target_id) for a in closure.items}
        != {(kind, t) for t in packet.target_ids for kind in ("PROSECUTION_CASE", "DEFENSE_CASE")}
        or len(closure.items) != 2 * len(packet.target_ids)
    ):
        raise Phase7AuthorityError(
            "Frozen batch items do not exactly cover all native role targets"
        )
    checkpoints = [
        c for c in closure.checkpoints if c.checkpoint_id == proposed.wire_ledger_checkpoint_id
    ]
    if len(checkpoints) != 1:
        raise Phase7AuthorityError("Frozen wire checkpoint is missing or foreign")
    checkpoint = checkpoints[0]
    if checkpoint.checkpoint_id != "wirecheckpoint_" + canonical_hash(
        checkpoint.model_dump(mode="json", exclude={"checkpoint_id"})
    ) or checkpoint.prefix_digest != canonical_hash(list(checkpoint.rows)):
        raise Phase7AuthorityError("Frozen wire checkpoint identity/prefix changed")
    header = session.get(WireCheckpointRow, checkpoint.checkpoint_id)
    assert header is not None
    if (header.run_id, header.context_id, header.assessment_id, header.snapshot_id) != (
        proposed.run_id,
        proposed.assessment_context_id,
        proposed.assessment_id,
        proposed.phase6_snapshot_id,
    ):
        raise Phase7AuthorityError("Frozen wire checkpoint indexed scope changed")
    prefix = tuple(
        session.scalars(
            select(WireCheckpointPrefixRow)
            .where(WireCheckpointPrefixRow.checkpoint_id == checkpoint.checkpoint_id)
            .order_by(WireCheckpointPrefixRow.ordinal)
        )
    )
    if tuple(r.ordinal for r in prefix) != tuple(range(1, checkpoint.last_ordinal + 1)) or tuple(
        r.document_json for r in prefix
    ) != tuple(canonical_json(row) for row in checkpoint.rows):
        raise Phase7AuthorityError(
            "Frozen wire checkpoint complete prefix rows are missing/changed"
        )
    validate_wire_prefix_in_session(
        session,
        load_view,
        checkpoint.journal_id,
        checkpoint.journal_scope,
        checkpoint.rows,
        through_ordinal=checkpoint.last_ordinal,
        frozen=True,
    )
    captured = {
        cast(str, row["reservation_id"])
        for row in checkpoint.rows
        if row.get("contract_kind") == "wire-reservation-v2"
        and row.get("run_id") == proposed.run_id
    }
    if captured != set(proposed.wire_reservation_ids):
        raise Phase7AuthorityError("Frozen wire prefix omits actual batch reservations")
    if require_bindings:
        expected_rows = {r.dependency_id: r for r in batch_dependency_rows(session, proposed)}
        actual_rows = {
            r.dependency_id: r
            for r in session.scalars(
                select(FrozenBatchDependencyRow).where(
                    FrozenBatchDependencyRow.adjudication_id == proposed.adjudication_id
                )
            )
        }
        fields = (
            "run_id",
            "context_id",
            "assessment_id",
            "snapshot_id",
            "configuration_id",
            "invocation_id",
            "outcome_id",
            "reservation_id",
            "checkpoint_id",
            "digest",
        )
        if set(actual_rows) != set(expected_rows) or any(
            any(
                getattr(actual_rows[key], field) != getattr(expected_rows[key], field)
                for field in fields
            )
            for key in expected_rows
        ):
            raise Phase7AuthorityError("Frozen batch dependency bindings are incomplete or changed")
