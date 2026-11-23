"""Versioned batch data never supplies model-written execution authority."""

import importlib
import importlib.util

import pytest

from novelty_harness.adjudication.models import Phase7Artifact, SemanticExecutionRecord
from novelty_harness.runtime.tracing.hashing import canonical_json


def batch_models():
    name = "novelty_harness.adjudication.batch_models"
    assert importlib.util.find_spec(name) is not None, "versioned batch contracts are missing"
    return importlib.import_module(name)


@pytest.mark.parametrize("role", ["PROSECUTION", "DEFENSE"])
def test_model_batch_schema_contains_only_existing_role_cases(role):
    models = batch_models()
    output = (
        models.BatchProsecutionResponseV1
        if role == "PROSECUTION"
        else models.BatchDefenseResponseV1
    )
    assert output.model_validate({"items": ()}).items == ()
    with pytest.raises(ValueError):
        output.model_validate({"items": (), "execution": {"invocation_id": "invented"}})


def test_explicit_artifact_reader_preserves_legacy_bytes_and_rejects_unknown_version():
    models = batch_models()
    legacy = Phase7Artifact(
        assessment_id="asm_one",
        assessment_context_id="ctx_one",
        phase6_snapshot_id="snap_one",
        target_id="mcu_one",
        artifact_id="artifact_one",
        run_id="run_one",
        kind="TEST",
        document_json="{}",
    )
    before = canonical_json(legacy)
    assert type(models.parse_phase7_artifact(before)) is Phase7Artifact
    assert canonical_json(models.parse_phase7_artifact(before)) == before
    assert "configuration_id" in SemanticExecutionRecord.model_fields
    assert "batch_configuration_id" not in SemanticExecutionRecord.model_fields
    with pytest.raises(ValueError, match="version|contract|kind"):
        models.parse_phase7_artifact(before.replace("phase7-artifact-v2", "phase7-artifact-v99"))


def test_child_execution_has_exact_parent_and_item_identity_without_payload_duplication():
    models = batch_models()
    value = models.RoleBatchItemExecutionV1(
        configuration_id="config_one",
        invocation_id="invoke_one",
        reservation_id="reserve_one",
        outcome_id="outcome_one",
        target_id="mcu_one",
        item_index=0,
        item_hash="1" * 64,
        response_hash="2" * 64,
        packet_digest="3" * 64,
    )
    assert value.item_index == 0
    assert "response" not in value.model_dump()
    with pytest.raises(ValueError):
        models.RoleBatchItemExecutionV1.model_validate(
            {**value.model_dump(), "response": {"items": []}}
        )
    with pytest.raises(ValueError):
        value.item_index = 1
