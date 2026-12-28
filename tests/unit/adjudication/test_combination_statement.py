"""ADR-129 (Proposed): research Rule 5, rule combination-statement-v1. A combination with
no agreed link is assessable only from a sentence of the idea relating two members;
otherwise it may only be found to exist. Nothing changes without the rule."""

import pytest

from novelty_harness.adjudication.combination_statement import stated_relation
from novelty_harness.adjudication.disagreement_scope import (
    COMBINATION_EXISTENCE_ONLY_LIMIT,
    COMBINATION_STATED_LIMIT,
    COMBINATION_STATEMENT,
    LINKS_TO_COMBINATION,
    DisagreementScope,
)
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.domain.enums import VerdictState
from novelty_harness.domain.mcu import MCU
from novelty_harness.runtime.tracing.hashing import canonical_hash
from scripts import live_smoke
from tests.unit.adjudication.test_disagreement_scope import _disputed
from tests.unit.adjudication.test_existence_only_mechanism import CONTROL, FREE, _verdict
from tests.unit.adjudication.test_gate_a_part_kind import _reseal_view
from tests.unit.adjudication.test_roles import build_packet

PROV = {"kind": "implemented", "component": "t", "detail": "d"}


def mcu(mcu_id, label):
    return MCU.model_validate(
        {"mcu_id": mcu_id, "label": label, "statement": label, "provenance": PROV}
    )


PUMP, VALVE, TANK = (
    mcu("mcu_pump", "Water pump"),
    mcu("mcu_valve", "Valve"),
    mcu("mcu_tank", "Tank"),
)
ALL = (PUMP, VALVE, TANK)


@pytest.mark.parametrize(
    ("text", "members", "found"),
    [
        ("The pump fills the tank.", (PUMP, TANK), True),
        ("The pump opens the valve when needed.", (PUMP, VALVE), True),
        ("It has a pump, a valve and a tank.", (PUMP, VALVE, TANK), False),  # a list
        ("It includes a pump with a valve.", (PUMP, VALVE), False),
        ("A pump. A valve.", (PUMP, VALVE), False),  # two sentences
        ("The pump unit and the valve.", (PUMP, VALVE), False),  # generic noun between
        ("The pump and the tank valve.", (PUMP, VALVE), False),  # another part between
        ("The water pump runs.", (PUMP, VALVE), False),  # one member only
        ("The pumps feed the valves.", (PUMP, VALVE), False),  # bare noun-like verb
        ("The pumps supplied the valves.", (PUMP, VALVE), True),  # plural folded
        # Review round 1 (M2): none of these states how two members work together.
        ("It has a pump, two valves and a tank.", (PUMP, VALVE, TANK), False),
        ("It has a pump and a brass valve.", (PUMP, VALVE), False),
        ("Parts list: pump, hose, valve", (PUMP, VALVE), False),
        ("A pump together with a valve.", (PUMP, VALVE), False),
        ("The pump does not feed the tank.", (PUMP, TANK), False),
        ("The pump doesn't feed the tank.", (PUMP, TANK), False),
        ("Known systems use a pump to fill a tank.", (PUMP, TANK), False),
        ("Prime and pump slowly until the tank is full.", (PUMP, TANK), False),
        ("The pump is optional, the valve is not", (PUMP, VALVE), False),
        ("pump 12V / valve 24V", (PUMP, VALVE), False),
        ("The pump switches the valve, which closes.", (PUMP, VALVE), False),  # round 9: safe miss
        ("The pump stopped the valve.", (PUMP, VALVE), True),
        # Review round 2 (M2): listed verbs used as nouns, questions, hypotheticals.
        ("It has a pump, a power supply and a tank.", (PUMP, TANK), False),
        ("It has a pump, a control panel and a tank.", (PUMP, TANK), False),
        ("A pump with an on/off switch and a tank.", (PUMP, TANK), False),
        ("The pump sits close to the tank.", (PUMP, TANK), False),
        ("The pump and an open tank.", (PUMP, TANK), False),
        ("Could the pump feed the tank?", (PUMP, TANK), False),
        ("If the pump feeds the tank it may overflow.", (PUMP, TANK), False),
        ("The pump fails to fill the tank.", (PUMP, TANK), False),
        ("Earlier designs had a pump that fills a tank.", (PUMP, TANK), False),
        ("The pump then fills the tank.", (PUMP, TANK), True),
        ("The pump that controls the valve.", (PUMP, VALVE), True),
        ("The pumps power the valve.", (PUMP, VALVE), False),  # bare noun-like verb
        # Review round 3: plural and gerund nouns, and adverbs of the past.
        ("The pump switches and the valve sit on one panel.", (PUMP, VALVE), False),
        ("The pump opening is wider than the valve.", (PUMP, VALVE), False),
        ("Pump supplies and valve spares are kept in stock.", (PUMP, VALVE), False),
        ("The pump signals are logged, and the valve is grey.", (PUMP, VALVE), False),
        ("Historically the pump starts the valve.", (PUMP, VALVE), False),
        ("The pump switches on the valve.", (PUMP, VALVE), True),
        # Review round 4: lists with punctuation, compounds, a verb not taking the
        # member as object.
        ("The kit holds pump supplies, valve spares and hoses.", (PUMP, VALVE), False),
        ("Spares: pump drives, valve seats, hoses.", (PUMP, VALVE), False),
        ("Pump signals, valve tags and tank labels are printed in red.", (PUMP, VALVE), False),
        ("The pump-switching valve is grey.", (PUMP, VALVE), False),
        ("The pump turns to face the valve.", (PUMP, VALVE), False),
        ("The pump drives the main valve.", (PUMP, VALVE), True),
        # Review round 5: order, place or likeness is not an interaction.
        ("The pump starts after the valve.", (PUMP, VALVE), False),
        ("The pump stops near the valve.", (PUMP, VALVE), False),
        ("The pump moves toward the valve.", (PUMP, VALVE), False),
        ("The pump opens like the valve.", (PUMP, VALVE), False),
        ("The pump starts then the valve opens.", (PUMP, VALVE), False),
        ("The pump feeds into the tank.", (PUMP, TANK), False),  # safe-side miss
        # Review round 6.
        ("Unlike the pump it drives the valve.", (PUMP, VALVE), False),
        ("Like the pump it drives the valve.", (PUMP, VALVE), False),
        ("The design prevents the case where the pump drives the valve.", (PUMP, VALVE), False),
        ("Perhaps the pump drives the valve.", (PUMP, VALVE), False),
        ("The pump moves into the tank.", (PUMP, TANK), False),
        ("The pump turns to the valve.", (PUMP, VALVE), False),
        ("The pump stops on the tank.", (PUMP, TANK), False),
        ("The pump turns off the valve.", (PUMP, VALVE), True),
        # Review round 7: the first member must open its clause as the subject.
        (
            "Unlike a bigger pump that drives the valve, this tank fills slowly.",
            (PUMP, VALVE),
            False,
        ),
        ("Nothing suggests the pump drives the valve.", (PUMP, VALVE), False),
        ("It is untrue that the pump drives the valve.", (PUMP, VALVE), False),
        ("Probably the pump drives the valve.", (PUMP, VALVE), False),
        ("Imagine the pump drives the valve.", (PUMP, VALVE), False),
        ("Without a 1.5 bar margin the pump drives the valve.", (PUMP, VALVE), False),
        ("In older designs the pump drives the valve.", (PUMP, VALVE), False),
        ("The water pump already drives the valve.", (PUMP, VALVE), True),
        ("The tank is full, and the same pump then drives the valve.", (PUMP, VALVE), True),
        # Review round 8: a comma or colon does not open a fresh clause.
        ("Probably, the pump drives the valve.", (PUMP, VALVE), False),
        ("It is untrue: the pump drives the valve.", (PUMP, VALVE), False),
        ("Nothing suggests that, in use, the pump drives the valve.", (PUMP, VALVE), False),
        ("Hypothesis: the pump drives the valve.", (PUMP, VALVE), False),
        # Review round 9: a tail set off after the relation; "and" joining subjects.
        ("The pump drives the valve, which is false.", (PUMP, VALVE), False),
        ("The pump drives the valve, the rival patent says.", (PUMP, VALVE), False),
        ("The pump drives the valve, supposedly.", (PUMP, VALVE), False),
        ("Nobody has shown that the tank and the pump activate the valve.", (PUMP, VALVE), False),
        ("The pump drives the valve when the tank is full.", (PUMP, VALVE), True),
    ],
)
def test_a_sentence_relates_two_members_only_with_a_relating_word(text, members, found) -> None:
    assert (stated_relation(text, members, ALL) is not None) == found


def test_a_word_two_parts_share_names_neither() -> None:
    a, b = mcu("mcu_a", "Front lamp"), mcu("mcu_b", "Rear lamp")
    assert stated_relation("The lamp lights the lamp.", (a, b), (a, b)) is None
    assert stated_relation("The front lamp lights the rear lamp.", (a, b), (a, b)) is None
    # Only the head noun names a part; a descriptive word does not.
    c, d = mcu("mcu_c", "Quick pump"), mcu("mcu_d", "Slow valve")
    assert stated_relation("Quick things make it slow.", (c, d), (c, d)) is None
    assert stated_relation("The pump feeds the valve.", (c, d), (c, d)) is not None
    assert stated_relation("Quick pump makes slow valve.", (c, d), (c, d)) is None  # no listed verb


def _packet(tmp_path, text):
    packet = _disputed(tmp_path)
    cir = packet.manifest.cir.model_copy(update={"original_input": text})
    return _reseal_view(packet, cir, packet.phase6_view.targets, tmp_path.name)


def _scope(packet, rules=(COMBINATION_STATEMENT,)):
    return DisagreementScope.model_validate(
        {"graph_digest": canonical_hash(packet.manifest.mcu_graph), "items": FREE, "rules": rules}
    )


def _combination(packet):
    profile = next(p for p in packet.target_profiles if p.target_kind == "COMBINATION")
    assert not profile.combination_relationships  # the fixture's combination has no link
    return TargetRef(kind="COMBINATION", id=str(profile.target_id))


def test_without_the_rule_a_combination_with_no_link_is_missing_its_topology(tmp_path) -> None:
    packet = _packet(tmp_path, "The relay switches the status indication.")
    target = _combination(packet)
    for scope in (None, _scope(packet, rules=())):
        finding, _ = evaluate_gate_a(packet, target, disagreement_scope=scope)
        assert "combination_topology" in finding.missing_fields


def test_a_stated_relation_makes_the_combination_assessable(tmp_path) -> None:
    packet = _packet(tmp_path, "The relay switches the status indication.")
    finding, needs = evaluate_gate_a(
        packet, _combination(packet), disagreement_scope=_scope(packet)
    )
    assert finding.missing_fields == () and needs == ()
    assert COMBINATION_STATED_LIMIT in finding.limiting_factors
    assert COMBINATION_EXISTENCE_ONLY_LIMIT not in finding.limiting_factors


def test_no_stated_relation_leaves_only_already_exists(tmp_path) -> None:
    packet = _packet(tmp_path, "It has a relay and a status indication.")
    finding, needs = evaluate_gate_a(
        packet, _combination(packet), disagreement_scope=_scope(packet)
    )
    assert finding.missing_fields == () and needs == ()
    assert finding.state == "LIMITED"
    assert COMBINATION_EXISTENCE_ONLY_LIMIT in finding.limiting_factors


def test_a_topology_unknown_still_blocks(tmp_path) -> None:
    packet = _disputed(tmp_path)
    cir = packet.manifest.cir.model_copy(
        update={
            "original_input": "The relay switches the status indication.",
            "unknowns": (*packet.manifest.cir.unknowns, "The topology is open."),
        }
    )
    sealed = _reseal_view(packet, cir, packet.phase6_view.targets, "topo")
    scope = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(sealed.manifest.mcu_graph),
            "items": (*FREE,),
            "rules": (COMBINATION_STATEMENT,),
        }
    )
    finding, _ = evaluate_gate_a(sealed, _combination(sealed), disagreement_scope=scope)
    assert "combination_topology" in finding.missing_fields
    assert COMBINATION_STATED_LIMIT not in finding.limiting_factors


def test_the_combination_existence_limit_allows_a_direct_match_and_nothing_new(tmp_path) -> None:
    from tests.unit.adjudication.test_gates import _partial_gate_d_inputs

    direct = build_packet(tmp_path / "direct")
    gate_a, _ = evaluate_gate_a(direct, CONTROL)
    limited = gate_a.model_copy(
        update={
            "state": "LIMITED",
            "limiting_factors": (*gate_a.limiting_factors, COMBINATION_EXISTENCE_ONLY_LIMIT),
        }
    )
    assert _verdict(direct, CONTROL, limited) == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    (tmp_path / "s").mkdir()
    packet, target, judge, localization = _partial_gate_d_inputs(tmp_path / "s", "SUBSTANTIVE")
    gate_a, _ = evaluate_gate_a(packet, target)
    withheld = gate_a.model_copy(
        update={
            "state": "LIMITED",
            "limiting_factors": (*gate_a.limiting_factors, COMBINATION_EXISTENCE_ONLY_LIMIT),
        }
    )
    assert (
        _verdict(packet, target, withheld, judge=judge, localization=localization)
        == VerdictState.UNASSESSABLE
    )


def test_the_link_rule_needs_rule5_everywhere(tmp_path) -> None:
    packet = _disputed(tmp_path)
    with pytest.raises(ValueError, match="needs combination-statement-v1"):
        _scope(packet, rules=(LINKS_TO_COMBINATION,))
    assert _scope(packet, rules=(COMBINATION_STATEMENT, LINKS_TO_COMBINATION)).rules
    run = {"max_targets": 8, "decomposition_scope": "part-scope-v3"}
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(
            33, 5400, **run, disagreement_scope="scoped-v1", verdict_rules=(LINKS_TO_COMBINATION,)
        )
    both = live_smoke.overrides(
        33,
        5400,
        **run,
        disagreement_scope="scoped-v1",
        verdict_rules=(LINKS_TO_COMBINATION, COMBINATION_STATEMENT),
    )
    assert both[live_smoke.VERDICT_RULES_KEY] == f"{COMBINATION_STATEMENT},{LINKS_TO_COMBINATION}"
