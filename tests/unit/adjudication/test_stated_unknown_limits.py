"""ADR-127 (Proposed): research Rule 4. Under the named verdict rule a stated unknown
withholds a new verdict only on the parts it overlaps (every target when it overlaps
none) and never an "already exists" one; nothing changes without the rule."""

from novelty_harness.adjudication.disagreement_scope import (
    STATED_UNKNOWN_LIMIT,
    STATED_UNKNOWN_LIMITS,
    DisagreementScope,
)
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.domain.enums import VerdictState
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_disagreement_scope import DISPUTED, _disputed, _item
from tests.unit.adjudication.test_existence_only_mechanism import _verdict
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs, _reseal
from tests.unit.adjudication.test_roles import build_packet

CONTROL = TargetRef(kind="MCU", id="mcu_control")
STATUS = TargetRef(kind="MCU", id="mcu_status")
FREE = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "STATED_UNKNOWN"))
ABOUT_SENSOR = "Which temperature sensor is used is unknown"


def _scope(packet, rules=(STATED_UNKNOWN_LIMITS,)):
    return DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": FREE,
            "rules": rules,
        }
    )


def _with_unknown(tmp_path, text):
    packet = _disputed(tmp_path)
    cir = packet.manifest.cir.model_copy(update={"unknowns": (text, *DISPUTED)})
    return _reseal(packet, tmp_path, cir=cir)


def test_without_the_rule_gate_a_reads_unknowns_as_before(tmp_path) -> None:
    packet = _with_unknown(tmp_path, ABOUT_SENSOR)
    for target in (CONTROL, STATUS):
        plain, _ = evaluate_gate_a(packet, target, disagreement_scope=_scope(packet, rules=()))
        assert STATED_UNKNOWN_LIMIT not in plain.limiting_factors


def test_an_unknown_limits_only_the_parts_it_overlaps(tmp_path) -> None:
    packet = _with_unknown(tmp_path, ABOUT_SENSOR)
    scope = _scope(packet)
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    status, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    assert STATED_UNKNOWN_LIMIT in control.limiting_factors
    # The fixture's own DISPUTED unknowns share no word with any part, so they still
    # reach every target: the status part is limited by them, not by the sensor one.
    assert STATED_UNKNOWN_LIMIT in status.limiting_factors


def test_an_unknown_about_one_part_leaves_the_other_free(tmp_path) -> None:
    packet = build_packet(tmp_path)
    cir = packet.manifest.cir.model_copy(update={"unknowns": (ABOUT_SENSOR,)})
    packet = _reseal(packet, tmp_path, cir=cir)
    scope = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": (),
            "rules": (STATED_UNKNOWN_LIMITS,),
        }
    )
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    status, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    assert STATED_UNKNOWN_LIMIT in control.limiting_factors
    assert STATED_UNKNOWN_LIMIT not in status.limiting_factors


def test_a_mechanism_unknown_limits_only_its_part(tmp_path) -> None:
    # The fixture's status part has no mechanism and no relationships, so it misses its
    # mechanism either way; the sensor unknown's limit lands on the sensor part only.
    packet = build_packet(tmp_path)
    text = "The temperature sensor mechanism is unknown"
    cir = packet.manifest.cir.model_copy(update={"unknowns": (text,)})
    packet = _reseal(packet, tmp_path, cir=cir)
    ruled = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": (),
            "rules": (STATED_UNKNOWN_LIMITS,),
        }
    )
    status, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=ruled)
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=ruled)
    assert STATED_UNKNOWN_LIMIT not in status.limiting_factors
    assert "mechanism" in status.missing_fields
    assert STATED_UNKNOWN_LIMIT in control.limiting_factors
    # The combination holding the sensor part is limited too.
    combination = next(t for t in packet.target_profiles if t.target_kind == "COMBINATION")
    held, _ = evaluate_gate_a(
        packet,
        TargetRef(kind="COMBINATION", id=combination.target_id),
        disagreement_scope=ruled,
    )
    assert STATED_UNKNOWN_LIMIT in held.limiting_factors


def test_the_limit_withholds_only_new_verdicts(tmp_path) -> None:
    direct = build_packet(tmp_path / "direct")
    gate_a, _ = evaluate_gate_a(direct, CONTROL)
    limited = gate_a.model_copy(
        update={
            "state": "LIMITED",
            "limiting_factors": (*gate_a.limiting_factors, STATED_UNKNOWN_LIMIT),
        }
    )
    assert _verdict(direct, CONTROL, limited) == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    for kind, after in (
        ("NON_SUBSTANTIVE", VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL),
        ("SUBSTANTIVE", VerdictState.UNASSESSABLE),
    ):
        (tmp_path / kind).mkdir()
        packet, target, judge, localization = _partial_gate_d_inputs(tmp_path / kind, kind)
        gate_a, _ = evaluate_gate_a(packet, target)
        withheld = gate_a.model_copy(
            update={
                "state": "LIMITED",
                "limiting_factors": (*gate_a.limiting_factors, STATED_UNKNOWN_LIMIT),
            }
        )
        assert _verdict(packet, target, withheld, judge=judge, localization=localization) == after
