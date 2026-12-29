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
        "cut_pairs": [],
    }
    assert [r.rank for r in rows] == sorted(r.rank for r in rows)


def test_the_report_lists_each_element_and_refuses_a_malformed_row() -> None:
    import pytest

    from novelty_harness.reporting.background_notice import BackgroundNotice, _ranked
    from novelty_harness.reporting.reader import _ranked_lines

    _, _, _, (_, _, rows) = _cases(5, [GAUGE_P, LID_P, STEP1, STEP2], [DEVICE, SEQ])
    parsed = _ranked({"ranked_elements": [r.record() for r in rows]})
    assert [p[:5] for p in parsed] == [
        ("B", "comb_steps", "Together", "combination", "combination"),
        ("B", "mcu_s2", "Valve opens", "part", "step-like"),
        ("B", "mcu_lid", "Lid", "part", "other"),
    ]
    text = "\n".join(_ranked_lines(BackgroundNotice(items=(), ranked=parsed)))
    assert "Reading B's part mcu\\_s2 (Valve opens), place" in text
    assert "listed only, not checked against sources." in text
    assert _ranked_lines(None) == [] and _ranked_lines(BackgroundNotice(items=())) == []
    empty = _ranked_lines(BackgroundNotice(items=(), ranked=()))
    assert empty[-1] == "- none: every target was judged in full."
    bad_rows = [
        {"ranked_elements": [{"reading": "C"}]},
        {"ranked_elements": [{**rows[0].record(), "rank": 0}]},
        {"ranked_elements": [{**rows[0].record(), "tier": "core"}]},
        {"ranked_elements": [{**rows[0].record(), "features": True}]},
        {},
    ]
    for bad in bad_rows:
        with pytest.raises(ValueError):
            _ranked(bad)


def test_a_carried_member_is_named_with_its_combination_in_the_report() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice, _ranked
    from novelty_harness.reporting.reader import _ranked_lines

    row = {
        "reading": "B",
        "item_id": "mcu_x0",
        "label": "Item 0",
        "kind": "part",
        "tier": "member",
        "rank": 7,
        "carried_to": ["comb_device"],
        "features": 1,
        "cut_pairs": [],
    }
    text = "\n".join(
        _ranked_lines(BackgroundNotice(items=(), ranked=_ranked({"ranked_elements": [row]})))
    )
    assert "place 7: 1 feature(s) checked with combination(s) comb\\_device." in text


def test_the_pipeline_needs_the_structural_scope_and_the_record() -> None:
    import pytest

    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="the ranking cap and its record go together"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            ranked_core=8,
        )
    with pytest.raises(ValueError, match="the ranking cap needs the structural scope"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            ranked_core=8,
            on_ranked_elements=lambda rows: None,
            on_ranked_refusal=lambda pairs: None,
        )
    with pytest.raises(ValueError, match="the ranking cap and its record go together"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            alignment_rule="call-confirmed-v2",
            structural_scope=True,
            on_structural_set_aside=lambda rows: None,
            ranked_core=8,
            on_ranked_elements=lambda rows: None,
        )


def test_the_rule_is_a_known_verdict_rule_name() -> None:
    from novelty_harness.adjudication.disagreement_scope import RANKED_CORE, VERDICT_RULES

    assert RANKED_CORE == "ranked-core-v1" and RANKED_CORE in VERDICT_RULES


def test_restricted_alignment_keeps_pairs_between_core_parts_only() -> None:
    from novelty_harness.mcu.ranked_core import restrict_alignment

    a, b, aligned, (left, right, rows) = _cases(5, [GAUGE_P, LID_P, STEP1, STEP2], [DEVICE, SEQ])
    restricted = restrict_alignment(aligned, left, right)
    kept_l = {c.mcu.mcu_id for c in left.candidates}
    kept_r = {c.mcu.mcu_id for c in right.candidates}
    assert all(p.left_mcu_id in kept_l and p.right_mcu_id in kept_r for p in restricted.pairs)
    assert set(restricted.unmatched_right) == kept_r - {p.right_mcu_id for p in restricted.pairs}
    assert upper_bound(left, right, restricted) == 5


# Review round 1.


def test_a_member_with_no_features_is_listed_only() -> None:
    bare = [
        _named(part(f"mcu_x{i}", [f"Tank {i} holds water."], []), f"Tank {i}") for i in range(3)
    ]
    device = combo(
        "comb_device",
        ["mcu_pump", "mcu_valve", *[f"mcu_x{i}" for i in range(3)]],
        [PUMP],
    )
    _, _, _, (_, _, rows) = _cases(4, bare, [device])
    assert rows and all(r.carried_to == () and r.features == 0 for r in rows)


def test_an_open_pair_never_moves_a_part_and_a_cut_one_is_reported() -> None:
    from novelty_harness.mcu.alignment import DecompositionAlignment
    from novelty_harness.mcu.ranked_core import restrict_alignment
    from novelty_harness.reporting.background_notice import BackgroundNotice, _ranked
    from novelty_harness.reporting.reader import _ranked_lines

    a, b, aligned, _ = _cases(8, [GAUGE_P, LID_P], [])
    pairs = [p.model_dump() for p in aligned.pairs]
    pairs.append(
        {
            **pairs[1],
            "right_mcu_id": "mcu_lid",
            "relation": "UNRESOLVED",
            "relationship_differences": ["Valve or lid?"],
        }
    )
    opened = DecompositionAlignment.model_validate(
        {**aligned.model_dump(), "pairs": pairs, "unmatched_right": ["mcu_gauge"]}
    )
    assert upper_bound(a, b, opened) == 4
    # Review round 2 (choice A): each part keeps its own place; the lid does not ride in
    # on the valve, and the valve is never dragged out by the lid.
    left, right, rows = apply_ranked_core(a, b, opened, 3)
    assert [r.item_id for r in rows] == ["mcu_lid"]
    assert rows[0].cut_pairs == (("A:mcu_valve", "UNRESOLVED"),)
    assert not any(
        p.relation == "UNRESOLVED" for p in restrict_alignment(opened, left, right).pairs
    )
    text = "\n".join(
        _ranked_lines(
            BackgroundNotice(
                items=(), ranked=_ranked({"ranked_elements": [r.record() for r in rows]})
            )
        )
    )
    assert "Reading A's core part mcu\\_valve: the two readings left open whether it is " in text
    assert "that open question was set aside by the cap." in text
    left, right, rows = apply_ranked_core(a, b, opened, 2)
    assert {r.item_id for r in rows} == {"mcu_gauge", "mcu_lid"}


def test_a_shown_pair_across_the_cut_is_still_shown() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _ranked_lines

    row = (
        "B",
        "mcu_lid",
        "Lid",
        "part",
        "other",
        6,
        (),
        1,
        (("A:mcu_valve", "SEPARATE_PARTS_SHARED_TEXT"),),
    )
    text = "\n".join(_ranked_lines(BackgroundNotice(items=(), ranked=(row,))))
    assert "were compared as separate parts shared text; shown here only." in text


def test_a_reading_left_with_no_parts_stops_the_run() -> None:
    import pytest

    a = reading("INDEPENDENCE_FOCUSED", [LID_P], [])
    b = reading("RELATIONSHIP_FOCUSED", [*_shared(), GAUGE_P], [DEVICE])
    aligned = asyncio.run(align_decompositions(a, b))
    with pytest.raises(ValueError, match="would leave reading A with no parts"):
        apply_ranked_core(a, b, aligned, 2)


def test_ordinary_component_wording_is_not_step_like() -> None:
    for text in (
        "A first valve closes the inlet.",
        "The gauge sits next to the tank.",
        "The pump then fills the tank when the float drops.",
    ):
        assert not step_like(MCUCandidate.model_validate(part("mcu_c", [text], ["c"])))
    for text in (
        "First, the pump runs.",
        "The pump runs; then the valve opens.",
        "Step 3 ends.",
        "Step one: the pump runs.",
        "(i) The pump starts.",
        "(a) The valve opens.",
        "b) The valve closes.",
    ):
        assert step_like(MCUCandidate.model_validate(part("mcu_c", [text], ["c"])))


def test_an_earlier_rules_line_says_when_its_combination_was_cut() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _ranked_lines, _typed_lines

    cut = (("A", "comb_x", "Together", "combination", "combination", 1, (), 2, ()),)
    typed = (
        ("A", "constraint", "mcu_c", "Indoors", "constraints[0]", ("whole idea",), ("comb_x",)),
    )
    notice = BackgroundNotice(items=(), typed=typed, ranked=cut)
    assert "comb\\_x, which was beyond the maximum of targets and is listed only" in "\n".join(
        _typed_lines(notice)
    )
    assert "the 2 feature(s) carried onto it" in "\n".join(_ranked_lines(notice))


def _lid_open(max_targets=8):
    from novelty_harness.mcu.alignment import DecompositionAlignment

    a, b, aligned, _ = _cases(max_targets, [GAUGE_P, LID_P], [])
    pairs = [p.model_dump() for p in aligned.pairs]
    pairs.append({**pairs[1], "right_mcu_id": "mcu_lid", "relation": "UNRESOLVED"})
    opened = DecompositionAlignment.model_validate(
        {**aligned.model_dump(), "pairs": pairs, "unmatched_right": ["mcu_gauge"]}
    )
    return a, b, opened


def test_open_pairs_across_the_cut_are_found_on_either_side() -> None:
    """Step 2: an open pair with either part, or both, beyond the cut."""
    from novelty_harness.mcu.ranked_core import open_pairs_across_cut

    a, b, opened = _lid_open()
    assert open_pairs_across_cut(opened, a, b) == ()
    left, right, _ = apply_ranked_core(a, b, opened, 3)
    assert open_pairs_across_cut(opened, left, right) == (
        ("A:mcu_valve", "B:mcu_lid", "UNRESOLVED"),
    )
    both = opened.model_copy(
        update={
            "pairs": (
                *opened.pairs,
                opened.pairs[1].model_copy(
                    update={
                        "left_mcu_id": "mcu_valve",
                        "right_mcu_id": "mcu_gauge",
                        "relation": "DISTINCT",
                    }
                ),
            )
        }
    )
    left, right, _ = apply_ranked_core(a, b, both, 2)
    found = open_pairs_across_cut(both, left, right)
    assert ("A:mcu_valve", "B:mcu_gauge", "DISTINCT") in found
    # Both sides beyond the cut (review round 7, m4).
    left, right, _ = apply_ranked_core(a, b, opened, 1)
    assert "mcu_valve" not in {c.mcu.mcu_id for c in left.candidates}
    assert "mcu_lid" not in {c.mcu.mcu_id for c in right.candidates}
    assert ("A:mcu_valve", "B:mcu_lid", "UNRESOLVED") in open_pairs_across_cut(opened, left, right)
    # A settled pair across the cut is not an open pair.
    settled = opened.model_copy(update={"pairs": opened.pairs[:2]})
    left, right, _ = apply_ranked_core(a, b, settled, 1)
    assert open_pairs_across_cut(settled, left, right) == ()


def test_the_pipeline_cuts_nothing_and_records_the_refusal(monkeypatch) -> None:
    """Step 2, material check: a run never goes on capped when an open pair crosses the
    cut. The readings go on whole and the refusal is recorded for the finish check."""
    import pytest

    from novelty_harness.intake import pipeline

    a, b, opened = _lid_open()
    seen: dict[str, object] = {}

    class Stop(Exception):
        pass

    async def aligned_as_called(left, right, **kwargs):
        return opened

    async def reconcile(idea, left, right, aligned, **kwargs):
        seen["left"], seen["right"], seen["aligned"] = left, right, aligned
        raise Stop

    monkeypatch.setattr(pipeline, "align_decompositions", aligned_as_called)
    monkeypatch.setattr(pipeline, "reconcile_reference_decompositions", reconcile)
    monkeypatch.setattr(pipeline, "apply_structural_scope", lambda x, y, **k: (x, y, ()))
    for limit, refused in ((3, [["A:mcu_valve", "B:mcu_lid", "UNRESOLVED"]]), (8, [])):
        components = pipeline.UnderstandingComponents(
            type("Runner", (), {"audits": []})(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            alignment_rule="call-confirmed-v2",
            structural_scope=True,
            on_structural_set_aside=lambda rows: None,
            ranked_core=limit,
            on_ranked_elements=lambda rows: seen.__setitem__("rows", rows),
            on_ranked_refusal=lambda pairs: seen.__setitem__("refusal", pairs),
        )
        components.decomposition_a, components.decomposition_b = a, b
        components.sufficiency = object()  # type: ignore[assignment]
        monkeypatch.setattr(components, "_require_idea", lambda idea: None)
        with pytest.raises(Stop):
            import asyncio

            asyncio.run(components.reconcile(object(), tuple(c.mcu for c in a.candidates)))  # type: ignore[arg-type]
        assert seen["refusal"] == refused
        assert seen["rows"] == []
        assert seen["left"] == a and seen["right"] == b and seen["aligned"] == opened
    # A cap that cuts with no open pair crossing still applies (review round 7, m4).
    settled = opened.model_copy(update={"pairs": opened.pairs[:2]})

    async def settled_as_called(left, right, **kwargs):
        return settled

    monkeypatch.setattr(pipeline, "align_decompositions", settled_as_called)
    components = pipeline.UnderstandingComponents(
        type("Runner", (), {"audits": []})(),  # type: ignore[arg-type]
        reconciliation_profile="mcu-reference-plan-v1",
        part_scope=True,
        alignment_rule="call-confirmed-v2",
        structural_scope=True,
        on_structural_set_aside=lambda rows: None,
        ranked_core=2,
        on_ranked_elements=lambda rows: seen.__setitem__("rows", rows),
        on_ranked_refusal=lambda pairs: seen.__setitem__("refusal", pairs),
    )
    components.decomposition_a, components.decomposition_b = a, b
    components.sufficiency = object()  # type: ignore[assignment]
    monkeypatch.setattr(components, "_require_idea", lambda idea: None)
    with pytest.raises(Stop):
        import asyncio

        asyncio.run(components.reconcile(object(), tuple(c.mcu for c in a.candidates)))  # type: ignore[arg-type]
    assert seen["refusal"] == []
    assert {r["item_id"] for r in seen["rows"]} >= {"mcu_gauge", "mcu_lid"}  # type: ignore[union-attr]
    assert seen["right"] != b
