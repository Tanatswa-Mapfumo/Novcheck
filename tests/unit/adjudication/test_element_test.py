"""ADR-144 (Proposed): research rule element-test-v1. The element chart decides: one
source showing every material element gives "already exists as described"; not shown in
at least 3 compared sources (each member part too, for a combination), with Gate A and
Gate B allowing it, gives "potentially novel"; otherwise Undecided. The debate's verdict
is recorded beside it when it differs. Needs typed-parts-v1."""

import sys
from types import SimpleNamespace as NS
from typing import Any

import pytest

from novelty_harness.adjudication import element_test, gates, policy
from novelty_harness.adjudication.disagreement_scope import (
    DIRECT_MATCH_THIN,
    ELEMENT_TEST,
    TYPED_PARTS,
)
from novelty_harness.adjudication.element_test import (
    DEBATE_DIFFERS_PREFIX,
    ELEMENT_BELOW_FLOOR_LIMIT,
    ELEMENT_EXISTS_LIMIT,
    ELEMENT_MARKS,
    ELEMENT_NOT_FOUND_LIMIT,
    ELEMENT_UNDECIDED_LIMIT,
    ElementDecision,
    element_decision,
)
from novelty_harness.adjudication.gates import (
    evaluate_gate_a_with_needs,
    evaluate_gate_b,
    evaluate_gate_c,
    evaluate_gate_d,
)
from novelty_harness.adjudication.judge import JudgeStability
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.domain.enums import PrecedentState, VerdictState
from novelty_harness.evidence.verification.models import SupportVerificationState
from scripts import live_smoke
from tests.unit.adjudication.test_direct_match_thin import _role_need, _scope, thin
from tests.unit.adjudication.test_policy import _qualifications
from tests.unit.adjudication.test_roles import build_packet

thin_packet = thin  # the fixture: an idea the sufficiency check calls insufficient
CONTROL = TargetRef(kind="MCU", id="mcu_control")
STATUS = TargetRef(kind="MCU", id="mcu_status")
RULES = (ELEMENT_TEST, TYPED_PARTS)


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("element"))


def _run(packet, target, scope, needs=(), stability=JudgeStability.STABLE):
    gate_a, _ = evaluate_gate_a_with_needs(packet, target, needs, disagreement_scope=scope)
    gate_c = evaluate_gate_c(packet, target, None)
    gate_d = evaluate_gate_d(
        packet, target, None, None, disagreement_scope=scope, proposed_needs=needs
    )
    robustness, domain = _qualifications(packet, target)
    finding = VerdictPermissionPolicy().evaluate(
        packet=packet,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(packet, target),
        gate_c=gate_c,
        gate_d=gate_d,
        stability=stability,
        robustness=robustness,
        domain=domain,
        disagreement_scope=scope,
    )
    return gate_d, finding


# --- selection -----------------------------------------------------------------------


def test_the_rule_needs_typed_parts(packet) -> None:
    with pytest.raises(ValueError, match="element-test-v1 needs typed-parts-v1"):
        _scope(packet, (ELEMENT_TEST,))
    assert _scope(packet, RULES).rules == tuple(sorted(RULES))
    assert live_smoke._rules_conflict([ELEMENT_TEST])
    assert not live_smoke._rules_conflict([ELEMENT_TEST, TYPED_PARTS])
    assert ELEMENT_TEST in live_smoke.VERDICT_RULES


def test_without_the_rule_no_mark_and_no_change(packet) -> None:
    for target in (CONTROL, STATUS):
        gate_d, _ = _run(packet, target, _scope(packet, (TYPED_PARTS,)))
        assert not set(ELEMENT_MARKS) & set(gate_d.limiting_factors)


def test_every_target_under_the_rule_carries_exactly_one_mark(packet) -> None:
    for profile in packet.target_profiles:
        target = TargetRef(kind=profile.target_kind, id=profile.target_id)
        gate_d, _ = _run(packet, target, _scope(packet, RULES))
        assert len(set(ELEMENT_MARKS) & set(gate_d.limiting_factors)) == 1
        assert not set(ELEMENT_MARKS) & set(gate_d.unresolved_questions)


# --- already exists as described ------------------------------------------------------


def test_one_source_showing_every_element_exists(packet) -> None:
    decision = element_decision(packet, CONTROL.id)
    assert decision.kind == "EXISTS" and decision.classification_ids
    gate_d, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert gate_d.state == "NOT_APPLICABLE_TO_DIRECT"
    assert gate_d.nearest_comparison_ids == decision.classification_ids
    assert finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    assert finding.decisive_phase6_ids == decision.classification_ids
    assert set(finding.supporting_phase6_ids) == set(decision.passage_ids)


def test_the_debate_does_not_decide_an_exists(packet) -> None:
    _, finding = _run(
        packet,
        CONTROL,
        _scope(packet, RULES),
        stability=JudgeStability.MATERIAL_ORDER_INSTABILITY,
    )
    assert finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    assert DEBATE_DIFFERS_PREFIX + "unassessable" in finding.limiting_factors


def test_a_thin_description_does_not_block_exists(thin_packet) -> None:
    gate_d, finding = _run(thin_packet, CONTROL, _scope(thin_packet, RULES))
    assert ELEMENT_EXISTS_LIMIT in gate_d.limiting_factors
    assert finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL


def test_a_role_request_for_input_blocks_exists(thin_packet) -> None:
    need = _role_need(thin_packet, CONTROL)
    gate_d, finding = _run(thin_packet, CONTROL, _scope(thin_packet, RULES), (need,))
    assert ELEMENT_UNDECIDED_LIMIT in gate_d.limiting_factors
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_a_missing_part_field_blocks_exists(packet) -> None:
    # mcu_status has no stated mechanism: Gate A misses a part-level field.
    gate_d, finding = _run(packet, STATUS, _scope(packet, RULES))
    assert ELEMENT_UNDECIDED_LIMIT in gate_d.limiting_factors
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_the_policy_checks_the_exists_mark_again(packet, monkeypatch) -> None:
    scope = _scope(packet, RULES)
    gate_d, _ = _run(packet, CONTROL, scope)
    monkeypatch.setattr(
        policy, "element_decision", lambda p, t: ElementDecision("UNDECIDED", (), (), 3)
    )
    robustness, domain = _qualifications(packet, CONTROL)
    gate_a, _ = evaluate_gate_a_with_needs(packet, CONTROL, (), disagreement_scope=scope)
    finding = VerdictPermissionPolicy().evaluate(
        packet=packet,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(packet, CONTROL),
        gate_c=evaluate_gate_c(packet, CONTROL, None),
        gate_d=gate_d,
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
        disagreement_scope=scope,
    )
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_with_the_thin_rule_too_the_element_rule_decides(thin_packet) -> None:
    scope = _scope(thin_packet, (DIRECT_MATCH_THIN, *RULES))
    gate_d, finding = _run(thin_packet, CONTROL, scope)
    assert ELEMENT_EXISTS_LIMIT in gate_d.limiting_factors
    assert finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL


# --- not found: potentially novel or undecided -----------------------------------------


def _as_not_found(monkeypatch, kind="NOT_FOUND"):
    def fake(p, t):
        ids = tuple(
            str(i.comparison.classification.classification_id)
            for i in p.comparisons
            if str(i.comparison.comparison.mcu_id) == t
        )
        return ElementDecision(kind, ids, (), 3)

    monkeypatch.setattr(gates, "element_decision", fake)
    monkeypatch.setattr(policy, "element_decision", fake)


def test_not_found_at_the_floor_is_potentially_novel(packet, monkeypatch) -> None:
    _as_not_found(monkeypatch)
    gate_d, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert ELEMENT_NOT_FOUND_LIMIT in gate_d.limiting_factors
    gate_b = evaluate_gate_b(packet, CONTROL)
    assert "MEANINGFUL_BOUNDED_POSITIVE_COMPARISON" in gate_b.permissions
    assert not {"budget_stopped", "provider_or_access_blocked"} & set(gate_b.limiting_factors)
    assert finding.verdict == VerdictState.POTENTIALLY_NOVEL  # never strong
    assert DEBATE_DIFFERS_PREFIX + "not_novel_at_claimed_level" in finding.limiting_factors


def test_a_cut_short_search_blocks_new(packet, monkeypatch) -> None:
    _as_not_found(monkeypatch)
    real = gates.evaluate_gate_b

    def stopped(p, t):
        found = real(p, t)
        return found.model_copy(
            update={"limiting_factors": (*found.limiting_factors, "budget_stopped")}
        )

    monkeypatch.setattr(sys.modules[__name__], "evaluate_gate_b", stopped)
    _, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_below_the_floor_stays_undecided(packet, monkeypatch) -> None:
    _as_not_found(monkeypatch, "BELOW_FLOOR")
    gate_d, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert ELEMENT_BELOW_FLOOR_LIMIT in gate_d.limiting_factors
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_not_found_needs_gate_a_in_full(thin_packet, monkeypatch) -> None:
    _as_not_found(monkeypatch)
    _, finding = _run(thin_packet, CONTROL, _scope(thin_packet, RULES))
    assert finding.verdict == VerdictState.UNASSESSABLE  # the thin idea blocks "new"


# --- the decision from the chart (fake comparisons) -------------------------------------


ELEMENTS = (("mech", "MECHANISM"), ("feat:0", "FEATURES"), ("purpose", "PURPOSE"))
MATERIAL = ("mech", "feat:0", "purpose")


@pytest.fixture
def fake_joins(monkeypatch):
    """The fake packets carry no graph; Gate C's join and the proposition builder are
    stood in for (the real ones are covered through build_packet above)."""
    monkeypatch.setattr(
        gates,
        "authorized_gate_c_relations",
        lambda p, item: ("edge",) if item.projection_status == "GRAPH_AUTHORIZED" else (),
    )
    monkeypatch.setattr(
        element_test,
        "build_proposition",
        lambda profile: NS(
            commitments=tuple(
                NS(commitment_id=c, text=getattr(profile, "texts", {}).get(c, c))
                for c, _ in ELEMENTS
            )
        ),
    )


def _item(target: str, source: str, states: dict[str, str], *, complete=True, **over: Any):
    verification = NS(
        source_id=source,
        verification_id=f"ver_{target}_{source}_{over.get('n', 0)}",
        commitment_states=tuple(
            NS(commitment_id=c, state=s, passage_ids=(f"psg_{source}",)) for c, s in states.items()
        ),
        material_commitment_ids=MATERIAL + tuple(c for c, _ in over.get("extra", ())),
        context_completeness="COMPLETE" if complete else "TRUNCATED",
        state=over.get("vstate", SupportVerificationState.SUPPORTED),
    )
    chain = NS(
        proposition=NS(
            commitments=tuple(
                NS(
                    commitment_id=c,
                    dimension=NS(value=d),
                    text=over.get("texts", {}).get(c, c),
                    relationship=None,
                )
                for c, d in (*ELEMENTS, *over.get("extra", ()))
            )
        ),
        bundle=NS(
            passages=(
                NS(
                    passage_id=f"psg_{source}",
                    text=over.get("passage_text", f"text of {source}"),
                    access_state=NS(value="ABSTRACT_ONLY"),
                    attestation=over.get("attestation", NS()),
                ),
            )
        ),
        verification=verification,
        source=NS(canonical_title=source, source_type="PAPER"),
        edge=NS(
            edge_id="edge",
            chronology=(chron := NS(state=over.get("chronology", "PREDATES_CUTOFF"))),
            eligibility=NS(
                chronology=chron,
                reasons=over.get("reasons", ())
                + (() if complete else ("Verification context is TRUNCATED",)),
            ),
        ),
    )
    version = f"ver_{source}"
    gaps = tuple(c for c, st in states.items() if st != "SUPPORTED")
    return NS(
        found_for=over.get("found_for"),
        comparison=NS(
            comparison=NS(mcu_id=target, source_id=source, source_version_id=version, chain=chain),
            classification=NS(
                classification_id=f"cls_{target}_{source}_{over.get('n', 0)}",
                # As the classifier would: a source missing an element is a related
                # source with that gap named (ruling 11 a), unless a test says otherwise.
                relation=over.get(
                    "relation",
                    PrecedentState.COMPONENT_PRECEDENT_ONLY
                    if gaps
                    else PrecedentState.DIRECT_PRECEDENT,
                ),
                decisive=over.get("decisive", True),
                missing_elements=over.get("missing", gaps),
                missing_relationships=(),
                configuration_gap=None,
                contradictions=over.get("contradictions", ()),
                unresolved=(),
                source_id=source,
                source_version_id=over.get("cls_version", version),
            ),
        ),
        cited_passages=(
            NS(
                passage=NS(
                    passage_id=f"psg_{source}",
                    text="x",
                    source_id=source,
                    source_version_id=version,
                )
            ),
        ),
        commit_id="c1",
        graph_edge_ids=("edge",),
        projection_status=over.get("projection", "GRAPH_AUTHORIZED"),
    )


ALL = {"mech": "SUPPORTED", "feat:0": "SUPPORTED", "purpose": "SUPPORTED"}
MISS = {"mech": "SUPPORTED", "feat:0": "NOT_SUPPORTED", "purpose": "SUPPORTED"}
PURPOSE_ONLY = {"mech": "SUPPORTED", "feat:0": "SUPPORTED", "purpose": "NOT_SUPPORTED"}


def _packet(*items, profiles=()):
    known = {p.target_id for p in profiles}
    extra = tuple(
        NS(target_id=t, target_kind="MCU", combination_members=())
        for t in dict.fromkeys(str(i.comparison.comparison.mcu_id) for i in items)
        if t not in known
    )
    # Ruling 16: every source was found by the part's own searches unless the test says
    # otherwise (found_for=<another part>).
    # As select_candidate_sources does, a member's find is the combination's own.
    wanted = {p.target_id: {p.target_id, *p.combination_members} for p in (*profiles, *extra)}

    def priority(i: Any) -> int:
        found = getattr(i, "found_for", None)
        target = str(i.comparison.comparison.mcu_id)
        return int(found is not None and found not in wanted.get(target, {target}))

    outcomes = tuple(
        NS(
            target_id=str(i.comparison.comparison.mcu_id),
            source_id=str(i.comparison.comparison.source_id),
            routing_priority=priority(i),
        )
        for i in items
    )
    return NS(
        comparisons=items,
        target_profiles=(*profiles, *extra),
        phase6_view=NS(lineage=(), candidate_outcomes=outcomes),
    )


def test_decision_exists_needs_every_guard(fake_joins) -> None:
    assert element_decision(_packet(_item("t", "s1", ALL)), "t").kind == "EXISTS"
    for over in (
        {"vstate": SupportVerificationState.PARTIALLY_SUPPORTED},
        {"chronology": "POSTDATES_CUTOFF"},
        {"missing": ("feat:0",)},
        {"projection": "NOT_AUTHORIZED"},
        {"decisive": False},
        {"relation": PrecedentState.SUPERFICIAL_SIMILARITY},
        {"relation": PrecedentState.UNRESOLVED},
        {"contradictions": ("c",)},
        {"cls_version": "ver_other"},
        {"reasons": ("Verifier citations do not attest a complete evidence unit",)},
        {"texts": {"mech": "an older, narrower wording"}},
    ):
        assert element_decision(_packet(_item("t", "s1", ALL, **over)), "t").kind != "EXISTS", over


def test_exists_needs_every_comparison_of_the_column(fake_joins) -> None:
    # Ruling 9 (merged columns): two comparisons of one source; one fails a guard.
    both = _packet(_item("t", "s1", ALL), _item("t", "s1", ALL, n=1, decisive=False))
    assert element_decision(both, "t").kind != "EXISTS"
    # ... or disagree on an element: the merged cell cannot tell.
    split = _packet(_item("t", "s1", ALL), _item("t", "s1", MISS, n=1))
    assert element_decision(split, "t").kind != "EXISTS"


def test_an_uncounted_source_never_decides(fake_joins) -> None:
    # A late source showing everything is left out; three counted misses decide alone.
    items = (
        _item("t", "late", ALL, chronology="POSTDATES_CUTOFF"),
        *(_item("t", s, MISS) for s in ("s1", "s2", "s3")),
    )
    decision = element_decision(_packet(*items), "t")
    assert decision.kind == "NOT_FOUND" and decision.sources == 3
    # An unauthorized source is left out of the count too.
    two = (
        _item("t", "x", MISS, projection="NOT_AUTHORIZED"),
        _item("t", "s1", MISS),
        _item("t", "s2", MISS),
    )
    decision = element_decision(_packet(*two), "t")
    assert decision.kind == "BELOW_FLOOR" and decision.sources == 2


def test_a_purpose_only_gap_is_undecided(fake_joins) -> None:
    # Ruling 10: purpose, target, context or outcome alone never count towards the floor.
    items = [_item("t", s, PURPOSE_ONLY) for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*items), "t").kind == "UNDECIDED"
    mixed = [_item("t", "s1", PURPOSE_ONLY), *(_item("t", s, MISS) for s in ("s2", "s3", "s4"))]
    assert element_decision(_packet(*mixed), "t").kind == "UNDECIDED"


def test_a_cannot_tell_mechanism_is_no_gap_for_the_floor(fake_joins) -> None:
    # Second review B1: a source that only misses the purpose, and cannot tell the
    # mechanism (two comparisons disagree, or no record), is no floor source.
    no_mech = {"mech": "NOT_SUPPORTED", "feat:0": "SUPPORTED", "purpose": "NOT_SUPPORTED"}
    split = [
        x
        for s in ("s1", "s2", "s3")
        for x in (_item("t", s, PURPOSE_ONLY), _item("t", s, no_mech, n=1))
    ]
    assert element_decision(_packet(*split), "t").kind != "NOT_FOUND"
    unrecorded = {"feat:0": "SUPPORTED", "purpose": "NOT_SUPPORTED"}
    items = [_item("t", s, unrecorded) for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*items), "t").kind != "NOT_FOUND"


def test_a_left_out_comparison_never_shapes_the_rows(fake_joins) -> None:
    # Second review B2: an older wording with an extra element is left out, and its
    # element does not turn "pieces spread" into "not shown".
    other = {"mech": "NOT_SUPPORTED", "feat:0": "SUPPORTED", "purpose": "SUPPORTED"}
    spread = [_item("t", "s1", MISS), _item("t", "s2", other), _item("t", "s3", MISS)]
    assert element_decision(_packet(*spread), "t").kind == "UNDECIDED"
    stale = _item("t", "s0", ALL, extra=(("oldmech", "MECHANISM"),))
    packet = _packet(stale, *spread)
    assert element_decision(packet, "t").kind == "UNDECIDED"
    chart = element_test.rule_chart(packet, "t")
    assert chart is not None
    assert "oldmech" not in {r.commitment_id for r in chart.rows}
    assert chart.columns[0].not_counted == (
        "compared with another wording of this part than the current one"
    )


def test_purpose_only_holds_even_beside_a_cell_that_cannot_tell(fake_joins) -> None:
    # Confirmation F1: a source whose only element not shown is the purpose holds the
    # part, even when a feature of it cannot be told (no record).
    items = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    items.append(_item("t", "s4", {"mech": "SUPPORTED", "purpose": "NOT_SUPPORTED"}))
    assert element_decision(_packet(*items), "t").kind == "UNDECIDED"


def test_row_wording_comes_from_counted_comparisons(fake_joins) -> None:
    # Confirmation F2: a left-out older wording never names a row.
    items = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    stale = _item("t", "s0", ALL, texts={"feat:0": "OLD"})
    chart = element_test.rule_chart(_packet(stale, *items), "t")
    assert chart is not None
    assert {r.text for r in chart.rows} == {"mech", "feat:0", "purpose"}


def test_decision_floor_counts_distinct_complete_sources(fake_joins) -> None:
    two = _packet(_item("t", "s1", MISS), _item("t", "s2", MISS))
    assert element_decision(two, "t").kind == "BELOW_FLOOR"
    three = _packet(_item("t", "s1", MISS), _item("t", "s2", MISS), _item("t", "s3", MISS))
    decision = element_decision(three, "t")
    assert decision.kind == "NOT_FOUND" and decision.sources == 3
    repeated = _packet(_item("t", "s1", MISS), _item("t", "s1", MISS, n=1), _item("t", "s2", MISS))
    assert element_decision(repeated, "t").kind == "BELOW_FLOOR"
    truncated = _packet(
        _item("t", "s1", MISS), _item("t", "s2", MISS), _item("t", "s3", MISS, complete=False)
    )
    assert element_decision(truncated, "t").kind == "BELOW_FLOOR"  # left out, not counted


def test_decision_pieces_spread_is_undecided(fake_joins) -> None:
    other = {"mech": "NOT_SUPPORTED", "feat:0": "SUPPORTED", "purpose": "SUPPORTED"}
    spread = _packet(_item("t", "s1", MISS), _item("t", "s2", other), _item("t", "s3", MISS))
    assert element_decision(spread, "t").kind == "UNDECIDED"


def test_a_combination_needs_the_floor_for_each_member(fake_joins) -> None:
    comb = NS(target_id="mcu_comb_x", target_kind="COMBINATION", combination_members=("a", "b"))
    items = [_item("mcu_comb_x", s, MISS) for s in ("s1", "s2", "s3")]
    a_items = [_item("a", s, MISS) for s in ("s1", "s2", "s3")]
    b_two = [_item("b", s, MISS) for s in ("s1", "s2")]
    below = _packet(*items, *a_items, *b_two, profiles=(comb,))
    assert element_decision(below, "mcu_comb_x").kind == "BELOW_FLOOR"
    b_three = [*b_two, _item("b", "s3", MISS)]
    met = _packet(*items, *a_items, *b_three, profiles=(comb,))
    assert element_decision(met, "mcu_comb_x").kind == "NOT_FOUND"
    b_purpose = [*b_two, _item("b", "s3", PURPOSE_ONLY)]
    held = _packet(*items, *a_items, *b_purpose, profiles=(comb,))
    assert element_decision(held, "mcu_comb_x").kind == "BELOW_FLOOR"


def test_the_debate_impact_check_never_sees_the_rule(packet) -> None:
    scope = _scope(packet, RULES)
    off = evaluate_gate_d(packet, CONTROL, None, None, disagreement_scope=scope, element_rule=False)
    bare = evaluate_gate_d(
        packet, CONTROL, None, None, disagreement_scope=_scope(packet, (TYPED_PARTS,))
    )
    assert off == bare
    assert not set(ELEMENT_MARKS) & set(off.limiting_factors)


def test_no_comparison_is_undecided() -> None:
    assert element_decision(_packet(), "t") == ElementDecision("UNDECIDED", (), (), 0)
    assert element_test.FLOOR == 3


# --- the Mac's read of ADR-144: rulings 11 and 12, m1, m2, n1, n3 ----------------------


def _lineage(*clusters):
    return NS(
        lineage=tuple(
            NS(source_ids=tuple(members), root_source_ids=tuple(roots))
            for members, roots in clusters
        )
    )


def test_ruling_11a_only_related_sources_with_a_named_gap_count(fake_joins) -> None:
    for relation in (
        PrecedentState.NO_DIRECT_PRECEDENT_IDENTIFIED,
        PrecedentState.SUPERFICIAL_SIMILARITY,
        PrecedentState.DIRECT_PRECEDENT,
    ):
        items = [_item("t", s, MISS, relation=relation) for s in ("s1", "s2", "s3")]
        decision = element_decision(_packet(*items), "t")
        assert decision.kind == "BELOW_FLOOR", relation
        assert (decision.floor_works, decision.unrelated) == (0, 3)
    # Related, but no gap named: not on the floor either.
    unnamed = [_item("t", s, MISS, missing=()) for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*unnamed), "t").kind == "BELOW_FLOOR"
    for relation in (
        PrecedentState.STRONG_PARTIAL_PRECEDENT,
        PrecedentState.COMPONENT_PRECEDENT_ONLY,
        PrecedentState.ANALOGOUS_PRECEDENT,
    ):
        items = [_item("t", s, MISS, relation=relation) for s in ("s1", "s2", "s3")]
        decision = element_decision(_packet(*items), "t")
        assert (decision.kind, decision.floor_works, decision.unrelated) == ("NOT_FOUND", 3, 0)
    # One unrelated source of four: the three related still meet the floor.
    mixed = [
        *(_item("t", s, MISS) for s in ("s1", "s2", "s3")),
        _item("t", "s4", MISS, relation=PrecedentState.SUPERFICIAL_SIMILARITY),
    ]
    decision = element_decision(_packet(*mixed), "t")
    assert (decision.kind, decision.floor_works, decision.unrelated) == ("NOT_FOUND", 3, 1)
    # A merged column counts only when every comparison in it is related with a gap.
    merged = [
        *(_item("t", s, MISS) for s in ("s1", "s2", "s3")),
        _item("t", "s3", MISS, n=1, relation=PrecedentState.NO_DIRECT_PRECEDENT_IDENTIFIED),
    ]
    assert element_decision(_packet(*merged), "t").kind == "BELOW_FLOOR"


def test_ruling_11b_an_open_comparison_blocks_not_found(fake_joins) -> None:
    base = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    for relation in (
        PrecedentState.UNASSESSABLE,
        PrecedentState.UNRESOLVED,
        PrecedentState.CONTRADICTORY_EVIDENCE,
    ):
        items = [*base, _item("t", "s4", MISS, relation=relation)]
        decision = element_decision(_packet(*items), "t")
        assert (decision.kind, decision.reason) == ("UNDECIDED", "OPEN"), relation
    # Only counted comparisons: a late open one is left out and does not block.
    late = [*base, _item("t", "s4", MISS, relation=relation, chronology="POSTDATES_CUTOFF")]
    assert element_decision(_packet(*late), "t").kind == "NOT_FOUND"
    # A combination member's open comparison blocks the combination.
    comb = NS(target_id="mcu_comb_x", target_kind="COMBINATION", combination_members=("a", "b"))
    items = [_item("mcu_comb_x", s, MISS) for s in ("s1", "s2", "s3")]
    a_items = [_item("a", s, MISS) for s in ("s1", "s2", "s3")]
    b_items = [
        *(_item("b", s, MISS) for s in ("s1", "s2", "s3")),
        _item("b", "s4", MISS, relation=PrecedentState.UNRESOLVED),
    ]
    decision = element_decision(_packet(*items, *a_items, *b_items, profiles=(comb,)), "mcu_comb_x")
    assert (decision.kind, decision.reason) == ("UNDECIDED", "OPEN")


def test_ruling_12_the_floor_counts_distinct_works(fake_joins) -> None:
    items = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    packet = _packet(*items)
    assert element_decision(packet, "t").floor_works == 3
    # s1 and s2 are one work (a version or mirror joined by lineage, one root).
    packet.phase6_view.lineage = _lineage((("s1", "s2"), ("s1",)), (("s3",), ("s3",))).lineage
    decision = element_decision(packet, "t")
    assert (decision.kind, decision.floor_works, decision.sources) == ("BELOW_FLOOR", 2, 3)
    # Clusters joined through a shared source count once, whatever their roots say.
    packet.phase6_view.lineage = _lineage(
        (("s1", "s2"), ("s1", "s2")), (("s2", "s3"), ("s3",))
    ).lineage
    assert element_decision(packet, "t").floor_works == 1
    # Singleton clusters are their own works.
    packet.phase6_view.lineage = _lineage(*((((s,), (s,))) for s in ("s1", "s2", "s3"))).lineage
    assert element_decision(packet, "t").kind == "NOT_FOUND"
    # A combination member's floor counts works too.
    comb = NS(target_id="mcu_comb_x", target_kind="COMBINATION", combination_members=("a",))
    three = [_item("mcu_comb_x", s, MISS) for s in ("s1", "s2", "s3")]
    a_items = [_item("a", s, MISS) for s in ("s1", "s2", "s3")]
    packet = _packet(*three, *a_items, profiles=(comb,))
    assert element_decision(packet, "mcu_comb_x").kind == "NOT_FOUND"
    packet.phase6_view.lineage = _lineage((("s1", "s2"), ("s1",))).lineage
    assert element_decision(packet, "mcu_comb_x").kind == "BELOW_FLOOR"


def test_m2_a_guard_stop_of_exists_has_its_own_reason(fake_joins) -> None:
    for over in ({"decisive": False}, {"vstate": SupportVerificationState.PARTIALLY_SUPPORTED}):
        decision = element_decision(_packet(_item("t", "s1", ALL, **over)), "t")
        assert (decision.kind, decision.reason) == ("UNDECIDED", "GUARD"), over
    held = [_item("t", s, PURPOSE_ONLY) for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*held), "t").reason == "HELD"


def test_n3_only_mechanism_feature_and_link_rows_are_gaps(fake_joins, monkeypatch) -> None:
    kinds = (*ELEMENTS, ("limit", "CONSTRAINTS"))
    monkeypatch.setattr(
        element_test,
        "build_proposition",
        lambda profile: NS(commitments=tuple(NS(commitment_id=c, text=c) for c, _ in kinds)),
    )
    states = {**ALL, "limit": "NOT_SUPPORTED"}
    items = [_item("t", s, states, extra=(("limit", "CONSTRAINTS"),)) for s in ("s1", "s2", "s3")]
    decision = element_decision(_packet(*items), "t")
    assert (decision.kind, decision.reason) == ("UNDECIDED", "HELD")
    assert element_test.GAP_KINDS == {
        "MECHANISM",
        "ARCHITECTURE",
        "FEATURES",
        "RELATIONSHIPS",
        "CONTROL_FLOW",
    }


def test_m1_the_policy_ignores_a_mark_without_the_sealed_rules(packet) -> None:
    scope = _scope(packet, RULES)
    gate_d, ruled = _run(packet, CONTROL, scope)
    assert ELEMENT_EXISTS_LIMIT in gate_d.limiting_factors
    robustness, domain = _qualifications(packet, CONTROL)
    gate_a, _ = evaluate_gate_a_with_needs(packet, CONTROL, (), disagreement_scope=scope)
    gates_only = _scope(packet, (TYPED_PARTS,))
    for rules in (None, NS(rules=(ELEMENT_TEST,)), gates_only):
        finding = VerdictPermissionPolicy().evaluate(
            packet=packet,
            gate_a=gate_a,
            gate_b=evaluate_gate_b(packet, CONTROL),
            gate_c=evaluate_gate_c(packet, CONTROL, None),
            gate_d=gate_d,
            stability=JudgeStability.STABLE,
            robustness=robustness,
            domain=domain,
            disagreement_scope=rules,
        )
        assert not any(m.startswith(DEBATE_DIFFERS_PREFIX) for m in finding.limiting_factors)
        assert finding.decisive_phase6_ids != ruled.decisive_phase6_ids or (
            finding.supporting_phase6_ids != ruled.supporting_phase6_ids
        ), rules


def test_n1_the_research_gap_loop_reads_gate_d_without_the_rule() -> None:
    import ast
    import inspect

    from novelty_harness.application import phase7

    tree = ast.parse(inspect.getsource(phase7))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "gate_d_research_gap"
    ]
    assert calls
    for call in calls:
        inner = [
            n
            for n in ast.walk(call)
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "evaluate_gate_d"
        ]
        assert inner and all(
            any(
                k.arg == "element_rule"
                and isinstance(k.value, ast.Constant)
                and k.value.value is False
                for k in n.keywords
            )
            for n in inner
        )


# --- ruling 13: a floor source shows a mechanism, feature or link too -----------------


def test_ruling_13_a_floor_source_shares_a_mechanism_feature_or_link(fake_joins) -> None:
    # Related only by purpose (the classifier's ANALOGOUS), missing mechanism and feature.
    purpose_only = {"mech": "NOT_SUPPORTED", "feat:0": "NOT_SUPPORTED", "purpose": "SUPPORTED"}
    items = [
        _item("t", s, purpose_only, relation=PrecedentState.ANALOGOUS_PRECEDENT)
        for s in ("s1", "s2", "s3")
    ]
    decision = element_decision(_packet(*items), "t")
    assert (decision.kind, decision.floor_works, decision.unrelated) == ("BELOW_FLOOR", 0, 3)
    assert decision.floor == ()


def test_ruling_13_a_part_with_one_such_element_is_never_new_alone(fake_joins, monkeypatch) -> None:
    kinds = (("mech", "MECHANISM"), ("purpose", "PURPOSE"))
    monkeypatch.setattr(
        element_test,
        "build_proposition",
        lambda profile: NS(commitments=tuple(NS(commitment_id=c, text=c) for c, _ in kinds)),
    )
    monkeypatch.setattr(sys.modules[__name__], "ELEMENTS", kinds)
    monkeypatch.setattr(sys.modules[__name__], "MATERIAL", ("mech", "purpose"))
    missing = {"mech": "NOT_SUPPORTED", "purpose": "SUPPORTED"}
    items = [_item("t", s, missing) for s in ("s1", "s2", "s3", "s4")]
    assert element_decision(_packet(*items), "t").kind == "BELOW_FLOOR"


def test_ruling_13_the_decision_records_each_floor_work(fake_joins) -> None:
    items = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    packet = _packet(*items)
    decision = element_decision(packet, "t")
    assert decision.kind == "NOT_FOUND"
    assert [(w.source_ids, w.relations, w.shows, w.misses) for w in decision.floor] == [
        ((s,), ("COMPONENT_PRECEDENT_ONLY",), ("mech",), ("feat:0",)) for s in ("s1", "s2", "s3")
    ]
    packet.phase6_view.lineage = _lineage((("s1", "s2"), ("s1",))).lineage
    record = element_decision(packet, "t").floor
    assert [w.source_ids for w in record] == [("s1", "s2"), ("s3",)]
    assert record[0].work == "root:s1"


# --- ruling 14 (same text, one work) and ruling 15 (a) (families never searched) ---------


def test_ruling_14_the_same_compared_text_is_one_work(fake_joins) -> None:
    same = [_item("t", s, MISS, passage_text="One  abstract,\ncopied.") for s in ("s1", "s2")]
    items = [*same, _item("t", "s3", MISS)]
    decision = element_decision(_packet(*items), "t")
    assert (decision.kind, decision.floor_works) == ("BELOW_FLOOR", 2)
    assert [w.source_ids for w in decision.floor] == [("s1", "s2"), ("s3",)]
    # White space only: a different word is a different text.
    other = [*same[:1], _item("t", "s2", MISS, passage_text="One abstract, copied!"), items[2]]
    assert element_decision(_packet(*other), "t").floor_works == 3


def _manifest(failures=(), cells=()):
    return NS(
        manifest=NS(
            access_failures=failures,
            coverage_cells=tuple(
                NS(mcu_id=m, evidence_family=NS(value=f), state=NS(value=st)) for m, f, st in cells
            ),
        ),
        target_profiles=(NS(target_id="c", target_kind="COMBINATION", combination_members=("a",)),),
    )


def test_ruling_15a_only_families_with_no_provider_are_set_aside() -> None:
    blocked = [("a", "PATENT", "BLOCKED_NO_PROVIDER"), ("c", "GENERAL_WEB", "BLOCKED_NO_PROVIDER")]
    packet = _manifest(
        ("BLOCKED_NO_PROVIDER",), (*blocked, ("x", "PRODUCT", "BLOCKED_NO_PROVIDER"))
    )
    assert element_test.unsearched_only(packet, "c") == ("GENERAL_WEB", "PATENT")
    assert element_test.unsearched_only(_manifest(), "c") == ()
    failed = _manifest(cells=(*blocked, ("a", "SCHOLARLY", "PROVIDER_FAILURE")))
    assert element_test.unsearched_only(failed, "c") is None
    for failure in (
        "PROVIDER_FAILURE",
        "OpenAlex returned 503",
        "Material multilingual hook unavailable",
    ):
        assert element_test.unsearched_only(_manifest((failure,), blocked), "c") is None


def test_ruling_15a_new_carries_the_families_never_searched(packet, monkeypatch) -> None:
    _as_not_found(monkeypatch)
    real = gates.evaluate_gate_b

    def blocked(p, t):
        found = real(p, t)
        return found.model_copy(
            update={"limiting_factors": (*found.limiting_factors, "provider_or_access_blocked")}
        )

    monkeypatch.setattr(sys.modules[__name__], "evaluate_gate_b", blocked)
    monkeypatch.setattr(policy, "unsearched_only", lambda p, t: ("PATENT", "PRODUCT"))
    _, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert finding.verdict == VerdictState.POTENTIALLY_NOVEL
    marks = [m for m in finding.limiting_factors if m.startswith(element_test.UNSEARCHED_PREFIX)]
    assert marks == ["element_test_not_searched_patent", "element_test_not_searched_product"]
    monkeypatch.setattr(policy, "unsearched_only", lambda p, t: None)
    _, finding = _run(packet, CONTROL, _scope(packet, RULES))
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_ruling_14_joins_source_by_source_and_never_on_empty_text(fake_joins) -> None:
    # s1 and s2 are one work by lineage with different texts; s3 repeats s1's text.
    items = [
        _item("t", "s1", MISS, passage_text="First text."),
        _item("t", "s2", MISS, passage_text="Second text."),
        _item("t", "s3", MISS, passage_text="First  text."),
        _item("t", "s4", MISS),
    ]
    packet = _packet(*items)
    packet.phase6_view.lineage = _lineage((("s1", "s2"), ("s1",))).lineage
    decision = element_decision(packet, "t")
    assert decision.floor_works == 2
    assert [w.source_ids for w in decision.floor] == [("s1", "s2", "s3"), ("s4",)]
    blank = [_item("t", s, MISS, passage_text="  ") for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*blank), "t").floor_works == 3


# --- ruling 16: the floor counts the part's own finds only ------------------------------


def test_ruling_16_works_found_for_another_part_never_meet_the_floor(fake_joins) -> None:
    others = [_item("t", s, MISS, found_for="u") for s in ("s1", "s2", "s3")]
    decision = element_decision(_packet(*others), "t")
    assert (decision.kind, decision.floor_works, len(decision.elsewhere)) == ("BELOW_FLOOR", 0, 3)
    assert decision.unrelated == 0  # related, only found elsewhere
    mixed = [_item("t", "s1", MISS), _item("t", "s2", MISS), _item("t", "s3", MISS, found_for="u")]
    decision = element_decision(_packet(*mixed), "t")
    assert (decision.kind, decision.floor_works, len(decision.elsewhere)) == ("BELOW_FLOOR", 2, 1)
    assert [w.source_ids for w in decision.elsewhere] == [("s3",)]
    own = [_item("t", s, MISS) for s in ("s1", "s2", "s3")]
    assert element_decision(_packet(*own), "t").kind == "NOT_FOUND"


def test_ruling_16_a_record_without_routing_is_not_own(fake_joins) -> None:
    packet = _packet(*[_item("t", s, MISS) for s in ("s1", "s2", "s3")])
    packet.phase6_view.candidate_outcomes = tuple(
        NS(target_id=o.target_id, source_id=o.source_id, routing_priority=None)
        for o in packet.phase6_view.candidate_outcomes
    )
    decision = element_decision(packet, "t")
    assert (decision.floor_works, len(decision.elsewhere), len(decision.unrouted)) == (0, 0, 3)
    # Exists is untouched: a source showing every element counts wherever it was found.
    assert element_decision(_packet(_item("t", "s1", ALL, found_for="u")), "t").kind == "EXISTS"


def test_ruling_16_a_combination_counts_its_members_finds(fake_joins) -> None:
    comb = NS(target_id="mcu_comb_x", target_kind="COMBINATION", combination_members=("a", "b"))
    items = [
        _item("mcu_comb_x", s, MISS, found_for=m)
        for s, m in (("s1", "a"), ("s2", "b"), ("s3", "a"))
    ]
    members = [_item(m, s, MISS) for m in ("a", "b") for s in ("s1", "s2", "s3")]
    assert (
        element_decision(_packet(*items, *members, profiles=(comb,)), "mcu_comb_x").kind
        == "NOT_FOUND"
    )
    other = [*items[:2], _item("mcu_comb_x", "s3", MISS, found_for="z")]
    decision = element_decision(_packet(*other, *members, profiles=(comb,)), "mcu_comb_x")
    assert (decision.kind, decision.floor_works, len(decision.elsewhere)) == ("BELOW_FLOOR", 2, 1)


def test_ruling_16_joins_works_before_sorting_them(fake_joins) -> None:
    # Lineage joins s1 (own) and s2 (found for u): one work, on the floor, not elsewhere.
    items = [
        _item("t", "s1", MISS),
        _item("t", "s2", MISS, found_for="u"),
        _item("t", "s3", MISS),
        _item("t", "s4", MISS),
    ]
    packet = _packet(*items)
    packet.phase6_view.lineage = _lineage((("s1", "s2"), ("s1",))).lineage
    decision = element_decision(packet, "t")
    assert [w.source_ids for w in decision.floor] == [("s1", "s2"), ("s3",), ("s4",)]
    assert decision.elsewhere == ()
    # The same by ruling 14's same text.
    same = [
        _item("t", "s1", MISS, passage_text="Same words."),
        _item("t", "s2", MISS, passage_text="Same words.", found_for="u"),
        _item("t", "s3", MISS),
    ]
    decision = element_decision(_packet(*same), "t")
    assert ([w.source_ids for w in decision.floor], decision.elsewhere) == (
        [("s1", "s2"), ("s3",)],
        (),
    )


def test_ruling_16_unrouted_works_are_neither_floor_nor_elsewhere(fake_joins) -> None:
    packet = _packet(*[_item("t", s, MISS) for s in ("s1", "s2")])
    packet.phase6_view.candidate_outcomes = packet.phase6_view.candidate_outcomes[:1]
    decision = element_decision(packet, "t")
    assert (len(decision.floor), len(decision.elsewhere), len(decision.unrouted)) == (1, 0, 1)


def test_ruling_16_an_undecided_decision_keeps_its_unrouted_works(fake_joins) -> None:
    items = [_item("t", "s1", MISS), _item("t", "s2", MISS), _item("t", "s3", PURPOSE_ONLY)]
    packet = _packet(*items)
    packet.phase6_view.candidate_outcomes = packet.phase6_view.candidate_outcomes[:1]
    decision = element_decision(packet, "t")
    assert (decision.kind, len(decision.floor), len(decision.unrouted)) == ("UNDECIDED", 1, 1)
