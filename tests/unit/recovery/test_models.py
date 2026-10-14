from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from novelty_harness.domain.enums import AssessmentStage, AssessmentStatus
from novelty_harness.robustness.models import ArtifactReference, ScopeBinding
from novelty_harness.runtime.budgets.controller import BudgetUsage
from novelty_harness.runtime.recovery.models import ResumeCheckpoint


def checkpoint_fields():
    return dict(
        checkpoint_id="checkpoint1",
        scope=ScopeBinding(
            assessment_id="a",
            attempt_id="try1",
            context_id="c",
            snapshot_id="s",
            target_ids=("t",),
            dependency_digest="a" * 64,
        ),
        stage=AssessmentStage.ROBUSTNESS_REVIEW,
        operation_id="operation1",
        parent_checkpoint_id=None,
        contract_version="recovery-v1",
        policy_version="policy-v1",
        source_digest="a" * 64,
        evidence_digest="b" * 64,
        context_digest="c" * 64,
        committed_artifacts=(ArtifactReference(artifact_id="artifact1", digest="d" * 64),),
        known_usage=BudgetUsage(provider_calls=1),
        unknown_call_ids=("call2",),
        pending_trace_delivery_ids=("trace1",),
        pending_export_delivery_ids=(),
        terminal_state=None,
        recorded_at=datetime(2026, 10, 14, tzinfo=UTC),
    )


def test_checkpoint_rejects_self_parent_after_valid_control():
    fields = checkpoint_fields()
    valid = ResumeCheckpoint(**fields)
    assert valid.known_usage.provider_calls == 1
    assert valid.unknown_call_ids == ("call2",)
    fields["parent_checkpoint_id"] = "checkpoint1"
    with pytest.raises(ValidationError, match="checkpoint cannot be its own parent"):
        ResumeCheckpoint(**fields)


@pytest.mark.parametrize(
    "field", ["committed_artifacts", "unknown_call_ids", "pending_trace_delivery_ids"]
)
def test_checkpoint_rejects_duplicate_locators(field):
    fields = checkpoint_fields()
    fields[field] = fields[field] * 2
    with pytest.raises(ValidationError, match="unique"):
        ResumeCheckpoint(**fields)


@pytest.mark.parametrize("value", [AssessmentStatus.ACTIVE, AssessmentStatus.PARTIAL, "imaginary"])
def test_checkpoint_terminal_state_cannot_claim_active_or_unknown(value):
    fields = checkpoint_fields()
    fields["terminal_state"] = value
    with pytest.raises(ValidationError):
        ResumeCheckpoint(**fields)


def test_checkpoint_utc_and_frozen_unknown_exposure_remains_separate():
    fields = checkpoint_fields()
    fields["recorded_at"] = datetime(2026, 10, 14, 2, tzinfo=UTC).astimezone(
        __import__("datetime").timezone(timedelta(hours=2))
    )
    record = ResumeCheckpoint(**fields)
    assert record.recorded_at == datetime(2026, 10, 14, 2, tzinfo=UTC)
    assert record.recorded_at.utcoffset() == timedelta(0)
    with pytest.raises(ValidationError):
        record.known_usage.provider_calls = 99
    with pytest.raises(ValidationError):
        record.operation_id = "changed"
    fields["recorded_at"] = datetime(2026, 10, 14)
    with pytest.raises(ValidationError, match="timezone-aware"):
        ResumeCheckpoint(**fields)


@pytest.mark.parametrize("amount", [-1, float("nan"), float("inf")])
def test_checkpoint_rejects_invalid_observed_budget(amount):
    fields = checkpoint_fields()
    fields["known_usage"] = {"elapsed_seconds": amount}
    with pytest.raises(ValidationError):
        ResumeCheckpoint(**fields)


def test_checkpoint_revalidates_immutable_copied_budget_after_valid_control():
    fields = checkpoint_fields()
    assert ResumeCheckpoint(**fields).known_usage.provider_calls == 1
    fields["known_usage"] = fields["known_usage"].model_copy(
        update={"elapsed_seconds": float("nan")}
    )
    with pytest.raises(ValidationError):
        ResumeCheckpoint(**fields)
