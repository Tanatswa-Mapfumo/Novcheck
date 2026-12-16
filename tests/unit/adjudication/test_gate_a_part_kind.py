"""ADR-071 (Proposed): Gate A carries an unstated part kind as a limit, never a pause."""

import pytest

from novelty_harness.adjudication.gates import evaluate_gate_a, evaluate_gate_d
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.domain.idea import ArtifactProvenance
from tests.unit.adjudication.test_gates import _reseal
from tests.unit.adjudication.test_roles import build_packet

UNKNOWN = "The kind of sensor is not stated."
V1 = "Extractive grounding; prompt normalization-v1; model-assisted."
V2 = "Extractive grounding; prompt normalization-v2; model-assisted."
CONTROL = TargetRef(kind="MCU", id="mcu_control")  # "Temperature sensor controls a relay"
STATUS = TargetRef(kind="MCU", id="mcu_status")  # "Show relay status"


@pytest.fixture
def base(tmp_path) -> AdjudicationCasePacket:
    return build_packet(tmp_path)


def _with_unknown(packet, tmp_path, detail: str, unknowns=(UNKNOWN,)):
    cir = packet.manifest.cir.model_copy(
        update={
            "unknowns": (*packet.manifest.cir.unknowns, *unknowns),
            "provenance": ArtifactProvenance(
                kind="implemented", component="FaithfulIdeaNormalizer", detail=detail
            ),
        }
    )
    return _reseal(packet, tmp_path, cir=cir)


def test_v2_part_kind_limits_only_the_parts_that_name_it(base, tmp_path) -> None:
    packet = _with_unknown(base, tmp_path, V2)
    finding, needs = evaluate_gate_a(packet, CONTROL)
    assert finding.state == "LIMITED"
    assert "unstated_part_kind" in finding.limiting_factors
    assert UNKNOWN in finding.unresolved_questions
    # Not a missing field and no input need: the run neither pauses nor asks.
    assert "part_kind" not in finding.missing_fields
    assert needs == ()
    other, _ = evaluate_gate_a(packet, STATUS)
    assert "unstated_part_kind" not in other.limiting_factors
    assert UNKNOWN not in other.unresolved_questions


def test_v2_part_kind_does_not_block_gate_d_or_add_research(base, tmp_path) -> None:
    packet = _with_unknown(base, tmp_path, V2)
    gate_d = evaluate_gate_d(packet, CONTROL, None, None)
    assert "input_clarification_required" not in gate_d.limiting_factors


def test_same_sentence_under_v1_leaves_gate_a_byte_identical(base, tmp_path) -> None:
    plain = _with_unknown(base, tmp_path, V1, unknowns=())
    with_sentence = _with_unknown(base, tmp_path, V1)
    for target in (CONTROL, STATUS):
        before, before_needs = evaluate_gate_a(plain, target)
        after, after_needs = evaluate_gate_a(with_sentence, target)
        assert after.state == before.state
        assert after.limiting_factors == before.limiting_factors
        assert after.missing_fields == before.missing_fields
        assert after.unresolved_questions == before.unresolved_questions
        assert after.basis_ids[2:] == before.basis_ids[2:]  # case ids differ by context
        assert [n.missing_input_fields for n in after_needs] == [
            n.missing_input_fields for n in before_needs
        ]
