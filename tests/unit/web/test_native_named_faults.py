"""ADR-074: decomposition and normalization re-asks name the items at fault.

Reference profile only (``step_guards=True``). Schema paths, positions and fixed
phrases only; the first request and the legacy profile's re-ask are unchanged.
"""

import json
from copy import deepcopy

import pytest

from novelty_harness.intake.excerpt_faults import EXCERPT_REASONS
from novelty_harness.intake.models import NormalizationDraft
from novelty_harness.intake.normalization import GroundingError, validate_extractive_grounding
from novelty_harness.intake.normalization_faults import normalization_faults
from novelty_harness.mcu.decomposition import validate_decomposition
from novelty_harness.mcu.decomposition_faults import decomposition_faults
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import understanding_responses
from tests.unit.web.test_semantic_recovery import SequentialProvider

DECOMPOSE_MESSAGES = (
    "candidate support absent from original",
    "unsupported material MCU field",
    "unsupported feature concept",
    "relationship predicate lacks input support",
    "unsupported combination",
    "combination relationship predicate lacks input support",
    "duplicate MCU IDs",
    "duplicate or colliding combination IDs",
    "duplicate feature IDs",
    "dangling feature relationship",
    "duplicate relationship",
    "dangling combination member",
    "dangling combination relationship",
)
ORIGINAL = make_fixture().idea.original_input


def decomposition(change=None):
    data = deepcopy(understanding_responses()["decompose_a"])
    if change is not None:
        change(data)
    return data


def rejection(data):
    with pytest.raises(ValueError) as caught:
        validate_decomposition(MCUDecomposition.model_validate(data), ORIGINAL)
    return str(caught.value)


def faults(message, data):
    return decomposition_faults(message, MCUDecomposition.model_validate(data), ORIGINAL)


def test_a_valid_decomposition_blames_nothing():
    data = decomposition()
    validate_decomposition(MCUDecomposition.model_validate(data), ORIGINAL)
    for message in DECOMPOSE_MESSAGES:
        assert faults(message, data) == ()


def set_mechanism(data):
    data["candidates"][1]["mcu"]["mechanism"] = "an invented mechanism"


def set_feature(data):
    data["candidates"][0]["mcu"]["features"][1]["concept"] = "invented feature"


def splice(data):
    data["candidates"][1]["source_support"] = ["A temperature sensor reduces operator checks."]


def relation(data):
    data["candidates"][0]["mcu"]["relationships"][0]["relation"] = "INVENTS"


def duplicate_id(data):
    data["candidates"][1]["mcu"]["mcu_id"] = data["candidates"][0]["mcu"]["mcu_id"]


@pytest.mark.parametrize(
    ("change", "message", "expected"),
    [
        (
            set_mechanism,
            "unsupported material MCU field",
            "candidates[1].mcu.mechanism: not copied exactly inside any of the candidate's "
            "source_support excerpts",
        ),
        (
            set_feature,
            "unsupported feature concept",
            "candidates[0].mcu.features[1].concept: does not occur in any of the candidate's "
            "source_support excerpts",
        ),
        (
            splice,
            "candidate support absent from original",
            "candidates[1].source_support[0]: " + EXCERPT_REASONS["NOT_COPIED"],
        ),
        (
            relation,
            "relationship predicate lacks input support",
            "candidates[0].mcu.relationships[0]: its relation words do not appear, as written "
            "or with an -s, -ed or -ing ending, in an excerpt that contains both of its "
            "endpoints",
        ),
    ],
)
def test_each_rule_names_its_item(change, message, expected):
    data = decomposition(change)
    assert rejection(data) == message
    assert faults(message, data) == (expected,)


def test_graph_rule_names_both_duplicates():
    data = decomposition(duplicate_id)
    message = rejection(data)
    assert message == "duplicate MCU IDs"
    assert faults(message, data) == (
        "candidates[0].mcu.mcu_id: repeats another candidate's",
        "candidates[1].mcu.mcu_id: repeats another candidate's",
    )


async def run_decompose(tmp_path, invalid, *, step_guards):
    provider = SequentialProvider([invalid, decomposition()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=step_guards)
    await runner.run(
        SemanticTaskSpec("decompose_a", "decomposition-a-v1", MCUDecomposition),
        "Use verbatim supported material.",
        [ContextBlock(label="canonical_idea", text=make_fixture().idea.model_dump_json())],
    )
    return [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]


@pytest.mark.asyncio
async def test_reference_reask_names_the_field_without_model_text(tmp_path):
    first, retry = await run_decompose(tmp_path, decomposition(set_mechanism), step_guards=True)
    assert "Items at fault" not in first
    assert "Items at fault: candidates[1].mcu.mechanism: not copied exactly" in retry
    assert "an invented mechanism" not in retry
    for candidate in decomposition()["candidates"]:
        assert candidate["mcu"]["mcu_id"] not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_legacy_profile_reask_is_unchanged(tmp_path):
    _, retry = await run_decompose(tmp_path, decomposition(set_mechanism), step_guards=False)
    assert "Items at fault" not in retry


@pytest.mark.asyncio
async def test_a_failing_detail_keeps_the_fixed_note(tmp_path, monkeypatch):
    from novelty_harness.web import semantic

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(semantic, "decomposition_faults", broken)
    _, retry = await run_decompose(tmp_path, decomposition(set_mechanism), step_guards=True)
    assert "MATERIAL_MCU_NOT_IN_SUPPORT" in retry and "Items at fault" not in retry


# --- normalization ---


def draft(change=None):
    data = deepcopy(understanding_responses()["normalize_idea"])
    if change is not None:
        change(data)
    return data


def grounding(data, original=make_fixture().request.input_text):
    with pytest.raises(GroundingError) as caught:
        validate_extractive_grounding(NormalizationDraft.model_validate(data), original)
    return str(caught.value)


def test_a_valid_draft_blames_nothing():
    data = draft()
    original = make_fixture().request.input_text
    validate_extractive_grounding(NormalizationDraft.model_validate(data), original)
    model = NormalizationDraft.model_validate(data)
    assert (
        normalization_faults("material field attributions must match exactly", model, original)
        == ()
    )


def test_missing_and_extra_attributions_are_named():
    original = make_fixture().request.input_text

    def change(data):
        dropped = data["source_attributions"].pop(0)
        data["source_attributions"].append({**dropped, "field_path": "explicit_unknowns.0"})

    data = draft(change)
    message = grounding(data)
    assert message == "material field attributions must match exactly"
    path = draft()["source_attributions"][0]["field_path"]
    found = normalization_faults(message, NormalizationDraft.model_validate(data), original)
    last = len(data["source_attributions"]) - 1
    assert found == (
        f"{path}: has no source_attributions entry",
        f"source_attributions[{last}]: its field_path is not a populated material value path",
    )


def test_unequal_excerpt_is_named_by_path():
    original = make_fixture().request.input_text

    def change(data):
        data["source_attributions"][0]["supporting_excerpt"] += " extra"

    data = draft(change)
    message = grounding(data)
    path = data["source_attributions"][0]["field_path"]
    assert message == f"unsupported material field: {path}"
    found = normalization_faults(message, NormalizationDraft.model_validate(data), original)
    assert found == (f"{path}: its supporting_excerpt is not equal to the value",)


@pytest.mark.asyncio
async def test_reference_normalization_reask_names_the_path(tmp_path):
    def change(data):
        data["source_attributions"][0]["supporting_excerpt"] += " extra"

    provider = SequentialProvider([draft(change), draft()])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await runner.run(
        SemanticTaskSpec("normalize_idea", "normalization-v1", NormalizationDraft),
        "Extract verbatim fields.",
        [ContextBlock(label="original_input", text=make_fixture().request.input_text)],
    )
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    path = draft()["source_attributions"][0]["field_path"]
    assert f"Items at fault: {path}: its supporting_excerpt is not equal to the value." in retry
    assert json.loads((tmp_path / "recovery-attempts.jsonl").read_text().splitlines()[0])


@pytest.mark.asyncio
async def test_legacy_retry_bytes_equal_the_reference_retry_without_detail(tmp_path, monkeypatch):
    from novelty_harness.web import semantic

    _, legacy = await run_decompose(tmp_path / "a", decomposition(set_mechanism), step_guards=False)
    monkeypatch.setattr(semantic, "_native_detail", lambda *_args: "")
    _, plain = await run_decompose(tmp_path / "b", decomposition(set_mechanism), step_guards=True)
    assert legacy == plain


def test_duplicate_attribution_and_value_not_in_input_are_named():
    original = make_fixture().request.input_text

    def duplicate(data):
        data["source_attributions"].append(dict(data["source_attributions"][0]))

    data = draft(duplicate)
    message = grounding(data)
    assert message == "material field attributions must match exactly"
    last = len(data["source_attributions"]) - 1
    found = normalization_faults(message, NormalizationDraft.model_validate(data), original)
    assert found == (
        "source_attributions[0]: repeats another entry's field_path",
        f"source_attributions[{last}]: repeats another entry's field_path",
    )

    def invent(data):
        path = data["source_attributions"][0]["field_path"]
        key, _, index = path.partition(".")
        value = "an invented value"
        if index:
            data[key][int(index)] = value
        else:
            data[key] = value
        data["source_attributions"][0]["supporting_excerpt"] = value

    data = draft(invent)
    message = grounding(data)
    path = data["source_attributions"][0]["field_path"]
    assert message == f"unsupported material field: {path}"
    assert normalization_faults(message, NormalizationDraft.model_validate(data), original) == (
        f"{path}: the value is not copied exactly from original_input",
    )
