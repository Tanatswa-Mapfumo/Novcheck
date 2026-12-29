"""ADR-132 (Proposed): research rule settled-partner-separate-v1. A pair the feature rule
calls "contained" (an empty feature set is contained in any other), which the call did
not map, is two separate parts sharing text when each part already has a settled
partner. Without the rule nothing changes."""

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    CALL_CONFIRMED_V2,
    SETTLED_SEPARATE,
    DisagreementScope,
)
from novelty_harness.mcu.alignment import SEPARATE_RELATION, align_decompositions
from novelty_harness.runtime.semantic.structured import SemanticRunner
from scripts import live_smoke
from tests.fixtures.phase2 import RecordedLLM
from tests.unit.mcu.test_alignment_call_confirmed import call, part, readings

T = "The pump starts when the tank is low."
S = "A float switch closes the inlet valve."


def named(mcu_id, label, excerpts, concepts=()):
    c = part(mcu_id, excerpts, list(concepts))
    c["mcu"]["label"] = label
    return c


def _readings():
    # A's parts have no features (as run 18's reading A); B's switch also quotes the
    # pump sentence, so A's pump is "contained" in B's switch by the feature rule.
    return readings(
        [named("mcu_pump", "Pump", [T]), named("mcu_switch", "Switch", [S])],
        [
            named("mcu_bpump", "Pump", [T], ["pump"]),
            named("mcu_bswitch", "Switch", [S, T], ["float switch"]),
        ],
    )


TRUE = (("mcu_pump", "mcu_bpump", ()), ("mcu_switch", "mcu_bswitch", ()))


async def _align(left, right, *pairs, separate=False):
    llm = RecordedLLM({"align_mcus": call(*pairs)})
    found = await align_decompositions(
        left,
        right,
        runner=SemanticRunner(llm),
        rule="call-confirmed-v2",
        separate_settled=separate,
    )
    return {(p.left_mcu_id, p.right_mcu_id): p.relation for p in found.pairs}


async def test_without_the_rule_the_cross_pair_stays_contained() -> None:
    found = await _align(*_readings(), *TRUE)
    assert found[("mcu_pump", "mcu_bswitch")] in ("LEFT_SUBSUMES_RIGHT", "RIGHT_SUBSUMES_LEFT")
    assert found[("mcu_pump", "mcu_bpump")] not in ("UNRESOLVED", SEPARATE_RELATION)


async def test_the_rule_shows_the_cross_pair_as_separate_and_keeps_the_true_pairs() -> None:
    plain = await _align(*_readings(), *TRUE)
    found = await _align(*_readings(), *TRUE, separate=True)
    assert found[("mcu_pump", "mcu_bswitch")] == SEPARATE_RELATION
    for key in TRUE:
        assert found[key[:2]] == plain[key[:2]]  # true pairs unchanged
    changed = {k for k in found if found[k] != plain[k]}
    assert changed == {("mcu_pump", "mcu_bswitch")}


async def test_a_silent_call_changes_nothing() -> None:
    left, right = _readings()
    assert await _align(left, right, separate=True) == await _align(left, right)


async def test_a_part_without_a_settled_partner_keeps_its_contained_pair() -> None:
    # Only the switch pair is mapped: A's pump has no settled partner, so its contained
    # pair with B's switch may be the one real match and stays as it was.
    left, right = _readings()
    one = (("mcu_switch", "mcu_bswitch", ()),)
    assert await _align(left, right, *one, separate=True) == await _align(left, right, *one)


async def test_the_rule_needs_call_confirmed_v2() -> None:
    left, right = _readings()
    with pytest.raises(ValueError, match="call-confirmed-v2"):
        await align_decompositions(left, right, rule="call-confirmed-v1", separate_settled=True)
    with pytest.raises(ValueError, match="needs call-confirmed-v2"):
        DisagreementScope(graph_digest="0" * 64, items=(), rules=(SETTLED_SEPARATE,))
    assert live_smoke._rules_conflict([SETTLED_SEPARATE])
    assert not live_smoke._rules_conflict(sorted((CALL_CONFIRMED_V2, SETTLED_SEPARATE)))


async def test_a_containment_resting_on_features_is_left_as_it_is() -> None:
    # A's pump now has a feature that B's switch also has: the containment rests on a
    # real feature, not on a shared sentence alone, so the rule leaves it.
    left, right = readings(
        [named("mcu_pump", "Pump", [T], ["float switch"]), named("mcu_switch", "Switch", [S])],
        [
            named("mcu_bpump", "Pump", [T], ["pump", "float switch"]),
            named("mcu_bswitch", "Switch", [S, T], ["float switch", "inlet"]),
        ],
    )
    plain = await _align(left, right, *TRUE)
    found = await _align(left, right, *TRUE, separate=True)
    assert plain[("mcu_pump", "mcu_bswitch")] == "RIGHT_SUBSUMES_LEFT"  # not vacuous
    assert found == plain


def test_settings_and_ports_refuse_the_rule_without_call_confirmed_v2(tmp_path) -> None:
    from novelty_harness.web.config import read_private_settings
    from tests.unit.web.test_live_smoke_kit import BASE_TEXT, private

    run = {"max_targets": 8, "decomposition_scope": "part-scope-v3"}
    plain = live_smoke.overrides(33, 5400, **run, disagreement_scope="scoped-v1")
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    hand = tmp_path / "hand.env"
    live_smoke.write_smoke_overlay(
        base, hand, {**plain, live_smoke.VERDICT_RULES_KEY: SETTLED_SEPARATE}
    )
    with pytest.raises(ValueError):
        read_private_settings(hand)
