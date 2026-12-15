"""Offline replay of live run 11 Phase 7 (model calls 31-33) from its saved Phase 6 state.

Real Phase 7 batch orchestration, adapters, validators and ADR-056 guard; the only
substitute is the HTTP transport, which answers from the saved raw replies. No network
(pytest-socket) and no provider credential. See docs/development/run11-replay.md.
"""

import json

import pytest

from novelty_harness.adjudication.reask_guard import PHASE7_NATIVE_CATEGORY
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.application.phase7_batch_model_adapter import RoleBatchModelOutputError
from novelty_harness.runtime.semantic.reask import (
    STEP_VERDICT_CATEGORY,
    STEP_VERDICT_CHANGED,
    StepVerdictChanged,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.run11_replay import (
    ATTEMPT_ONE,
    ATTEMPT_TWO,
    DEFENSE,
    patched,
    replay_run11,
    run11,
    saved_answers,
)

CITATION_RULE = "Role citation requires a packet comparison ID"


@pytest.mark.asyncio
async def test_run11_replays_to_its_recorded_stop(tmp_path):
    expected = run11()
    replay = await replay_run11(tmp_path)

    # (a) The rebuilt requests are byte-identical to what run 11 sent.
    assert [e.task for e in replay.exchanges] == [a.task for a in saved_answers()]
    for exchange, answer in zip(replay.exchanges, saved_answers(), strict=True):
        assert exchange.request_hash == answer.request_hash
        assert exchange.wire_request_digest == answer.wire_request_digest
        assert exchange.semantic_request_hash == answer.semantic_request_hash
        assert exchange.configuration_id == answer.configuration_id
    assert replay.run_id == expected["run_id"]
    assert replay.packet_digest == expected["packet_digest"]

    # (b) Attempt 1 is rejected natively with the exact message.
    assert replay.recoveries[0]["category"] == PHASE7_NATIVE_CATEGORY
    assert replay.recoveries[0]["message"] == CITATION_RULE
    assert replay.exchanges[ATTEMPT_TWO].recovery_rule == CITATION_RULE
    assert replay.native_rejection(ATTEMPT_ONE) == CITATION_RULE
    assert replay.citation_without_comparison(ATTEMPT_ONE) == [
        ("mcu_ref_8d2b27c32a9bd578d48831e315c678c9", "src_9cf7")
    ]

    # (c) Attempt 2 is stopped by the verdict guard; run 11's journal is reproduced.
    assert replay.recoveries == expected["step_recoveries"]
    assert replay.recoveries[-1]["category"] == STEP_VERDICT_CATEGORY
    assert replay.recoveries[-1]["message"] == STEP_VERDICT_CHANGED
    difference = replay.guard_difference()
    assert difference is not None
    assert difference.target_id == "mcu_comb_bfa46c7a41019798eefd124d"
    assert difference.fact == "needs"  # attempt 1's COVERAGE research gap was dropped
    assert difference.after == ()
    # Attempt 2 itself is natively valid. Before the fix the batch store refused to
    # record the guard rejection as NATIVE_REJECTED and the run stopped on a
    # Phase7AuthorityError with no attempt-2 outcome. Now the store re-runs the guard
    # itself and records the named GUARD_REJECTED outcome with its first difference;
    # the run stops on the guard's own failure.
    assert replay.native_rejection(ATTEMPT_TWO) is None
    assert isinstance(replay.stop, StepVerdictChanged)
    assert not isinstance(replay.stop, Phase7AuthorityError)
    assert str(replay.stop) == STEP_VERDICT_CHANGED
    rejected = replay.stop.__context__
    assert isinstance(rejected, RoleBatchModelOutputError)
    assert rejected.outcome.failure_code == "GUARD_REJECTED"
    stored = replay.outcome(ATTEMPT_TWO)
    assert stored is not None
    assert stored.status == "REJECTED"
    assert stored.failure_code == "GUARD_REJECTED"
    assert stored.response_hash == canonical_hash(
        json.loads(replay.exchanges[ATTEMPT_TWO].answer.raw_text)
    )
    recorded = stored.guard_difference
    assert recorded is not None
    assert (recorded.target_id, recorded.fact, recorded.after) == (
        difference.target_id,
        difference.fact,
        [],
    )
    assert recorded.before == [list(row) for row in difference.before]
    assert recorded.before == [
        ["GAP", "mcu_comb_bfa46c7a41019798eefd124d", "COVERAGE", "FIRST_PASS"]
    ]

    # (d) The defense answer is accepted by the real validators.
    assert replay.outcome_status(DEFENSE) == "ACCEPTED"
    assert replay.outcome_status(ATTEMPT_ONE) == "REJECTED"
    assert replay.outcome_status(ATTEMPT_TWO) == "REJECTED"  # run 11 recorded none


def test_patched_answer_changes_only_the_named_json(tmp_path):
    original = saved_answers()[ATTEMPT_TWO]
    value = json.loads(original.raw_text)
    target = value["items"][0]["target_id"]
    changed = patched(
        original,
        [
            {"op": "test", "path": "/items/0/target_id", "value": target},
            {"op": "replace", "path": "/items/0/target_id", "value": "changed"},
            {"op": "add", "path": "/items/0/challenges/-", "value": {"x": 1}},
            {"op": "remove", "path": "/items/1"},
        ],
    )
    after = json.loads(changed.raw_text)
    assert after["items"][0]["target_id"] == "changed"
    assert after["items"][0]["challenges"][-1] == {"x": 1}
    assert len(after["items"]) == len(value["items"]) - 1
    assert changed.task == original.task and changed.request_hash == original.request_hash
    with pytest.raises(ValueError, match="test"):
        patched(original, [{"op": "test", "path": "/items/0/target_id", "value": "nope"}])


@pytest.mark.asyncio
async def test_replaying_attempt_one_as_attempt_two_passes_the_guard(tmp_path):
    """A swapped-in answer: attempt 2 repeats attempt 1 exactly, so the guard keeps
    every verdict and the unchanged citation check rejects it again (no 4th call)."""
    answers = list(saved_answers())
    answers[ATTEMPT_TWO] = patched(answers[ATTEMPT_ONE], [])
    replay = await replay_run11(tmp_path, answers=answers)
    assert len(replay.exchanges) == 3
    assert replay.recoveries[-1]["category"] == PHASE7_NATIVE_CATEGORY
    assert replay.recoveries[-1]["message"] == CITATION_RULE
    assert replay.recoveries[-1]["will_retry"] is False
    assert replay.guard_difference() is None
    assert replay.outcome_status(ATTEMPT_TWO) == "REJECTED"
    assert isinstance(replay.stop, Phase7AuthorityError)
    assert str(replay.stop) == "Observed role recovery exhausted"
