"""ADR-125 (Proposed): research Rule 7. A part with no stated mechanism is LIMITED to an
"already exists" answer under the named verdict rule; nothing changes without it."""

import pytest

from novelty_harness.adjudication.context import Phase7InputManifest
from novelty_harness.adjudication.disagreement_scope import (
    EXISTENCE_ONLY_LIMIT,
    EXISTENCE_ONLY_MECHANISM,
    DisagreementScope,
)
from novelty_harness.adjudication.gates import (
    evaluate_gate_a,
    evaluate_gate_b,
    evaluate_gate_c,
    evaluate_gate_d,
)
from novelty_harness.adjudication.judge import JudgeStability
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.domain.enums import VerdictState
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.web.config import read_private_settings
from scripts import live_smoke
from tests.unit.adjudication.test_disagreement_scope import DISPUTED, _disputed, _item
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs
from tests.unit.adjudication.test_policy import _qualifications
from tests.unit.adjudication.test_roles import build_packet
from tests.unit.web.test_live_smoke_kit import BASE_TEXT, approval, private

CONTROL = TargetRef(kind="MCU", id="mcu_control")
STATUS = TargetRef(kind="MCU", id="mcu_status")  # the fixture's part with no mechanism
FREE = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "STATED_UNKNOWN"))


def _scope(packet, *, rules=()) -> DisagreementScope:
    return DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": FREE,
            "rules": rules,
        }
    )


def _verdict(packet, target, gate_a, *, judge=None, localization=None):
    robustness, domain = _qualifications(packet, target)
    return (
        VerdictPermissionPolicy()
        .evaluate(
            packet=packet,
            gate_a=gate_a,
            gate_b=evaluate_gate_b(packet, target),
            gate_c=evaluate_gate_c(packet, target, judge),
            gate_d=evaluate_gate_d(packet, target, judge, localization),
            stability=JudgeStability.STABLE,
            robustness=robustness,
            domain=domain,
        )
        .verdict
    )


def test_no_rule_leaves_the_scope_bytes_and_gate_a_unchanged(tmp_path) -> None:
    packet = _disputed(tmp_path)
    plain = DisagreementScope(graph_digest=canonical_hash(packet.manifest.mcu_graph), items=FREE)
    assert "rules" not in plain.model_dump_json()
    assert canonical_hash(_scope(packet)) == canonical_hash(plain)
    finding, needs = evaluate_gate_a(packet, STATUS, disagreement_scope=plain)
    assert finding.state == "INSUFFICIENT"
    assert "mechanism" in finding.missing_fields
    assert EXISTENCE_ONLY_LIMIT not in finding.limiting_factors


def test_the_rule_makes_a_part_without_mechanism_limited(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(packet, rules=(EXISTENCE_ONLY_MECHANISM,))
    assert '"rules"' in scope.model_dump_json()
    finding, needs = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    assert finding.state == "LIMITED"
    assert finding.missing_fields == ()
    assert needs == ()
    assert EXISTENCE_ONLY_LIMIT in finding.limiting_factors
    # A part that states its mechanism is untouched by the rule.
    control, _ = evaluate_gate_a(packet, CONTROL, disagreement_scope=scope)
    assert EXISTENCE_ONLY_LIMIT not in control.limiting_factors
    assert control.limiting_factors == (
        evaluate_gate_a(packet, CONTROL, disagreement_scope=_scope(packet))[0].limiting_factors
    )


def test_the_rule_does_not_free_a_part_another_item_blocks(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": (_item(DISPUTED[0], "PARTS", "mcu_status"), FREE[1]),
            "rules": (EXISTENCE_ONLY_MECHANISM,),
        }
    )
    finding, _ = evaluate_gate_a(packet, STATUS, disagreement_scope=scope)
    assert "unresolved_graph_decomposition" in finding.limiting_factors


def test_existence_only_allows_a_direct_match_and_nothing_new(tmp_path) -> None:
    direct = build_packet(tmp_path / "direct")
    gate_a, _ = evaluate_gate_a(direct, CONTROL)
    limited = gate_a.model_copy(
        update={
            "state": "LIMITED",
            "limiting_factors": (*gate_a.limiting_factors, EXISTENCE_ONLY_LIMIT),
        }
    )
    assert _verdict(direct, CONTROL, limited) == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL
    for kind, before in (
        ("NON_SUBSTANTIVE", VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL),
        ("SUBSTANTIVE", VerdictState.POTENTIALLY_NOVEL),
    ):
        (tmp_path / kind).mkdir()
        packet, target, judge, localization = _partial_gate_d_inputs(tmp_path / kind, kind)
        gate_a, _ = evaluate_gate_a(packet, target)
        assert _verdict(packet, target, gate_a, judge=judge, localization=localization) == before
        withheld = gate_a.model_copy(
            update={
                "state": "LIMITED",
                "limiting_factors": (*gate_a.limiting_factors, EXISTENCE_ONLY_LIMIT),
            }
        )
        # A partial match needs the part's working to judge the difference; a new
        # verdict needs it too. Both are withheld.
        assert (
            _verdict(packet, target, withheld, judge=judge, localization=localization)
            == VerdictState.UNASSESSABLE
        )


@pytest.mark.parametrize(
    "rules",
    [
        ("existence-only-mechanism-v9",),
        (EXISTENCE_ONLY_MECHANISM, EXISTENCE_ONLY_MECHANISM),
    ],
)
def test_unknown_or_repeated_rules_are_refused(tmp_path, rules) -> None:
    packet = _disputed(tmp_path)
    with pytest.raises(ValueError):
        _scope(packet, rules=rules)


def test_a_live_manifest_carries_the_rule(tmp_path) -> None:
    packet = _disputed(tmp_path)
    scope = _scope(packet, rules=(EXISTENCE_ONLY_MECHANISM,))
    manifest = Phase7InputManifest.model_validate(
        {**packet.manifest.model_dump(), "disagreement_scope": scope.model_dump()}
    )
    assert manifest.disagreement_scope.rules == (EXISTENCE_ONLY_MECHANISM,)


def test_the_kit_names_the_rule_only_with_scoped_v1_and_the_record(tmp_path) -> None:
    run = {"max_targets": 8, "decomposition_scope": "part-scope-v3"}
    plain = live_smoke.overrides(33, 5400, **run, disagreement_scope="scoped-v1")
    assert live_smoke.VERDICT_RULES_KEY not in plain
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(33, 5400, **run, verdict_rules=(EXISTENCE_ONLY_MECHANISM,))
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(
            33, 5400, **run, disagreement_scope="scoped-v1", verdict_rules=("nothing-v1",)
        )
    named = live_smoke.overrides(
        33,
        5400,
        **run,
        disagreement_scope="scoped-v1",
        verdict_rules=(EXISTENCE_ONLY_MECHANISM,),
    )
    assert named[live_smoke.VERDICT_RULES_KEY] == EXISTENCE_ONLY_MECHANISM
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "rules.env"
    live_smoke.write_smoke_overlay(base, overlay, named)
    assert read_private_settings(overlay).verdict_rule_names == (EXISTENCE_ONLY_MECHANISM,)
    hand = tmp_path / "hand.env"
    live_smoke.write_smoke_overlay(
        base,
        hand,
        {**plain, live_smoke.VERDICT_RULES_KEY: EXISTENCE_ONLY_MECHANISM}
        | {live_smoke.DISAGREEMENT_SCOPE_KEY: "every-target"},
    )
    with pytest.raises(ValueError):
        read_private_settings(hand)
    check = live_smoke.validate_approval
    args = {"cap": 33, "deadline": 5400, "prior_calls": 136, "disagreement_scope": "scoped-v1"}
    record = approval(disagreement_scope="scoped-v1")
    assert check(record, **args) == []
    assert check(record, **args, verdict_rules=(EXISTENCE_ONLY_MECHANISM,))  # must be named
    named_record = approval(
        disagreement_scope="scoped-v1", verdict_rules=[EXISTENCE_ONLY_MECHANISM]
    )
    assert check(named_record, **args, verdict_rules=(EXISTENCE_ONLY_MECHANISM,)) == []
    assert check(named_record, **args)  # a record naming it cannot run without it
    from novelty_harness.adjudication.disagreement_scope import VERDICT_RULES

    assert live_smoke.VERDICT_RULES == VERDICT_RULES
    assert live_smoke.parse(["--dry-run"]).verdict_rule is None


def test_the_report_names_the_rule_and_its_limit() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import (
        LIMITATION_WORDS,
        _disagreement_rule_lines,
    )

    plain = BackgroundNotice(items=(), disagreements=())
    named = BackgroundNotice(items=(), disagreements=(), verdict_rules=(EXISTENCE_ONLY_MECHANISM,))
    assert EXISTENCE_ONLY_MECHANISM not in "\n".join(_disagreement_rule_lines(plain))
    said = "\n".join(_disagreement_rule_lines(named))
    assert EXISTENCE_ONLY_MECHANISM in said and "never called new" in said
    assert "never to be new" in LIMITATION_WORDS[EXISTENCE_ONLY_LIMIT]


def test_ports_refuse_rules_without_the_scoped_rule() -> None:
    from novelty_harness.ports.adjudication import Phase7Ports

    required = dict.fromkeys(
        ("prosecutor", "defender", "prosecutor_rebuttal", "defender_rebuttal", "judge")
    )
    with pytest.raises(ValueError, match="verdict rules"):
        Phase7Ports(**required, verdict_rules=(EXISTENCE_ONLY_MECHANISM,))


def test_a_malformed_rule_record_is_reported_not_dropped(tmp_path) -> None:
    from novelty_harness.reporting.background_notice import UNREADABLE_RULES, BackgroundNotice
    from novelty_harness.reporting.reader import _disagreement_rule_lines

    notice = BackgroundNotice(items=(), disagreements=(), verdict_rules=(UNREADABLE_RULES,))
    assert "could not be read" in "\n".join(_disagreement_rule_lines(notice))
