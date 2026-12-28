"""ADR-119 amendment (structural-scope-v2): S1 never sets aside, in both readings, a
candidate both readings list for the same text; reading A keeps it as a part."""

from novelty_harness.mcu.structural_scope import apply_structural_scope
from tests.unit.mcu.test_structural_scope import (
    PARTS,
    S1,
    STEPS,
    WHOLE,
    G,
    L,
    W,
    b_with,
    combo,
    ids,
    part,
    reading,
)

SW = "The switch cuts the power."


def _both_list_the_switch_as_a_step():
    """The Mac's counterfactual: a featureless switch is a member of each reading's
    combination, named by no link, whose text holds the switch's sentence."""
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_switch", [SW])],
        [
            combo(
                "comb_a",
                ["mcu_g", "mcu_w", "mcu_switch"],
                [f"{G} {W} {SW}"],
                [("mcu_g", "mcu_w")],
            )
        ],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_bg", [G], ["gear"]), part("mcu_bw", [W], ["widget"]), part("mcu_bs", [SW])],
        [
            combo(
                "comb_b",
                ["mcu_bg", "mcu_bw", "mcu_bs"],
                [f"{G} {W} {SW}"],
                [("mcu_bg", "mcu_bw")],
            )
        ],
    )
    return a, b


def test_v1_drops_a_part_both_readings_list_from_both() -> None:
    a, b = _both_list_the_switch_as_a_step()
    left, right, _ = apply_structural_scope(a, b)
    assert "mcu_switch" not in ids(left)[0] and "mcu_bs" not in ids(right)[0]


def test_v2_keeps_it_as_a_part_in_reading_a() -> None:
    a, b = _both_list_the_switch_as_a_step()
    left, right, records = apply_structural_scope(a, b, keep_shared_steps=True)
    assert "mcu_switch" in ids(left)[0]
    assert ("comb_a", ("mcu_g", "mcu_w", "mcu_switch")) in ids(left)[1]
    assert "mcu_bs" not in ids(right)[0]  # counted once
    assert [(r.reading, r.item_id) for r in records] == [("B", "mcu_bs")]


def test_steps_only_one_reading_lists_still_fold() -> None:
    # Run 17's shape: reading B lists no step, so A's steps fold as under v1, even
    # where they share text with B's parts.
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, *STEPS],
        [combo("comb_steps", ["mcu_s1", "mcu_s2"], [WHOLE])],
    )
    b = b_with(f"{G} {W} {WHOLE}")
    assert apply_structural_scope(a, b, keep_shared_steps=True) == apply_structural_scope(a, b)


def test_a_step_sharing_text_only_with_a_part_of_b_still_folds() -> None:
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_s1", [S1])],
        [combo("comb", ["mcu_g", "mcu_w", "mcu_s1"], [f"{G} {W} {S1}"], [("mcu_g", "mcu_w")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_bg", [G], ["gear"]), part("mcu_bs", [S1], ["drum"])],  # a part, not a step
        [combo("comb_b", ["mcu_bg", "mcu_bs"], [f"{G} {S1} {L}"], [("mcu_bg", "mcu_bs")])],
    )
    assert apply_structural_scope(a, b, keep_shared_steps=True) == apply_structural_scope(a, b)


def test_without_the_rule_nothing_changes() -> None:
    a, b = _both_list_the_switch_as_a_step()
    assert apply_structural_scope(a, b, keep_shared_steps=False) == apply_structural_scope(a, b)


def test_the_pipeline_needs_the_structural_scope_for_the_guard() -> None:
    import pytest

    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="shared-step guard"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            alignment_rule="call-confirmed-v1",
            keep_shared_steps=True,
        )


def test_review_f1_a_chain_through_a_newly_kept_combination_loses_nothing() -> None:
    gx, x, y, z = "Gear spins.", "Part X runs.", "Part Y runs.", "Part Z runs."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [part("mcu_g", [gx], ["gear"]), part("mcu_s", [x]), part("mcu_x", [f"{y} {z}"])],
        [combo("ca", ["mcu_g", "mcu_s", "mcu_x"], [f"{gx} {x} {y} {z} {L}"])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [part("mcu_bs", [x]), part("mcu_by", [f"{z} {L}"])],
        [combo("cb", ["mcu_bs", "mcu_by"], [f"{x} {y} {z} {L}"])],
    )
    left, right, _ = apply_structural_scope(a, b, keep_shared_steps=True)
    a_ids, b_ids = ids(left)[0], ids(right)[0]
    # The part quoted as "Z" is kept in at least one reading, and so is "X".
    assert "mcu_x" in a_ids or "mcu_by" in b_ids
    assert "mcu_s" in a_ids or "mcu_bs" in b_ids


def test_review_f2_partly_overlapping_quotes_count_as_the_same_text() -> None:
    x, y, z = "Part X runs.", "Part Y runs.", "Part Z runs."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_s", [f"{x} {y}"])],
        [combo("ca", ["mcu_g", "mcu_w", "mcu_s"], [f"{G} {W} {x} {y}"], [("mcu_g", "mcu_w")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
            part("mcu_bs", [f"{y} {z}"]),
        ],
        [combo("cb", ["mcu_bg", "mcu_bw", "mcu_bs"], [f"{G} {W} {y} {z}"], [("mcu_bg", "mcu_bw")])],
    )
    v1 = apply_structural_scope(a, b)
    assert "mcu_s" not in ids(v1[0])[0] and "mcu_bs" not in ids(v1[1])[0]
    left, right, _ = apply_structural_scope(a, b, keep_shared_steps=True)
    assert "mcu_s" in ids(left)[0]


def test_review_f4_a_guarded_candidate_is_not_set_aside_by_s2_instead() -> None:
    cup, lid, tap = "The cup is red.", "The lid is shut.", "The tap is open."
    p, q = "Part P is long.", "Part Q is wide."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [part("mcu_s", [f"{cup} {lid}"]), part("mcu_p", [p], ["p"]), part("mcu_q", [q], ["q"])],
        [combo("k", ["mcu_s", "mcu_p", "mcu_q"], [f"{cup} {lid} {p} {q}"], [("mcu_p", "mcu_q")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_b1", [cup], ["cup"]),
            part("mcu_b2", [lid], ["lid"]),
            part("mcu_t", [f"{lid} {tap}"]),
            part("mcu_b3", [p], ["p"]),
            part("mcu_b4", [q], ["q"]),
        ],
        [
            combo("bh", ["mcu_b1", "mcu_b2"], [f"{cup} {lid}"], [("mcu_b1", "mcu_b2")]),
            combo(
                "bt",
                ["mcu_t", "mcu_b3", "mcu_b4"],
                [f"{lid} {tap} {p} {q}"],
                [("mcu_b3", "mcu_b4")],
            ),
        ],
    )
    left, right, _ = apply_structural_scope(a, b, keep_shared_steps=True)
    assert "mcu_s" in ids(left)[0] or "mcu_t" in ids(right)[0]


def test_review_f5_a_quote_cut_before_its_period_still_matches() -> None:
    x, y, z = "Part X runs.", "Part Y runs.", "Part Z runs."
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_s", [f"{x} {y[:-1]}"])],
        [combo("ca", ["mcu_g", "mcu_w", "mcu_s"], [f"{G} {W} {x} {y}"], [("mcu_g", "mcu_w")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
            part("mcu_bs", [f"{y} {z}"]),
        ],
        [combo("cb", ["mcu_bg", "mcu_bw", "mcu_bs"], [f"{G} {W} {y} {z}"], [("mcu_bg", "mcu_bw")])],
    )
    left, _, _ = apply_structural_scope(a, b, keep_shared_steps=True)
    assert "mcu_s" in ids(left)[0]
