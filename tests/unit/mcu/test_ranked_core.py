"""ADR-134 (Proposed): at most N core targets; the rest are kept as elements by rank."""

import asyncio

from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.models import MCUCandidate
from novelty_harness.mcu.ranked_core import apply_ranked_core, rank_units, step_like, upper_bound
from tests.unit.mcu.test_structural_scope import combo, ids, part, reading

PUMP, VALVE = "The pump fills the tank.", "The valve drains the tank."
GAUGE, LID = "A gauge shows the level.", "The lid is hinged."
S1, S2 = "Step 1: the pump runs until the float rises.", "Then the valve opens."


def _named(c, label):
    c["mcu"]["label"] = label
    return c


def _shared():
    return [
        _named(part("mcu_pump", [PUMP], ["fills tank"]), "Pump"),
        _named(part("mcu_valve", [VALVE], ["drains tank"]), "Valve"),
    ]


def _cases(max_targets, b_extra=(), b_combos=()):
    a = reading("INDEPENDENCE_FOCUSED", _shared(), [])
    b = reading("RELATIONSHIP_FOCUSED", [*_shared(), *b_extra], list(b_combos))
    aligned = asyncio.run(align_decompositions(a, b))
    return a, b, aligned, apply_ranked_core(a, b, aligned, max_targets)


GAUGE_P = _named(part("mcu_gauge", [GAUGE], ["shows level"]), "Gauge")
LID_P = _named(part("mcu_lid", [LID], ["hinged"]), "Lid")
STEP1 = _named(part("mcu_s1", [S1], ["run until float", "float rises"]), "Pump runs")
STEP2 = _named(part("mcu_s2", [S2], ["valve opens"]), "Valve opens")
DEVICE = combo("comb_device", ["mcu_pump", "mcu_valve", "mcu_gauge"], [f"{PUMP} {VALVE} {GAUGE}"])
SEQ = combo("comb_steps", ["mcu_s1", "mcu_s2"], [f"{S1} {S2}"])


def test_within_the_maximum_nothing_changes() -> None:
    a, b, aligned, (left, right, rows) = _cases(8, [GAUGE_P, LID_P], [DEVICE])
    assert upper_bound(a, b, aligned) == 5
    assert left is a and right is b and rows == ()


def test_the_order_is_combinations_pairs_members_steps_then_the_rest() -> None:
    a, b, aligned, _ = _cases(8, [GAUGE_P, LID_P, STEP1, STEP2], [DEVICE, SEQ])
    order = [(u.tier, u.members) for u in rank_units(a, b, aligned)]
    assert [t for t, _ in order] == [
        "combination",
        "combination",
        "pair",
        "pair",
        "member",
        "step-like",
        "step-like",
        "other",
    ]
    assert order[4][1] == (("B", "mcu_gauge"),)
    assert order[-1][1] == (("B", "mcu_lid"),)


def test_beyond_the_cut_parts_become_elements_and_nothing_is_lost() -> None:
    a, b, aligned, (left, right, rows) = _cases(5, [GAUGE_P, LID_P, STEP1, STEP2], [DEVICE, SEQ])
    assert upper_bound(a, b, aligned) == 8
    # The step combination keeps no two core members, so it is no longer a target and
    # its place goes to the next part in line (the first step).
    assert ids(right) == (
        ["mcu_pump", "mcu_valve", "mcu_gauge", "mcu_s1"],
        [("comb_device", ("mcu_pump", "mcu_valve", "mcu_gauge"))],
    )
    assert [(r.reading, r.item_id, r.kind, r.tier, r.carried_to) for r in rows] == [
        ("B", "comb_steps", "combination", "combination", ()),
        ("B", "mcu_s2", "part", "step-like", ()),
        ("B", "mcu_lid", "part", "other", ()),
    ]
    kept = {c.mcu.mcu_id for c in (*left.candidates, *right.candidates)}
    every = {c.mcu.mcu_id for c in (*a.candidates, *b.candidates)}
    assert every == kept | {r.item_id for r in rows if r.kind == "part"}
    assert left == a


def test_a_member_beyond_the_cut_is_checked_on_its_combination() -> None:
    extra = [
        _named(part(f"mcu_x{i}", [f"Part {i} is here."], [f"x{i}"]), f"Item {i}") for i in range(3)
    ]
    device = combo(
        "comb_device",
        ["mcu_pump", "mcu_valve", *[f"mcu_x{i}" for i in range(3)]],
        [PUMP + " " + VALVE + " " + " ".join(f"Part {i} is here." for i in range(3))],
        [("mcu_pump", "mcu_x2")],
    )
    _, _, _, (_, right, rows) = _cases(4, extra, [device])
    (kept_combo,) = right.combinations
    dropped = [r.item_id for r in rows]
    assert len(dropped) == 2 and "mcu_x2" not in dropped  # the linked member ranks first
    assert all(r.carried_to == ("comb_device",) for r in rows)
    assert {f.feature_id for f in kept_combo.combination.features} == {
        f"rank:B:{m}:F1" for m in dropped
    }
    assert not set(dropped) & set(kept_combo.combination.member_ids)
    assert ("mcu_pump", "mcu_x2") in {
        (x.subject, x.object) for x in kept_combo.combination.relationships
    }


def test_sequence_wording_only_lowers_the_rank() -> None:
    assert step_like(MCUCandidate.model_validate(STEP1))
    assert step_like(MCUCandidate.model_validate(STEP2))
    assert not step_like(MCUCandidate.model_validate(GAUGE_P))
    numbered = _named(part("mcu_n", ["2) The pump stops."], ["stops"]), "Stop")
    assert step_like(MCUCandidate.model_validate(numbered))
    # Within the maximum a step-like part stays a target like any other.
    _, _, _, (_, right, rows) = _cases(8, [STEP1], [])
    assert "mcu_s1" in ids(right)[0] and rows == ()


def test_records_carry_rank_and_depth() -> None:
    _, _, _, (_, _, rows) = _cases(5, [GAUGE_P, LID_P, STEP1, STEP2], [DEVICE, SEQ])
    assert rows[1].record() == {
        "reading": "B",
        "item_id": "mcu_s2",
        "label": "Valve opens",
        "kind": "part",
        "tier": "step-like",
        "rank": rows[1].rank,
        "carried_to": [],
        "features": 1,
    }
    assert [r.rank for r in rows] == sorted(r.rank for r in rows)
