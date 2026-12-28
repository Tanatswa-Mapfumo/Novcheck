"""ADR-118 (Proposed): pairing the two readings' parts by mutual best match."""

import pytest

from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.mcu.alignment import (
    MUTUAL_BEST_NOTE,
    align_decompositions,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM, candidate, decomposition

LAMP = "The widget is a blue widget."
SWITCH = "The gear turns the widget through a lever."


def part(mcu_id, excerpts, concepts, mechanism=None, label="Part", links=()):
    c = candidate(mcu_id, statement=excerpts[0])
    c["source_support"] = list(excerpts)
    c["mcu"]["label"] = label
    c["mcu"]["mechanism"] = mechanism
    c["mcu"]["features"] = [
        {"feature_id": f"F{i}", "concept": concept} for i, concept in enumerate(concepts, 1)
    ]
    c["mcu"]["relationships"] = list(links)
    return c


def readings(left, right):
    return (
        MCUDecomposition.model_validate(decomposition("INDEPENDENCE_FOCUSED", left)),
        MCUDecomposition.model_validate(decomposition("RELATIONSHIP_FOCUSED", right)),
    )


def relations(alignment):
    return {(p.left_mcu_id, p.right_mcu_id): p.relation for p in alignment.pairs}


async def test_same_part_worded_differently_is_paired_with_both_wordings_noted() -> None:
    left, right = readings(
        [part("mcu_lamp", [LAMP], ["lamp"], mechanism=None)],
        [part("mcu_l", [LAMP], ["lamp", "driver"], mechanism="A spring moves the widget.")],
    )
    original = await align_decompositions(left, right)
    assert relations(original) == {("mcu_lamp", "mcu_l"): "UNRESOLVED"}
    paired = await align_decompositions(left, right, rule="mutual-best-v1")
    assert relations(paired) == {("mcu_lamp", "mcu_l"): "RIGHT_SUBSUMES_LEFT"}
    (only,) = paired.pairs
    assert MUTUAL_BEST_NOTE in only.structural_reasons
    assert (
        "Worded differently (how it works): A: (none); B: A spring moves the widget."
        in only.relationship_differences
    )


async def test_a_cross_pair_from_a_shared_excerpt_is_dropped_once_both_are_paired() -> None:
    left, right = readings(
        [part("mcu_lamp", [LAMP], ["lamp"]), part("mcu_switch", [SWITCH], ["switch"])],
        [
            part("mcu_l", [LAMP], ["lamp"], mechanism="x"),
            # B's switch also quotes the lamp sentence: a shared excerpt, not the same part.
            part("mcu_s", [SWITCH, LAMP], ["switch"], mechanism="y"),
        ],
    )
    original = relations(await align_decompositions(left, right))
    assert ("mcu_lamp", "mcu_s") in original
    paired = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    assert set(paired) == {("mcu_lamp", "mcu_l"), ("mcu_switch", "mcu_s")}
    assert "UNRESOLVED" not in paired.values()


async def test_a_tie_pairs_nothing_and_stays_unresolved() -> None:
    left, right = readings(
        [part("mcu_switch", [SWITCH], [])],
        [
            part("mcu_s", [SWITCH], ["switch"], mechanism="x"),
            part("mcu_t", [SWITCH, LAMP], ["timer"], mechanism="y"),
        ],
    )
    paired = await align_decompositions(left, right, rule="mutual-best-v1")
    assert relations(paired) == {
        ("mcu_switch", "mcu_s"): "UNRESOLVED",
        ("mcu_switch", "mcu_t"): "UNRESOLVED",
    }
    assert not any(MUTUAL_BEST_NOTE in p.structural_reasons for p in paired.pairs)


async def test_labels_alone_never_pair() -> None:
    left, right = readings(
        [part("mcu_a", [LAMP], ["lamp"], label="Same name")],
        [part("mcu_b", [SWITCH], ["switch"], label="Same name")],
    )
    paired = await align_decompositions(left, right, rule="mutual-best-v1")
    assert paired.pairs == ()


async def test_the_align_call_mapping_a_part_elsewhere_blocks_the_pair() -> None:
    left, right = readings(
        [part("mcu_lamp", [LAMP], ["lamp"]), part("mcu_other", [SWITCH], ["x"])],
        [part("mcu_l", [LAMP], ["light"], mechanism="x"), part("mcu_s", [SWITCH], ["y"])],
    )
    proposal = {
        "prompt_version": "alignment-v2",
        "mappings": [
            {
                "left_mcu_id": "mcu_other",
                "right_mcu_id": "mcu_l",
                "feature_pairs": [],
                "explanation": "The call maps this part elsewhere",
            }
        ],
    }
    original = await align_decompositions(left, right)
    assert ("mcu_other", "mcu_l") not in relations(original)
    # The call may map only listed pairs; list the contradicting pair as unresolved.
    left2, right2 = readings(
        [part("mcu_lamp", [LAMP], ["light"]), part("mcu_other", [SWITCH, LAMP], ["x"])],
        [part("mcu_l", [LAMP], ["light"], mechanism="x"), part("mcu_s", [SWITCH], ["y"])],
    )
    without_call = await align_decompositions(left2, right2, rule="mutual-best-v1")
    assert relations(without_call)[("mcu_lamp", "mcu_l")] != "UNRESOLVED"  # mutual best
    paired = await align_decompositions(
        left2,
        right2,
        runner=SemanticRunner(RecordedLLM({"align_mcus": proposal})),
        rule="mutual-best-v1",
    )
    assert relations(paired)[("mcu_lamp", "mcu_l")] == "UNRESOLVED"


async def test_distinct_stays_distinct() -> None:
    links = [{"subject": "F1", "relation": "CONTROLS", "object": "F2"}]
    reverse = [{"subject": "F2", "relation": "CONTROLS", "object": "F1"}]
    left, right = readings(
        [part("mcu_a", [LAMP], ["lamp", "timer"], mechanism="m", links=links)],
        [part("mcu_b", [LAMP], ["lamp", "timer"], mechanism="m", links=reverse)],
    )
    paired = await align_decompositions(left, right, rule="mutual-best-v1")
    assert relations(paired) == {("mcu_a", "mcu_b"): "DISTINCT"}


async def test_default_rule_is_the_original() -> None:
    left, right = readings(
        [part("mcu_lamp", [LAMP], ["lamp"]), part("mcu_switch", [SWITCH], ["switch"])],
        [part("mcu_l", [LAMP], ["lamp"], mechanism="x"), part("mcu_s", [SWITCH, LAMP], ["s"])],
    )
    assert await align_decompositions(left, right) == await align_decompositions(
        left, right, rule="exact-scope-v1"
    )
    with pytest.raises(ValueError, match="unsupported alignment rule"):
        await align_decompositions(left, right, rule="other")  # type: ignore[arg-type]


def test_mutual_best_needs_part_scope_and_a_known_rule() -> None:
    runner = SemanticRunner(RecordedLLM({}))
    with pytest.raises(ValueError, match="needs part scope"):
        UnderstandingComponents(
            runner, reconciliation_profile="mcu-reference-plan-v1", alignment_rule="mutual-best-v1"
        )
    with pytest.raises(ValueError, match="unsupported alignment rule"):
        UnderstandingComponents(runner, alignment_rule="other")  # type: ignore[arg-type]
    chosen = UnderstandingComponents(
        runner,
        reconciliation_profile="mcu-reference-plan-v1",
        part_scope=True,
        alignment_rule="mutual-best-v1",
    )
    assert chosen.alignment_rule == "mutual-best-v1"
    assert UnderstandingComponents(runner).alignment_rule == "exact-scope-v1"


def test_reader_lists_parts_worded_differently_only_when_recorded() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _wording_lines

    assert _wording_lines(None) == []
    assert _wording_lines(BackgroundNotice(items=())) == []  # every other run: no bytes
    assert _wording_lines(BackgroundNotice(items=(), wording=()))[-1] == "- none"
    unreadable = BackgroundNotice(items=(), wording=(), wording_unreadable=True)
    assert _wording_lines(unreadable)[-1] == "- The record of these parts could not be read."
    note = "Worded differently (how it works): A: (none); B: x"
    lines = _wording_lines(
        BackgroundNotice(
            items=(),
            wording=(
                ("mcu_lamp", "mcu_l", "RIGHT_SUBSUMES_LEFT", (note,)),
                ("mcu_x", "mcu_y", "DISTINCT", (note,)),
            ),
        )
    )
    assert "## Parts the two readings described differently" in lines
    assert any(line.startswith("- Reading A's part mcu\\_lamp") for line in lines)
    assert any("stays an open disagreement" in line for line in lines)


def test_kit_accepts_part_scope_v2_only_when_named() -> None:
    from scripts import live_smoke

    assert live_smoke.parse(["--dry-run"]).decomposition_scope == "part-scope-v1"
    named = live_smoke.parse(["--dry-run", "--decomposition-scope", "part-scope-v2"])
    assert named.decomposition_scope == "part-scope-v2"
    assert "part-scope-v2" in live_smoke.DECOMPOSITION_SCOPES


LINK = [{"subject": "F1", "relation": "FEEDS", "object": "F2"}]
X, W, Z, V = "Sentence X here.", "Sentence W here.", "Sentence Z here.", "Sentence V here."


async def test_an_exact_pair_is_never_dropped_or_re_paired() -> None:
    # Review M1: the original EQUIVALENT pair a=b survives; nothing pairs across.
    left, right = readings(
        [
            part("mcu_a", [X, W], ["lamp", "driver"], mechanism="m", links=LINK),
            part("mcu_a2", [Z, V], ["coil"], mechanism="c"),
        ],
        [
            part("mcu_b", [Z, V], ["lamp", "driver"], mechanism="m", links=LINK),
            part("mcu_b2", [X, W], ["sensor"], mechanism="s"),
        ],
    )
    original = relations(await align_decompositions(left, right))
    assert original[("mcu_a", "mcu_b")] == "EQUIVALENT"
    paired = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    assert paired[("mcu_a", "mcu_b")] == "EQUIVALENT"
    assert ("mcu_a", "mcu_b2") not in paired or paired[("mcu_a", "mcu_b2")] == "UNRESOLVED"


async def test_a_distinct_pair_is_never_dropped() -> None:
    reverse = [{"subject": "F2", "relation": "FEEDS", "object": "F1"}]
    left, right = readings(
        [
            part("mcu_a", [X, W], ["lamp", "driver"], mechanism="m", links=LINK),
            part("mcu_a2", [Z, V], ["coil"], mechanism="c"),
        ],
        [
            part("mcu_b", [Z, V], ["lamp", "driver"], mechanism="m", links=reverse),
            part("mcu_b2", [X, W], ["sensor"], mechanism="s"),
        ],
    )
    original = relations(await align_decompositions(left, right))
    paired = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    assert original[("mcu_a", "mcu_b")] == paired[("mcu_a", "mcu_b")] == "DISTINCT"


async def test_a_settled_part_is_never_made_ambiguous() -> None:
    # Review M2: a settled EQUIVALENT pair is not re-paired into an ambiguity.
    left, right = readings(
        [part("mcu_a", [X, W], ["lamp", "driver"], mechanism="m", links=LINK)],
        [
            part("mcu_b", [Z], ["lamp", "driver"], mechanism="m", links=LINK),
            part("mcu_b2", [X, W], ["lamp", "driver"], mechanism="other", links=LINK),
        ],
    )
    original = await align_decompositions(left, right)
    assert await align_decompositions(left, right, rule="mutual-best-v1") == original


async def test_the_call_mapping_a_part_twice_blocks_whatever_the_order() -> None:
    # Review M3: partners are sets, so mapping order never matters.
    left, right = readings(
        [part("mcu_a", [X, W], ["sensor"], mechanism="m")],
        [part("mcu_b1", [X], ["sensor"], mechanism="n"), part("mcu_b2", [X, W], ["eye"])],
    )
    found = []
    for order in (("mcu_b1", "mcu_b2"), ("mcu_b2", "mcu_b1")):
        proposal = {
            "prompt_version": "alignment-v2",
            "mappings": [
                {"left_mcu_id": "mcu_a", "right_mcu_id": b, "feature_pairs": [], "explanation": "e"}
                for b in order
            ],
        }
        found.append(
            await align_decompositions(
                left,
                right,
                runner=SemanticRunner(RecordedLLM({"align_mcus": proposal})),
                rule="mutual-best-v1",
            )
        )
    assert found[0] == found[1]
    assert not any(MUTUAL_BEST_NOTE in p.structural_reasons for p in found[0].pairs)


async def test_no_pair_the_original_rule_did_not_form() -> None:
    # Review M4: a clause held in a longer excerpt never creates a new pair.
    left, right = readings(
        [part("mcu_relay", ["the gear meets the lever"], ["relay"])],
        [
            part(
                "mcu_timer",
                ["When the drum stops the gear meets the lever and the widget turns."],
                ["timer"],
            )
        ],
    )
    assert (await align_decompositions(left, right)).pairs == ()
    assert (await align_decompositions(left, right, rule="mutual-best-v1")).pairs == ()


async def test_an_overlapping_cross_pair_never_knocks_out_the_true_pair() -> None:
    # Re-review M1: a whole-device part overlaps each small part through one shared
    # excerpt; the small parts' true pair must not be dropped for it.
    left, right = readings(
        [
            part("mcu_sens", [Z], ["cell", "glow"]),
            part("mcu_dev", [X, Z, W], ["device", "cell", "gear"], mechanism="photo"),
        ],
        [
            part("mcu_s", [Z], ["cell", "glow"], mechanism="photo"),
            part("mcu_whole", [X, Z, V], ["device", "cell", "drum"]),
        ],
    )
    original = relations(await align_decompositions(left, right))
    assert original[("mcu_sens", "mcu_whole")] == "OVERLAPPING"
    assert original[("mcu_sens", "mcu_s")] == "UNRESOLVED"
    paired = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    for key, relation in original.items():  # nothing the original rule judged is lost
        if relation != "UNRESOLVED":
            assert paired[key] == relation
    assert paired[("mcu_sens", "mcu_s")] != "UNRESOLVED"
    assert paired[("mcu_dev", "mcu_whole")] != "UNRESOLVED"


async def test_a_pair_the_call_mapped_is_never_dropped() -> None:
    left, right = readings(
        [
            part("mcu_a", [X], ["cell", "pin"], mechanism="m"),
            part("mcu_a2", [W], ["gear", "cell"], mechanism="g"),
        ],
        [
            part("mcu_b", [X], ["cell", "pin"], mechanism="m"),
            part("mcu_b2", [W], ["gear", "cell"], mechanism="g"),
        ],
    )
    original = relations(await align_decompositions(left, right))
    assert original[("mcu_a", "mcu_b")] == original[("mcu_a2", "mcu_b2")] == "EQUIVALENT"
    assert original[("mcu_a2", "mcu_b")] == "UNRESOLVED"
    unmapped = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    assert ("mcu_a2", "mcu_b") not in unmapped  # both settled: a shared concept only
    proposal = {
        "prompt_version": "alignment-v2",
        "mappings": [
            {
                "left_mcu_id": "mcu_a2",
                "right_mcu_id": "mcu_b",
                "feature_pairs": [],
                "explanation": "e",
            }
        ],
    }
    paired = relations(
        await align_decompositions(
            left,
            right,
            runner=SemanticRunner(RecordedLLM({"align_mcus": proposal})),
            rule="mutual-best-v1",
        )
    )
    assert paired[("mcu_a2", "mcu_b")] == "UNRESOLVED"  # the call mapped it: kept


async def test_a_cross_pair_winning_on_excerpts_never_knocks_out_the_true_pair() -> None:
    # Third review M1: excerpts outweigh concepts in the score; the true pair with the
    # same concepts stays visible as a disagreement.
    p, p2, p3, q = "Sentence P.", "Sentence P2.", "Sentence P3.", "Sentence Q."
    left, right = readings(
        [
            part("mcu_widget", [p, p2], ["widget", "gear"]),
            part("mcu_lever", [p, p3], ["lever", "gear"], mechanism="x"),
        ],
        [
            part("mcu_w", [p, p3], ["widget", "gear"], mechanism="x"),
            part("mcu_whole", [p, p2, q], ["widget", "device"]),
        ],
    )
    original = relations(await align_decompositions(left, right))
    paired = relations(await align_decompositions(left, right, rule="mutual-best-v1"))
    assert original[("mcu_widget", "mcu_w")] == "UNRESOLVED"
    assert paired[("mcu_widget", "mcu_w")] == "UNRESOLVED"
