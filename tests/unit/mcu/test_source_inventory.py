"""Actual source scope and preservation controls for reference reconciliation."""

import hashlib
from pathlib import Path

import pytest

from novelty_harness.mcu.critic import validate_criticism
from novelty_harness.mcu.decomposition import validate_decomposition


def test_saved_case_fixture_preserves_original_critic_failures():
    fixture = Path(__file__).parents[2] / "fixtures/alpha_harness_reference_recording.json"
    assert fixture.is_file(), "The source-bound saved harness fixture must be preserved"
    from tests.fixtures.reference_batch import load_saved_harness_case

    case = load_saved_harness_case()
    assert hashlib.sha256(case.input_text.encode()).hexdigest() == (
        "f7aaf733e0f6bb1ba97debfe506853059df28737f862696086dab42271dad0fd"
    )
    assert case.cir.original_input == case.input_text.rstrip("\n")
    assert (len(case.left.candidates), len(case.left.combinations)) == (29, 8)
    assert (len(case.right.candidates), len(case.right.combinations)) == (21, 6)
    validate_decomposition(case.left, case.input_text)
    validate_decomposition(case.right, case.input_text)
    assert any(
        feature.concept == "comparative improvement"
        for candidate in case.right.candidates
        for feature in candidate.mcu.features
    )
    expected = (
        "meaningful combination relationship lost during reconciliation",
        "reconciliation loses material statement or qualifier",
        "reconciliation loses supported feature",
    )
    assert len(case.legacy_proposals) == 3
    for proposal, failure in zip(case.legacy_proposals, expected, strict=True):
        with pytest.raises(ValueError) as error:
            validate_criticism(proposal, case.cir, case.left, case.right)
        assert str(error.value) == failure
    assert set(case.provenance_sha256) == {
        "input",
        "normalization",
        "decomposition_a",
        "decomposition_b",
        "model_results",
    }
