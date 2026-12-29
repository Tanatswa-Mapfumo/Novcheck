"""ADR-134 step 2 (Proposed): an open pair the ranking cap cut (a core part against an
element beyond the cut) withholds every new verdict on the core part, and on each
combination holding it, as a stated unknown does; "already exists" stays possible."""

import pytest
from pydantic import ValidationError

from novelty_harness.adjudication.disagreement_scope import (
    CUT_OPEN_PAIR_LIMIT,
    RANKED_CORE,
    STATED_UNKNOWN_LIMITS_V2,
    DisagreementScope,
    derive_disagreement_scope,
)
from novelty_harness.adjudication.gates import evaluate_gate_a
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.domain.enums import VerdictState
from novelty_harness.mcu.ranked_core import CutOpenPair, RankedCut, RankedElement, ranked_cut
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_disagreement_scope import _reconciled
from tests.unit.adjudication.test_existence_only_mechanism import _verdict
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs
from tests.unit.adjudication.test_roles import build_packet

CONTROL = TargetRef(kind="MCU", id="mcu_control")
STATUS = TargetRef(kind="MCU", id="mcu_status")
RULES = (RANKED_CORE, STATED_UNKNOWN_LIMITS_V2)


def _cut(*pairs: tuple[str, str]) -> RankedCut:
    return RankedCut(
        open_pairs=tuple(
            CutOpenPair(strategy=s, mcu_id=m, element_id="mcu_elsewhere", relation="UNRESOLVED")  # type: ignore[arg-type]
            for s, m in pairs
        )
    )


def _scope(packet, parts=(), rules=RULES) -> DisagreementScope:
    return DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": (),
            "rules": tuple(sorted(rules)),
            "cut_open_parts": parts,
        }
    )


def test_ranked_cut_keeps_only_open_pairs_by_strategy() -> None:
    from novelty_harness.mcu.alignment import DecompositionAlignment
    from novelty_harness.mcu.ranked_core import apply_ranked_core
    from tests.unit.mcu.test_ranked_core import GAUGE_P, LID_P, _cases

    a, b, aligned, _ = _cases(8, [GAUGE_P, LID_P], [])
    pairs = [p.model_dump() for p in aligned.pairs]
    pairs.append({**pairs[1], "right_mcu_id": "mcu_lid", "relation": "UNRESOLVED"})
    opened = DecompositionAlignment.model_validate(
        {**aligned.model_dump(), "pairs": pairs, "unmatched_right": ["mcu_gauge"]}
    )
    left, right, rows = apply_ranked_core(a, b, opened, 3)
    cut = ranked_cut(rows, left, right)
    assert [(p.strategy, p.mcu_id, p.element_id, p.relation) for p in cut.open_pairs] == [
        ("INDEPENDENCE_FOCUSED", "mcu_valve", "mcu_lid", "UNRESOLVED")
    ]
    # A settled or shown pair across the cut adds nothing; no rows, no pairs.
    shown = RankedElement(
        "B", "mcu_x", "X", "part", "rest", 9, (), 0, (("A:mcu_pump", "SUBSUMES"),)
    )
    assert ranked_cut((shown,), left, right).open_pairs == ()
    assert ranked_cut((), left, right).open_pairs == ()


def test_derive_maps_the_core_part_to_its_reconciled_parts() -> None:
    graph, idea, reconciliation, version, _ = _reconciled()
    scope = derive_disagreement_scope(
        graph,
        idea,
        reconciliation,
        version,
        rules=RULES,
        cut=_cut(("RELATIONSHIP_FOCUSED", "mcu_b2")),
    )
    assert scope.cut_open_parts == ("mcu_status",)
    assert "cut_open_parts" in scope.model_dump(mode="json")


def test_an_untraced_core_part_reaches_every_part() -> None:
    graph, idea, reconciliation, version, _ = _reconciled()
    for lost in (("INDEPENDENCE_FOCUSED", "mcu_a2"), ("INDEPENDENCE_FOCUSED", "mcu_nowhere")):
        scope = derive_disagreement_scope(
            graph, idea, reconciliation, version, rules=RULES, cut=_cut(lost)
        )
        assert scope.cut_open_parts == tuple(sorted(m.mcu_id for m in graph.mcus))


def test_nothing_cut_serializes_as_before() -> None:
    graph, idea, reconciliation, version, _ = _reconciled()
    scope = derive_disagreement_scope(
        graph, idea, reconciliation, version, rules=RULES, cut=RankedCut()
    )
    assert scope.cut_open_parts == ()
    assert "cut_open_parts" not in scope.model_dump(mode="json")


def test_the_rule_and_the_cut_record_go_together() -> None:
    graph, idea, reconciliation, version, _ = _reconciled()
    with pytest.raises(ValueError, match="cut record"):
        derive_disagreement_scope(graph, idea, reconciliation, version, rules=RULES)
    with pytest.raises(ValueError, match="cut record"):
        derive_disagreement_scope(
            graph,
            idea,
            reconciliation,
            version,
            rules=(STATED_UNKNOWN_LIMITS_V2,),
            cut=RankedCut(),
        )


def test_cut_parts_without_the_rule_or_unsorted_are_refused(tmp_path) -> None:
    packet = build_packet(tmp_path)
    with pytest.raises(ValidationError, match="cut open parts"):
        _scope(packet, ("mcu_control",), rules=(STATED_UNKNOWN_LIMITS_V2,))
    with pytest.raises(ValidationError, match="cut open parts"):
        _scope(packet, ("mcu_status", "mcu_control"))
    with pytest.raises(ValueError, match="cut parts the graph does not have"):
        evaluate_gate_a(packet, CONTROL, disagreement_scope=_scope(packet, ("mcu_nowhere",)))


def test_gate_a_limits_the_core_part_and_combinations_holding_it(tmp_path) -> None:
    packet = build_packet(tmp_path)
    scope = _scope(packet, ("mcu_control",))
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    status, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    assert CUT_OPEN_PAIR_LIMIT in control.limiting_factors
    assert CUT_OPEN_PAIR_LIMIT not in status.limiting_factors
    holding = [
        t
        for t in packet.target_profiles
        if t.target_kind == "COMBINATION" and "mcu_control" in t.combination_members
    ]
    assert holding
    for combination in holding:
        held, _ = evaluate_gate_a(
            packet,
            TargetRef(kind="COMBINATION", id=combination.target_id),
            disagreement_scope=scope,
        )
        assert CUT_OPEN_PAIR_LIMIT in held.limiting_factors
    plain, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=_scope(packet))
    assert CUT_OPEN_PAIR_LIMIT not in plain.limiting_factors


def test_the_limit_withholds_only_new_verdicts(tmp_path) -> None:
    direct = build_packet(tmp_path / "direct")
    gate_a, _ = evaluate_gate_a(direct, CONTROL)
    limited = gate_a.model_copy(
        update={
            "state": "LIMITED",
            "limiting_factors": (*gate_a.limiting_factors, CUT_OPEN_PAIR_LIMIT),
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
                "limiting_factors": (*gate_a.limiting_factors, CUT_OPEN_PAIR_LIMIT),
            }
        )
        assert _verdict(packet, target, withheld, judge=judge, localization=localization) == after
