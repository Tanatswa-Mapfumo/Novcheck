"""Previous answer (Proposed): under phase7_step_previous_answer=show-v1 a named
whole-answer retry shows attempt 1's answer and says to copy the kept values from it.
Absent the selector every byte is as before; the store admits the note only where it
is selected."""

import json

import pytest

from novelty_harness.adjudication.batch_prompts import ALLOWED_RULES
from novelty_harness.adjudication.models import StepRecoveryItemsRejected
from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION, UNTRUSTED_CONTEXT_SUFFIX
from novelty_harness.adjudication.step_recovery import (
    PREVIOUS_ANSWER_KEY,
    PREVIOUS_ANSWER_LABEL,
    PREVIOUS_ANSWER_NOTE,
    REBUTTAL_KEEP,
    STEP_RECOVERY_KEY,
    approved_invocation_texts,
    named_step_note,
    previous_answer_selected,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from tests.unit.adjudication.test_step_named_rule import (
    DISPUTE_RULE,
    NAMED,
    check,
    packet,  # noqa: F401  (module fixture)
    rebuttal_run,
    stored,
    system_texts,
)
from tests.unit.adjudication.test_step_reask_phase7 import dumped, rebuttal_case

SHOWN = {**NAMED, PREVIOUS_ANSWER_KEY: "show-v1"}


def _blocks(provider, index):
    return provider.requests[index][2][1:]


async def test_a_named_retry_shows_the_previous_answer_and_the_note(packet):  # noqa: F811
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    _, result, provider = await rebuttal_run(packet, first, SHOWN)
    assert result.dispute_ids == ("p7dispute_step",)
    first_text, retry_text = system_texts(provider)
    assert retry_text == (
        first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + named_step_note(REBUTTAL_KEEP, DISPUTE_RULE)
        + PREVIOUS_ANSWER_NOTE
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    first_blocks, retry_blocks = _blocks(provider, 0), _blocks(provider, 1)
    assert [b.label for b in retry_blocks] == [
        *(b.label for b in first_blocks),
        PREVIOUS_ANSWER_LABEL,
    ]
    assert [b.text for b in retry_blocks[:-1]] == [b.text for b in first_blocks]
    assert json.loads(retry_blocks[-1].text) == json.loads(canonical_json(first))


async def test_without_the_selector_the_retry_bytes_are_unchanged(packet):  # noqa: F811
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    _, _, provider = await rebuttal_run(packet, first, NAMED)
    assert PREVIOUS_ANSWER_NOTE not in system_texts(provider)[1]
    assert [b.label for b in _blocks(provider, 1)] == [b.label for b in _blocks(provider, 0)]


async def test_the_store_admits_the_note_only_where_it_is_selected(packet):  # noqa: F811
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    adapter, proposal, _ = await rebuttal_run(packet, first, SHOWN)
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    check(registration, execution, proposal, "REBUTTAL")
    plain, plain_proposal, _ = await rebuttal_run(packet, first, NAMED)
    plain_registration, plain_execution = stored(plain, plain_proposal, "REBUTTAL")
    with pytest.raises(ValueError, match="approved instruction/recovery"):
        check(
            plain_registration,
            plain_execution.model_copy(
                update={"invocation_prompt_hash": execution.invocation_prompt_hash}
            ),
            plain_proposal,
            "REBUTTAL",
        )


def test_approved_texts_add_the_note_variant_only_when_selected():
    named = approved_invocation_texts("I", "JUDGE_RUN", NAMED)
    shown = approved_invocation_texts("I", "JUDGE_RUN", SHOWN)
    assert named < shown
    assert len(shown) == 1 + 2 * len(ALLOWED_RULES)
    assert all(PREVIOUS_ANSWER_NOTE + UNTRUSTED_CONTEXT_SUFFIX in t for t in shown - named)
    generic = {STEP_RECOVERY_KEY: "generic-v1", PREVIOUS_ANSWER_KEY: "show-v1"}
    assert approved_invocation_texts("I", "JUDGE_RUN", generic) == {
        "I" + UNTRUSTED_CONTEXT_SUFFIX,
        "I" + RECOVERY_INSTRUCTION + UNTRUSTED_CONTEXT_SUFFIX,
    }
    assert canonical_hash("I") != canonical_hash("I" + PREVIOUS_ANSWER_NOTE)


def test_the_selector_refuses_unknown_values():
    assert previous_answer_selected({}) is False
    assert previous_answer_selected({PREVIOUS_ANSWER_KEY: "show-v1"}) is True
    with pytest.raises(StepRecoveryItemsRejected):
        previous_answer_selected({PREVIOUS_ANSWER_KEY: "show-v2"})
