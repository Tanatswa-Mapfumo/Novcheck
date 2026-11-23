"""Schema11: scoped parent attempts, wire mirrors and immutable item dependencies."""

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from novelty_harness.evidence.graph.phase7_models import Phase7FrozenManifestRow, Phase7RunRow
from novelty_harness.evidence.graph.sqlalchemy_models import Base

RUN_SCOPE_INDEX = Index(
    "uq_phase7_run_scope",
    Phase7RunRow.run_id,
    Phase7RunRow.context_id,
    Phase7RunRow.assessment_id,
    Phase7RunRow.snapshot_id,
    unique=True,
)
FROZEN_SCOPE_INDEX = Index(
    "uq_phase7_frozen_scope",
    Phase7FrozenManifestRow.adjudication_id,
    Phase7FrozenManifestRow.run_id,
    Phase7FrozenManifestRow.context_id,
    Phase7FrozenManifestRow.assessment_id,
    Phase7FrozenManifestRow.snapshot_id,
    unique=True,
)
SCOPE = ("run_id", "context_id", "assessment_id", "snapshot_id")


def scope_fk(table: str, *identity: str) -> ForeignKeyConstraint:
    names = (*identity, *SCOPE)
    return ForeignKeyConstraint(names, tuple(f"{table}.{name}" for name in names))


class ScopeColumns:
    run_id: Mapped[str] = mapped_column(String(512), nullable=False)
    context_id: Mapped[str] = mapped_column(String(512), nullable=False)
    assessment_id: Mapped[str] = mapped_column(String(512), nullable=False)
    snapshot_id: Mapped[str] = mapped_column(String(512), nullable=False)


class BatchScope(ScopeColumns):
    document_json: Mapped[str] = mapped_column(Text, nullable=False)


class RoleBatchConfigurationRow(BatchScope, Base):
    __tablename__ = "phase7_role_batch_configurations"
    __table_args__ = (UniqueConstraint("configuration_id", *SCOPE), scope_fk("phase7_runs"))
    configuration_id: Mapped[str] = mapped_column(String(512), primary_key=True)


class RoleBatchAttemptRow(BatchScope, Base):
    __tablename__ = "phase7_role_batch_attempts"
    __table_args__ = (
        UniqueConstraint("invocation_id", "configuration_id", *SCOPE),
        UniqueConstraint("invocation_id", *SCOPE),
        UniqueConstraint("configuration_id", "attempt_number"),
        scope_fk("phase7_role_batch_configurations", "configuration_id"),
    )
    invocation_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    configuration_id: Mapped[str] = mapped_column(String(512), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)


class Phase7WireReservationRow(BatchScope, Base):
    __tablename__ = "phase7_wire_reservations"
    __table_args__ = (
        UniqueConstraint("journal_id", "journal_scope", "ordinal"),
        UniqueConstraint("invocation_id"),
        UniqueConstraint("reservation_id", "invocation_id", "configuration_id", *SCOPE),
        UniqueConstraint("reservation_id", *SCOPE),
        scope_fk("phase7_role_batch_attempts", "invocation_id", "configuration_id"),
    )
    reservation_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    invocation_id: Mapped[str] = mapped_column(String(512), nullable=False)
    configuration_id: Mapped[str] = mapped_column(String(512), nullable=False)
    journal_id: Mapped[str] = mapped_column(String(512), nullable=False)
    journal_scope: Mapped[str] = mapped_column(String(512), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)


class RoleBatchOutcomeRow(BatchScope, Base):
    __tablename__ = "phase7_role_batch_attempt_outcomes"
    __table_args__ = (
        UniqueConstraint("invocation_id"),
        UniqueConstraint("outcome_id", "invocation_id", "configuration_id", *SCOPE),
        UniqueConstraint("outcome_id", *SCOPE),
        scope_fk("phase7_role_batch_attempts", "invocation_id", "configuration_id"),
        scope_fk("phase7_wire_reservations", "reservation_id", "invocation_id", "configuration_id"),
    )
    outcome_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    invocation_id: Mapped[str] = mapped_column(String(512), nullable=False)
    configuration_id: Mapped[str] = mapped_column(String(512), nullable=False)
    reservation_id: Mapped[str | None] = mapped_column(String(512), nullable=True)


class RoleBatchItemRow(BatchScope, Base):
    __tablename__ = "phase7_role_batch_items"
    __table_args__ = (
        UniqueConstraint("run_id", "role", "target_id"),
        UniqueConstraint("invocation_id", "item_index"),
        scope_fk(
            "phase7_role_batch_attempt_outcomes", "outcome_id", "invocation_id", "configuration_id"
        ),
        scope_fk("phase7_wire_reservations", "reservation_id", "invocation_id", "configuration_id"),
    )
    artifact_id: Mapped[str] = mapped_column(
        String(512), ForeignKey("phase7_artifacts.artifact_id"), primary_key=True
    )
    invocation_id: Mapped[str] = mapped_column(String(512), nullable=False)
    configuration_id: Mapped[str] = mapped_column(String(512), nullable=False)
    reservation_id: Mapped[str] = mapped_column(String(512), nullable=False)
    outcome_id: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(512), nullable=False)
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)


class WireCheckpointRow(BatchScope, Base):
    __tablename__ = "phase7_wire_checkpoints"
    __table_args__ = (UniqueConstraint("checkpoint_id", *SCOPE), scope_fk("phase7_runs"))
    checkpoint_id: Mapped[str] = mapped_column(String(512), primary_key=True)


class WireCheckpointPrefixRow(Base):
    __tablename__ = "phase7_wire_checkpoint_rows"
    checkpoint_id: Mapped[str] = mapped_column(
        String(512), ForeignKey("phase7_wire_checkpoints.checkpoint_id"), primary_key=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_json: Mapped[str] = mapped_column(Text, nullable=False)


class FrozenBatchDependencyRow(ScopeColumns, Base):
    __tablename__ = "phase7_frozen_batch_dependencies"
    __table_args__ = (
        CheckConstraint(
            "(configuration_id IS NOT NULL) + (invocation_id IS NOT NULL) + "
            "(outcome_id IS NOT NULL) + (reservation_id IS NOT NULL) + "
            "(checkpoint_id IS NOT NULL) = 1"
        ),
        scope_fk("phase7_frozen_manifests", "adjudication_id"),
        scope_fk("phase7_role_batch_configurations", "configuration_id"),
        scope_fk("phase7_role_batch_attempts", "invocation_id"),
        scope_fk("phase7_role_batch_attempt_outcomes", "outcome_id"),
        scope_fk("phase7_wire_reservations", "reservation_id"),
        scope_fk("phase7_wire_checkpoints", "checkpoint_id"),
    )
    adjudication_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    dependency_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    configuration_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    invocation_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    outcome_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    reservation_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    checkpoint_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
