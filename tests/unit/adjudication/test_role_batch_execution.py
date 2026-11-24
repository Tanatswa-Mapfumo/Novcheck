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


def frozen_api():
    name = "novelty_harness.adjudication.batch_frozen"
    assert importlib.util.find_spec(name) is not None, "versioned batch frozen reader missing"
    return importlib.import_module(name)


def test_versioned_frozen_reader_preserves_old_document_without_upgrading():
    m = frozen_api()
    from novelty_harness.domain.enums import VerdictState
    from tests.unit.adjudication.test_frozen import _frozen, target

    legacy = _frozen((target("mcu_old", VerdictState.UNASSESSABLE),))
    document = canonical_json(legacy)
    assert type(m.parse_frozen_adjudication(document)) is type(legacy)
    assert canonical_json(m.parse_frozen_adjudication(document)) == document
    with pytest.raises(ValueError):
        m.parse_frozen_adjudication(
            document.replace("phase7-frozen-adjudication-v1", "phase7-frozen-adjudication-v99")
        )


def test_new_frozen_shape_pins_exact_parent_sets_and_cannot_be_read_as_legacy():
    m = frozen_api()
    from novelty_harness.adjudication.frozen import FrozenAdjudication
    from novelty_harness.domain.enums import VerdictState
    from tests.unit.adjudication.test_frozen import _frozen, target

    legacy = _frozen((target("mcu_new", VerdictState.UNASSESSABLE),))
    value = {
        **legacy.model_dump(mode="json"),
        "contract_kind": "phase7-frozen-adjudication-v2",
        "method_version": "phase7-adjudication-v2",
        "batch_configuration_ids": ["config_one"],
        "batch_attempt_ids": ["attempt_one"],
        "batch_outcome_ids": ["outcome_one"],
        "wire_reservation_ids": ["reservation_one"],
        "wire_ledger_checkpoint_id": "checkpoint_one",
    }
    frozen = m.FrozenAdjudicationV2.model_validate(value)
    assert type(m.parse_frozen_adjudication(canonical_json(frozen))) is m.FrozenAdjudicationV2
    with pytest.raises(ValueError):
        FrozenAdjudication.model_validate_json(canonical_json(frozen))
    with pytest.raises(ValueError):
        m.FrozenAdjudicationV2.model_validate(
            {**value, "batch_attempt_ids": ["attempt_one", "attempt_one"]}
        )
    with pytest.raises(ValueError):
        m.FrozenAdjudicationV2.model_validate({**value, "wire_reservation_ids": []})
