"""ADR-127 (Proposed): research Rule 4. Under the named verdict rule a stated unknown
withholds a new verdict only on the parts it overlaps (every target when it overlaps
none) and never an "already exists" one; nothing changes without the rule."""

import pytest
from pydantic import ValidationError

from novelty_harness.adjudication.disagreement_scope import (
    STATED_UNKNOWN_LIMIT,
    STATED_UNKNOWN_LIMITS,
    STATED_UNKNOWN_LIMITS_V2,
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


# ADR-127 amendment (v2): an unknown that matches no part withholds nothing.


def test_v2_an_unknown_matching_no_part_withholds_nothing(tmp_path) -> None:
    packet = _with_unknown(tmp_path, ABOUT_SENSOR)
    scope = _scope(packet, rules=(STATED_UNKNOWN_LIMITS_V2,))
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    status, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    # The sensor unknown still limits its part; the fixture's DISPUTED unknowns match
    # no part, so under v2 they leave the status part free (v1 limited it).
    assert STATED_UNKNOWN_LIMIT in control.limiting_factors
    assert STATED_UNKNOWN_LIMIT not in status.limiting_factors


def test_v2_keeps_the_keyword_checks_global(tmp_path) -> None:
    packet = build_packet(tmp_path)
    text = "How the pieces are connected is unknown"
    cir = packet.manifest.cir.model_copy(update={"unknowns": (text,)})
    packet = _reseal(packet, tmp_path, cir=cir)
    plain, _ = evaluate_gate_a(packet, STATUS)
    ruled, _ = evaluate_gate_a(
        packet,
        STATUS,
        disagreement_scope=DisagreementScope.model_validate(
            {
                "graph_digest": canonical_hash(packet.manifest.mcu_graph),
                "items": (),
                "rules": (STATED_UNKNOWN_LIMITS_V2,),
            }
        ),
    )
    assert STATED_UNKNOWN_LIMIT not in ruled.limiting_factors
    assert ruled.missing_fields == plain.missing_fields


def test_both_versions_cannot_be_named(tmp_path) -> None:
    packet = build_packet(tmp_path)
    with pytest.raises(ValidationError, match="stated-unknown"):
        _scope(packet, rules=(STATED_UNKNOWN_LIMITS, STATED_UNKNOWN_LIMITS_V2))


def test_v2_is_refused_beside_v1_before_the_run() -> None:
    from novelty_harness.ports.adjudication import Phase7Ports
    from scripts import live_smoke

    both = (STATED_UNKNOWN_LIMITS, STATED_UNKNOWN_LIMITS_V2)
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(
            33,
            5400,
            max_targets=8,
            decomposition_scope="part-scope-v3",
            disagreement_scope="scoped-v1",
            verdict_rules=both,
        )
    with pytest.raises(ValueError, match="both versions"):
        Phase7Ports(
            **dict.fromkeys(
                ("prosecutor", "defender", "prosecutor_rebuttal", "defender_rebuttal", "judge")
            ),
            disagreement_scope="scoped-v1",
            verdict_rules=both,
        )


def test_v2_report_lists_general_and_part_unknowns() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _disagreement_lines, _disagreement_rule_lines

    notice = BackgroundNotice(
        items=(),
        disagreements=(
            ("which sensor", "STATED_UNKNOWN_PARTS", ("mcu_control",)),
            ("budget", "GENERAL_UNKNOWN", ()),
        ),
        verdict_rules=(STATED_UNKNOWN_LIMITS_V2,),
    )
    said = "\n".join(_disagreement_lines(notice))
    assert "mcu\\_control" in said
    assert "tied to no part, so it held nothing back" in said
    assert "stated-unknown-limits-v2" in "\n".join(_disagreement_rule_lines(notice))


def test_v2_report_rows_come_from_the_word_check(tmp_path) -> None:
    from novelty_harness.reporting.background_notice import _stated_v2

    packet = build_packet(tmp_path)
    graph = packet.manifest.mcu_graph
    assert _stated_v2(ABOUT_SENSOR, graph)[1:] == ("STATED_UNKNOWN_PARTS", ("mcu_control",))
    assert _stated_v2(DISPUTED[0], graph) == (DISPUTED[0], "GENERAL_UNKNOWN", ())


def test_v2_report_has_a_row_for_every_stated_unknown(tmp_path) -> None:
    # Review finding: rows come from the idea's unknowns, not only from scope items, so
    # an unknown that never came back as a disagreement is still listed.
    from novelty_harness.reporting.background_notice import (
        DISAGREEMENT_SCOPE_RECORD,
        _disagreements,
    )

    packet = build_packet(tmp_path / "p")
    cir = packet.manifest.cir.model_copy(update={"unknowns": (ABOUT_SENSOR, DISPUTED[0])})
    graph = packet.manifest.mcu_graph
    asm = tmp_path / "asm"
    asm.mkdir()
    (asm / "mcu_graph.json").write_text(graph.model_dump_json())
    (asm / "canonical_idea.json").write_text(cir.model_dump_json())
    for rules, expected in (
        ((STATED_UNKNOWN_LIMITS_V2,), 2),
        ((STATED_UNKNOWN_LIMITS,), 0),
        ((), 0),
    ):
        scope = DisagreementScope.model_validate(
            {"graph_digest": canonical_hash(graph), "items": (), "rules": rules}
        )
        (asm / DISAGREEMENT_SCOPE_RECORD).write_text(scope.model_dump_json())
        rows = _disagreements(asm)
        assert len(rows) == expected
        if expected:
            assert [row[1] for row in rows] == ["STATED_UNKNOWN_PARTS", "GENERAL_UNKNOWN"]
