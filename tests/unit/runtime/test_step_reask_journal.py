"""ADR-056: step re-ask journal rows carry identifiers and constants only."""

import json

import pytest

from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase3 import applicability_response
from tests.fixtures.step_reask import QueuedLLM


def missing_row():
    data = applicability_response()
    data["assessments"].pop()
    data["assessments"][0]["rationale"] = "SECRET-IDEA-TEXT"
    return data


async def test_each_noted_rejection_is_appended_at_once_without_raw_text(tmp_path):
    path = tmp_path / "step-recoveries.jsonl"
    provider = QueuedLLM(
        {"assess_families": applicability_response()},
        {"assess_families": [missing_row(), missing_row()]},
    )
    fixture = make_fixture()
    with pytest.raises(ValueError):
        await EvidenceFamilyApplicabilityAssessor(
            SemanticRunner(provider), reask=reask.StepReask(path)
        ).assess(idea=fixture.idea, mcus=fixture.graph.mcus)
    text = path.read_text()
    assert "SECRET-IDEA-TEXT" not in text and fixture.idea.original_input not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert [(r["policy"], r["task"], r["attempt"], r["will_retry"]) for r in rows] == [
        (reask.STEP_POLICY, "assess_families", 1, True),
        (reask.STEP_POLICY, "assess_families", 2, False),
    ]
    assert {r["category"] for r in rows} == {"FAMILY_MATRIX"}
    assert {r["message"] for r in rows} == {
        "applicability must assess all families exactly once per known MCU"
    }
