"""ADR-099 review finding (26 Dec): a judge answer whose first answer was unreadable is
never retried, so the reader must not say that a retry was refused.

The adapter refuses an unreadable first answer at attempt 1 (kind UNREADABLE, one
attempt, final rule UNREADABLE_MESSAGE); the stored code still carries the separator
" | retry: ", which is fixed and hashed into stored records, so only the reader's
words change.
"""

import pytest

from novelty_harness.adjudication import reask_guard as guard
from novelty_harness.adjudication.batch_prompts import SCHEMA_RULE, UNNAMED_RULE
from novelty_harness.adjudication.judge_no_decision import (
    STEP_PATCH_REJECTED,
    JudgeRefusal,
    RefusedAttempt,
    no_decision_code,
)
from novelty_harness.reporting.reader import no_decision_reason, no_decision_sentence
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CHANGED
from tests.unit.adjudication.test_judge_no_decision import packet, run_judge  # noqa: F401
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup

ATTEMPT = RefusedAttempt(request_hash="r", response_hash="s", validation_state="INVALID")


def _code(kind, first, final, attempts):
    return no_decision_code(
        JudgeRefusal(kind=kind, first_rule=first, final_rule=final, attempts=attempts).checked()
    )


@pytest.mark.parametrize("first", [SCHEMA_RULE, UNNAMED_RULE])
def test_unreadable_first_answer_says_no_retry_was_made(first):
    code = _code("UNREADABLE", first, guard.UNREADABLE_MESSAGE, (ATTEMPT,))
    reason = no_decision_reason(code)
    assert reason is not None
    assert "retry was refused" not in reason
    assert reason.endswith(", and its decision could not be read from it, so no retry was made")
    sentence = no_decision_sentence(code)
    assert sentence is not None and "so no retry was made. No judge decision" in sentence


def test_unreadable_as_the_only_rule_says_no_retry_was_made():
    code = _code("UNREADABLE", guard.UNREADABLE_MESSAGE, guard.UNREADABLE_MESSAGE, (ATTEMPT,))
    assert no_decision_reason(code) == (
        "The judge's answer for this part could not be used: its decision could not be read"
        " from the answer, so no retry was made"
    )


@pytest.mark.parametrize(
    ("kind", "first", "final", "retry_words"),
    [
        ("GUARD", SCHEMA_RULE, STEP_VERDICT_CHANGED, "the retry changed the decision"),
        ("PATCH", SCHEMA_RULE, STEP_PATCH_REJECTED, "the corrected lists"),
        ("SCHEMA", UNNAMED_RULE, SCHEMA_RULE, "the answer did not match"),
    ],
)
def test_a_real_retry_is_still_reported_as_refused(kind, first, final, retry_words):
    reason = no_decision_reason(_code(kind, first, final, (ATTEMPT, ATTEMPT)))
    assert reason is not None
    assert ", and its one retry was refused because " + retry_words in reason
    assert "no retry was made" not in reason


@pytest.mark.parametrize(
    ("kind", "rule", "words"),
    [
        ("VALIDATOR", SCHEMA_RULE, "the answer did not match the required answer format"),
        ("SCHEMA", SCHEMA_RULE, "the answer did not match the required answer format"),
        ("VALIDATOR", UNNAMED_RULE, "the answer failed a check that has no stated rule"),
    ],
)
def test_same_rule_twice_says_the_retry_was_refused_for_the_same_reason(kind, rule, words):
    code = _code(kind, rule, rule, (ATTEMPT, ATTEMPT))
    assert no_decision_reason(code) == (
        "The judge's answer for this part could not be used: "
        + words
        + ", and its one retry was refused for the same reason"
    )
    sentence = no_decision_sentence(code)
    assert sentence is not None and "no retry was made" not in sentence
    assert sentence.endswith(
        "for the same reason. No judge decision was used for this part, so it is left unassessed."
    )


async def test_adapter_unreadable_refusal_reads_as_no_retry(packet):  # noqa: F811
    """End to end from the adapter: one request sent, and the reader says no retry."""
    from novelty_harness.adjudication.judge_no_decision import JUDGE_NO_DECISION_KEY, RECORD_NOTE

    _, finding, _ = judge_setup(packet)
    queued = [dumped(finding) | {"accepted_challenge_ids": "not-a-list"}]
    error, provider, _ = await run_judge(
        packet, queued, metadata={JUDGE_NO_DECISION_KEY: RECORD_NOTE}
    )
    assert error.refusal is not None and error.refusal.kind == "UNREADABLE"
    assert len(provider.requests) == 1
    reason = no_decision_reason(no_decision_code(error.refusal))
    assert reason is not None and reason.endswith("so no retry was made")
    assert "retry was refused" not in reason
