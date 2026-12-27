"""ADR-114: parts are only what the idea is and does (selector part-scope-v1)."""

import pytest

from novelty_harness.mcu.decomposition import (
    ReferenceIndependenceFocusedDecomposer,
    ReferenceRelationshipFocusedDecomposer,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.part_scope import (
    FRAMING_MESSAGE,
    RETENTION_MESSAGE,
    SUMMARY_MESSAGE,
    ScopeFlag,
    answer_snapshot,
    combination_snapshot,
    framing_faults,
    framing_fields,
    framing_path,
    retention_faults,
    scope_flags,
    scope_outcomes,
    summarized,
    summary_faults,
    validate_part_scope,
    validate_retention,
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
    spread = {0: "Step one. Step two.", 1: "Step one.", 2: "Step two.", 3: "Step two."}
    assert summarized(spread) == {0: (1, 2, 3)}
    assert summarized({0: "Step two.", 1: "Step one.", 2: "Step one. Step two."}) == {2: (0, 1)}


def test_a_part_inside_one_larger_candidate_is_never_named() -> None:
    """Mac review F1: a smaller real part wholly inside ONE other candidate stays a part,
    whatever else repeats its sentences and in whatever order."""
    contained = {0: "Step one. Step two.", 1: "Step one. Step two. Step three.", 2: "Step two."}
    assert summarized(contained) == {}
    reordered = {0: "Step one. Step two. Step three.", 1: "Step two.", 2: "Step one. Step two."}
    assert summarized(reordered) == {}
    assert summarized({0: "Step one. Step two.", 1: "Intro. Step one. Step two."}) == {}


def test_a_candidate_with_a_mechanism_is_never_named_a_summary() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    first, second = result.candidates[0].mcu.statement, result.candidates[1].mcu.statement
    summary = _with(result, 2, statement=first + " " + second)
    assert summary_faults(_with(summary, 2, mechanism=first), idea) == ()
    # Overlapping windows and cycles of equal size are never named (Mac minor 1): only a
    # candidate larger than each one it repeats summarizes them.
    chain = {0: "Step one. Step two.", 1: "Step two. Step three.", 2: "Step three. Step four."}
    assert summarized(chain) == {}
    cycle = {0: "Step one. Step two.", 1: "Step two. Step three.", 2: "Step three. Step one."}
    assert summarized(cycle) == {}


def test_a_container_with_a_heading_still_covers_its_contents() -> None:
    """Mac review of v3, MAT-1: headings are set aside on both sides."""
    original = "Intro.\nOperation: Step one. Step two. Step three."
    contained = {
        0: "Step one. Step two.",
        1: "Operation: Step one. Step two. Step three.",
        2: "Step one.",
    }
    assert summarized(contained, original=original) == {}
    assert summarized({k: v.removeprefix("Operation: ") for k, v in contained.items()}) == {}
    # The headed candidate itself is still a summary of its smaller contents.
    parts = {0: "Step one.", 1: "Step two. Step three.", 2: contained[1]}
    assert summarized(parts, original=original) == {2: (0, 1)}


def test_an_identical_copy_covers_and_no_copy_is_named() -> None:
    """Mac minor 2: two identical candidates are never both named."""
    copies = {0: "Step one. Step two.", 1: "Step one. Step two.", 2: "Step one.", 3: "Step two."}
    assert summarized(copies) == {}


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


def test_flags_record_rule_paths_and_feature_counts_and_retention_holds_for_background() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    flags = scope_flags(result, idea)
    assert [(f.mcu_id, f.rule, f.position, f.matched) for f in flags] == [
        ("mcu_indoor_constraint", "framing", 3, ("constraints[0]",)),
        ("mcu_energy_advantage", "framing", 4, ("claimed_advantages[0].statement",)),
    ]
    kept = tuple(c for i, c in enumerate(result.candidates) if i < 3)
    trimmed = result.model_copy(update={"candidates": kept, "combinations": ()})
    assert retention_faults(flags, trimmed) == ()
    rows = scope_outcomes(flags, trimmed)
    assert [r["outcome"] for r in rows] == ["set_aside_as_background"] * 2
    assert rows[1]["features"] == rows[1]["features_in_matched_framing"] == 2


def test_a_feature_held_nowhere_else_keeps_its_candidate() -> None:
    flag = ScopeFlag(
        mcu_id="m9",
        rule="framing",
        position=9,
        matched=("constraints[0]",),
        framing=("only indoors.",),
        features=("indoors", "float switch"),
    )
    result = candidates("A")
    assert retention_faults([flag], result) == (
        "candidates[9] of named proposal 1: its features[1] is held by no candidate of this "
        "answer and is not in the framing it matched; keep that candidate and set its "
        "mechanism from the input's own words",
    )
    with pytest.raises(ValueError, match=RETENTION_MESSAGE):
        validate_retention([flag], result)
    # The framing is read as grounding reads support: anywhere, case aside.
    partial = ScopeFlag("m9", "framing", 9, ("constraints[0]",), ("only indoors.",), ("door",))
    assert retention_faults([partial], result) == ()


def test_a_summary_stated_as_a_combination_is_recorded_so() -> None:
    result = candidates("A")
    members = result.combinations[0].combination.member_ids
    flag = ScopeFlag("m9", "summary", 9, tuple(members), (), ())
    assert scope_outcomes([flag], result)[0]["outcome"] == "stated_as_combination"
    assert (
        scope_outcomes([flag], result.model_copy(update={"combinations": ()}))[0]["outcome"]
        == "left_out"
    )


def test_a_renamed_candidate_counts_as_kept_and_a_featureless_one_has_nothing_to_hold() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    flags = scope_flags(result, idea)
    renamed = _with(result, 4, mcu_id="mcu_renamed", mechanism="x")
    assert retention_faults(flags, renamed) == ()
    assert [r["outcome"] for r in scope_outcomes(flags, renamed)] == [
        "kept",
        "kept_with_mechanism",
    ]
    # A named candidate with no features can always be set aside (ADR residual risk).
    bare = ScopeFlag("m9", "framing", 9, ("constraints[0]",), ("only indoors.",), ())
    assert retention_faults([bare], result) == ()


def test_the_retention_fault_names_the_proposal_the_position_refers_to() -> None:
    flag = ScopeFlag("m9", "summary", 2, ("m1", "m2"), (), ("float switch",), answer=2)
    assert retention_faults([flag], candidates("A"))[0].startswith(
        "candidates[2] of named proposal 2: its features[0] is held by no candidate of this "
        "answer; keep that candidate"
    )


def test_a_short_feature_is_held_only_by_the_same_concept() -> None:
    """Mac minor 4: "a" or "is that" is a phrase of almost anything."""
    result = candidates("A")
    for short in ("a", "is that", "the"):
        flag = ScopeFlag("m9", "framing", 9, ("constraints[0]",), ("a is that the.",), (short,))
        assert retention_faults([flag], result) != ()
    flag = ScopeFlag("m9", "unnamed", 9, (), (), ("timer",))
    assert retention_faults([flag], result) == ()  # same concept in a kept candidate


def test_an_id_alone_never_keeps_a_candidate_and_every_candidate_is_held() -> None:
    """Mac review of v3, MAT-2: id theft (a) and an unnamed part dropped (b)."""
    idea, _, _ = valid()
    result = candidates("A")
    snapshot = answer_snapshot(result, idea)
    assert [f.rule for f in snapshot] == ["unnamed"] * 3 + ["framing"] * 2
    # (b) the framing candidates go, and so does unnamed candidates[1] (its "lamp").
    dropped = result.model_copy(
        update={"candidates": (result.candidates[0], result.candidates[2]), "combinations": ()}
    )
    faults = retention_faults(snapshot, dropped)
    assert faults and faults[0].startswith("candidates[1] of named proposal 1: its features[")
    # (a) candidates[0] takes candidates[1]'s id: the id alone keeps nothing.
    thief = result.candidates[0].model_copy(
        update={
            "mcu": result.candidates[0].mcu.model_copy(
                update={"mcu_id": result.candidates[1].mcu.mcu_id}
            )
        }
    )
    stolen = dropped.model_copy(update={"candidates": (thief, result.candidates[2])})
    assert retention_faults(snapshot, stolen) == faults
    named = [f for f in snapshot if f.rule != "unnamed"]
    lamp = ScopeFlag(
        result.candidates[1].mcu.mcu_id, "framing", 1, ("constraints[0]",), (), ("lamp",)
    )
    assert [r["outcome"] for r in scope_outcomes([lamp], stolen)] == ["set_aside_as_background"]
    assert len(scope_outcomes([*named, *named], dropped)) == 2  # first naming only


def _keep(result: MCUDecomposition, keep: set[int], *, combinations: bool) -> MCUDecomposition:
    return result.model_copy(
        update={
            "candidates": tuple(c for i, c in enumerate(result.candidates) if i in keep),
            "combinations": result.combinations if combinations else (),
        }
    )


def test_a_real_part_whose_concepts_live_elsewhere_is_still_held() -> None:
    """Fourth-round review (material): candidates[2] ("Sensor enables Timer.") has only
    concepts other candidates also carry; dropping it, its relationship and the
    combination is refused by sentences, relationships and combinations."""
    idea, _, _ = valid()
    result = candidates("A")
    flags = answer_snapshot(result, idea)
    combos = combination_snapshot(result, idea)
    dropped = _keep(result, {0, 1}, combinations=False)
    faults = retention_faults(flags, dropped, combos)
    assert faults == (
        "candidates[2] of named proposal 1: no candidate of this answer states exactly its "
        "statement; keep that candidate as it was",
    )
    # Every real part kept, but the combination deleted.
    assert retention_faults(flags, _keep(result, {0, 1, 2}, combinations=False), combos) == (
        "combinations[0] of named proposal 1: its kept members and the relationships between "
        "them are stated by no one combination of this answer; keep that combination (without "
        "any member set aside as background)",
    )
    # A relationship changed ("enables" to "controls").
    rel = result.candidates[2].mcu.relationships[0].model_copy(update={"relation": "controls"})
    changed = _with(_keep(result, {0, 1, 2}, combinations=True), 2, relationships=(rel,))
    assert retention_faults(flags, changed, combos) == (
        "candidates[2] of named proposal 1: the candidate stating exactly its statement lacks "
        "its relationships[0]; keep that candidate as it was",
    )
    # Setting the two framing candidates aside, everything else kept, passes.
    assert retention_faults(flags, _keep(result, {0, 1, 2}, combinations=True), combos) == ()


def test_an_unnamed_featureless_part_is_held_by_its_sentence() -> None:
    idea, _, _ = valid()
    result = candidates("A")
    bare = _with(result, 1, features=(), relationships=())
    flags = answer_snapshot(bare, idea)
    assert flags[1].rule == "unnamed" and flags[1].features == ()
    assert retention_faults(flags, _keep(bare, {0, 2}, combinations=False)) == (
        "candidates[1] of named proposal 1: no candidate of this answer states exactly its "
        "statement; keep that candidate as it was",
    )


def _combined(
    result: MCUDecomposition,
    members: tuple[str, ...],
    relations: tuple[object, ...] = (),
    **changes: object,
) -> MCUDecomposition:
    item = result.combinations[0]
    combination = item.combination.model_copy(
        update={"member_ids": members, "relationships": relations, **changes}
    )
    return result.model_copy(
        update={"combinations": (item.model_copy(update={"combination": combination}),)}
    )


def test_fifth_round_counterexamples_are_refused_and_correct_answers_pass() -> None:
    from novelty_harness.domain.mcu import MCURelationship

    idea, _, _ = valid()
    base = candidates("A")
    ids = [c.mcu.mcu_id for c in base.candidates]
    enables = MCURelationship(subject=ids[2], relation="enables", object=ids[1])
    first = _combined(base, (ids[1], ids[2]), (enables,))
    flags, combos = answer_snapshot(first, idea), combination_snapshot(first, idea)
    message = (
        "combinations[0] of named proposal 1: its kept members and the relationships between "
        "them are stated by no one combination of this answer; keep that combination (without "
        "any member set aside as background)"
    )
    kept = _keep(first, {0, 1, 2}, combinations=True)
    assert retention_faults(flags, kept, combos) == ()  # framing set aside: correct
    # 1(i) the combination's relationship dropped; 1(ii) its members swapped.
    assert retention_faults(flags, _combined(kept, (ids[1], ids[2])), combos) == (message,)
    assert retention_faults(flags, _combined(kept, (ids[0], ids[1]), ()), combos) == (message,)
    # 2: a combination with a framing member; its real members must stay combined.
    framed = _combined(base, (ids[1], ids[2], ids[4]), (enables,))
    flags, combos = answer_snapshot(framed, idea), combination_snapshot(framed, idea)
    real = _combined(kept, (ids[1], ids[2]), (enables,))
    assert retention_faults(flags, _keep(framed, {0, 1, 2}, combinations=False), combos) == (
        message,
    )
    assert retention_faults(flags, real, combos) == ()
    # 3: real parts folded into a larger candidate with a mechanism.
    folded = _with(
        _keep(base, {0, 1, 2}, combinations=False),
        0,
        statement="Sensor controls relay. Timer controls lamp.",
        mechanism="Sensor controls relay. Timer controls lamp.",
    )
    flags = answer_snapshot(_keep(base, {0, 1, 2}, combinations=False), idea)
    assert any("states exactly its statement" in f for f in retention_faults(flags, folded))


def test_a_summary_stated_as_a_combination_is_not_refused_for_its_own_words() -> None:
    """Fifth round (material 3): a summary's feature found only in its support (a
    heading word) goes with it once a combination states it."""
    from novelty_harness.domain.mcu import MCUFeature

    idea, _, _ = valid()
    base = _keep(candidates("A"), {0, 1, 2}, combinations=False)
    ids = [c.mcu.mcu_id for c in base.candidates]
    summary = base.candidates[0].model_copy(
        update={
            "mcu": base.candidates[0].mcu.model_copy(
                update={
                    "mcu_id": "mcu_sum",
                    "statement": "Sensor controls relay. Timer controls lamp.",
                    "features": (MCUFeature(feature_id="f_loop", concept="control loop"),),
                    "relationships": (),
                }
            )
        }
    )
    first = base.model_copy(update={"candidates": (*base.candidates, summary)})
    flags = answer_snapshot(first, idea)
    assert flags[3].rule == "summary"
    item = candidates("A").combinations[0]
    stated = base.model_copy(
        update={
            "combinations": (
                item.model_copy(
                    update={
                        "combination": item.combination.model_copy(
                            update={
                                "member_ids": (ids[0], ids[1]),
                                "statement": "Sensor controls relay. Timer controls lamp.",
                            }
                        )
                    }
                ),
            )
        }
    )
    assert retention_faults(flags, stated, combination_snapshot(first, idea)) == ()
    assert retention_faults(flags, base) != ()  # dropped without a combination


def test_sixth_round_an_unnamed_part_keeps_its_fields_and_its_own_structure() -> None:
    idea, _, _ = valid()
    base = _keep(candidates("A"), {0, 1, 2}, combinations=True)
    rich = _with(base, 0, mechanism="Sensor controls relay.", purpose="controls relay")
    flags = answer_snapshot(rich, idea)
    combos = combination_snapshot(rich, idea)
    assert retention_faults(flags, rich, combos) == ()
    # 1: the mechanism and purpose dropped.
    assert retention_faults(flags, base, combos) == (
        "candidates[0] of named proposal 1: the candidate stating exactly its statement lacks "
        "its mechanism, purpose; keep that candidate as it was",
    )
    # 2: stripped to a shell, its features and relationship moved to another candidate.
    shell = _with(rich, 2, features=(), relationships=())
    moved = rich.candidates[2].mcu
    donor = _with(
        shell,
        1,
        features=(*shell.candidates[1].mcu.features, *moved.features),
        relationships=(*shell.candidates[1].mcu.relationships, *moved.relationships),
    )
    assert retention_faults(flags, donor, combos) == (
        "candidates[2] of named proposal 1: the candidate stating exactly its statement lacks "
        "its features[0], features[1], relationships[0]; keep that candidate as it was",
    )


def test_sixth_round_a_later_summary_can_be_stated_as_a_combination() -> None:
    """Counterexample 4: a candidate snapshotted as unnamed and named a summary only in a
    later answer is held as a summary, so its re-ask can be followed."""
    idea, _, _ = valid()
    base = candidates("A")
    sec = base.candidates[1].model_copy(
        update={
            "mcu": base.candidates[1].mcu.model_copy(
                update={
                    "mcu_id": "mcu_sec",
                    "statement": "Sensor controls relay. Timer controls lamp.",
                }
            )
        }
    )
    first = base.model_copy(
        update={
            "candidates": (base.candidates[0], sec, *base.candidates[2:]),
            "combinations": (),
        }
    )
    second = base.model_copy(
        update={"candidates": (base.candidates[0], sec, *base.candidates[1:3]), "combinations": ()}
    )
    one, two = answer_snapshot(first, idea), answer_snapshot(second, idea, answer=2)
    assert one[1].rule == "unnamed" and two[1].rule == "summary"
    stated = _combined(
        _keep(base, {0, 1, 2}, combinations=True),
        (base.candidates[0].mcu.mcu_id, base.candidates[1].mcu.mcu_id),
        statement="Sensor controls relay. Timer controls lamp.",
    )
    assert retention_faults((*one, *two), stated) == ()


def test_sixth_round_a_summary_relationship_moves_to_its_combination() -> None:
    from novelty_harness.domain.mcu import MCUFeature, MCURelationship

    idea, _, _ = valid()
    base = _keep(candidates("A"), {0, 1, 2}, combinations=False)
    ids = [c.mcu.mcu_id for c in base.candidates]
    features = (
        MCUFeature(feature_id="f_relay", concept="relay"),
        MCUFeature(feature_id="f_lamp", concept="lamp"),
    )
    powers = MCURelationship(subject="f_relay", relation="powers", object="f_lamp")
    summary = base.candidates[0].model_copy(
        update={
            "mcu": base.candidates[0].mcu.model_copy(
                update={
                    "mcu_id": "mcu_sum",
                    "statement": "Sensor controls relay. Timer controls lamp.",
                    "features": features,
                    "relationships": (powers,),
                }
            )
        }
    )
    flags = answer_snapshot(
        base.model_copy(update={"candidates": (*base.candidates, summary)}), idea
    )
    statement = "Sensor controls relay. Timer controls lamp."
    plain = _combined(candidates("A"), (ids[0], ids[1]), statement=statement)
    plain = plain.model_copy(update={"candidates": base.candidates})
    assert retention_faults(flags, plain) == (
        "candidates[3] of named proposal 1: its relationships[0] is held by no candidate or "
        "combination relationship of this answer; move it to the combination that states it",
    )
    link = MCURelationship(subject=ids[0], relation="powers", object=ids[1])
    linked = _combined(plain, (ids[0], ids[1]), (link,), statement=statement)
    assert retention_faults(flags, linked) == ()


def test_seventh_round_feature_list_and_stem_forms() -> None:
    from novelty_harness.domain.mcu import MCUFeature

    idea, _, _ = valid()
    base = _keep(candidates("A"), {0, 1, 2, 3}, combinations=True)
    # A framing candidate whose feature is a stem of its sentence can be set aside.
    indoor = _with(base, 3, features=(MCUFeature(feature_id="f_in", concept="indoor"),))
    flags = answer_snapshot(indoor, idea)
    assert flags[3].rule == "framing"
    assert retention_faults(flags, _keep(indoor, {0, 1, 2}, combinations=True)) == ()
    # An unnamed candidate's feature stays in its own list, not only in its statement.
    extra = MCUFeature(feature_id="f_cr", concept="controls relay")
    listed = _with(base, 0, features=(*base.candidates[0].mcu.features, extra))
    flags = answer_snapshot(listed, idea)
    assert retention_faults(flags, base) == (
        "candidates[0] of named proposal 1: the candidate stating exactly its statement lacks "
        "its features[2]; keep that candidate as it was",
    )


def test_an_id_alone_never_records_a_featureless_candidate_as_kept() -> None:
    """Mac review of v4, m3: "Only indoors." has no features; another candidate taking
    its id does not keep it."""
    idea, _, _ = valid()
    result = candidates("A")
    flags = [f for f in answer_snapshot(result, idea) if f.rule == "framing"]
    assert flags[0].features == ()
    thief = _with(_keep(result, {0, 1, 2}, combinations=True), 0, mcu_id=flags[0].mcu_id)
    assert scope_outcomes(flags, thief)[0]["outcome"] == "set_aside_as_background"


def test_a_summary_relationship_is_not_held_by_a_lookalike() -> None:
    """Mac review of v5, MAT-B (replaces the ninth round's lookalike rule): "sensor unit
    controls relay" is not held by "Sensor controls relay"; exact match only."""
    from novelty_harness.domain.mcu import MCUFeature, MCURelationship

    idea, _, _ = valid()
    base = _keep(candidates("A"), {0, 1, 2}, combinations=False)
    features = (
        MCUFeature(feature_id="f_unit", concept="sensor unit"),
        MCUFeature(feature_id="f_relay", concept="relay"),
    )
    rel = MCURelationship(subject="f_unit", relation="controls", object="f_relay")
    summary = base.candidates[0].model_copy(
        update={
            "mcu": base.candidates[0].mcu.model_copy(
                update={
                    "mcu_id": "mcu_sum",
                    "statement": "Sensor controls relay. Timer controls lamp.",
                    "features": features,
                    "relationships": (rel,),
                }
            )
        }
    )
    flags = answer_snapshot(
        base.model_copy(update={"candidates": (*base.candidates, summary)}), idea
    )
    assert flags[3].rule == "summary"
    moved = [f for f in retention_faults(flags, base) if "relationships" in f]
    assert moved == [
        "candidates[3] of named proposal 1: its relationships[0] is held by no candidate or "
        "combination relationship of this answer; move it to the combination that states it"
    ]


def test_a_framing_part_kept_with_a_mechanism_is_never_recorded_as_set_aside() -> None:
    """Review of ADR-115 v2: a framing candidate kept as a part with a mechanism, having
    dropped a framing feature that is no phrase of it, passes retention and is searched;
    it must be recorded as kept, never listed as background."""
    from novelty_harness.domain.mcu import MCUFeature

    idea, _, _ = valid()
    base = candidates("A")
    energy = base.candidates[4].mcu
    extra = MCUFeature(feature_id="f_control", concept="control")
    first = _with(base, 4, features=(*energy.features, extra))
    flags = answer_snapshot(first, idea)
    final = _with(_keep(first, {0, 1, 2, 4}, combinations=False), 3, mechanism=energy.statement)
    final = _with(final, 3, features=energy.features)
    validate_part_scope(final, idea)
    assert retention_faults(flags, final) == ()
    rows = {r["first_position"]: r["outcome"] for r in scope_outcomes(flags, final)}
    assert rows == {3: "set_aside_as_background", 4: "kept_with_mechanism"}
