"""ADR-114: parts are only what the idea is and does (selector part-scope-v1)."""

import re

import pytest

from novelty_harness.mcu.decomposition import (
    ReferenceIndependenceFocusedDecomposer,
    ReferenceRelationshipFocusedDecomposer,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.part_scope import (
    CONTAINED_MESSAGE,
    FRAMING_MESSAGE,
    contained_pairs,
    framing_fields,
    framing_path,
    part_scope_faults,
    validate_part_scope,
)
from novelty_harness.mcu.reference_models import LiteralInputSpanV1
from novelty_harness.mcu.reference_prompts import (
    PART_SCOPE_A_INSTRUCTION,
    PART_SCOPE_A_VERSION,
    PART_SCOPE_B_VERSION,
    PART_SCOPE_PLAN_INSTRUCTION,
    PART_SCOPE_PLAN_VERSION,
    REFERENCE_A_INSTRUCTION,
    REFERENCE_A_VERSION,
    REFERENCE_PLAN_INSTRUCTION,
    REFERENCE_PLAN_VERSION,
)
from novelty_harness.mcu.reference_reask import PLAN_NOTES
from novelty_harness.mcu.reference_reconciliation import (
    construct_reconciliation,
    scope_containment_faults,
)
from tests.unit.mcu.test_reference_plan_faults import FIXTURES, valid

FIELDS = (
    ("problem.statement", "Lamps stay on in empty rooms. This wastes energy."),
    ("constraints[0]", "Only indoors."),
    ("claimed_advantages[0].statement", "It uses less energy than a fixed timer."),
)


def candidates(name: str) -> MCUDecomposition:
    path = FIXTURES / "live_smoke_04" / f"mcu_candidates_{name}.json"
    return MCUDecomposition.model_validate_json(path.read_text())


@pytest.mark.parametrize(
    ("statement", "path"),
    [
        ("Only indoors.", "constraints[0]"),
        ("This wastes energy.", "problem.statement"),
        ("Lamps stay on in empty rooms. This wastes energy.", "problem.statement"),
        (
            "Why it is better: It uses less energy than a fixed timer.",
            "claimed_advantages[0].statement",
        ),
        ("Lamps stay on in empty rooms.  Only indoors.", "problem.statement"),
    ],
)
def test_a_statement_that_only_restates_framing_is_framing(statement: str, path: str) -> None:
    assert framing_path(statement, FIELDS) == path


ADVANTAGE = "It uses less energy than a fixed timer."


def test_a_heading_is_layout_only_when_short_at_a_line_start_and_naming_no_concept() -> None:
    path = "claimed_advantages[0].statement"
    original = "Intro.\nWhy it is better: " + ADVANTAGE
    statement = "Why it is better: " + ADVANTAGE
    assert framing_path(statement, FIELDS, original=original) == path
    assert framing_path(statement, FIELDS, original="Intro. " + statement) is None  # mid-line
    clause = "The sensor wakes the relay: " + ADVANTAGE
    assert framing_path(clause, FIELDS, original="x\n" + clause, concepts=("relay",)) is None
    long = "One two three four five six seven eight nine: " + ADVANTAGE
    assert framing_path(long, FIELDS, original="x\n" + long) is None
    # A function word shared with a concept ("have") does not count as naming it.
    known = "What I have yet: " + ADVANTAGE
    assert framing_path(known, FIELDS, original="\n" + known, concepts=("I have not",)) == path


@pytest.mark.parametrize(
    "statement",
    [
        "empty rooms",  # a phrase inside a framing sentence is never enough
        "Lamps stay on",
        "Only indoors. A sensor enables the timer.",  # says more than the framing
        "A sensor enables the timer.",
        "Why it is better: a sensor enables the timer.",
        "Only indoors",  # the field says "Only indoors." (conservative: no match)
    ],
)
def test_a_statement_that_says_more_is_not_framing(statement: str) -> None:
    assert framing_path(statement, FIELDS) is None


def test_the_reference_idea_framing_candidates_are_named_by_position_and_path() -> None:
    idea, _, _ = valid()
    for name in ("A", "B"):
        found = part_scope_faults(candidates(name), idea)
        assert [item.split(":")[0] for item in found] == ["candidates[3]", "candidates[4]"]
        assert "constraints[0]" in found[0]
        assert "claimed_advantages[0].statement" in found[1]
        with pytest.raises(ValueError, match=FRAMING_MESSAGE):
            validate_part_scope(candidates(name), idea)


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
    assert part_scope_faults(trimmed, idea) == ()


def test_framing_fields_cover_every_framing_field_and_never_the_title() -> None:
    idea, _, _ = valid()
    paths = [path for path, _ in framing_fields(idea)]
    assert "problem.statement" in paths
    assert not any(path.startswith("title") for path in paths)


def test_containment_needs_whole_sentences_and_a_valid_fold() -> None:
    statements = {"whole": "Step one. Step two.", "one": "Step one.", "other": "Unrelated."}
    empty: dict[str, str | None] = {}
    assert contained_pairs(statements, {}) == (("whole", "one"),)
    # A phrase inside a sentence is never contained: "a latching relay" stays a part.
    phrase = {"m": "The sensor triggers a latching relay.", "r": "a latching relay"}
    assert contained_pairs(phrase, {}) == ()
    # A material clash makes the fold invalid; nested values do not.
    clash = {"whole": {"mechanism": "a relay"}, "one": {"mechanism": "a timer"}, "other": empty}
    assert contained_pairs(statements, clash) == ()
    nested = {"whole": {"mechanism": "a relay and a timer"}, "one": {"mechanism": "a timer"}}
    assert contained_pairs(statements, nested) == (("whole", "one"),)
    same = {"a": "Step one.", "b": "Step one."}
    assert contained_pairs(same, {}) == (("a", "b"),)


def test_containment_never_collapses_a_combination() -> None:
    statements = {"s": "One. Two. Three.", "a": "One.", "b": "Two.", "c": "Three."}
    g = frozenset
    # Members a and b, no relationship: folding both into s would collapse it.
    members = ((g({"a"}), g({"b"})), ())
    assert set(contained_pairs(statements, {}, (members,))) == {("s", "a"), ("s", "c")}
    # a and b joined by a relationship: they may never share a fold either.
    linked = ((g({"a"}), g({"b"}), g({"s"})), ((g({"a"}), g({"b"})),))
    assert set(contained_pairs(statements, {}, (linked,))) == {("s", "a"), ("s", "c")}


def summary_plan(k: int):
    """The valid reference plan with group k's statement bound to the whole input."""
    idea, inventory, plan = valid()
    span = LiteralInputSpanV1(start=0, end=len(idea.original_input))
    group = plan.groups[k]
    materials = tuple(
        m.model_copy(update={"source": span}) if m.field == "statement" else m
        for m in group.materials
    )
    groups = list(plan.groups)
    groups[k] = group.model_copy(update={"materials": materials})
    return idea, inventory, plan.model_copy(update={"groups": tuple(groups)})


def test_a_summary_beside_its_contents_is_refused_only_under_part_scope() -> None:
    idea, inventory, plan = summary_plan(0)
    construct_reconciliation(idea, inventory, plan)  # unchanged without the selector
    with pytest.raises(ValueError) as caught:
        construct_reconciliation(idea, inventory, plan, part_scope=True)
    assert str(caught.value) == CONTAINED_MESSAGE
    found = scope_containment_faults(idea, inventory, plan)
    assert all(
        f.startswith("groups[0]: its statement contains the statement of groups[") for f in found
    )
    assert "resolve the sources of groups[" in found[0] and "into groups[0]" in found[0]


def fold(plan, faults):
    """Apply exactly the folds the re-ask detail names, as a model would."""
    ids = [g.group_id for g in plan.groups]
    into = {
        ids[int(inner)]: ids[int(outer)]
        for outer, inner in (re.findall(r"groups\[(\d+)\]", f)[:2] for f in faults)
    }

    def moved(groups):
        return tuple(dict.fromkeys(into.get(g, g) for g in groups))

    def resolution(r):
        out = moved(r.output_group_ids)
        routes = {
            name: ()
            if len(out) == 1
            else tuple(x.model_copy(update={"group_ids": moved(x.group_ids)}) for x in value)
            for name in ("feature_routes", "edge_routes", "material_routes")
            for value in (getattr(r, name),)
        }
        return r.model_copy(update={"output_group_ids": out, **routes})

    def binding(b):
        d = b.destination
        if getattr(d, "kind", "") == "TARGET":
            d = d.model_copy(update={"group_id": into.get(d.group_id, d.group_id)})
        return b.model_copy(
            update={"target_group_ids": moved(b.target_group_ids), "destination": d}
        )

    return plan.model_copy(
        update={
            "resolutions": tuple(resolution(r) for r in plan.resolutions),
            "groups": tuple(g for g in plan.groups if g.group_id not in into),
            "feature_attachments": tuple(
                a.model_copy(update={"group_id": into.get(a.group_id, a.group_id)})
                for a in plan.feature_attachments
            ),
            "context_bindings": tuple(binding(b) for b in plan.context_bindings),
        }
    )


@pytest.mark.parametrize("k", range(5))
def test_folding_exactly_the_named_groups_gives_an_accepted_plan(k: int) -> None:
    idea, inventory, plan = summary_plan(k)
    faults = scope_containment_faults(idea, inventory, plan)
    assert faults  # the fixture's combination keeps one group out of the fold
    folded = fold(plan, faults)
    built = construct_reconciliation(idea, inventory, folded, part_scope=True)
    assert len(built.candidates) == len(plan.groups) - len(faults)


def test_the_reference_plan_is_unchanged_under_part_scope() -> None:
    idea, inventory, plan = valid()
    assert construct_reconciliation(idea, inventory, plan, part_scope=True) == (
        construct_reconciliation(idea, inventory, plan)
    )


def test_the_containment_message_has_a_named_plan_note() -> None:
    category, note = PLAN_NOTES[CONTAINED_MESSAGE]
    assert category == "PLAN_CONTAINED_GROUP" and CONTAINED_MESSAGE not in note


def test_versions_and_texts_extend_the_earlier_ones_byte_for_byte() -> None:
    assert (REFERENCE_A_VERSION, REFERENCE_PLAN_VERSION) == (
        "decomposition-a-v2",
        "mcu-reference-plan-v3",
    )
    assert (PART_SCOPE_A_VERSION, PART_SCOPE_B_VERSION, PART_SCOPE_PLAN_VERSION) == (
        "decomposition-a-v3",
        "decomposition-b-v3",
        "mcu-reference-plan-v4",
    )
    assert PART_SCOPE_A_INSTRUCTION.startswith(REFERENCE_A_INSTRUCTION)
    assert PART_SCOPE_PLAN_INSTRUCTION.startswith(REFERENCE_PLAN_INSTRUCTION)


def test_decomposers_default_to_the_earlier_scope() -> None:
    runner = object()
    assert ReferenceIndependenceFocusedDecomposer(runner).part_scope is False  # type: ignore[arg-type]
    assert ReferenceRelationshipFocusedDecomposer(runner, part_scope=True).part_scope is True  # type: ignore[arg-type]
