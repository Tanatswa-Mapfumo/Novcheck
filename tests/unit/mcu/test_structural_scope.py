"""ADR-119 (Proposed): steps and the whole configuration are not parts."""

from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.structural_scope import apply_structural_scope
from tests.fixtures.phase2 import candidate, decomposition

S1, S2, S3, S4 = "First the drum turns.", "Then the gear stops.", "Next.", "Last."
WHOLE = f"{S1} {S2} {S3} {S4}"
G, W, L = "The gear is steel.", "The widget is blue.", "The lever is long."


def part(mcu_id, excerpts, concepts=(), questions=()):
    c = candidate(mcu_id, statement=excerpts[0])
    c["source_support"] = list(excerpts)
    c["mcu"]["features"] = [
        {"feature_id": f"F{i}", "concept": x} for i, x in enumerate(concepts, 1)
    ]
    c["mcu"]["relationships"] = []
    c["unresolved_questions"] = list(questions)
    return c


def combo(cid, members, excerpts, links=()):
    return {
        "combination": {
            "combination_id": cid,
            "label": "Together",
            "statement": excerpts[0],
            "member_ids": list(members),
            "relationships": [{"subject": s, "relation": "DRIVES", "object": o} for s, o in links],
            "provenance": {"kind": "implemented", "component": "decomposition", "detail": "x"},
        },
        "source_support": list(excerpts),
    }


def reading(strategy, parts, combos):
    return MCUDecomposition.model_validate(decomposition(strategy, parts, combinations=combos))


def ids(d):
    return [c.mcu.mcu_id for c in d.candidates], [
        (k.combination.combination_id, k.combination.member_ids) for k in d.combinations
    ]


STEPS = [part("mcu_s1", [S1]), part("mcu_s2", [S2])]
PARTS = [part("mcu_g", [G], ["gear"]), part("mcu_w", [W], ["widget"])]


def b_with(text):
    return reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_bg", [G], ["gear"]), part("mcu_bw", [W], ["widget"])],
        [combo("comb_b", ["mcu_bg", "mcu_bw"], [text], [("mcu_bg", "mcu_bw")])],
    )


def test_steps_and_their_combination_are_set_aside_when_another_holds_the_text() -> None:
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, *STEPS],
        [combo("comb_steps", ["mcu_s1", "mcu_s2"], [WHOLE])],
    )
    left, right, records = apply_structural_scope(a, b_with(f"{G} {W} {WHOLE}"))
    assert ids(left) == (["mcu_g", "mcu_w"], [])
    assert right == b_with(f"{G} {W} {WHOLE}")
    assert [(r.reading, r.rule, r.kind, r.item_id, r.held_by_combination) for r in records] == [
        ("A", "step", "combination", "comb_steps", "comb_b"),
        ("A", "step", "candidate", "mcu_s1", "comb_b"),
        ("A", "step", "candidate", "mcu_s2", "comb_b"),
    ]


def test_nothing_is_set_aside_when_no_kept_combination_holds_the_steps_text() -> None:
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, *STEPS],
        [combo("comb_steps", ["mcu_s1", "mcu_s2"], [WHOLE])],
    )
    left, _, records = apply_structural_scope(a, b_with(f"{G} {W}"))
    assert left == a and records == ()


def test_a_step_in_a_combination_that_keeps_two_parts_leaves_the_combination() -> None:
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_s1", [S1])],
        [combo("comb", ["mcu_g", "mcu_w", "mcu_s1"], [f"{G} {W} {S1}"], [("mcu_g", "mcu_w")])],
    )
    left, _, records = apply_structural_scope(a, b_with(L))
    assert ids(left) == (["mcu_g", "mcu_w"], [("comb", ("mcu_g", "mcu_w"))])
    assert [(r.item_id, r.held_by_reading, r.held_by_combination) for r in records] == [
        ("mcu_s1", "A", "comb")
    ]


def test_a_step_with_a_feature_text_outside_a_link_or_a_question_stays_a_part() -> None:
    for step in (
        part("mcu_s1", [S1], ["drum"]),  # a feature
        part("mcu_s1", [S1, L]),  # text outside its combination
        part("mcu_s1", [S1], questions=["Which drum?"]),  # an open question
    ):
        a = reading(
            "INDEPENDENCE_FOCUSED",
            [*PARTS, step],
            [combo("comb", ["mcu_g", "mcu_w", "mcu_s1"], [f"{G} {W} {S1}"])],
        )
        assert apply_structural_scope(a, b_with(L))[2] == ()
    named = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_s1", [S1])],
        [combo("comb", ["mcu_g", "mcu_w", "mcu_s1"], [f"{G} {W} {S1}"], [("mcu_s1", "mcu_g")])],
    )
    assert apply_structural_scope(named, b_with(L))[2] == ()


def test_the_whole_configuration_given_as_a_part_is_set_aside() -> None:
    # Reading A's parts quote their own sentences, outside the whole-arrangement text.
    whole = "The gear and the widget work as one."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        PARTS,
        [combo("comb_a", ["mcu_g", "mcu_w"], [whole], [("mcu_g", "mcu_w")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_all", [whole], ["gear", "widget"]),
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
        ],
        [
            combo(
                "comb_b",
                ["mcu_all", "mcu_bg", "mcu_bw"],
                [f"{whole} {L}"],
                [("mcu_bg", "mcu_bw")],
            )
        ],
    )
    _, right, records = apply_structural_scope(a, b)
    assert ids(right) == (["mcu_bg", "mcu_bw"], [("comb_b", ("mcu_bg", "mcu_bw"))])
    assert [
        (r.reading, r.rule, r.item_id, r.held_by_reading, r.held_by_combination) for r in records
    ] == [("B", "whole-configuration", "mcu_all", "A", "comb_a")]


def test_the_whole_configuration_stays_when_linked_or_needed_as_a_member() -> None:
    whole = f"{G} {W}"
    a = reading(
        "INDEPENDENCE_FOCUSED",
        PARTS,
        [combo("comb_a", ["mcu_g", "mcu_w"], [whole], [("mcu_g", "mcu_w")])],
    )
    linked = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_all", [whole], ["gear"]),
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
        ],
        [combo("comb_b", ["mcu_all", "mcu_bg", "mcu_bw"], [whole], [("mcu_all", "mcu_bg")])],
    )
    assert apply_structural_scope(a, linked)[2] == ()
    needed = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_all", [whole], ["gear"]), part("mcu_bg", [G], ["gear"])],
        [combo("comb_b", ["mcu_all", "mcu_bg"], [whole])],
    )
    assert apply_structural_scope(a, needed)[2] == ()
    partly = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_all", [whole, L], ["gear"]),
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
        ],
        [combo("comb_b", ["mcu_bg", "mcu_bw"], [whole])],
    )
    assert apply_structural_scope(a, partly)[2] == ()  # text outside the combination


def test_the_runner_writes_the_list_into_the_part_scope_record(tmp_path) -> None:
    import json

    from novelty_harness.web.semantic import AlphaSemanticRunner

    runner = AlphaSemanticRunner(object(), recovery_dir=tmp_path)  # type: ignore[arg-type]
    runner.record_structural_set_asides([{"reading": "A", "rule": "step"}])
    record = json.loads((tmp_path / "part-scope-v1.json").read_text())
    assert record["structural_set_asides"] == [{"reading": "A", "rule": "step"}]
    assert record["contract_kind"] == "part-scope-v1"


def test_the_pipeline_refuses_structural_scope_without_its_parts() -> None:
    import pytest

    from novelty_harness.intake.pipeline import UnderstandingComponents

    for kwargs in (
        {"structural_scope": True, "alignment_rule": "mutual-best-v1"},
        {"structural_scope": True, "on_structural_set_aside": print},
    ):
        with pytest.raises(ValueError, match="structural scope"):
            UnderstandingComponents(
                object(),  # type: ignore[arg-type]
                reconciliation_profile="mcu-reference-plan-v1",
                part_scope=True,
                **kwargs,  # type: ignore[arg-type]
            )


def test_s2_never_removes_a_part_both_readings_or_two_parts_quote() -> None:
    # Review M2: each reading's part quotes the other reading's combination text.
    v = "The valve, housing and spring act together."
    h, x = "The housing is round.", "The spring is short."

    def side(strategy):
        return reading(
            strategy,
            [
                part("mcu_v", [v], ["valve"]),
                part("mcu_h", [h], ["housing"]),
                part("mcu_x", [x], ["spring"]),
            ],
            [combo("comb_1", ["mcu_v", "mcu_h", "mcu_x"], [v])],
        )

    assert (
        apply_structural_scope(side("INDEPENDENCE_FOCUSED"), side("RELATIONSHIP_FOCUSED"))[2] == ()
    )
    # Two parts of one reading quote the same text: neither goes, whatever the order.
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [
            part("mcu_p", [v], ["valve"]),
            part("mcu_q", [v], ["seal"]),
            part("mcu_y", [h], ["housing"]),
        ],
        [combo("comb_a", ["mcu_p", "mcu_q", "mcu_y"], [f"{v} {h}"])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_bh", [h], ["housing"]), part("mcu_bx", [x], ["spring"])],
        [combo("comb_b", ["mcu_bh", "mcu_bx"], [v])],
    )
    assert apply_structural_scope(a, b)[2] == ()


def test_s2_never_removes_a_part_the_other_reading_quotes_with_more_text() -> None:
    # Re-review R1: crosswise, each counterpart quotes one more excerpt.
    v, z = "The valve seals the pipe.", "It opens on demand."
    h, x = "The housing is round.", "The spring is short."

    def side(strategy, own, combo_text):
        return reading(
            strategy,
            [
                part("mcu_v", own, ["valve"]),
                part("mcu_h", [h], ["housing"]),
                part("mcu_x", [x], ["spring"]),
            ],
            [combo("comb_1", ["mcu_v", "mcu_h", "mcu_x"], combo_text)],
        )

    a = side("INDEPENDENCE_FOCUSED", [v], [v, z])
    b = side("RELATIONSHIP_FOCUSED", [v, z], [v])
    assert apply_structural_scope(a, b)[2] == ()


def test_s2_does_not_depend_on_the_order_of_the_answer() -> None:
    # Re-review R2: two parts would each leave their combination short.
    e, f, y = "Sentence E.", "Sentence F.", "Sentence Y."
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_b1", [y], ["y"]), part("mcu_b2", ["Sentence Q."], ["q"])],
        [combo("comb_e", ["mcu_b1", "mcu_b2"], [e]), combo("comb_f", ["mcu_b1", "mcu_b2"], [f])],
    )
    found = set()
    for order in ((0, 1), (1, 0)):
        parts = [part("mcu_p", [e], ["p"]), part("mcu_q", [f], ["q"])]
        a = reading(
            "INDEPENDENCE_FOCUSED",
            [parts[i] for i in order] + [part("mcu_y", [y], ["y"])],
            [combo("comb_a", ["mcu_p", "mcu_q", "mcu_y"], [f"{e} {f} {y}"])],
        )
        found.add(tuple(r.item_id for r in apply_structural_scope(a, b)[2]))
    assert found == {()}


def test_s2_never_sets_aside_both_sides_of_a_crosswise_match() -> None:
    # Third review R1': partial overlap and disjoint text, crosswise.
    v, p, q = "The valve seals.", "Sentence P.", "Sentence Q."
    h, x = "The housing is round.", "The spring is short."
    for a_own, a_combo, b_own, b_combo in (
        ([v, p], [v, q], [v, q], [v, p]),
        ([p], [q], [q], [p]),
    ):

        def side(strategy, own, text):
            return reading(
                strategy,
                [
                    part("mcu_v", own, ["valve"]),
                    part("mcu_h", [h], ["housing"]),
                    part("mcu_x", [x], ["spring"]),
                ],
                [combo("comb_1", ["mcu_v", "mcu_h", "mcu_x"], text)],
            )

        a = side("INDEPENDENCE_FOCUSED", a_own, a_combo)
        b = side("RELATIONSHIP_FOCUSED", b_own, b_combo)
        assert apply_structural_scope(a, b)[2] == ()


def test_s2_never_empties_both_readings_through_a_step_or_a_chain() -> None:
    # Fourth review R1'': (a) S1 removes the counterpart; (b) a chain of combinations.
    v = "The valve seals the pipe when the housing and spring press it."
    h, x, w = "The housing is round.", "The spring is short.", "Sentence W."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [
            part("mcu_v", [v], ["valve seals"]),
            part("mcu_h", [h], ["housing"]),
            part("mcu_x", [x], ["spring"]),
        ],
        [],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_bv", ["The valve seals the pipe"]),
            part("mcu_bh", [h], ["housing"]),
            part("mcu_bx", [x], ["spring"]),
        ],
        [combo("comb_b", ["mcu_bv", "mcu_bh", "mcu_bx"], [v])],
    )
    assert not any(r.rule == "whole-configuration" for r in apply_structural_scope(a, b)[2])
    chain_a = reading(
        "INDEPENDENCE_FOCUSED",
        [
            part("mcu_v", [v], ["valve seals"]),
            part("mcu_h", [h], ["housing"]),
            part("mcu_x", [x], ["spring"]),
        ],
        [combo("comb_a", ["mcu_h", "mcu_x"], [w])],
    )
    chain_b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_v", [w], ["valve seals"]),
            part("mcu_h", [h], ["housing"]),
            part("mcu_x", [x], ["spring"]),
        ],
        [combo("comb_b", ["mcu_h", "mcu_x"], [v])],
    )
    assert apply_structural_scope(chain_a, chain_b)[2] == ()


def test_adr140_without_s1_a_step_stays_and_the_whole_configuration_still_leaves() -> None:
    """ADR-140 (typed-decomposition-v1): S1 is off, S2 applies as before."""
    whole = "The gear and the widget work as one."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, *STEPS],
        [
            combo("comb_a", ["mcu_g", "mcu_w"], [whole], [("mcu_g", "mcu_w")]),
            combo("comb_steps", ["mcu_s1", "mcu_s2"], [WHOLE]),
        ],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_all", [whole], ["gear", "widget"]),
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
        ],
        [combo("comb_b", ["mcu_all", "mcu_bg", "mcu_bw"], [f"{whole} {L} {WHOLE}"])],
    )
    with_s1 = apply_structural_scope(a, b)[2]
    assert any(r.rule == "step" for r in with_s1)
    left, right, records = apply_structural_scope(a, b, steps=False)
    assert ids(left)[0] == ["mcu_g", "mcu_w", "mcu_s1", "mcu_s2"]
    assert ids(right)[0] == ["mcu_bg", "mcu_bw"]
    assert [(r.reading, r.rule, r.item_id) for r in records] == [
        ("B", "whole-configuration", "mcu_all")
    ]
