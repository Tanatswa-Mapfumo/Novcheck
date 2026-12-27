"""ADR-114: a framing candidate gets one named re-ask on a part-scope decomposition only."""

import json
from typing import Any, cast

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_reference_plan_faults import FIXTURES
from tests.unit.web.test_semantic_recovery import SequentialProvider

ROOT = FIXTURES / "live_smoke_04"


def idea() -> CanonicalIdeaRepresentation:
    return CanonicalIdeaRepresentation.model_validate_json((ROOT / "cir.json").read_text())


def answer(version: str, *, trimmed: bool) -> dict[str, object]:
    data = json.loads((ROOT / "mcu_candidates_A.json").read_text())
    data["prompt_version"] = version
    if trimmed:
        removed = {c["mcu"]["mcu_id"] for c in data["candidates"][3:5]}
        data["candidates"] = data["candidates"][:3]
        data["combinations"] = [
            c for c in data["combinations"] if not removed & set(c["combination"]["member_ids"])
        ]
    return data


async def run(tmp_path, version: str, answers: list[dict[str, object]]):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_a", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    texts = [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]
    return result, texts


@pytest.mark.asyncio
async def test_framing_candidates_are_named_and_the_trimmed_answer_is_accepted(tmp_path):
    version = "decomposition-a-v3"
    result, texts = await run(
        tmp_path, version, [answer(version, trimmed=False), answer(version, trimmed=True)]
    )
    assert len(result.candidates) == 3
    first, retry = texts
    assert "PART_SCOPE_FRAMING" not in first.split("Native validation contract")[0]
    assert "Never delete a component, mechanism or step." in first
    assert "Native rejection category PART_SCOPE_FRAMING" in retry
    assert "candidates[3]: its statement only restates the idea's constraints[0]" in retry
    assert "candidates[4]: its statement only restates the idea's claimed_advantages[0]" in retry
    assert "Only indoors" not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_the_earlier_version_accepts_the_same_answer_and_keeps_its_bytes(tmp_path):
    version = "decomposition-a-v2"
    result, texts = await run(tmp_path, version, [answer(version, trimmed=False)])
    assert len(result.candidates) == 5 and len(texts) == 1
    assert "Never delete a component, mechanism or step." not in texts[0]


def side(name: str, version: str, *, trimmed: bool) -> dict[str, object]:
    data = json.loads((ROOT / f"mcu_candidates_{name}.json").read_text())
    data["prompt_version"] = version
    if trimmed:
        removed = {c["mcu"]["mcu_id"] for c in data["candidates"][3:5]}
        data["candidates"] = data["candidates"][:3]
        data["combinations"] = [
            c for c in data["combinations"] if not removed & set(c["combination"]["member_ids"])
        ]
    return data


@pytest.mark.asyncio
async def test_decomposition_b_gets_the_same_named_reask(tmp_path):
    version = "decomposition-b-v3"
    provider = SequentialProvider(
        [side("B", version, trimmed=False), side("B", version, trimmed=True)]
    )
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_b", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert len(result.candidates) == 3 and len(provider.requests) == 2


class _Fixed:
    """A runner that returns one fixed answer, for the native decomposer's own check."""

    def __init__(self, data: dict[str, object]) -> None:
        self.data = data
        self.specs: list[SemanticTaskSpec[MCUDecomposition]] = []

    async def run(self, spec, instruction, context):  # noqa: ANN001, ANN201
        self.specs.append(spec)
        return MCUDecomposition.model_validate(self.data)


@pytest.mark.asyncio
async def test_the_native_decomposer_applies_the_same_check():
    from novelty_harness.mcu.decomposition import (
        ReferenceIndependenceFocusedDecomposer,
        ReferenceRelationshipFocusedDecomposer,
    )

    framing = _Fixed(answer("decomposition-a-v3", trimmed=False))
    with pytest.raises(ValueError, match="candidate restates idea framing"):
        await ReferenceIndependenceFocusedDecomposer(framing, part_scope=True).decompose_result(
            idea()
        )
    assert framing.specs[0].prompt_version == "decomposition-a-v3"
    trimmed = _Fixed(side("B", "decomposition-b-v3", trimmed=True))
    result = await ReferenceRelationshipFocusedDecomposer(
        trimmed, part_scope=True
    ).decompose_result(idea())
    assert len(result.candidates) == 3
    earlier = _Fixed(answer("decomposition-a-v2", trimmed=False))
    result = await ReferenceIndependenceFocusedDecomposer(earlier).decompose_result(idea())
    assert len(result.candidates) == 5 and earlier.specs[0].prompt_version == "decomposition-a-v2"


def summary_answer(version: str) -> dict[str, object]:
    """Candidates 0 and 1 are two adjacent input sentences; candidate 2 states both."""
    import re as _re

    data = answer(version, trimmed=True)
    original = idea().original_input
    sentences = [s for s in _re.split(r"(?<=[.!?])\s+", " ".join(original.split())) if s]
    pair = next(
        (a, b)
        for a, b in zip(sentences, sentences[1:], strict=False)
        if f"{a} {b}" in original and a.endswith(".") and b.endswith(".")
    )
    texts = (pair[0], pair[1], f"{pair[0]} {pair[1]}")
    candidates = data["candidates"]
    assert isinstance(candidates, list)
    for candidate, text in zip(candidates, texts, strict=True):
        mcu = candidate["mcu"]
        mcu.update(statement=text, features=[], relationships=[])
        for field in ("mechanism", "purpose", "object_or_target", "intended_effect", "context"):
            mcu[field] = None
        candidate["source_support"] = [text]
    data["combinations"] = []
    return data


@pytest.mark.asyncio
async def test_a_summary_candidate_is_reasked_as_a_combination(tmp_path):
    version = "decomposition-a-v3"
    fixed = summary_answer(version)
    candidates = fixed["candidates"]
    assert isinstance(candidates, list)
    fixed["candidates"] = candidates[:2]
    provider = SequentialProvider([summary_answer(version), fixed])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_a", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert len(result.candidates) == 2
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    assert "Native rejection category PART_SCOPE_SUMMARY" in retry
    assert (
        "candidates[2]: every sentence of its statement is a sentence of candidates[0], "
        "candidates[1]; state candidates[2] as a combination of them instead"
    ) in retry


@pytest.mark.asyncio
async def test_unfixed_framing_stops_after_the_attempt_limit_and_names_it_each_time(tmp_path):
    """Mac review F5: a decomposition that keeps its framing candidates stops at the
    attempt limit (one first request and two re-asks); it never continues."""
    version = "decomposition-a-v3"
    provider = SequentialProvider([answer(version, trimmed=False) for _ in range(4)])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(ValueError, match="^candidate restates idea framing$"):
        await runner.run(
            SemanticTaskSpec("decompose_a", version, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    assert len(provider.requests) == 3
    for request in provider.requests[1:]:
        text = "\n".join(b.text for b in request["context"] if b.trusted_instruction)
        assert "Native rejection category PART_SCOPE_FRAMING" in text


def test_one_reask_names_every_part_scope_fault() -> None:
    """Mac review F4: run 16's A had 14 framing candidates; the cap of 12 named items does
    not apply to part-scope faults, so one re-ask can carry all of them."""
    from novelty_harness.runtime.semantic.fault_text import MAX_ITEMS, describe

    items = [f"candidates[{i}]: x" for i in range(MAX_ITEMS + 8)]
    assert "more" in describe(items, " Rule.")
    full = describe(items, " Rule.", limit=None)
    assert "more" not in full and all(item in full for item in items)


def _edit(data: dict[str, object], keep: set[int], **mcu: dict[str, object]) -> dict[str, object]:
    candidates = cast(list[dict[str, Any]], data["candidates"])
    for key, changes in mcu.items():
        candidates[int(key.removeprefix("c"))]["mcu"].update(changes)
    ids = {c["mcu"]["mcu_id"] for i, c in enumerate(candidates) if i not in keep}
    data["candidates"] = [c for i, c in enumerate(candidates) if i in keep]
    combinations = cast(list[dict[str, Any]], data["combinations"])
    data["combinations"] = [
        c for c in combinations if not ids & set(c["combination"]["member_ids"])
    ]
    return data


@pytest.mark.asyncio
async def test_a_set_aside_candidate_may_not_take_a_feature_with_it(tmp_path):
    """Mac review of ea284515: a named candidate may be left out only if each of its
    features is carried by a kept candidate or is in the framing it matched."""
    version = "decomposition-a-v3"
    energy = cast(list[dict[str, Any]], answer(version, trimmed=False)["candidates"])[4]
    lamp = {"features": [*energy["mcu"]["features"], {"feature_id": "f_lamp", "concept": "lamp"}]}
    support = ["Timer controls lamp.", "The relay controller uses less energy than a fixed timer."]
    first = _edit(answer(version, trimmed=False), {0, 1, 2, 3, 4}, c4=lamp)
    cast(list[dict[str, Any]], first["candidates"])[4]["source_support"] = support
    lost = _edit(answer(version, trimmed=False), {0, 2})  # "lamp" now held by nobody
    statement = "The relay controller uses less energy than a fixed timer."
    kept = _edit(answer(version, trimmed=False), {0, 1, 2, 4}, c4={**lamp, "mechanism": statement})
    cast(list[dict[str, Any]], kept["candidates"])[3]["source_support"] = support
    result, texts = await run(tmp_path, version, [first, lost, kept])
    assert [c.mcu.mcu_id for c in result.candidates][-1] == "mcu_energy_advantage"
    assert "Native rejection category PART_SCOPE_FRAMING" in texts[1]
    assert "Native rejection category PART_SCOPE_RETENTION" in texts[2]
    assert (
        "candidates[4] of named proposal 1: its features[2] is held by no candidate of this answer"
    ) in texts[2]
    assert "lamp" not in texts[2].split("Native rejection category")[1]
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    rows = record["decompositions"]["decompose_a"]
    assert [(r["mcu_id"], r["outcome"], r["matched"]) for r in rows] == [
        ("mcu_indoor_constraint", "set_aside_as_background", ["constraints[0]"]),
        (
            "mcu_energy_advantage",
            "kept_with_mechanism",
            ["claimed_advantages[0].statement"],
        ),
    ]


@pytest.mark.asyncio
async def test_background_set_aside_is_recorded_per_candidate(tmp_path):
    version = "decomposition-a-v3"
    result, _ = await run(
        tmp_path, version, [answer(version, trimmed=False), answer(version, trimmed=True)]
    )
    assert len(result.candidates) == 3
    rows = json.loads((tmp_path / "part-scope-v1.json").read_text())["decompositions"][
        "decompose_a"
    ]
    assert [(r["rule"], r["first_position"], r["outcome"]) for r in rows] == [
        ("framing", 3, "set_aside_as_background"),
        ("framing", 4, "set_aside_as_background"),
    ]
    assert rows[1]["features"] == rows[1]["features_in_matched_framing"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task", "name", "version"),
    [("decompose_a", "A", "decomposition-a-v3"), ("decompose_b", "B", "decomposition-b-v3")],
)
async def test_the_retention_reask_shows_the_answer_its_positions_refer_to(
    tmp_path, task, name, version
):
    """Re-review of v3 (material): the retention re-ask names positions in an earlier
    answer, so that answer goes with it as untrusted data (decompositions A and B)."""
    energy = cast(list[dict[str, Any]], side(name, version, trimmed=False)["candidates"])[4]
    concept = {"feature_id": "f_lamp", "concept": "lamp"}
    lamp = {"features": [*energy["mcu"]["features"], concept]}
    support = ["Timer controls lamp.", energy["mcu"]["statement"]]

    def variant(keep: set[int], **changes: dict[str, object]) -> dict[str, object]:
        data = _edit(side(name, version, trimmed=False), keep, **changes)
        for candidate in cast(list[dict[str, Any]], data["candidates"]):
            if candidate["mcu"]["mcu_id"] == energy["mcu"]["mcu_id"]:
                candidate["source_support"] = support
        return data

    named = variant({0, 1, 2, 3, 4}, c4=lamp)
    lost = variant({0, 2})
    kept = variant({0, 1, 2, 4}, c4={**lamp, "mechanism": energy["mcu"]["statement"]})
    provider = SequentialProvider([named, lost, kept])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec(task, version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert energy["mcu"]["mcu_id"] in {c.mcu.mcu_id for c in result.candidates}
    shown = [
        b for b in provider.requests[2]["context"] if b.label.startswith("alpha_part_scope_named")
    ]
    assert [b.label for b in shown] == ["alpha_part_scope_named_proposal_1"]
    assert not shown[0].trusted_instruction
    assert json.loads(shown[0].text)["candidates"][4]["mcu"]["features"][-1] == concept
    assert not any(
        b.label.startswith("alpha_part_scope_named") for b in provider.requests[1]["context"]
    )
    rows = json.loads((tmp_path / "part-scope-v1.json").read_text())["decompositions"][task]
    assert {r["outcome"] for r in rows} == {"set_aside_as_background", "kept_with_mechanism"}


def _dropped(version: str, *, thief: bool = False) -> dict[str, object]:
    """The framing candidates go (fine) and so does unnamed candidates[1], a real part
    whose "lamp" no other candidate holds; with ``thief``, candidates[0] takes its id."""
    data = _edit(answer(version, trimmed=False), {0, 2})
    if thief:
        candidates = cast(list[dict[str, Any]], data["candidates"])
        lost = cast(list[dict[str, Any]], answer(version, trimmed=False)["candidates"])[1]
        candidates[0]["mcu"]["mcu_id"] = lost["mcu"]["mcu_id"]
    return data


@pytest.mark.asyncio
@pytest.mark.parametrize("thief", [False, True])
async def test_a_reask_that_loses_an_unnamed_part_or_steals_its_id_is_reasked(tmp_path, thief):
    """Mac review of v3, MAT-2, through the runner: (b) the framing re-ask also drops an
    unnamed real part; (a) another candidate takes its id. Both are re-asked, and the
    answer that keeps the part is accepted."""
    version = "decomposition-a-v3"
    result, texts = await run(
        tmp_path,
        version,
        [
            answer(version, trimmed=False),
            _dropped(version, thief=thief),
            answer(version, trimmed=True),
        ],
    )
    assert len(result.candidates) == 3
    assert "Native rejection category PART_SCOPE_RETENTION" in texts[2]
    assert "candidates[1] of named proposal 1: its features[" in texts[2]


@pytest.mark.asyncio
async def test_retention_that_is_never_fixed_ends_in_the_typed_stop_and_is_recorded(tmp_path):
    """Mac minors 5 and 7: exhausted retention re-asks stop the step, and the record is
    written with the stop."""
    version = "decomposition-a-v3"
    provider = SequentialProvider(
        [answer(version, trimmed=False), _dropped(version), _dropped(version)]
    )
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(ValueError, match="^set-aside candidate feature not retained$"):
        await runner.run(
            SemanticTaskSpec("decompose_a", version, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    assert len(provider.requests) == 3
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["stopped"] == ["decompose_a"]
    assert [r["outcome"] for r in record["decompositions"]["decompose_a"]] == [
        "set_aside_as_background",
        "set_aside_as_background",
    ]
    assert runner.part_scope_summary() == {
        "decompose_a": {"named": 2, "stopped": 1, "set_aside_as_background": 2}
    }


def test_part_scope_summary_counts_per_task_and_outcome(tmp_path):
    """Mac minor 6."""
    runner = AlphaSemanticRunner(SequentialProvider([]), recovery_dir=tmp_path)
    assert runner.part_scope_summary() == {}
    runner._record_part_scope(  # noqa: SLF001 - the record writer itself is under test
        "decompose_b",
        [{"outcome": "kept_with_mechanism"}, {"outcome": "set_aside_as_background"}],
    )
    runner._record_part_scope("decompose_a", [])  # noqa: SLF001
    assert runner.part_scope_summary() == {
        "decompose_a": {"named": 0},
        "decompose_b": {"named": 2, "kept_with_mechanism": 1, "set_aside_as_background": 1},
    }
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["contract_kind"] == "part-scope-v1" and record["stopped"] == []


@pytest.mark.asyncio
async def test_a_reask_that_drops_a_part_whose_concepts_live_elsewhere_is_reasked(tmp_path):
    """Fourth-round review (material), through the runner: dropping "Sensor enables
    Timer." (concepts carried elsewhere), its relationship and the combination."""
    version = "decomposition-a-v3"
    dropped = _edit(answer(version, trimmed=False), {0, 1})
    result, texts = await run(
        tmp_path, version, [answer(version, trimmed=False), dropped, answer(version, trimmed=True)]
    )
    assert len(result.candidates) == 3 and len(result.combinations) == 1
    assert "candidates[2] of named proposal 1: no candidate of this answer states" in texts[2]


def _with_summary(version: str, *, trimmed: bool) -> dict[str, object]:
    """Fixture A plus a summary of candidates 1 and 2 that carries its own relationship
    (Sensor controls lamp), which no inner step carries."""
    data = answer(version, trimmed=trimmed)
    candidates = cast(list[dict[str, Any]], data["candidates"])
    statement = "Timer controls lamp. Sensor enables Timer."
    summary = json.loads(json.dumps(candidates[1]))
    summary["mcu"].update(
        mcu_id="mcu_summary",
        label="summary",
        statement=statement,
        features=[
            {"feature_id": "f_sum_sensor", "concept": "Sensor"},
            {"feature_id": "f_sum_lamp", "concept": "lamp"},
        ],
        relationships=[{"subject": "f_sum_sensor", "relation": "controls", "object": "f_sum_lamp"}],
    )
    summary["source_support"] = [statement]
    candidates.append(summary)
    return data


@pytest.mark.asyncio
@pytest.mark.parametrize("combination", [True, False])
async def test_a_summary_left_out_keeps_its_own_relationship(tmp_path, combination):
    """Mac review of v4, MAT-A (its probe), and m1: the framing re-ask also names the
    summary; leaving the summary out loses its relationship and is re-asked. Mac review
    of v5, m-a: also with no combination left in the answer."""
    version = "decomposition-a-v3"
    first = _with_summary(version, trimmed=False)
    left_out = answer(version, trimmed=True)
    if not combination:
        left_out["combinations"] = []
    provider = SequentialProvider([first, left_out, left_out])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(ValueError, match="^set-aside candidate feature not retained$"):
        await runner.run(
            SemanticTaskSpec("decompose_a", version, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    texts = [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]
    assert "Native rejection category PART_SCOPE_FRAMING" in texts[1]
    assert "state candidates[5] as a combination of them instead" in texts[1]  # m1
    assert (
        "candidates[5] of named proposal 1: its relationships[0] is held by no candidate or "
        "combination relationship of this answer"
    ) in texts[2]
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["stopped"] == ["decompose_a"]


@pytest.mark.asyncio
async def test_a_later_rejected_answer_is_not_a_baseline(tmp_path):
    """Mac review of v4, m2: answer 2 (rejected again) adds an unnamed candidate that
    answer 1 did not have as one; answer 3 may leave it out, since answer 1 is the
    baseline."""
    version = "decomposition-a-v3"
    statement = "The relay controller uses less energy than a fixed timer."
    second = _edit(answer(version, trimmed=False), {0, 1, 2, 3, 4}, c4={"mechanism": statement})
    result, texts = await run(
        tmp_path, version, [answer(version, trimmed=False), second, answer(version, trimmed=True)]
    )
    assert len(result.candidates) == 3
    assert "PART_SCOPE_RETENTION" not in "\n".join(texts)


def _with_lookalike(version: str, *, combination: bool) -> dict[str, object]:
    """The trimmed answer, summary left out, plus an unrelated part whose relationship
    only looks like the summary's (Mac review of v5, MAT-B)."""
    data = answer(version, trimmed=True)
    candidates = cast(list[dict[str, Any]], data["candidates"])
    housing = json.loads(json.dumps(candidates[1]))
    housing["mcu"].update(
        mcu_id="mcu_housing",
        label="housing",
        statement="Sensor housing controls lamp holder.",
        features=[
            {"feature_id": "f_housing", "concept": "Sensor housing"},
            {"feature_id": "f_holder", "concept": "lamp holder"},
        ],
        relationships=[{"subject": "f_housing", "relation": "controls", "object": "f_holder"}],
    )
    housing["source_support"] = ["Sensor housing controls lamp holder."]
    candidates.append(housing)
    if not combination:
        data["combinations"] = []
    return data


@pytest.mark.asyncio
@pytest.mark.parametrize("combination", [True, False])
async def test_a_lookalike_relationship_does_not_hold_a_summary_relationship(tmp_path, combination):
    """Mac review of v5, MAT-B: "Sensor housing controls lamp holder" does not stand in
    for the left-out summary's "Sensor controls lamp"; re-asked, then the typed stop."""
    version = "decomposition-a-v3"
    # The lookalike part is quoted from the input, so only retention can refuse it.
    base = idea()
    grounded = base.model_copy(
        update={"original_input": base.original_input + "\nSensor housing controls lamp holder."}
    )
    first = _with_summary(version, trimmed=False)
    lookalike = _with_lookalike(version, combination=combination)
    provider = SequentialProvider([first, lookalike, lookalike])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(ValueError, match="^set-aside candidate feature not retained$"):
        await runner.run(
            SemanticTaskSpec("decompose_a", version, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=grounded.model_dump_json())],
        )
    texts = [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]
    assert len(texts) == 3
    assert (
        "candidates[5] of named proposal 1: its relationships[0] is held by no candidate or "
        "combination relationship of this answer"
    ) in texts[2]
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["stopped"] == ["decompose_a"]


def _reused_id_answers(version: str, *, keep_first: bool) -> list[dict[str, object]]:
    """Mac review of ADR-115, M1: answer 1 names "Only indoors."; answer 2 drops it and
    gives its id to another background sentence (the energy claim), named in turn."""
    first = _edit(answer(version, trimmed=False), {0, 1, 2, 3})
    reused = _edit(
        answer(version, trimmed=False), {0, 1, 2, 4}, c4={"mcu_id": "mcu_indoor_constraint"}
    )
    final = (
        _edit(answer(version, trimmed=False), {0, 1, 2, 3}, c3={"mechanism": "Only indoors."})
        if keep_first
        else answer(version, trimmed=True)
    )
    return [first, reused, final]


@pytest.mark.asyncio
@pytest.mark.parametrize("keep_first", [False, True])
async def test_a_reused_id_gives_each_named_statement_its_own_row(tmp_path, keep_first):
    """Mac review of ADR-115, M1: rows are keyed by rule and statement, never by id, so
    both set-asides are recorded, and a kept first statement does not hide the second."""
    version = "decomposition-a-v3"
    result, texts = await run(tmp_path, version, _reused_id_answers(version, keep_first=keep_first))
    assert len(texts) == 3
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    rows = record["decompositions"]["decompose_a"]
    bound = record["ideas"]["decompose_a"]  # ADR-115 m2: the record names its idea
    assert bound["idea_id"] == idea().idea_id and len(bound["original_input_sha256"]) == 64
    assert [
        (r["mcu_id"], r["named_proposal"], r["first_position"], r["outcome"]) for r in rows
    ] == [
        (
            "mcu_indoor_constraint",
            1,
            3,
            "kept_with_mechanism" if keep_first else "set_aside_as_background",
        ),
        ("mcu_indoor_constraint", 2, 3, "set_aside_as_background"),
    ]
    assert [r["matched"] for r in rows] == [["constraints[0]"], ["claimed_advantages[0].statement"]]
