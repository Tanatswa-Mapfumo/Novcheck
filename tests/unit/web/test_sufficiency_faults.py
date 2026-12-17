"""ADR-075 rank 9: the sufficiency re-ask names repeated attributions (reference only)."""

from copy import deepcopy

import pytest

from novelty_harness.intake.sufficiency import StructuralSufficiencyAnalyzer, SufficiencyReasoning
from novelty_harness.intake.sufficiency_faults import DUPLICATE, RULE, sufficiency_faults
from novelty_harness.runtime.semantic.fault_text import describe
from novelty_harness.web import semantic as module
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import understanding_responses
from tests.unit.web.test_semantic_recovery import SequentialProvider


def valid():
    return understanding_responses()["assess_sufficiency"]


def repeated():
    data = deepcopy(valid())
    data["source_attributions"].append(deepcopy(data["source_attributions"][0]))
    return data


def text(request):
    return "\n".join(b.text for b in request["context"] if b.trusted_instruction)


def test_the_message_is_the_noted_one_and_only_repeats_are_named():
    assert DUPLICATE in module._SUFFICIENCY_NOTES  # pyright: ignore[reportPrivateUsage]
    data = repeated()
    n = len(data["source_attributions"]) - 1
    reasoning = SufficiencyReasoning.model_validate(data)
    assert sufficiency_faults(DUPLICATE, reasoning) == (
        f"source_attributions[{n}]: repeats the field_path of source_attributions[0]",
    )
    assert sufficiency_faults(DUPLICATE, SufficiencyReasoning.model_validate(valid())) == ()
    assert sufficiency_faults("other", reasoning) == ()


@pytest.mark.parametrize("guards", [True, False])
async def test_the_reask_names_the_repeat_in_the_reference_profile_only(tmp_path, guards):
    data = repeated()
    n = len(data["source_attributions"]) - 1
    provider = SequentialProvider([data, valid()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=guards)
    await StructuralSufficiencyAnalyzer(runner).analyze(make_fixture().idea)
    item = f"source_attributions[{n}]: repeats the field_path of source_attributions[0]"
    retry = text(provider.requests[1])
    assert (describe((item,), RULE) in retry) is guards
    assert "Items at fault" not in text(provider.requests[0])
    excerpt = data["source_attributions"][0]["supporting_excerpt"]
    assert excerpt not in retry.split("Native rejection category")[1]


async def test_a_raising_locator_keeps_the_fixed_note(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("locator failed")

    monkeypatch.setattr(module, "sufficiency_faults", boom)
    provider = SequentialProvider([repeated(), valid()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await StructuralSufficiencyAnalyzer(runner).analyze(make_fixture().idea)
    retry = text(provider.requests[1])
    assert module._SUFFICIENCY_NOTES[DUPLICATE][1] in retry  # pyright: ignore[reportPrivateUsage]
    assert "Items at fault" not in retry


async def test_first_request_and_legacy_retry_bytes_are_unchanged(tmp_path, monkeypatch):
    def run(guards, path):
        provider = SequentialProvider([repeated(), valid()])
        runner = AlphaSemanticRunner(provider, recovery_dir=path, step_guards=guards)
        return provider, StructuralSufficiencyAnalyzer(runner).analyze(make_fixture().idea)

    named, job = run(True, tmp_path / "a")
    await job
    legacy, job = run(False, tmp_path / "b")
    await job
    monkeypatch.setattr(module, "_native_detail", lambda *args: "")
    plain, job = run(True, tmp_path / "c")
    await job
    assert text(named.requests[0]) == text(plain.requests[0])
    # Legacy retry equals the reference retry without the named items.
    assert text(legacy.requests[1]) == text(plain.requests[1])
    assert "Items at fault" in text(named.requests[1])
