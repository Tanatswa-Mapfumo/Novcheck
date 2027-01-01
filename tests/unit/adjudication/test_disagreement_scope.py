"""ADR-117 (Proposed): scoped disagreement rule at Gate A, off by default."""

import asyncio

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    G1_LIMIT,
    G2_LIMIT,
    DisagreementScope,
    ScopedDisagreement,
)
from novelty_harness.adjudication.gates import evaluate_gate_a, evaluate_gate_d
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.adjudication.readjudication import READJUDICATION_MARK
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.domain.enums import VerdictState
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.integration.test_phase6_evidence_pipeline import graph_database
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs, _reseal, _target
from tests.unit.adjudication.test_roles import build_packet

DISPUTED = ("first reading differs", "second reading differs")


def _disputed(tmp_path) -> AdjudicationCasePacket:
    packet = build_packet(tmp_path)
    graph = packet.manifest.mcu_graph.model_copy(update={"unresolved_disagreements": DISPUTED})
    # The idea states both texts as its own unknowns, so V1 may apply to them.
    cir = packet.manifest.cir.model_copy(
        update={"unknowns": (*packet.manifest.cir.unknowns, *DISPUTED)}
    )
    return _reseal(packet, tmp_path, graph=graph, cir=cir)


def _scope(packet, *items: ScopedDisagreement, mode="g0") -> DisagreementScope:
    return DisagreementScope(
        global_mode=mode,
        graph_digest=canonical_hash(packet.manifest.mcu_graph),
        items=items,
    )


def _item(text, reach, *parts):
    return ScopedDisagreement(text=text, reach=reach, part_ids=parts)


CONTROL = TargetRef(kind="MCU", id="mcu_control")


def test_default_gate_a_is_unchanged_without_a_scope(tmp_path) -> None:
    packet = _disputed(tmp_path)
    plain = evaluate_gate_a(packet, CONTROL)
    assert plain == evaluate_gate_a(packet, CONTROL, disagreement_scope=None)
    assert "unresolved_graph_decomposition" in plain[0].limiting_factors


def test_stated_unknowns_and_other_parts_do_not_block(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(
        packet,
        _item(DISPUTED[0], "STATED_UNKNOWN"),
        _item(DISPUTED[1], "PARTS", "mcu_status"),
    )
    finding, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    assert "unresolved_graph_decomposition" not in finding.limiting_factors
    assert finding.gate_id != evaluate_gate_a(packet, CONTROL)[0].gate_id
    named, _ = evaluate_gate_a(
        packet,
        TargetRef(kind="MCU", id="mcu_status"),
        disagreement_scope=scope,
    )
    assert "mechanism" in named.missing_fields


def test_part_item_blocks_its_part_and_combinations_with_it(tmp_path) -> None:
    packet = _disputed(tmp_path)
    combination = _target(packet, kind="COMBINATION")
    members = next(
        p.combination_members for p in packet.target_profiles if p.target_id == combination.id
    )
    scope = _scope(
        packet,
        _item(DISPUTED[0], "PARTS", "mcu_control"),
        _item(DISPUTED[1], "STATED_UNKNOWN"),
    )
    finding, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    assert "unresolved_graph_decomposition" in finding.limiting_factors
    combined, _ = evaluate_gate_a(packet, combination, disagreement_scope=scope)
    assert ("stable_decomposition" in combined.missing_fields) == ("mcu_control" in members)


def _linked(tmp_path):
    """A packet whose first disagreement is reconciliation's combination-links text
    for the packet's combination."""
    from novelty_harness.mcu.reconciliation import COMBINATION_DISAGREEMENT

    base = build_packet(tmp_path)
    combination = base.manifest.mcu_graph.combinations[0]
    text = COMBINATION_DISAGREEMENT + ", ".join(sorted(combination.member_ids))
    disputed = (text, DISPUTED[1])
    graph = base.manifest.mcu_graph.model_copy(update={"unresolved_disagreements": disputed})
    cir = base.manifest.cir.model_copy(
        update={"unknowns": (*base.manifest.cir.unknowns, DISPUTED[1])}
    )
    return _reseal(base, tmp_path, graph=graph, cir=cir), text, combination


def test_combination_item_blocks_only_that_combination(tmp_path) -> None:
    packet, text, graph_combination = _linked(tmp_path)
    combination = _target(packet, kind="COMBINATION")
    profile = next(p for p in packet.target_profiles if p.target_id == combination.id)
    assert profile.combination_id == graph_combination.combination_id
    scope = _scope(
        packet,
        ScopedDisagreement(
            text=text, reach="COMBINATION", combination_ids=(profile.combination_id,)
        ),
        _item(DISPUTED[1], "STATED_UNKNOWN"),
    )
    combined, _ = evaluate_gate_a(packet, combination, disagreement_scope=scope)
    assert "stable_decomposition" in combined.missing_fields
    for member in profile.combination_members:
        part, _ = evaluate_gate_a(
            packet, TargetRef(kind="MCU", id=member), disagreement_scope=scope
        )
        assert "unresolved_graph_decomposition" not in part.limiting_factors


@pytest.mark.parametrize(
    ("reach", "combinations", "parts", "message"),
    [
        ("COMBINATION", ("c_none",), (), "text does not"),
        ("COMBINATION", (), (), "text does not"),
        ("PARTS", ("own",), (), "reach takes none"),
        ("COMBINATION", ("own",), ("mcu_control",), "reach takes none"),
    ],
)
def test_combination_ids_must_be_those_the_text_names(
    tmp_path, reach, combinations, parts, message
) -> None:
    packet, text, graph_combination = _linked(tmp_path)
    ids = tuple(graph_combination.combination_id if c == "own" else c for c in combinations)
    item = ScopedDisagreement(text=text, reach=reach, combination_ids=ids, part_ids=parts)
    scope = _scope(packet, item, _item(DISPUTED[1], "STATED_UNKNOWN"))
    with pytest.raises(ValueError, match=message):
        evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)


def test_combination_id_on_another_text_is_refused(tmp_path) -> None:
    packet, _, graph_combination = _linked(tmp_path)
    packet = _disputed(tmp_path / "other")
    item = ScopedDisagreement(
        text=DISPUTED[0], reach="COMBINATION", combination_ids=(graph_combination.combination_id,)
    )
    scope = _scope(packet, item, _item(DISPUTED[1], "STATED_UNKNOWN"))
    with pytest.raises(ValueError, match="text does not"):
        evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)


@pytest.mark.parametrize(
    ("mode", "blocked", "limit"),
    [("g0", True, None), ("g1", False, G1_LIMIT), ("g2", False, G2_LIMIT)],
)
def test_global_item_modes(tmp_path, mode, blocked, limit) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(
        packet,
        _item(DISPUTED[0], "EVERY_TARGET"),
        _item(DISPUTED[1], "STATED_UNKNOWN"),
        mode=mode,
    )
    finding, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    assert ("unresolved_graph_decomposition" in finding.limiting_factors) is blocked
    assert {G1_LIMIT, G2_LIMIT} & set(finding.limiting_factors) == ({limit} if limit else set())


def test_scope_for_another_graph_is_refused(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = DisagreementScope(graph_digest="0" * 64, items=())
    with pytest.raises(ValueError, match="not bound"):
        evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)


def test_g1_withholds_new_verdicts_but_not_already_exists(tmp_path) -> None:
    from tests.unit.adjudication.test_policy import _evaluate, _qualifications

    packet, target, judge, localization = _partial_gate_d_inputs(tmp_path, "SUBSTANTIVE")
    assert _evaluate(packet, target, judge=judge, localization=localization).verdict == (
        VerdictState.POTENTIALLY_NOVEL
    )
    gate_a, _ = evaluate_gate_a(packet, target)
    withheld = gate_a.model_copy(update={"limiting_factors": (*gate_a.limiting_factors, G1_LIMIT)})
    robustness, domain = _qualifications(packet, target)
    from novelty_harness.adjudication.gates import evaluate_gate_b, evaluate_gate_c
    from novelty_harness.adjudication.judge import JudgeStability

    finding = VerdictPermissionPolicy().evaluate(
        packet=packet,
        gate_a=withheld,
        gate_b=evaluate_gate_b(packet, target),
        gate_c=evaluate_gate_c(packet, target, judge),
        gate_d=evaluate_gate_d(packet, target, judge, localization),
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
    )
    assert finding.verdict == VerdictState.UNASSESSABLE
    negative_packet = build_packet(tmp_path / "negative")
    gate_a, _ = evaluate_gate_a(negative_packet, CONTROL)
    robustness, domain = _qualifications(negative_packet, CONTROL)
    negative = VerdictPermissionPolicy().evaluate(
        packet=negative_packet,
        gate_a=gate_a.model_copy(update={"limiting_factors": (*gate_a.limiting_factors, G1_LIMIT)}),
        gate_b=evaluate_gate_b(negative_packet, CONTROL),
        gate_c=evaluate_gate_c(negative_packet, CONTROL, None),
        gate_d=evaluate_gate_d(negative_packet, CONTROL, None, None),
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
    )
    assert negative.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL


def _freeze(tmp_path, packet):
    from novelty_harness.application.phase7 import run_phase7
    from tests.integration.test_phase7_slice import _real_ports

    repository = SqlAlchemyEvidenceGraphRepository(graph_database(tmp_path))
    frozen = asyncio.run(
        run_phase7(
            packet.assessment_id,
            context_id=packet.assessment_context_id,
            repository=repository,
            ports=_real_ports(packet),
        )
    )
    return repository, frozen


def test_readjudication_is_marked_read_only_and_bound(tmp_path, monkeypatch) -> None:
    packet = _disputed(tmp_path)
    repository, frozen = _freeze(tmp_path, packet)
    try:
        by_target = {f.target_id: f.verdict for f in frozen.target_findings}
        assert by_target["mcu_control"] == VerdictState.UNASSESSABLE
        unchanged = repository.readjudicate_frozen_adjudication(
            packet.assessment_id,
            adjudication_id=frozen.adjudication_id,
            scope=_scope(packet, *(_item(t, "EVERY_TARGET") for t in DISPUTED)),
        )
        assert [t.rescoped.verdict for t in unchanged.targets] == [
            f.verdict for f in frozen.target_findings
        ]
        freed = repository.readjudicate_frozen_adjudication(
            packet.assessment_id,
            adjudication_id=frozen.adjudication_id,
            scope=_scope(packet, *(_item(t, "STATED_UNKNOWN") for t in DISPUTED)),
        )
        assert freed.mark == READJUDICATION_MARK
        assert freed.adjudication_id == frozen.adjudication_id
        assert freed.case_id == frozen.case_id
        assert [t.frozen_verdict for t in freed.targets] == [
            f.verdict for f in frozen.target_findings
        ]
        rescoped = {t.target_id: t.rescoped.verdict for t in freed.targets}
        assert rescoped["mcu_control"] == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
        from scripts.readjudicate_scoped import summary

        shown = summary(freed)
        assert shown.startswith(f"# {READJUDICATION_MARK}")
        assert all(f"- {text}: your own stated unknown" in shown for text in DISPUTED)
        assert "| mcu_control | UNASSESSABLE | NOT_NOVEL_AT_CLAIMED_LEVEL |" in shown
        assert frozen == repository.load_frozen_adjudication(
            packet.assessment_id, adjudication_id=frozen.adjudication_id
        )
        # A target the scope frees may need a neutral review the frozen run never had
        # (roles agreeing on a target Gate A blocked): refused, never decided without it.
        import novelty_harness.evidence.graph.phase7_store as store

        default_issues = store.neutral_review_issues

        def issues(*args, disagreement_scope=None, **kwargs):
            found = default_issues(*args, disagreement_scope=disagreement_scope, **kwargs)
            return found if disagreement_scope is None else found[:0]

        with monkeypatch.context() as patched:
            patched.setattr(store, "neutral_review_issues", issues)
            with pytest.raises(Phase7AuthorityError, match="changes a target's disputes"):
                repository.readjudicate_frozen_adjudication(
                    packet.assessment_id,
                    adjudication_id=frozen.adjudication_id,
                    scope=_scope(packet, *(_item(t, "STATED_UNKNOWN") for t in DISPUTED)),
                )
        with pytest.raises(Phase7AuthorityError, match="not bound"):
            repository.readjudicate_frozen_adjudication(
                packet.assessment_id,
                adjudication_id=frozen.adjudication_id,
                scope=DisagreementScope(graph_digest="0" * 64, items=()),
            )
        # ADR-144: a run not decomposed with typed-parts-v1 cannot be re-read under the
        # element rule, even when the rescope names typed-parts-v1 itself.
        from novelty_harness.adjudication.disagreement_scope import ELEMENT_TEST, TYPED_PARTS

        element = _scope(packet).model_copy(update={"rules": (ELEMENT_TEST, TYPED_PARTS)})
        with pytest.raises(Phase7AuthorityError, match="element-test-v1 needs a run made"):
            repository.readjudicate_frozen_adjudication(
                packet.assessment_id, adjudication_id=frozen.adjudication_id, scope=element
            )
    finally:
        repository.close()


def _reconciled(*, unknown_text=None, review_text=None):
    from novelty_harness.domain.enums import SufficiencyState
    from novelty_harness.mcu.alignment import DecompositionAlignment, MCUAlignmentPair
    from novelty_harness.mcu.critic import CandidateResolution, StructuralTestResult
    from novelty_harness.mcu.overrides import create_mcu_version
    from novelty_harness.mcu.reconciliation import COMBINATION_DISAGREEMENT, ReconciliationResult
    from tests.fixtures.phase1 import FIXED_TIME, make_fixture

    fixture = make_fixture()
    graph, idea = fixture.graph, fixture.idea
    stated = idea.unknowns[0]
    pairs = (
        MCUAlignmentPair(
            left_mcu_id="mcu_a1",
            right_mcu_id="mcu_b1",
            relation="DISTINCT",
            structural_reasons=("different boundary",),
            relationship_differences=("one reading adds a link",),
        ),
        MCUAlignmentPair(
            left_mcu_id="mcu_a2",
            right_mcu_id="mcu_b2",
            relation="UNRESOLVED",
            structural_reasons=("unclear",),
            relationship_differences=(),
        ),
    )
    resolutions = (
        CandidateResolution(
            strategy="INDEPENDENCE_FOCUSED",
            input_mcu_id="mcu_a1",
            output_mcu_ids=("mcu_control",),
            reason="kept",
        ),
        CandidateResolution(
            strategy="RELATIONSHIP_FOCUSED",
            input_mcu_id="mcu_b1",
            output_mcu_ids=("mcu_control",),
            reason="kept",
        ),
        CandidateResolution(
            strategy="INDEPENDENCE_FOCUSED",
            input_mcu_id="mcu_a2",
            output_mcu_ids=("mcu_gone",),
            reason="dropped later",
        ),
        CandidateResolution(
            strategy="RELATIONSHIP_FOCUSED",
            input_mcu_id="mcu_b2",
            output_mcu_ids=("mcu_status",),
            reason="kept",
        ),
    )
    tests = (
        StructuralTestResult(
            test_name="REMOVAL",
            mcu_ids=("mcu_status",),
            passed=False,
            severity="MATERIAL",
            explanation="status removal unclear",
        ),
        StructuralTestResult(
            test_name="MERGE",
            mcu_ids=(),
            passed=None,
            severity="WARNING",
            explanation="no part named",
        ),
        StructuralTestResult(
            test_name="SPECIFICITY",
            mcu_ids=("mcu_status",),
            passed=False,
            severity="WARNING",
            explanation=unknown_text or "also stated",
        ),
    )
    texts = {
        "pair": "mcu_a1/mcu_b1: DISTINCT; one reading adds a link",
        "pair_lost": "mcu_a2/mcu_b2: UNRESOLVED; ",
        "test_parts": "REMOVAL: status removal unclear",
        "test_global": "MERGE: no part named",
        "stated": stated,
        "stated_and_test": f"SPECIFICITY: {unknown_text or 'also stated'}",
        "review": review_text or "the review asks something about the whole idea",
        "combination": COMBINATION_DISAGREEMENT + "mcu_control, mcu_status",
        "combination_lost": COMBINATION_DISAGREEMENT + "mcu_control, mcu_gone",
    }
    if unknown_text is not None:
        idea = idea.model_copy(update={"unknowns": (*idea.unknowns, texts["stated_and_test"])})
    unresolved = tuple(texts.values())
    graph = graph.model_copy(update={"unresolved_disagreements": unresolved})
    reconciliation = ReconciliationResult(
        mcus=graph.mcus,
        combinations=graph.combinations,
        alignment=DecompositionAlignment(pairs=pairs, unmatched_left=(), unmatched_right=()),
        structural_tests=tests,
        unresolved_disagreements=unresolved,
        decomposition_stability="MATERIAL_DISAGREEMENT",
        assessment_ceiling=SufficiencyState.EXPLORATORY,
        resolutions=resolutions,
    )
    version = create_mcu_version(
        mcus=graph.mcus,
        combinations=graph.combinations,
        source_reconciliation_hash=canonical_hash(reconciliation),
        created_at=FIXED_TIME,
        created_by="test",
    )
    return graph, idea, reconciliation, version, texts


def test_derive_traces_each_item_to_its_source() -> None:
    from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope

    graph, idea, reconciliation, version, texts = _reconciled(unknown_text="said by both")
    scope = derive_disagreement_scope(graph, idea, reconciliation, version, global_mode="g2")
    combination_ids = [
        c.combination_id
        for c in graph.combinations
        if tuple(sorted(c.member_ids)) == ("mcu_control", "mcu_status")
    ]
    assert combination_ids
    reach = {item.text: (item.reach, item.part_ids or item.combination_ids) for item in scope.items}
    assert reach == {
        texts["pair"]: ("PARTS", ("mcu_control",)),
        texts["pair_lost"]: ("EVERY_TARGET", ()),
        texts["test_parts"]: ("PARTS", ("mcu_status",)),
        texts["test_global"]: ("EVERY_TARGET", ()),
        texts["stated"]: ("STATED_UNKNOWN", ()),
        # Stated by the idea and also a failed test naming a part: the wider scope wins.
        texts["stated_and_test"]: ("PARTS", ("mcu_status",)),
        texts["review"]: ("EVERY_TARGET", ()),
        # Correction: it reaches only the combination, never its members as parts.
        texts["combination"]: ("COMBINATION", tuple(combination_ids)),
        texts["combination_lost"]: ("EVERY_TARGET", ()),
    }
    assert scope.global_mode == "g2"
    assert scope.graph_digest == canonical_hash(graph)
    assert [item.text for item in scope.items] == list(graph.unresolved_disagreements)


def test_derive_refuses_anything_not_bound_to_the_graph() -> None:
    from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope

    graph, idea, reconciliation, version, _ = _reconciled()
    other = reconciliation.model_copy(update={"decomposition_stability": "STABLE"})
    with pytest.raises(ValueError, match="source"):
        derive_disagreement_scope(graph, idea, other, version)
    fewer = graph.model_copy(
        update={"unresolved_disagreements": graph.unresolved_disagreements[1:]}
    )
    with pytest.raises(ValueError, match="disagreements differ"):
        derive_disagreement_scope(fewer, idea, reconciliation, version)
    renamed = graph.model_copy(
        update={"mcus": (graph.mcus[0].model_copy(update={"label": "renamed"}), *graph.mcus[1:])}
    )
    with pytest.raises(ValueError, match="differs from the case graph"):
        derive_disagreement_scope(renamed, idea, reconciliation, version)


def test_gate_a_refuses_a_forged_or_unbound_item_list(tmp_path) -> None:
    packet = _disputed(tmp_path)
    missing = _scope(packet, _item(DISPUTED[0], "STATED_UNKNOWN"))
    with pytest.raises(ValueError, match="not bound"):
        evaluate_gate_a(packet, CONTROL, disagreement_scope=missing)
    plain = build_packet(tmp_path / "plain")
    graph = plain.manifest.mcu_graph.model_copy(update={"unresolved_disagreements": DISPUTED})
    unstated = _reseal(plain, tmp_path / "plain", graph=graph)
    scope = _scope(unstated, *(_item(t, "STATED_UNKNOWN") for t in DISPUTED))
    with pytest.raises(ValueError, match="does not state"):
        evaluate_gate_a(unstated, CONTROL, disagreement_scope=scope)


def test_model_note_with_the_combination_opening_is_not_narrowed() -> None:
    from novelty_harness.adjudication.disagreement_scope import derive_disagreement_scope
    from novelty_harness.mcu.overrides import create_mcu_version
    from novelty_harness.mcu.reconciliation import COMBINATION_DISAGREEMENT
    from tests.fixtures.phase1 import FIXED_TIME

    graph, idea, reconciliation, _, _ = _reconciled()
    note = COMBINATION_DISAGREEMENT + "mcu_status"
    texts = (*graph.unresolved_disagreements, note)
    graph = graph.model_copy(update={"unresolved_disagreements": texts})
    reconciliation = reconciliation.model_copy(update={"unresolved_disagreements": texts})
    version = create_mcu_version(
        mcus=graph.mcus,
        combinations=graph.combinations,
        source_reconciliation_hash=canonical_hash(reconciliation),
        created_at=FIXED_TIME,
        created_by="test",
    )
    scope = derive_disagreement_scope(graph, idea, reconciliation, version)
    assert next(i for i in scope.items if i.text == note).reach == "EVERY_TARGET"


def test_neutral_review_reads_gate_a_under_the_scope(tmp_path, monkeypatch) -> None:
    import novelty_harness.adjudication.gates as gates
    from novelty_harness.adjudication.roles import neutral_review_issues
    from tests.unit.adjudication.test_roles import valid_case

    packet = _disputed(tmp_path)
    seen = []
    original = gates.evaluate_gate_a

    def spy(*args, **kwargs):
        seen.append(kwargs.get("disagreement_scope"))
        return original(*args, **kwargs)

    monkeypatch.setattr(gates, "evaluate_gate_a", spy)
    prosecution = valid_case(packet)
    from novelty_harness.adjudication.roles import DefenseCase
    from tests.unit.adjudication.test_roles import scope as role_scope

    defense = DefenseCase(
        **role_scope(packet, prosecution.target_id), case_id="p7def_agree", points=()
    )
    scope = _scope(packet, *(_item(t, "STATED_UNKNOWN") for t in DISPUTED))
    neutral_review_issues(prosecution, defense, packet, disagreement_scope=scope)
    neutral_review_issues(prosecution, defense, packet)
    assert seen[-2:] == [scope, None]
