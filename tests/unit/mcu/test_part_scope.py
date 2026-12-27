"""ADR-114: parts are only what the idea is and does (selector part-scope-v1)."""

import pytest

from novelty_harness.mcu.decomposition import (
    ReferenceIndependenceFocusedDecomposer,
    ReferenceRelationshipFocusedDecomposer,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.part_scope import (
    FRAMING_MESSAGE,
    SUMMARY_MESSAGE,
    framing_faults,
    framing_fields,
    framing_path,
    summarized,
    summary_faults,
    validate_part_scope,
)
from novelty_harness.mcu.reference_prompts import (
    PART_SCOPE_A_INSTRUCTION,
    PART_SCOPE_A_VERSION,
    PART_SCOPE_B_INSTRUCTION,
    PART_SCOPE_B_VERSION,
    REFERENCE_A_INSTRUCTION,
    REFERENCE_A_VERSION,
    REFERENCE_B_INSTRUCTION,
)
from tests.unit.mcu.test_reference_plan_faults import FIXTURES, valid

FIELDS = (
    ("problem.statement", "Alpha is slow. Beta is costly."),
    ("constraints[0]", "Only indoors."),
    ("claimed_advantages[0].statement", "It is cheaper than gamma."),
)
ADVANTAGE = "It is cheaper than gamma."


def candidates(name: str) -> MCUDecomposition:
    path = FIXTURES / "live_smoke_04" / f"mcu_candidates_{name}.json"
    return MCUDecomposition.model_validate_json(path.read_text())


@pytest.mark.parametrize(
    ("statement", "path"),
    [
        ("Only indoors.", "constraints[0]"),
        ("Beta is costly.", "problem.statement"),
        ("Alpha is slow. Beta is costly.", "problem.statement"),
        ("Why it is better: It is cheaper than gamma.", "claimed_advantages[0].statement"),
        ("Alpha is slow.  Only indoors.", "problem.statement"),
    ],
)
def test_a_statement_that_only_restates_framing_is_framing(statement: str, path: str) -> None:
    assert framing_path(statement, FIELDS) == path


@pytest.mark.parametrize(
    "statement",
    [
        "is slow",  # a phrase inside a framing sentence is never enough
        "Alpha is slow",
        "Only indoors. A part enables another part.",  # says more than the framing
        "A part enables another part.",
        "Why it is better: a part enables another part.",
        "Only indoors",  # the field says "Only indoors." (conservative: no match)
    ],
)
def test_a_statement_that_says_more_is_not_framing(statement: str) -> None:
    assert framing_path(statement, FIELDS) is None


def test_a_heading_is_layout_only_when_short_at_a_line_start_and_naming_no_concept() -> None:
    path = "claimed_advantages[0].statement"
    statement = "Why it is better: " + ADVANTAGE
    assert framing_path(statement, FIELDS, original="Intro.\n" + statement) == path
    assert framing_path(statement, FIELDS, original="Intro. " + statement) is None  # mid-line
    clause = "The first part wakes the second: " + ADVANTAGE
    assert framing_path(clause, FIELDS, original="x\n" + clause, concepts=("second",)) is None
    long = "One two three four five six seven eight nine: " + ADVANTAGE
    assert framing_path(long, FIELDS, original="x\n" + long) is None
    # A function word shared with a concept ("have") does not count as naming it.
    known = "What I have yet: " + ADVANTAGE
    assert framing_path(known, FIELDS, original="\n" + known, concepts=("I have not",)) == path


def _with(result: MCUDecomposition, index: int, **changes: object) -> MCUDecomposition:
    items = list(result.candidates)
    mcu = items[index].mcu.model_copy(update=changes)
    items[index] = items[index].model_copy(update={"mcu": mcu})
    return result.model_copy(update={"candidates": tuple(items)})


def test_the_reference_idea_framing_candidates_are_named_by_position_and_path() -> None:
    idea, _, _ = valid()
    for name in ("A", "B"):
        found = framing_faults(candidates(name), idea)
        assert [item.split(":")[0] for item in found] == ["candidates[3]", "candidates[4]"]
        assert "constraints[0]" in found[0]
        assert "claimed_advantages[0].statement" in found[1]
        with pytest.raises(ValueError, match=FRAMING_MESSAGE):
            validate_part_scope(candidates(name), idea)


def test_a_framing_sentence_that_says_how_the_idea_works_is_kept_with_its_mechanism() -> None:
    """Mac review M2: a sentence the CIR also holds as framing can be a real part. Given
    its mechanism in the input's own words, it is never refused."""
    idea, _, _ = valid()
    result = candidates("A")
    statement = result.candidates[4].mcu.statement
    kept = _with(result, 4, mechanism=statement)
    assert [f.split(":")[0] for f in framing_faults(kept, idea)] == ["candidates[3]"]


def test_an_unknown_counts_only_when_it_is_quoted_from_the_input() -> None:
    idea, _, _ = valid()
    quoted = idea.model_copy(update={"unknowns": ("Only indoors.", "A model-written gap.")})
    paths = [path for path, _ in framing_fields(quoted)]
    assert "unknowns[0]" in paths and "unknowns[1]" not in paths


def test_a_decomposition_without_framing_candidates_passes() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    kept = tuple(c for i, c in enumerate(result.candidates) if i not in {3, 4})
    removed = {result.candidates[3].mcu.mcu_id, result.candidates[4].mcu.mcu_id}
    combinations = tuple(
        c for c in result.combinations if not removed & set(c.combination.member_ids)
    )
    trimmed = result.model_copy(update={"candidates": kept, "combinations": combinations})
    validate_part_scope(trimmed, idea)
    assert framing_faults(trimmed, idea) == () and summary_faults(trimmed, idea) == ()


def test_framing_fields_never_use_the_title() -> None:
    idea, _, _ = valid()
    paths = [path for path, _ in framing_fields(idea)]
    assert "problem.statement" in paths
    assert not any(path.startswith("title") for path in paths)


def test_a_summary_is_only_a_candidate_whose_every_sentence_is_another_candidates() -> None:
    """Mac review M3: the summary is the one asked to change; its contents always stay."""
    parts = {0: "Step one.", 1: "Step two.", 2: "Step one. Step two.", 3: "Unrelated."}
    assert summarized(parts) == {2: (0, 1)}
    # A sentence of its own means it is not a summary (a mechanism naming a component).
    own = {0: "Part A.", 1: "Part B.", 2: "Part A. Part B. They work together."}
    assert summarized(own) == {}
    # A phrase inside a sentence never counts.
    phrase = {0: "a first part", 1: "a second part", 2: "Join a first part to a second part."}
    assert summarized(phrase) == {}
    # One repeated candidate is a duplicate, not a summary (reconciliation merges those).
    assert summarized({0: "Step one.", 1: "Step one."}) == {}
    # A heading is ignored only as layout.
    headed = {0: "Step one.", 1: "Step two.", 2: "How it works: Step one. Step two."}
    original = "Intro.\nHow it works: Step one. Step two."
    assert summarized(headed, original=original) == {2: (0, 1)}
    assert summarized(headed, original="Intro. How it works: Step one. Step two.") == {}
    # The result does not depend on candidate order; every matching candidate is named.
    ordered = {0: "Step one. Step two.", 1: "Step one. Step two. Step three.", 2: "Step two."}
    reordered = {0: "Step one. Step two. Step three.", 1: "Step two.", 2: "Step one. Step two."}
    assert summarized(ordered) == {0: (1, 2)}
    assert summarized(reordered) == {2: (0, 1)}
    # A two-sentence window between two neighbours becomes a combination of them (never
    # deleted): its relationship is carried by that combination.
    chain = {0: "Step one. Step two.", 1: "Step two. Step three.", 2: "Step three. Step four."}
    assert summarized(chain) == {1: (0, 2)}


def test_the_summary_fault_names_positions_and_asks_for_a_combination() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    first, second = result.candidates[0].mcu.statement, result.candidates[1].mcu.statement
    summary = _with(result, 2, statement=first + " " + second)
    assert summary_faults(summary, idea) == (
        "candidates[2]: every sentence of its statement is a sentence of candidates[0], "
        "candidates[1]; state candidates[2] as a combination of them instead",
    )
    no_framing = _with(_with(summary, 3, mechanism="x"), 4, mechanism="x")
    with pytest.raises(ValueError, match=SUMMARY_MESSAGE):
        validate_part_scope(no_framing, idea)


def test_versions_and_texts_extend_the_earlier_ones_byte_for_byte() -> None:
    assert REFERENCE_A_VERSION == "decomposition-a-v2"
    assert (PART_SCOPE_A_VERSION, PART_SCOPE_B_VERSION) == (
        "decomposition-a-v3",
        "decomposition-b-v3",
    )
    assert PART_SCOPE_A_INSTRUCTION.startswith(REFERENCE_A_INSTRUCTION)
    assert PART_SCOPE_B_INSTRUCTION.startswith(REFERENCE_B_INSTRUCTION)
    assert "Never drop one of those." in PART_SCOPE_A_INSTRUCTION


def test_decomposers_default_to_the_earlier_scope() -> None:
    runner = object()
    assert ReferenceIndependenceFocusedDecomposer(runner).part_scope is False  # type: ignore[arg-type]
    assert ReferenceRelationshipFocusedDecomposer(runner, part_scope=True).part_scope is True  # type: ignore[arg-type]
