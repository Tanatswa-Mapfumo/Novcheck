"""ADR-120 amendment (call-confirmed-v2): in a tie the call settles a pair only when the
parts' own names corroborate it; a strictly best pair settles as under v1."""

from novelty_harness.mcu.alignment import CONFIRMED_NOTE, TIE_CORROBORATED_NOTE
from tests.unit.mcu.test_alignment_call_confirmed import V, X, Z, align, part, readings, relations

V2 = "call-confirmed-v2"


def named(mcu_id, label, excerpts, concepts=(), mechanism=None):
    c = part(mcu_id, excerpts, list(concepts), mechanism)
    c["mcu"]["label"] = label
    return c


def _tie(labels):
    """Two left parts with no features and two right parts, all quoting one sentence."""
    (s, t, bs, bt) = labels
    return readings(
        [named("mcu_p1", s, [Z]), named("mcu_p2", t, [Z])],
        [named("mcu_q1", bs, [Z], ["one"], "m"), named("mcu_q2", bt, [Z], ["two"], "n")],
    )


SWAPPED = (("mcu_p1", "mcu_q2", ()), ("mcu_p2", "mcu_q1", ()))
TRUE = (("mcu_p1", "mcu_q1", ()), ("mcu_p2", "mcu_q2", ()))


async def test_a_swapped_call_on_a_tie_settles_nothing_under_v2() -> None:
    left, right = _tie(("Pump", "Valve", "Pump", "Valve"))
    v1, _ = await align(left, right, *SWAPPED)
    assert "RIGHT_SUBSUMES_LEFT" in relations(v1).values()  # v1 settles the swap
    v2, _ = await align(left, right, *SWAPPED, rule=V2)
    assert set(relations(v2).values()) == {"UNRESOLVED"}


async def test_a_corroborated_call_on_a_tie_settles_and_is_marked() -> None:
    left, right = _tie(("Pump", "Valve", "Pump", "Valve"))
    found, _ = await align(left, right, *TRUE, rule=V2)
    for key in (("mcu_p1", "mcu_q1"), ("mcu_p2", "mcu_q2")):
        assert found[key].relation != "UNRESOLVED"
        assert TIE_CORROBORATED_NOTE in found[key].structural_reasons


async def test_equal_or_generic_names_corroborate_nothing() -> None:
    for labels in (
        ("Unit", "Unit", "Unit", "Unit"),  # equal labels on all four
        ("Control unit", "Control unit", "Control unit", "Control unit"),
        ("Main part", "Main part", "Main part", "Main part"),
    ):
        left, right = _tie(labels)
        found, _ = await align(left, right, *TRUE, rule=V2)
        assert set(relations(found).values()) == {"UNRESOLVED"}, labels


async def test_a_word_every_rival_shares_does_not_count() -> None:
    # "unit" is in every name; only the distinguishing words can corroborate.
    left, right = _tie(("Pump unit", "Valve unit", "Pump unit", "Valve unit"))
    found, _ = await align(left, right, *TRUE, rule=V2)
    assert set(relations(found).values()) != {"UNRESOLVED"}
    found, _ = await align(left, right, *SWAPPED, rule=V2)
    assert set(relations(found).values()) == {"UNRESOLVED"}


async def test_a_label_that_names_the_other_part_corroborates_nothing() -> None:
    # p1's label names both right parts, so its names point both ways.
    left, right = _tie(("Pump feeding the valve", "Valve", "Pump", "Valve"))
    for call in (SWAPPED, TRUE):
        found, _ = await align(left, right, *call, rule=V2)
        assert found[("mcu_p1", "mcu_q1")].relation in ("UNRESOLVED", "SEPARATE_PARTS_SHARED_TEXT")
        assert CONFIRMED_NOTE not in found[("mcu_p1", "mcu_q1")].structural_reasons
        assert CONFIRMED_NOTE not in found[("mcu_p1", "mcu_q2")].structural_reasons


async def test_ids_corroborate_like_labels_without_prefix_or_hash() -> None:
    left, right = readings(
        [named("mcu_pump", "Part", [Z]), named("mcu_valve", "Part", [Z])],
        [
            named("mcu_ref_pump_0123456789abcdef0", "Part", [Z], ["one"], "m"),
            named("mcu_ref_valve_0123456789abcdef1", "Part", [Z], ["two"], "n"),
        ],
    )
    found, _ = await align(
        left,
        right,
        ("mcu_pump", "mcu_ref_pump_0123456789abcdef0", ()),
        ("mcu_valve", "mcu_ref_valve_0123456789abcdef1", ()),
        rule=V2,
    )
    assert found[("mcu_pump", "mcu_ref_pump_0123456789abcdef0")].relation != "UNRESOLVED"


async def test_a_strictly_best_pair_settles_as_under_v1() -> None:
    # Names share nothing, but each pair is best by a margin: v2 changes nothing.
    left, right = readings(
        [named("mcu_a", "Alpha", [Z], ["switch"]), named("mcu_b", "Beta", [V], ["timer"])],
        [
            named("mcu_c", "Gamma", [Z], ["switch"], "m"),
            named("mcu_d", "Delta", [V, X], ["timer"], "n"),
        ],
    )
    call = (("mcu_a", "mcu_c"), ("mcu_b", "mcu_d"))
    v1, _ = await align(left, right, *call)
    v2, _ = await align(left, right, *call, rule=V2)
    assert relations(v1) == relations(v2)
    assert all(TIE_CORROBORATED_NOTE not in p.structural_reasons for p in v2.values())


async def test_v1_bytes_are_unchanged_by_the_amendment() -> None:
    left, right = _tie(("Pump", "Valve", "Pump", "Valve"))
    found, _ = await align(left, right, *TRUE)
    assert all(TIE_CORROBORATED_NOTE not in p.structural_reasons for p in found.values())


async def test_review_a_generic_word_the_rival_lacks_corroborates_nothing() -> None:
    # Case A: a one-sided tie; only "device" links the wrong pair.
    left, right = readings(
        [named("mcu_p", "Pump device", [Z])],
        [
            named("mcu_qv", "Valve device", [Z], ["one"], "m"),
            named("mcu_qi", "Impeller", [Z], ["two"], "n"),
        ],
    )
    found, _ = await align(left, right, ("mcu_p", "mcu_qv", ()), rule=V2)
    assert set(relations(found).values()) == {"UNRESOLVED"}


async def test_review_g_a_swapped_call_through_generic_words_settles_nothing() -> None:
    left, right = readings(
        [named("mcu_p1", "Pump device", [Z]), named("mcu_p2", "Flow gate unit", [Z])],
        [
            named("mcu_q1", "Impeller unit", [Z], ["one"], "m"),
            named("mcu_q2", "Valve device", [Z], ["two"], "n"),
        ],
    )
    found, _ = await align(left, right, ("mcu_p1", "mcu_q2", ()), ("mcu_p2", "mcu_q1", ()), rule=V2)
    assert set(relations(found).values()) == {"UNRESOLVED"}


async def test_review_folds_and_joined_words_corroborate_nothing() -> None:
    for mine, wrong, other in (
        ("Corner guard", "Corn hopper", "Edge shield"),
        ("Heater", "Heat sink", "Warming element"),
        ("Sea lion feeder", "Seal ion detector", "Marine mammal holder"),
    ):
        left, right = readings(
            [named("mcu_p", mine, [Z])],
            [named("mcu_qa", wrong, [Z], ["one"], "m"), named("mcu_qb", other, [Z], ["two"], "n")],
        )
        found, _ = await align(left, right, ("mcu_p", "mcu_qa", ()), rule=V2)
        assert set(relations(found).values()) == {"UNRESOLVED"}, mine


async def test_a_tie_break_names_its_shared_word_for_the_reader(tmp_path) -> None:
    import json

    from novelty_harness.mcu.alignment import TIE_WORD_NOTE, TIE_WORD_PREFIX
    from novelty_harness.reporting import background_notice
    from novelty_harness.reporting.reader import _wording_lines

    assert background_notice.TIE_WORD_PREFIX == TIE_WORD_PREFIX  # the two copies agree
    left, right = _tie(("Pump", "Valve", "Pump", "Valve"))
    found, _ = await align(left, right, *TRUE, rule=V2)
    note = TIE_WORD_NOTE.format(words="pump")
    assert note in found[("mcu_p1", "mcu_q1")].relationship_differences
    pairs = [p.model_dump(mode="json") for p in found.values()]
    (tmp_path / background_notice.ALIGNMENT_RECORD).write_text(json.dumps({"pairs": pairs}))
    rows = background_notice._wording(tmp_path)
    assert ("mcu_p1", "mcu_q1") in {(r[0], r[1]) for r in rows}
    shown = _wording_lines(background_notice.BackgroundNotice(items=(), wording=rows))
    assert f"  - {note}" in shown
    # A strictly best pair (no tie) never carries the note; v1 never does.
    v1, _ = await align(left, right, *TRUE)
    assert not any(
        n.startswith(TIE_WORD_PREFIX) for p in v1.values() for n in p.relationship_differences
    )
