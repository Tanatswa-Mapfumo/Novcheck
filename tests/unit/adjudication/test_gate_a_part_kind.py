"""ADR-071 (Proposed): Gate A carries an unstated part kind as a limit, never a pause."""

import pytest

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.adjudication.gates import evaluate_gate_a, evaluate_gate_d
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.domain.idea import ArtifactProvenance
from novelty_harness.evidence.mapping.dimensions import build_mcu_comparison_profile
from novelty_harness.runtime.tracing.hashing import canonical_hash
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


def _control_without_mechanism(packet, cir):
    graph = packet.manifest.mcu_graph
    mcus = tuple(
        mcu.model_copy(update={"mechanism": None}) if mcu.mcu_id == "mcu_control" else mcu
        for mcu in graph.mcus
    )
    manifest = packet.manifest.model_copy(
        update={"cir": cir, "mcu_graph": graph.model_copy(update={"mcus": mcus})}
    )
    view = packet.phase6_view.model_copy(
        update={
            "targets": tuple(
                build_mcu_comparison_profile(mcus[0]) if item.target_id == "mcu_control" else item
                for item in packet.target_profiles
            )
        }
    )
    context = SealedAssessmentContext(
        context_id="p7ctx_fixture_part_kind_mechanism_word",
        assessment_id=packet.assessment_id,
        snapshot_id=packet.phase6_snapshot_id,
        phase6_view_digest=canonical_hash(view),
        manifest_id="p7manifest_" + manifest.content_digest(),
        manifest_digest=manifest.content_digest(),
        manifest=manifest,
    )
    return build_adjudication_case(context, view)


@pytest.mark.parametrize("detail,expected", [(V2, "LIMITED"), (V1, "INSUFFICIENT")])
def test_a_part_kind_sentence_with_the_word_mechanism_is_not_a_missing_mechanism(
    base, detail, expected
) -> None:
    sentence = "The kind of drive mechanism is not stated."
    cir = base.manifest.cir.model_copy(
        update={
            "original_input": base.manifest.cir.original_input + " A drive mechanism turns it.",
            "unknowns": (*base.manifest.cir.unknowns, sentence),
            "provenance": ArtifactProvenance(
                kind="implemented", component="FaithfulIdeaNormalizer", detail=detail
            ),
        }
    )
    finding, needs = evaluate_gate_a(_control_without_mechanism(base, cir), CONTROL)
    # v2: recognised, so only the existing clarification path for an absent mechanism.
    # v1: the same sentence is an ordinary unknown and keeps the old keyword reading.
    assert finding.state == expected
    assert needs[0].missing_input_fields == ("mechanism",)


def _cir_with(base, sentence: str, words: str, detail: str):
    return base.manifest.cir.model_copy(
        update={
            "original_input": base.manifest.cir.original_input + f" {words}",
            "unknowns": (*base.manifest.cir.unknowns, sentence),
            "provenance": ArtifactProvenance(
                kind="implemented", component="FaithfulIdeaNormalizer", detail=detail
            ),
        }
    )


def _reseal_view(packet, cir, targets, name: str):
    manifest = packet.manifest.model_copy(update={"cir": cir})
    view = packet.phase6_view.model_copy(update={"targets": targets})
    context = SealedAssessmentContext(
        context_id=f"p7ctx_fixture_part_kind_{name}",
        assessment_id=packet.assessment_id,
        snapshot_id=packet.phase6_snapshot_id,
        phase6_view_digest=canonical_hash(view),
        manifest_id="p7manifest_" + manifest.content_digest(),
        manifest_digest=manifest.content_digest(),
        manifest=manifest,
    )
    return build_adjudication_case(context, view)


@pytest.mark.parametrize("detail", [V2, V1])
def test_a_part_kind_sentence_naming_a_topology_still_limits_the_combination(base, detail) -> None:
    """Mac review, 27 Dec: the sentence is left out of the mechanism check only."""
    control = next(t for t in base.target_profiles if t.target_id == "mcu_control")
    combination = next(t for t in base.target_profiles if t.target_kind == "COMBINATION")
    # The combination gets a stated topology, so only the unknown can call it unknown.
    targets = tuple(
        t.model_copy(update={"combination_relationships": control.relationships})
        if t.target_kind == "COMBINATION"
        else t
        for t in base.target_profiles
    )
    target = TargetRef(kind="COMBINATION", id=str(combination.target_id))
    plain = _reseal_view(base, base.manifest.cir, targets, "topology_plain")
    assert "combination_topology" not in evaluate_gate_a(plain, target)[0].missing_fields
    cir = _cir_with(
        base, "The kind of network topology is not stated.", "The network topology is open.", detail
    )
    finding, _ = evaluate_gate_a(_reseal_view(base, cir, targets, "topology"), target)
    assert finding.state == "INSUFFICIENT"
    assert "combination_topology" in finding.missing_fields
    assert "unknown_combination_topology" in finding.limiting_factors


@pytest.mark.parametrize("detail", [V2, V1])
def test_a_part_kind_sentence_naming_a_relationship_direction_still_limits_the_part(
    base, detail
) -> None:
    """Mac review, 27 Dec: the sentence is left out of the mechanism check only."""
    plain, _ = evaluate_gate_a(base, CONTROL)
    assert "relationship_direction" not in plain.missing_fields
    cir = _cir_with(
        base,
        "The kind of mcu_control relationship direction is not stated.",
        "The mcu_control relationship direction varies.",
        detail,
    )
    finding, needs = evaluate_gate_a(
        _reseal_view(base, cir, base.target_profiles, "direction"), CONTROL
    )
    assert finding.state == "INSUFFICIENT"
    assert "relationship_direction" in finding.missing_fields
    assert "unresolved_relationship_direction" in finding.limiting_factors
    assert needs and needs[0].material_gate == "A"
