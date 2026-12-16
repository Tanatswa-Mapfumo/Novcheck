"""Native mirror/checkpoint port. Callers acquire the journal before SQL writes."""

from pydantic import JsonValue
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from novelty_harness.adjudication.batch_models import (
    RoleBatchAttemptV1,
    WireLedgerCheckpointV1,
    WireReservationV2,
)
from novelty_harness.adjudication.models import Phase7RunRecord, Phase7RunState
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.evidence.graph.phase7_batch_models import (
    Phase7WireReservationRow,
    RoleBatchAttemptRow,
    RoleBatchOutcomeRow,
    WireCheckpointPrefixRow,
    WireCheckpointRow,
)
from novelty_harness.evidence.graph.phase7_batch_store import (
    LoadView,
    batch_attempt_in_session,
    batch_outcome_in_session,
    batch_packet_in_session,
    batch_reservation_in_session,
    scope_columns,
)
from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from novelty_harness.runtime.wire_records import validate_wire_rows


def validate_wire_prefix_in_session(
    session: Session,
    load_view: LoadView,
    journal_id: str,
    journal_scope: str,
    rows: tuple[dict[str, JsonValue], ...],
    *,
    through_ordinal: int | None = None,
    frozen: bool = False,
) -> None:
    """``frozen`` only when re-verifying a frozen checkpoint: each attempt is then
    checked under its configuration's own registered method version."""
    validate_wire_rows(rows, category="model", journal_id=journal_id, journal_scope=journal_scope)
    expected: set[str] = set()
    for row in rows:
        if row.get("contract_kind") != "wire-reservation-v2":
            continue
        reservation = WireReservationV2.model_validate_json(canonical_json(row), strict=True)
        native_row = session.get(Phase7WireReservationRow, reservation.reservation_id)
        if native_row is None:
            raise Phase7AuthorityError("Wire accounting prefix has no pre-dispatch mirror")
        run, packet = batch_packet_in_session(session, load_view, native_row.run_id)
        attempt, _ = batch_attempt_in_session(
            session, run, packet, native_row.invocation_id, frozen=frozen
        )
        actual = batch_reservation_in_session(session, run, attempt, native_row.reservation_id)
        if canonical_json(actual) != canonical_json(row) or actual != reservation:
            raise Phase7AuthorityError("Wire accounting prefix conflicts with exact native mirror")
        expected.add(actual.reservation_id)
    query = select(Phase7WireReservationRow.reservation_id).where(
        Phase7WireReservationRow.journal_id == journal_id,
        Phase7WireReservationRow.journal_scope == journal_scope,
    )
    if through_ordinal is not None:
        query = query.where(Phase7WireReservationRow.ordinal <= through_ordinal)
    actual_ids = set(session.scalars(query))
    if actual_ids != expected:
        raise Phase7AuthorityError("Wire accounting has a native mirror outside its actual prefix")


class NativeBatchDispatchJournal:
    def __init__(self, engine: Engine, load_view: LoadView, run_id: str) -> None:
        self.engine, self.load_view, self.run_id = engine, load_view, run_id

    def _intent(
        self, session: Session, intent: ModelDispatchIntentV1, *, unused: bool
    ) -> tuple[Phase7RunRecord, RoleBatchAttemptV1]:
        run, packet = batch_packet_in_session(session, self.load_view, self.run_id)
        attempt, _ = batch_attempt_in_session(session, run, packet, intent.attempt.invocation_id)
        if intent.attempt != attempt:
            raise Phase7AuthorityError("Dispatch intent differs from native committed scope")
        if unused:
            if run.state != Phase7RunState.CASE_BUILT:
                raise Phase7AuthorityError("Dispatch requires an active first-pass run")
            reserved = session.scalar(
                select(Phase7WireReservationRow).where(
                    Phase7WireReservationRow.invocation_id == attempt.invocation_id
                )
            )
            completed = session.scalar(
                select(RoleBatchOutcomeRow).where(
                    RoleBatchOutcomeRow.invocation_id == attempt.invocation_id
                )
            )
            if reserved is not None or completed is not None:
                raise Phase7AuthorityError(
                    "Native invocation already reserved/dispatched or completed"
                )
        return run, attempt

    def verify_intent(self, intent: ModelDispatchIntentV1) -> None:
        with Session(self.engine) as session, session.begin():
            session.connection().exec_driver_sql("BEGIN")
            self._intent(session, intent, unused=True)

    def _prefix(
        self,
        session: Session,
        journal_id: str,
        journal_scope: str,
        rows: tuple[dict[str, JsonValue], ...],
    ) -> None:
        validate_wire_prefix_in_session(session, self.load_view, journal_id, journal_scope, rows)

    def verify_prefix(
        self, journal_id: str, journal_scope: str, rows: tuple[dict[str, JsonValue], ...]
    ) -> None:
        with Session(self.engine) as session, session.begin():
            session.connection().exec_driver_sql("BEGIN")
            self._prefix(session, journal_id, journal_scope, rows)

    def mirror_reservation(self, reservation: WireReservationV2) -> None:
        reservation = WireReservationV2.model_validate_json(
            reservation.model_dump_json(), strict=True
        )
        with Session(self.engine) as session, session.begin():
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            run, packet = batch_packet_in_session(session, self.load_view, self.run_id)
            attempt, _ = batch_attempt_in_session(session, run, packet, reservation.invocation_id)
            self._intent(session, ModelDispatchIntentV1.from_attempt(attempt), unused=True)
            if (
                reservation.configuration_id != attempt.configuration_id
                or scope_columns(reservation) != scope_columns(run)
                or reservation.reserved_at < attempt.created_at
            ):
                raise Phase7AuthorityError("Wire reservation differs from native intent scope")
            session.add(
                Phase7WireReservationRow(
                    **scope_columns(run),
                    reservation_id=reservation.reservation_id,
                    invocation_id=reservation.invocation_id,
                    configuration_id=reservation.configuration_id,
                    journal_id=reservation.journal_id,
                    journal_scope=reservation.journal_scope,
                    ordinal=reservation.attempt,
                    document_json=canonical_json(reservation),
                )
            )

    def reservation_for(self, intent: ModelDispatchIntentV1) -> WireReservationV2 | None:
        with Session(self.engine) as session, session.begin():
            session.connection().exec_driver_sql("BEGIN")
            run, attempt = self._intent(session, intent, unused=False)
            row = session.scalar(
                select(Phase7WireReservationRow).where(
                    Phase7WireReservationRow.invocation_id == attempt.invocation_id
                )
            )
            return (
                batch_reservation_in_session(session, run, attempt, row.reservation_id)
                if row
                else None
            )

    def checkpoint(
        self, journal_id: str, journal_scope: str, rows: tuple[dict[str, JsonValue], ...]
    ) -> WireLedgerCheckpointV1:
        # The caller holds the actual journal lock; never acquire that lock from SQL.
        with Session(self.engine) as session, session.begin():
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            run, packet = batch_packet_in_session(session, self.load_view, self.run_id)
            self._prefix(session, journal_id, journal_scope, rows)
            for attempt in session.scalars(
                select(RoleBatchAttemptRow).where(RoleBatchAttemptRow.run_id == self.run_id)
            ):
                outcome_row = session.scalar(
                    select(RoleBatchOutcomeRow).where(
                        RoleBatchOutcomeRow.invocation_id == attempt.invocation_id
                    )
                )
                if outcome_row is None:
                    raise Phase7AuthorityError(
                        "Cannot checkpoint an active/unobserved native outcome"
                    )
                outcome = batch_outcome_in_session(session, run, packet, attempt.invocation_id)
                if outcome.status == "UNKNOWN":
                    raise Phase7AuthorityError("Cannot checkpoint an unknown native outcome")
            prefix: list[JsonValue] = list(rows)
            value = WireLedgerCheckpointV1(
                assessment_id=run.assessment_id,
                assessment_context_id=run.assessment_context_id,
                phase6_snapshot_id=run.phase6_snapshot_id,
                run_id=run.run_id,
                journal_id=journal_id,
                journal_scope=journal_scope,
                rows=rows,
                reserved_count=len(rows),
                last_ordinal=len(rows),
                prefix_digest=canonical_hash(prefix),
            )
            value = value.model_copy(
                update={
                    "checkpoint_id": "wirecheckpoint_"
                    + canonical_hash(value.model_dump(mode="json", exclude={"checkpoint_id"}))
                }
            )
            existing = session.get(WireCheckpointRow, value.checkpoint_id)
            if existing is not None:
                persisted_rows = tuple(
                    session.scalars(
                        select(WireCheckpointPrefixRow)
                        .where(WireCheckpointPrefixRow.checkpoint_id == value.checkpoint_id)
                        .order_by(WireCheckpointPrefixRow.ordinal)
                    )
                )
                if (
                    existing.document_json != canonical_json(value)
                    or any(getattr(existing, k) != v for k, v in scope_columns(run).items())
                    or tuple(row.ordinal for row in persisted_rows)
                    != tuple(range(1, len(rows) + 1))
                    or tuple(row.document_json for row in persisted_rows)
                    != tuple(canonical_json(row) for row in rows)
                ):
                    raise Phase7AuthorityError("Wire checkpoint prefix metadata/content changed")
                return value
            session.add(
                WireCheckpointRow(
                    checkpoint_id=value.checkpoint_id,
                    **scope_columns(run),
                    document_json=canonical_json(value),
                )
            )
            session.flush()
            for index, row in enumerate(rows, 1):
                session.add(
                    WireCheckpointPrefixRow(
                        checkpoint_id=value.checkpoint_id,
                        ordinal=index,
                        document_json=canonical_json(row),
                    )
                )
            return value
