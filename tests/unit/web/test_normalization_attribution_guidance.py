"""Exact normalization instructions preserve the native uncertainty boundary."""

import json
import re
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.intake.models import NormalizationDraft
from novelty_harness.intake.normalization import (
    FaithfulIdeaNormalizer,
    GroundingError,
    validate_extractive_grounding,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase2 import normalization_draft
from tests.unit.web.test_semantic_recovery import SequentialProvider

MATERIAL_FIELDS = {
    "problem",
    "target_users_or_context",
    "domains",
    "application_setting",
    "mechanism",
    "relationship_statements",
    "extracted_claims",
    "advantage_statements",
    "constraints",
    "user_supplied_evidence",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("request_index", [0, 1], ids=["initial", "native-recovery"])
async def test_normalizer_contract_names_material_boundary_and_preserves_unknowns(
    tmp_path, request_index
):
    text = "Sensor controls relay. Comparative reliability is unknown."
    unknown = "Comparative reliability is unknown."
    valid = normalization_draft(
        mechanism="Sensor controls relay.",
        explicit_unknowns=[unknown],
        source_attributions=[
            {"field_path": "mechanism", "supporting_excerpt": "Sensor controls relay."}
        ],
    )
    invalid = deepcopy(valid)
    invalid["source_attributions"].append(
        {"field_path": "explicit_unknowns.0", "supporting_excerpt": unknown}
    )
    preserved = deepcopy(invalid)
    provider = SequentialProvider([invalid, valid])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path)
    request = AssessmentRequest(
        idea_id="idea_uncertainty", input_text=text, as_of=date(2026, 11, 20)
    )
    result = await FaithfulIdeaNormalizer(runner).normalize_result(request)
    assert result.explicit_unknowns == (unknown,) and unknown in result.cir.unknowns
    assert invalid == preserved
    assert len(provider.requests) == 2
    rejected = [b for b in provider.requests[1]["context"] if b.label == "alpha_rejected_proposal"]
    assert len(rejected) == 1 and not rejected[0].trusted_instruction
    assert json.loads(rejected[0].text) == invalid
    rows = [
        json.loads(line) for line in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 1 and rows[0]["native_category"] == "EXACT_ATTRIBUTION_REQUIRED"
    trusted = "\n".join(
        b.text for b in provider.requests[request_index]["context"] if b.trusted_instruction
    )
    assert all(field in trusted for field in MATERIAL_FIELDS)
    assert re.search(r"Do not add attributions for.*explicit_unknowns.*ambiguities", trusted, re.S)
    assert "supporting_excerpt" in trusted and "character-for-character" in trusted
    assert "preserve" in trusted.lower() and "unknown" in trusted


def test_untouched_live_novcheck_extra_unknown_attributions_still_fail_native_gate():
    path = Path(__file__).parents[2] / "fixtures/alpha_novcheck_normalization_recording.json"
    record = json.loads(path.read_text())
    draft = NormalizationDraft.model_validate(record["normalization"])
    assert {
        a.field_path
        for a in draft.source_attributions
        if a.field_path.startswith("explicit_unknowns.")
    } == {"explicit_unknowns.0", "explicit_unknowns.1"}
    with pytest.raises(GroundingError, match="^material field attributions must match exactly$"):
        validate_extractive_grounding(draft, record["input"])


@pytest.mark.asyncio
async def test_unrelated_task_does_not_acquire_normalization_contract(tmp_path):
    provider = SequentialProvider([normalization_draft()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path)
    instruction = "Unrelated operation."
    await runner.run(
        SemanticTaskSpec("unrelated", "unrelated-v1", NormalizationDraft),
        instruction,
        [ContextBlock(label="data", text="untrusted input")],
    )
    trusted = [b.text for b in provider.requests[0]["context"] if b.trusted_instruction]
    assert len(trusted) == 1 and trusted[0].startswith(instruction)
    assert "Native validation contract:" not in trusted[0]
    assert "explicit_unknowns" not in trusted[0]
