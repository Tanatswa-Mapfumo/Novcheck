"""ADR-110 end to end: a judge answer broken only in a piece no retry can fix.

Under ``phase7_judge_set_aside=drop-v1`` the broken counterfactual is set aside with no
model call, the rest of the answer is used, the run freezes and reloads (the store
re-derives the set-aside from attempt 1's stored answer), and the frozen limitations
state what was set aside. Without the selector the same answer is retried as before.
"""

import json

import pytest

from novelty_harness.adjudication.judge_no_decision import (
    JUDGE_NO_DECISION_KEY,
    JUDGE_NO_DECISION_KIND,
    RECORD_NOTE,
)
from novelty_harness.adjudication.judge_set_aside import (
    JUDGE_SET_ASIDE_KEY,
    REMOVED_ELEMENT_RULE,
    SET_ASIDE_NOTE,
    SET_ASIDE_SENTENCES,
    StepSetAsideV1,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.integration.test_phase7_judge_no_decision import run, valid_answer
from tests.unit.adjudication.test_roles import valid_case

RECORD = {JUDGE_NO_DECISION_KEY: RECORD_NOTE}
SET_ASIDE = {**RECORD, JUDGE_SET_ASIDE_KEY: SET_ASIDE_NOTE}
SENTENCE = SET_ASIDE_SENTENCES["COUNTERFACTUAL"] + REMOVED_ELEMENT_RULE


def broken_counterfactual(packet):
    """The fixture's comparisons are direct matches with no differences, so any removed
    element breaks the localized-difference rule, which a retry cannot fix."""
    answer = valid_answer(packet)
    case = valid_case(packet)
    counterfactual = {
        key: answer[key]
        for key in ("assessment_id", "assessment_context_id", "phase6_snapshot_id", "target_id")
    } | {
        "localization_id": "p7cf_broken",
        "nearest_comparison_id": case.challenges[0].comparison_ids[0],
        "removed_element": "a difference the comparison does not have",
        "remaining_differences": [],
        "substantial_equivalence_after_removal": True,
        "reason": "Removing it leaves the same thing",
    }
    return [answer | {"counterfactual": counterfactual}]


def _without_selector(artifact):
    document = json.loads(artifact.document_json)
    del document["configuration"]["config"]["metadata"][JUDGE_SET_ASIDE_KEY]
    return artifact.model_copy(update={"document_json": json.dumps(document)})


def judge_runs(repository, frozen):
    return [a for a in repository.load_phase7_artifacts(frozen.run_id) if a.kind == "JUDGE_RUN"]


def test_broken_counterfactual_is_set_aside_and_the_run_freezes(tmp_path):
    packet, repository, frozen, provider, runner = run(
        tmp_path, default=valid_answer, queued=broken_counterfactual, metadata=SET_ASIDE
    )
    try:
        assert not isinstance(frozen, Exception), frozen
        assert frozen == repository.load_frozen_adjudication(
            packet.assessment_id, adjudication_id=frozen.adjudication_id
        )
        # Both orders asked once each: no retry was made.
        assert len([a for a in runner.audits if a.task_name == "phase7_judge"]) == 2
        artifacts = repository.load_phase7_artifacts(frozen.run_id)
        assert not [a for a in artifacts if a.kind == JUDGE_NO_DECISION_KIND]
        set_aside = [
            a
            for a in judge_runs(repository, frozen)
            if a.execution is not None and a.execution.recovery_set_aside is not None
        ]
        assert len(set_aside) == 1
        execution = set_aside[0].execution
        assert execution is not None
        assert execution.recovery_set_aside == StepSetAsideV1(
            rule=REMOVED_ELEMENT_RULE, piece="COUNTERFACTUAL"
        )
        assert execution.recovery_first_response is not None
        assert execution.recovery_first_response["counterfactual"] is not None
        assert SENTENCE in frozen.limiting_factors
    finally:
        repository.close()


def test_without_the_selector_the_answer_is_retried_as_before(tmp_path):
    packet, repository, frozen, provider, runner = run(
        tmp_path, default=valid_answer, queued=broken_counterfactual, metadata=RECORD
    )
    try:
        assert not isinstance(frozen, Exception), frozen
        # Attempt 1 refused, its retry (the default answer, without a counterfactual)
        # refused by the guard, recorded as no judge decision; then the other order.
        assert len([a for a in runner.audits if a.task_name == "phase7_judge"]) == 3
        artifacts = repository.load_phase7_artifacts(frozen.run_id)
        assert len([a for a in artifacts if a.kind == JUDGE_NO_DECISION_KIND]) == 1
        assert all(
            a.execution is None or a.execution.recovery_set_aside is None
            for a in judge_runs(repository, frozen)
        )
        assert SENTENCE not in frozen.limiting_factors
    finally:
        repository.close()


def test_an_unknown_selector_value_is_refused(tmp_path):
    from novelty_harness.adjudication.judge_set_aside import (
        JudgeSetAsideRejected,
        judge_set_aside_selected,
    )

    assert judge_set_aside_selected({}) is False
    assert judge_set_aside_selected({JUDGE_SET_ASIDE_KEY: SET_ASIDE_NOTE}) is True
    with pytest.raises(JudgeSetAsideRejected):
        judge_set_aside_selected({JUDGE_SET_ASIDE_KEY: "drop-v2"})


def test_the_store_refuses_a_set_aside_it_cannot_re_derive(tmp_path):
    from novelty_harness.adjudication.judge_set_aside import (
        NEAREST_NOT_CITED_RULE,
        NO_COMPARISON_RULE,
    )
    from novelty_harness.adjudication.repository import Phase7AuthorityError
    from novelty_harness.evidence.graph.phase7_store import _check_step_items

    packet, repository, frozen, provider, runner = run(
        tmp_path, default=valid_answer, queued=broken_counterfactual, metadata=SET_ASIDE
    )
    try:
        artifacts = repository.load_phase7_artifacts(frozen.run_id)
        stored = next(
            a
            for a in artifacts
            if a.kind == "JUDGE_RUN"
            and a.execution is not None
            and a.execution.recovery_set_aside is not None
        )
        execution = stored.execution
        assert execution is not None
        _check_step_items(stored, packet, artifacts)  # as stored: accepted

        def check(**changes):
            changed = stored.model_copy(update={"execution": execution.model_copy(update=changes)})
            with pytest.raises(Phase7AuthorityError):
                _check_step_items(changed, packet, artifacts)

        # Another rule: the counterfactual does not break it, or nothing re-derives.
        for rule in (NEAREST_NOT_CITED_RULE, NO_COMPARISON_RULE):
            check(recovery_set_aside=StepSetAsideV1(rule=rule, piece="COUNTERFACTUAL"))
        # A proposal that is not attempt 1 minus the broken piece.
        check(proposal_hash="0" * 64)
        # The answer stored is not this call's answer.
        check(response_hash="0" * 64)
        # A piece that was not broken: attempt 1 without its counterfactual.
        forged = dict(execution.recovery_first_response or {}) | {"counterfactual": None}
        check(
            recovery_first_response=forged,
            recovery_first_response_hash=canonical_hash(forged),
            response_hash=canonical_hash(forged),
        )
        # No committed configuration, or one that does not select drop-v1.
        without = tuple(a for a in artifacts if a.kind != "SEMANTIC_CONFIGURATION")
        with pytest.raises(Phase7AuthorityError, match="no committed configuration"):
            _check_step_items(stored, packet, without)
        unselected = tuple(
            _without_selector(a) if a.artifact_id == execution.configuration_id else a
            for a in artifacts
        )
        with pytest.raises(Phase7AuthorityError, match="needs the drop-v1 selector"):
            _check_step_items(stored, packet, unselected)
    finally:
        repository.close()


def test_set_aside_removes_only_the_broken_piece(tmp_path):
    from novelty_harness.adjudication.judge_set_aside import FOREIGN_TARGET_RULE, set_aside
    from tests.unit.adjudication.test_judge import _scripted_judge
    from tests.unit.adjudication.test_roles import build_packet

    packet = build_packet(tmp_path)
    finding = _scripted_judge(packet, valid_case(packet)).finding
    # Nothing to remove: no set-aside, the step goes on as before.
    assert set_aside(finding, REMOVED_ELEMENT_RULE) is None
    assert set_aside(finding, FOREIGN_TARGET_RULE) is None
    assert set_aside(finding, "Judge proposal cites an absent or contradictory argument") is None
    with pytest.raises(ValueError):
        StepSetAsideV1(rule=FOREIGN_TARGET_RULE, piece="COUNTERFACTUAL")


def test_foreign_needs_are_removed_and_own_ones_kept(tmp_path):
    from novelty_harness.adjudication.judge_set_aside import FOREIGN_TARGET_RULE, set_aside
    from tests.unit.adjudication.test_gate_d_research_origin import disguised_gap
    from tests.unit.adjudication.test_judge import _scripted_judge
    from tests.unit.adjudication.test_roles import build_packet

    packet = build_packet(tmp_path)
    finding = _scripted_judge(packet, valid_case(packet)).finding
    other = next(t for t in sorted(packet.target_ids) if t != finding.target_id)
    own = disguised_gap(packet, finding.target_id)
    foreign = disguised_gap(packet, other).model_copy(update={"request_id": "p7gap_foreign"})
    broken = finding.model_copy(
        update={
            "research_gaps": (own, foreign),
            "research_gap_ids": (own.request_id, "p7gap_foreign"),
        }
    )
    result = set_aside(broken, FOREIGN_TARGET_RULE)
    assert result is not None
    kept, note = result
    assert kept.research_gaps == (own,) and kept.research_gap_ids == (own.request_id,)
    assert kept.counterfactual == broken.counterfactual
    assert kept.limitations[-1].endswith(FOREIGN_TARGET_RULE)
    assert note == StepSetAsideV1(rule=FOREIGN_TARGET_RULE, piece="FOREIGN_NEEDS")
    # Everything else is attempt 1's answer unchanged.
    unchanged = {"research_gaps", "research_gap_ids", "limitations"}
    assert {k: v for k, v in kept if k not in unchanged} == {
        k: v for k, v in broken if k not in unchanged
    }


def test_when_the_rest_still_fails_the_step_goes_on_as_before(tmp_path):
    """A broken counterfactual and a dangling gap reference: removing the counterfactual
    leaves a refused answer, so the one retry is made and ADR-099 records the part."""

    def broken_twice(packet):
        (answer,) = broken_counterfactual(packet)
        return [answer | {"research_gap_ids": ["p7gap_dangling"]}]

    packet, repository, frozen, provider, runner = run(
        tmp_path, default=valid_answer, queued=broken_twice, metadata=SET_ASIDE
    )
    try:
        assert not isinstance(frozen, Exception), frozen
        assert len([a for a in runner.audits if a.task_name == "phase7_judge"]) == 3
        artifacts = repository.load_phase7_artifacts(frozen.run_id)
        assert len([a for a in artifacts if a.kind == JUDGE_NO_DECISION_KIND]) == 1
        assert all(
            a.execution is None or a.execution.recovery_set_aside is None
            for a in judge_runs(repository, frozen)
        )
        assert SENTENCE not in frozen.limiting_factors
    finally:
        repository.close()
