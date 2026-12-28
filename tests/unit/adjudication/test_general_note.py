"""ADR-126 (Proposed): research Rule 6. Under the named verdict rule a note that names no
part withholds only a new verdict; a note that shares words with a part reaches it."""

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    G1_LIMIT,
    GENERAL_NOTE_NEW_ONLY,
    DisagreementScope,
    ScopedDisagreement,
    derive_disagreement_scope,
    parts_overlapped,
)
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_disagreement_scope import DISPUTED, _disputed, _reconciled

CONTROL = TargetRef(kind="MCU", id="mcu_control")
WHOLE = "the review asks something about the whole idea"


def _reach(scope):
    return {item.text: (item.reach, item.part_ids) for item in scope.items}


def test_overlap_uses_names_features_statements_and_folds() -> None:
    graph, *_ = _reconciled()
    # A plural folds; a statement word counts (the status part shows the relay).
    assert parts_overlapped("Which relays are meant?", graph) == ("mcu_control", "mcu_status")
    assert parts_overlapped("is the temperature fixed", graph) == ("mcu_control",)
    assert "mcu_status" in parts_overlapped("a note on indication", graph)
    assert parts_overlapped("whether this is unclear", graph) == ()
    assert parts_overlapped(WHOLE, graph) == ()
    led = graph.model_copy(
        update={
            "mcus": tuple(
                m.model_copy(update={"label": "LED battery"}) if m.mcu_id == "mcu_status" else m
                for m in graph.mcus
            )
        }
    )
    assert parts_overlapped("is the led red", led) == ("mcu_status",)  # three letters
    assert parts_overlapped("which batteries", led) == ("mcu_status",)  # -ies folds


def test_without_the_rule_the_scope_is_unchanged() -> None:
    graph, idea, reconciliation, version, _ = _reconciled(unknown_text="said by both")
    plain = derive_disagreement_scope(graph, idea, reconciliation, version)
    again = derive_disagreement_scope(graph, idea, reconciliation, version, rules=())
    assert canonical_hash(plain) == canonical_hash(again)
    assert "GENERAL_NOTE" not in plain.model_dump_json()


def test_only_notes_change_and_structural_items_still_block_everything() -> None:
    graph, idea, reconciliation, version, texts = _reconciled(unknown_text="said by both")
    plain = _reach(derive_disagreement_scope(graph, idea, reconciliation, version))
    ruled = _reach(
        derive_disagreement_scope(
            graph, idea, reconciliation, version, rules=(GENERAL_NOTE_NEW_ONLY,)
        )
    )
    assert ruled[texts["review"]] == ("GENERAL_NOTE", ())
    # An untraced pair, a failed test naming no part and an unmatched combination item
    # are not notes: they still reach every target.
    for key in ("pair_lost", "test_global", "combination_lost"):
        assert ruled[texts[key]] == ("EVERY_TARGET", ()) == plain[texts[key]]
    assert {k: v for k, v in ruled.items() if k != texts["review"]} == {
        k: v for k, v in plain.items() if k != texts["review"]
    }


def test_a_note_sharing_words_with_a_part_reaches_only_that_part() -> None:
    graph, idea, reconciliation, version, texts = _reconciled(
        review_text="is the sensor bought or built"
    )
    ruled = _reach(
        derive_disagreement_scope(
            graph, idea, reconciliation, version, rules=(GENERAL_NOTE_NEW_ONLY,)
        )
    )
    assert ruled[texts["review"]] == ("PARTS", ("mcu_control",))


def _scope(packet, reach, *, rules=(GENERAL_NOTE_NEW_ONLY,)):
    return DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": (
                ScopedDisagreement(text=DISPUTED[0], reach=reach, note=reach == "GENERAL_NOTE"),
                ScopedDisagreement(text=DISPUTED[1], reach="STATED_UNKNOWN"),
            ),
            "rules": rules,
        }
    )


def test_a_general_note_withholds_only_new_verdicts_at_gate_a(tmp_path) -> None:
    packet = _disputed(tmp_path)
    finding, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=_scope(packet, "GENERAL_NOTE"))
    assert "unresolved_graph_decomposition" not in finding.limiting_factors
    assert G1_LIMIT in finding.limiting_factors
    # The policy's existing g1 test shows G1_LIMIT keeps "already exists" and withholds
    # every new verdict (test_disagreement_scope.test_g1_withholds_new_verdicts...).
    held, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=_scope(packet, "EVERY_TARGET"))
    assert "unresolved_graph_decomposition" in held.limiting_factors


def test_a_general_note_needs_its_rule_and_must_name_no_part(tmp_path) -> None:
    packet = _disputed(tmp_path)
    with pytest.raises(ValueError, match="general note"):
        evaluate_gate_a(
            packet, CONTROL, disagreement_scope=_scope(packet, "GENERAL_NOTE", rules=())
        )
    # The fixture's graph has a relay part; a "general" note about relays is refused.
    graph = packet.manifest.mcu_graph
    named = graph.model_copy(update={"unresolved_disagreements": ("which relay", DISPUTED[1])})
    from tests.unit.adjudication.test_gates import _reseal

    cir = packet.manifest.cir.model_copy(
        update={"unknowns": (*packet.manifest.cir.unknowns, "which relay")}
    )
    other = _reseal(packet, tmp_path, graph=named, cir=cir)
    forged = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(other.manifest.mcu_graph),
            "items": (
                ScopedDisagreement(text="which relay", reach="GENERAL_NOTE", note=True),
                ScopedDisagreement(text=DISPUTED[1], reach="STATED_UNKNOWN"),
            ),
            "rules": (GENERAL_NOTE_NEW_ONLY,),
        }
    )
    with pytest.raises(ValueError, match="general note"):
        evaluate_gate_a(other, CONTROL, disagreement_scope=forged)


def test_the_report_words_a_general_note() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _disagreement_lines, _disagreement_rule_lines

    notice = BackgroundNotice(
        items=(),
        disagreements=((WHOLE, "GENERAL_NOTE", ()),),
        verdict_rules=(GENERAL_NOTE_NEW_ONLY,),
    )
    assert "never an 'already exists' one" in "\n".join(_disagreement_lines(notice))
    assert GENERAL_NOTE_NEW_ONLY in "\n".join(_disagreement_rule_lines(notice))


def test_a_note_scoped_to_a_part_still_withholds_new_verdicts_elsewhere(tmp_path) -> None:
    # Review A: a note can share a word with the wrong part; it must never leave the
    # part it is really about wholly free.
    packet = _disputed(tmp_path)
    graph = packet.manifest.mcu_graph
    text = DISPUTED[0]
    overlapped = parts_overlapped(text, graph)
    assert overlapped == ()  # the fixture's disputed text names no part
    words = "which sensor"
    named = graph.model_copy(update={"unresolved_disagreements": (words, DISPUTED[1])})
    from tests.unit.adjudication.test_gates import _reseal

    cir = packet.manifest.cir.model_copy(
        update={"unknowns": (*packet.manifest.cir.unknowns, words)}
    )
    other = _reseal(packet, tmp_path, graph=named, cir=cir)
    reached = parts_overlapped(words, other.manifest.mcu_graph)
    assert reached == ("mcu_control",)
    scope = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(other.manifest.mcu_graph),
            "items": (
                ScopedDisagreement(text=words, reach="PARTS", part_ids=reached, note=True),
                ScopedDisagreement(text=DISPUTED[1], reach="STATED_UNKNOWN"),
            ),
            "rules": (GENERAL_NOTE_NEW_ONLY,),
        }
    )
    held, _ = evaluate_gate_a(other, CONTROL, disagreement_scope=scope)
    assert "unresolved_graph_decomposition" in held.limiting_factors
    status, _ = evaluate_gate_a(
        other, TargetRef(kind="MCU", id="mcu_status"), disagreement_scope=scope
    )
    assert "unresolved_graph_decomposition" not in status.limiting_factors
    assert G1_LIMIT in status.limiting_factors
    # A note's parts must be exactly those it overlaps.
    wrong = scope.model_copy(
        update={
            "items": (
                ScopedDisagreement(text=words, reach="PARTS", part_ids=("mcu_status",), note=True),
                scope.items[1],
            )
        }
    )
    with pytest.raises(ValueError, match="general note"):
        evaluate_gate_a(other, CONTROL, disagreement_scope=wrong)


def test_v2_matches_single_words_only_on_names_and_features() -> None:
    from novelty_harness.adjudication.disagreement_scope import parts_overlapped_v2

    graph, *_ = _reconciled()
    # "relay" is a feature of the control part but only a statement word of the status
    # part: v2 reaches the control part alone, v1 both.
    assert parts_overlapped_v2("Which relays are meant?", graph) == ("mcu_control",)
    assert parts_overlapped("Which relays are meant?", graph) == ("mcu_control", "mcu_status")
    # A two-word phrase of a statement still reaches the part.
    assert "mcu_status" in parts_overlapped_v2("how is relay status shown", graph)
    # The generated id prefix and a hash are not words of the part.
    hashed = graph.model_copy(
        update={
            "mcus": tuple(
                m.model_copy(update={"mcu_id": "mcu_ref_" + "ab12" * 8})
                if m.mcu_id == "mcu_status"
                else m
                for m in graph.mcus
            ),
            "combinations": (),
        }
    )
    assert parts_overlapped_v2("the mcu and its ref", hashed) == ()
    assert parts_overlapped_v2(WHOLE, graph) == ()


def test_both_versions_of_the_rule_cannot_be_named(tmp_path) -> None:
    from novelty_harness.adjudication.disagreement_scope import GENERAL_NOTE_NEW_ONLY_V2

    packet = _disputed(tmp_path)
    with pytest.raises(ValueError, match="both versions"):
        _scope(packet, "GENERAL_NOTE", rules=(GENERAL_NOTE_NEW_ONLY, GENERAL_NOTE_NEW_ONLY_V2))


def test_v2_derives_notes_with_its_own_matching() -> None:
    from novelty_harness.adjudication.disagreement_scope import GENERAL_NOTE_NEW_ONLY_V2

    graph, idea, reconciliation, version, texts = _reconciled(review_text="Which relays are meant?")
    reach = {
        rule: _reach(
            derive_disagreement_scope(graph, idea, reconciliation, version, rules=(rule,))
        )[texts["review"]]
        for rule in (GENERAL_NOTE_NEW_ONLY, GENERAL_NOTE_NEW_ONLY_V2)
    }
    assert reach[GENERAL_NOTE_NEW_ONLY] == ("PARTS", ("mcu_control", "mcu_status"))
    assert reach[GENERAL_NOTE_NEW_ONLY_V2] == ("PARTS", ("mcu_control",))


def test_v2_closes_cheap_gaps_by_adding_matches_only() -> None:
    from novelty_harness.adjudication.disagreement_scope import parts_overlapped_v2

    graph, *_ = _reconciled()
    combination = graph.combinations[0]
    named = graph.model_copy(
        update={
            "mcus": tuple(
                m.model_copy(update={"label": "On-time box lid"}) if m.mcu_id == "mcu_status" else m
                for m in graph.mcus
            ),
            "combinations": (combination.model_copy(update={"label": "Dashboard"}),),
        }
    )
    assert "mcu_status" in parts_overlapped_v2("is it ontime", named)  # joined words
    assert "mcu_status" in parts_overlapped_v2("which boxes", named)  # -es fold
    assert "mcu_control" in parts_overlapped_v2("what is sensing here", named)  # -ing
    # A combination's label matches by a single word and reaches its members.
    assert set(combination.member_ids) <= set(
        parts_overlapped_v2("is the dashboard meant to show history", named)
    )
    # A statement phrase matches in either order with function words between.
    assert "mcu_status" in parts_overlapped_v2("the status of the relay", named)


def test_both_versions_are_refused_before_the_run() -> None:
    from novelty_harness.adjudication.disagreement_scope import GENERAL_NOTE_NEW_ONLY_V2
    from scripts import live_smoke

    both = (GENERAL_NOTE_NEW_ONLY, GENERAL_NOTE_NEW_ONLY_V2)
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(
            33,
            5400,
            max_targets=8,
            decomposition_scope="part-scope-v3",
            disagreement_scope="scoped-v1",
            verdict_rules=both,
        )
    from novelty_harness.ports.adjudication import Phase7Ports

    with pytest.raises(ValueError, match="both versions"):
        Phase7Ports(
            **dict.fromkeys(
                ("prosecutor", "defender", "prosecutor_rebuttal", "defender_rebuttal", "judge")
            ),
            disagreement_scope="scoped-v1",
            verdict_rules=both,
        )


def test_a_note_scoped_to_parts_is_reported_with_its_wider_limit() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _disagreement_lines

    notice = BackgroundNotice(
        items=(),
        disagreements=(("which relay", "PARTS_NOTE", ("mcu_control",)),),
        verdict_rules=(GENERAL_NOTE_NEW_ONLY,),
    )
    said = "\n".join(_disagreement_lines(notice))
    assert "mcu\\_control" in said and "every other part from being called new" in said
