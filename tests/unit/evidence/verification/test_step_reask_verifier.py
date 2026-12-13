"""ADR-056: one guarded fixed-note re-ask of verify_support (reference profile only)."""

import json

import pytest

from novelty_harness.evidence.verification import verifier as module
from novelty_harness.evidence.verification.gates import VerificationValidationError
from novelty_harness.evidence.verification.prompts import (
    VERIFIER_INSTRUCTION,
    VERIFIER_PROMPT_VERSION,
)
from novelty_harness.evidence.verification.verifier import IndependentSupportVerifier
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import SRC, QueuedLLM, blocks, instruction, raised_messages
from tests.unit.evidence.verification.test_verifier import NOW, bundle

EVERY = "Verifier must judge every material commitment exactly once"
INVENTED = "Verifier cited passages that were not supplied"
UNCITED = "Evidential judgment must cite at least one supplied passage"
PARTIAL = "PARTIALLY_SUPPORTED requires the supported subset and the unsupported remainder"


def judged(*states, passages=("pass_1",)):
    return {
        "prompt_version": VERIFIER_PROMPT_VERSION,
        "judgments": [
            {
                "commitment_id": cid,
                "state": state,
                "rationale": f"judgment for {cid}",
                "passage_ids": list(passages),
            }
            for cid, state in states
        ],
        "context_needed": [],
    }


GOOD = judged(("mech", "SUPPORTED"), ("outcome", "NOT_SUPPORTED"))


async def verify(*queued, reask_on=True, deny_after=None):
    provider = QueuedLLM(
        {"verify_support": GOOD}, {"verify_support": list(queued)}, deny_after=deny_after
    )
    log = reask.StepReask() if reask_on else None
    verifier = IndependentSupportVerifier(SemanticRunner(provider), reask=log)
    result = await verifier.verify(bundle(), clock=lambda: NOW)
    return result, provider, log


async def test_missing_commitment_is_reasked_with_a_constant_message_note():
    result, provider, log = await verify(judged(("mech", "SUPPORTED")))
    assert len(provider.requests) == 2
    assert {r.commitment_id: r.state for r in result.commitment_states} == {
        "mech": "SUPPORTED",
        "outcome": "NOT_SUPPORTED",
    }
    category, note = module.VERIFY_NOTES[EVERY]
    text = instruction(provider.requests[1])
    assert instruction(provider.requests[0]) == VERIFIER_INSTRUCTION
    assert text.startswith(VERIFIER_INSTRUCTION) and note in text and EVERY not in text
    assert provider.requests[1][3].metadata["prompt_version"] == VERIFIER_PROMPT_VERSION
    assert reask.STEP_REJECTED_LABEL in blocks(provider.requests[1])
    assert [(r.task, r.scope, r.category, r.message) for r in log.records] == [
        ("verify_support", "claim_1", category, EVERY)
    ]


@pytest.mark.parametrize(
    ("first", "message"),
    [
        (
            judged(("mech", "SUPPORTED"), ("outcome", "NOT_SUPPORTED"), passages=["pass_9"]),
            INVENTED,
        ),
        (judged(("mech", "SUPPORTED"), ("outcome", "NOT_SUPPORTED"), passages=[]), UNCITED),
    ],
)
async def test_constant_citation_messages_are_noted(first, message):
    _, provider, log = await verify(first)
    assert len(provider.requests) == 2
    assert [(r.category, r.message) for r in log.records] == [
        (module.VERIFY_NOTES[message][0], message)
    ]


async def test_partial_support_schema_message_is_unwrapped_to_its_note():
    first = judged(("mech", "PARTIALLY_SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    retry = judged(("mech", "PARTIALLY_SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    retry["judgments"][0] |= {"supported_subset": "the loop", "unsupported_remainder": "the rest"}
    result, provider, log = await verify(first, retry)
    assert module.VERIFY_NOTES[PARTIAL][1] in instruction(provider.requests[1])
    assert [r.message for r in log.records] == [PARTIAL]
    assert {r.commitment_id: r.state for r in result.commitment_states}["mech"] == (
        "PARTIALLY_SUPPORTED"
    )


async def test_messages_keep_their_detail_out_of_band():
    provider = QueuedLLM({"verify_support": judged(("mech", "SUPPORTED"))})
    with pytest.raises(VerificationValidationError) as caught:
        await IndependentSupportVerifier(SemanticRunner(provider)).verify(
            bundle(), clock=lambda: NOW
        )
    assert str(caught.value) == EVERY
    assert caught.value.detail == "missing=['outcome'] unknown=[]"


@pytest.mark.parametrize(
    "retry",
    [
        judged(("mech", "INSUFFICIENT"), ("outcome", "NOT_SUPPORTED")),  # downgrade
        judged(("mech", "CONTRADICTED"), ("outcome", "NOT_SUPPORTED")),  # flip
    ],
)
async def test_guard_rejects_a_reask_that_changes_a_judged_state(retry):
    first = judged(("mech", "SUPPORTED"))  # outcome missing
    with pytest.raises(reask.StepVerdictChanged):
        await verify(first, retry)


async def test_guard_journals_and_second_rejection_is_terminal():
    provider = QueuedLLM(
        {"verify_support": GOOD},
        {"verify_support": [judged(("mech", "SUPPORTED")), judged(("mech", "SUPPORTED"))]},
    )
    log = reask.StepReask()
    with pytest.raises(VerificationValidationError):
        await IndependentSupportVerifier(SemanticRunner(provider), reask=log).verify(
            bundle(), clock=lambda: NOW
        )
    assert len(provider.requests) == 2
    assert [r.will_retry for r in log.records] == [True, False]


async def test_budget_denial_on_the_reask_is_terminal():
    with pytest.raises(BudgetExhausted):
        await verify(judged(("mech", "SUPPORTED")), deny_after=1)


async def test_legacy_profile_never_reasks_and_request_is_byte_identical():
    _, legacy, _ = await verify(reask_on=False)
    _, reference, _ = await verify()
    assert legacy.requests[0][2] == reference.requests[0][2]
    with pytest.raises(VerificationValidationError):
        await verify(judged(("mech", "SUPPORTED")), reask_on=False)


def test_every_verifier_message_is_constant_and_classified_exactly_once():
    types = ("ValueError", "VerificationValidationError")
    messages = raised_messages(
        SRC / "evidence" / "verification" / "gates.py",
        "validate_judgments",
        "aggregate_verification",
        types=types,
    ) | raised_messages(
        SRC / "evidence" / "verification" / "prompts.py",
        "CommitmentJudgmentProposal",
        "VerifierProposal",
    )
    assert "<dynamic>" not in messages
    assert {EVERY, INVENTED, UNCITED, PARTIAL} <= messages
    assert messages == set(module.VERIFY_NOTES) | module.VERIFY_TERMINAL
    assert not set(module.VERIFY_NOTES) & module.VERIFY_TERMINAL
    for message, (category, note) in module.VERIFY_NOTES.items():
        assert message not in note and category.startswith("VERIFY_")
    json.dumps(module.VERIFY_NOTES)


# --- support-verifier-v2: reference profile only ---


async def test_reference_prompt_v2_states_the_partial_rules_and_is_recorded():
    from novelty_harness.evidence.verification.prompts import (
        VERIFIER_REFERENCE_INSTRUCTION,
        VERIFIER_REFERENCE_PROMPT_VERSION,
    )

    answer = GOOD | {"prompt_version": VERIFIER_REFERENCE_PROMPT_VERSION}
    provider = QueuedLLM({"verify_support": answer})
    result = await IndependentSupportVerifier(
        SemanticRunner(provider),
        reask=reask.StepReask(),
        prompt_version=VERIFIER_REFERENCE_PROMPT_VERSION,
    ).verify(bundle(), clock=lambda: NOW)
    text = instruction(provider.requests[0])
    assert text == VERIFIER_REFERENCE_INSTRUCTION and text.startswith(VERIFIER_INSTRUCTION)
    assert "supported_subset" in text and "unsupported_remainder" in text
    assert provider.requests[0][3].metadata["prompt_version"] == VERIFIER_REFERENCE_PROMPT_VERSION
    assert result.verifier_prompt_version == VERIFIER_REFERENCE_PROMPT_VERSION


async def test_v1_answer_under_the_v2_prompt_is_a_schema_rejection():
    from novelty_harness.evidence.verification.prompts import VERIFIER_REFERENCE_PROMPT_VERSION

    provider = QueuedLLM({"verify_support": GOOD})
    log = reask.StepReask()
    with pytest.raises(Exception, match="invalid structured semantic output"):
        await IndependentSupportVerifier(
            SemanticRunner(provider), reask=log, prompt_version=VERIFIER_REFERENCE_PROMPT_VERSION
        ).verify(bundle(), clock=lambda: NOW)
    assert [r.category for r in log.records] == [reask.SCHEMA_CATEGORY] * 2


async def test_legacy_verifier_records_v1_and_schema_is_unchanged():
    result, provider, _ = await verify(reask_on=False)
    assert result.verifier_prompt_version == VERIFIER_PROMPT_VERSION
    from novelty_harness.evidence.verification.prompts import VerifierProposal

    assert provider.requests[0][1] == VerifierProposal.model_json_schema()


# --- review B1: a validator-rejected first answer still has verdicts to keep ---


@pytest.mark.parametrize(
    "first",
    [
        judged(("mech", "PARTIALLY_SUPPORTED"), ("outcome", "NOT_SUPPORTED")),  # partial fields
        {  # the same commitment judged twice
            **judged(("mech", "SUPPORTED"), ("mech", "SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
        },
    ],
)
async def test_flipped_state_after_a_validator_rejection_is_caught(first):
    retry = judged(("mech", "NOT_SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    with pytest.raises(reask.StepVerdictChanged):
        await verify(first, retry)


async def test_validator_rejection_retry_keeping_states_is_accepted():
    first = judged(("mech", "SUPPORTED"), ("mech", "SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    result, provider, _ = await verify(first)
    assert len(provider.requests) == 2 and result.commitment_states


async def test_wrong_top_level_shape_retries_unguarded():
    result, provider, log = await verify(
        {"prompt_version": VERIFIER_PROMPT_VERSION, "judgments": "not a list"}
    )
    assert len(provider.requests) == 2
    assert [r.category for r in log.records] == [reask.SCHEMA_CATEGORY]


async def test_unreadable_judgment_after_a_validator_rejection_is_terminal():
    first = judged(("mech", "SUPPORTED"), ("mech", "NOT_SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    provider = QueuedLLM({"verify_support": GOOD}, {"verify_support": [first]})
    log = reask.StepReask()
    with pytest.raises(ValueError, match="invalid structured semantic output"):
        await IndependentSupportVerifier(SemanticRunner(provider), reask=log).verify(
            bundle(), clock=lambda: NOW
        )
    assert len(provider.requests) == 1
    assert [(r.message, r.will_retry) for r in log.records] == [
        ("Each commitment must be judged at most once", False)
    ]


@pytest.mark.parametrize("cid", ["mech ", "MECH"])
async def test_unmatched_commitment_id_is_terminal(cid):
    first = judged((cid, "SUPPORTED"), ("outcome", "NOT_SUPPORTED"))
    provider = QueuedLLM({"verify_support": GOOD}, {"verify_support": [first]})
    with pytest.raises(VerificationValidationError):
        await IndependentSupportVerifier(SemanticRunner(provider), reask=reask.StepReask()).verify(
            bundle(), clock=lambda: NOW
        )
    assert len(provider.requests) == 1
