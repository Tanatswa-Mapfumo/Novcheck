"""ADR-139: the answer recovery rules are opt-in, named by the record, reference only."""

import pytest
from pydantic import ValidationError

from novelty_harness.web.config import ANSWER_RECOVERY_RULES, AlphaSettings
from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import SECRETS, approval, by_name, namespace

RUN = {"cap": 33, "deadline": 5400, "prior_calls": 136}


def test_both_lists_of_rule_names_agree():
    assert live_smoke.ANSWER_RECOVERY_RULES == ANSWER_RECOVERY_RULES


def test_settings_accept_known_rules_on_the_reference_profile_only():
    base = {**SECRETS, "_env_file": None, "execution_profile": "private-alpha-reference-batch-v1"}
    settings = AlphaSettings(**base, answer_recovery=",".join(ANSWER_RECOVERY_RULES))
    assert settings.answer_recovery_names == tuple(sorted(ANSWER_RECOVERY_RULES))
    assert AlphaSettings(**base).answer_recovery_names == ()
    with pytest.raises(ValidationError, match="answer recovery"):
        AlphaSettings(**base, answer_recovery="retry-everything-v1")
    with pytest.raises(ValidationError, match="answer recovery"):
        AlphaSettings(**SECRETS, _env_file=None, answer_recovery=ANSWER_RECOVERY_RULES[0])


def test_the_kit_sets_the_rules_only_when_named():
    assert live_smoke.ANSWER_RECOVERY_KEY not in live_smoke.overrides(33, 5400)
    values = live_smoke.overrides(33, 5400, answer_recovery=tuple(reversed(ANSWER_RECOVERY_RULES)))
    assert values[live_smoke.ANSWER_RECOVERY_KEY] == ",".join(sorted(ANSWER_RECOVERY_RULES))
    with pytest.raises(ValueError, match="answer recovery"):
        live_smoke.overrides(33, 5400, answer_recovery=("retry-everything-v1",))


def test_the_record_must_name_exactly_the_rules_of_the_run():
    rules = tuple(ANSWER_RECOVERY_RULES)
    assert live_smoke.validate_approval(approval(), **RUN) == []
    assert any(
        "answer_recovery" in p
        for p in live_smoke.validate_approval(approval(), **RUN, answer_recovery=rules)
    )
    named = approval(answer_recovery=sorted(rules))
    assert live_smoke.validate_approval(named, **RUN, answer_recovery=rules) == []
    assert any("answer_recovery" in p for p in live_smoke.validate_approval(named, **RUN))


def test_preflight_lists_the_rules_only_when_named(tmp_path):
    plain, _ = live_smoke.preflight(namespace(tmp_path))
    assert "answer_recovery" not in by_name(plain)
    checks, facts = live_smoke.preflight(
        namespace(tmp_path, answer_recovery=list(ANSWER_RECOVERY_RULES))
    )
    assert by_name(checks)["answer_recovery"].ok
    overlay = facts["effective_overlay"]
    assert overlay[live_smoke.ANSWER_RECOVERY_KEY] == ",".join(sorted(ANSWER_RECOVERY_RULES))


def test_the_kit_checks_the_decoder_only_under_the_time_limit_rule(tmp_path, monkeypatch):
    """ADR-145 F3: the pre-flight (the dry run included) checks httpx's decoder."""
    import httpx

    plain, _ = live_smoke.preflight(namespace(tmp_path))
    assert "call_time_limit_decoder" not in by_name(plain)
    other, _ = live_smoke.preflight(
        namespace(tmp_path, answer_recovery=["duplicate-keys-identical-v1"])
    )
    assert "call_time_limit_decoder" not in by_name(other)
    named = namespace(tmp_path, answer_recovery=["call-time-limit-v1"])
    checks, _ = live_smoke.preflight(named)
    assert by_name(checks)["call_time_limit_decoder"].ok
    monkeypatch.delattr(httpx.Response, "_get_content_decoder")
    checks, _ = live_smoke.preflight(named)
    assert not by_name(checks)["call_time_limit_decoder"].ok


def test_all_faults_needs_the_baseline_shown():
    # ADR-146, the Mac's read W2, F2.
    base = {**SECRETS, "_env_file": None, "execution_profile": "private-alpha-reference-batch-v1"}
    with pytest.raises(ValidationError, match="needs reask-baseline-shown-v1"):
        AlphaSettings(**base, answer_recovery="reask-all-faults-v1")
    both = "reask-all-faults-v1,reask-baseline-shown-v1"
    assert AlphaSettings(**base, answer_recovery=both).answer_recovery_names
    assert AlphaSettings(**base, answer_recovery="reask-baseline-shown-v1").answer_recovery_names


def test_the_kit_refuses_all_faults_without_the_baseline_before_any_file(tmp_path):
    # ADR-146, the Mac's read W2, F2, mirrored in the kit (the separate review).
    with pytest.raises(ValueError, match="needs reask-baseline-shown-v1"):
        live_smoke.overrides(33, 5400, answer_recovery=("reask-all-faults-v1",))
    both = ("reask-all-faults-v1", "reask-baseline-shown-v1")
    assert live_smoke.overrides(33, 5400, answer_recovery=both)[live_smoke.ANSWER_RECOVERY_KEY]
    assert live_smoke._recovery_conflict(["reask-all-faults-v1"])
    assert not live_smoke._recovery_conflict(list(both))
    assert not live_smoke._recovery_conflict(["reask-baseline-shown-v1"])


def test_the_preflight_fails_its_check_for_all_faults_alone(tmp_path):
    checks, _ = live_smoke.preflight(namespace(tmp_path, answer_recovery=["reask-all-faults-v1"]))
    check = by_name(checks)["answer_recovery"]
    assert not check.ok and "needs reask-baseline-shown-v1" in check.detail
    both = ["reask-all-faults-v1", "reask-baseline-shown-v1"]
    checks, _ = live_smoke.preflight(namespace(tmp_path, answer_recovery=both))
    assert by_name(checks)["answer_recovery"].ok
