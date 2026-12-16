"""ADR-075 rank 6: the alignment re-ask names the mappings at fault (run 6 replay)."""

import pytest

from novelty_harness.mcu.alignment import AlignmentProposal, align_decompositions, candidate_pairs
from novelty_harness.mcu.alignment_faults import MESSAGE, RULE, alignment_faults
from novelty_harness.runtime.semantic.fault_text import describe
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_alignment_prompt_v2 import EQUIVALENT_PAIR, decompositions, live_answer
from tests.unit.web.test_semantic_recovery import SequentialProvider

SETTLED = (
    "its pair is already settled by the deterministic alignment and is not in unresolved_pairs"
)


def faults(answer):
    proposal = AlignmentProposal.model_validate(answer)
    return alignment_faults(MESSAGE, proposal, candidate_pairs(*decompositions()))


def test_run_6_answer_names_only_the_settled_pair():
    answer = live_answer()
    keys = [(m["left_mcu_id"], m["right_mcu_id"]) for m in answer["mappings"]]
    k = keys.index(EQUIVALENT_PAIR)
    assert faults(answer) == (f"mappings[{k}]: {SETTLED}",)


def test_unknown_and_repeated_pairs_are_named():
    answer = live_answer()
    answer["mappings"] = [
        m for m in answer["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    assert answer["mappings"], "run 6 has an unresolved mapping to repeat"
    first = answer["mappings"][0]
    answer["mappings"].append(dict(first))
    answer["mappings"].append({**first, "left_mcu_id": "mcu_nowhere"})
    n = len(answer["mappings"])
    assert faults(answer) == (
        f"mappings[{n - 2}]: repeats the pair of mappings[0]",
        f"mappings[{n - 1}]: its pair is not in unresolved_pairs",
    )
    assert not any("mcu_nowhere" in item for item in faults(answer))


def test_copies_with_different_feature_pairs_are_all_named():
    from novelty_harness.web.semantic import _alignment_kept  # pyright: ignore[reportPrivateUsage]

    answer = live_answer()
    answer["mappings"] = [
        m for m in answer["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    first = answer["mappings"][0]
    assert first["feature_pairs"], "run 6's mapping has feature pairs"
    other = {**first, "feature_pairs": first["feature_pairs"][:-1] or []}
    other["feature_pairs"] = [{**first["feature_pairs"][0], "right_feature_id": "feat_other"}]
    answer["mappings"].append(other)
    n = len(answer["mappings"])
    reason = "repeats a pair whose copies give different feature_pairs; remove every copy of it"
    assert faults(answer) == (f"mappings[0]: {reason}", f"mappings[{n - 1}]: {reason}")
    rejected = AlignmentProposal.model_validate(answer)
    dropped = dict(answer, mappings=answer["mappings"][1:-1])
    kept_first = dict(answer, mappings=answer["mappings"][:-1])
    assert _alignment_kept(rejected, AlignmentProposal.model_validate(dropped))
    assert not _alignment_kept(rejected, AlignmentProposal.model_validate(kept_first))


def test_a_valid_answer_blames_nothing():
    answer = live_answer()
    answer["mappings"] = [
        m for m in answer["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    assert faults(answer) == ()
    assert (
        alignment_faults("another message", AlignmentProposal.model_validate(live_answer()), [])
        == ()
    )


@pytest.mark.asyncio
async def test_run_6_reask_names_the_settled_mapping(tmp_path):
    bad = live_answer()
    good = live_answer()
    good["mappings"] = [
        m for m in good["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    provider = SequentialProvider([bad, good])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await align_decompositions(*decompositions(), runner=runner)
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    first = "\n".join(b.text for b in provider.requests[0]["context"] if b.trusted_instruction)
    assert "Items at fault" not in first
    keys = [(m["left_mcu_id"], m["right_mcu_id"]) for m in bad["mappings"]]
    expected = describe((f"mappings[{keys.index(EQUIVALENT_PAIR)}]: {SETTLED}",), RULE)
    assert expected in retry
    assert "mcu_only_indoors" not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_a_raising_locator_keeps_the_fixed_note(tmp_path, monkeypatch):
    from novelty_harness.web import semantic

    def boom(*args, **kwargs):
        raise RuntimeError("locator failed")

    monkeypatch.setattr(semantic, "alignment_faults", boom)
    bad = live_answer()
    good = live_answer()
    good["mappings"] = [
        m for m in good["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    provider = SequentialProvider([bad, good])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await align_decompositions(*decompositions(), runner=runner)
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    assert "Native rejection category" in retry and "Items at fault" not in retry


@pytest.mark.asyncio
async def test_legacy_profile_does_not_reask_alignment(tmp_path):
    provider = SequentialProvider([live_answer()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=False)
    with pytest.raises(ValueError, match="invalid semantic alignment references"):
        await align_decompositions(*decompositions(), runner=runner)
    assert len(provider.requests) == 1


@pytest.mark.asyncio
async def test_first_request_bytes_are_unchanged(tmp_path, monkeypatch):
    from novelty_harness.web import semantic

    async def run(path):
        bad = live_answer()
        good = live_answer()
        good["mappings"] = [
            m for m in good["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
        ]
        provider = SequentialProvider([bad, good])
        runner = AlphaSemanticRunner(provider, recovery_dir=path, step_guards=True)
        await align_decompositions(*decompositions(), runner=runner)
        return provider

    def text(request):
        return "\n".join(b.text for b in request["context"] if b.trusted_instruction)

    named = await run(tmp_path / "a")
    monkeypatch.setattr(semantic, "_native_detail", lambda *args: "")
    plain = await run(tmp_path / "b")
    assert text(named.requests[0]) == text(plain.requests[0])
    bad = live_answer()
    keys = [(m["left_mcu_id"], m["right_mcu_id"]) for m in bad["mappings"]]
    named_items = describe((f"mappings[{keys.index(EQUIVALENT_PAIR)}]: {SETTLED}",), RULE)
    assert named_items in text(named.requests[1])
    assert text(named.requests[1]).replace(named_items, "") == text(plain.requests[1])
