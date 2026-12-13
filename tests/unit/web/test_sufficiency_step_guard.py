"""ADR-056: on the reference profile, a sufficiency re-proposal may not change the
proposed state or any signal of the rejected first answer (legacy is unchanged)."""

import json
from copy import deepcopy

import pytest

from novelty_harness.intake.sufficiency import StructuralSufficiencyAnalyzer
from novelty_harness.runtime.semantic.reask import StepVerdictChanged
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import understanding_responses
from tests.unit.web.test_semantic_recovery import SequentialProvider


def answers(change):
    valid = understanding_responses()["assess_sufficiency"]
    invalid = deepcopy(valid)
    invalid["source_attributions"].append(deepcopy(invalid["source_attributions"][0]))
    retry = deepcopy(valid)
    change(retry)
    return [invalid, retry]


def flip_state(data):
    data["proposed_state"] = (
        "EXPLORATORY" if data["proposed_state"] != "EXPLORATORY" else "ASSESSABLE"
    )


def flip_signal(data):
    data["signals"]["mechanism_described"] = not data["signals"]["mechanism_described"]


def add_unknown(data):
    data["signals"]["critical_unknowns"] = [*data["signals"]["critical_unknowns"], "a new unknown"]


@pytest.mark.parametrize("change", [flip_state, flip_signal, add_unknown])
async def test_reference_guard_rejects_a_changed_sufficiency_judgment(tmp_path, change):
    provider = SequentialProvider(answers(change))
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(StepVerdictChanged):
        await StructuralSufficiencyAnalyzer(runner).analyze(make_fixture().idea)
    assert len(provider.requests) == 2
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert [r["native_category"] for r in rows] == [
        "DUPLICATE_SUFFICIENCY_ATTRIBUTION",
        "STEP_VERDICT_CHANGED",
    ]


async def test_reference_guard_accepts_an_unchanged_judgment(tmp_path):
    provider = SequentialProvider(answers(lambda data: None))
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await StructuralSufficiencyAnalyzer(runner).analyze(make_fixture().idea)
    assert len(provider.requests) == 2


async def test_legacy_runner_keeps_accepting_the_reproposal(tmp_path):
    provider = SequentialProvider(answers(flip_signal))
    await StructuralSufficiencyAnalyzer(
        AlphaSemanticRunner(provider, recovery_dir=tmp_path)
    ).analyze(make_fixture().idea)
    assert len(provider.requests) == 2
