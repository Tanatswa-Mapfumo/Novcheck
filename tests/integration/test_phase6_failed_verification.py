"""ADR-086: a verifier answer still rejected after its one re-ask is recorded as
FAILED_VERIFICATION and the run continues, as a rejected mapping already is."""

import pytest

from novelty_harness.evidence import phase6_pipeline
from novelty_harness.evidence.verification.gates import (
    PassageIntegrityError,
    VerificationValidationError,
)
from novelty_harness.evidence.verification.verifier import verifier_answer_rejected
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.reask import StepVerdictChanged
from tests.fixtures.phase6 import map_evidence_response, verify_support_response
from tests.fixtures.step_reask import QueuedLLM
from tests.integration.test_phase6_step_reask import run


def invented(context):
    answer = dict(verify_support_response(context))
    answer["judgments"] = [j | {"passage_ids": ["pass_not_supplied"]} for j in answer["judgments"]]
    return answer


def flipped(context):
    answer = dict(verify_support_response(context))
    answer["judgments"] = [
        j | {"state": "NOT_SUPPORTED", "passage_ids": []} for j in answer["judgments"]
    ]
    return answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "retry,category",
    [(invented, "VERIFY_PASSAGE_REFERENCE"), (flipped, "STEP_VERDICT_CHANGED")],
)
async def test_a_verifier_rejected_after_its_reask_is_recorded_and_the_run_goes_on(
    tmp_path, retry, category
):
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"verify_support": [invented, retry]},
    )
    log = reask.StepReask()
    result, ledger, trace = await run(tmp_path, provider, log)
    tasks = [r[0] for r in provider.requests if r[0] == "verify_support"]
    assert len(tasks) >= 3  # the failed pair, then the run went on to other candidates
    failed = [c for c in result.candidate_assessments if c.status == "FAILED_VERIFICATION"]
    assert len(failed) == 1 and failed[0].failure in result.failures
    assert failed[0].failure_stage == "VERIFICATION" and failed[0].chain is None
    assert "verification failed" in failed[0].failure
    assert [r["decision"] for r in ledger].count("FAILED_VERIFICATION") == 1
    assert any(e.reason_code == "EVIDENCE_VERIFICATION_FAILED" for e in trace.events)
    assert [(r.category, r.will_retry) for r in log.records] == [
        ("VERIFY_PASSAGE_REFERENCE", True),
        (category, False),
    ]
    assert any(c.status == "ASSESSED" for c in result.candidate_assessments)


@pytest.mark.asyncio
async def test_a_verifier_slip_fixed_by_the_reask_is_assessed(tmp_path):
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"verify_support": [invented]},
    )
    result, ledger, _ = await run(tmp_path, provider, reask.StepReask())
    assert not [c for c in result.candidate_assessments if c.status == "FAILED_VERIFICATION"]
    assert "FAILED_VERIFICATION" not in [r["decision"] for r in ledger]


@pytest.mark.asyncio
async def test_an_integrity_error_still_ends_the_run(tmp_path, monkeypatch):
    async def broken(*args, **kwargs):
        raise PassageIntegrityError("Passage content hash does not match its text")

    monkeypatch.setattr(phase6_pipeline, "verify_with_context_retry", broken)
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response}
    )
    with pytest.raises(PassageIntegrityError):
        await run(tmp_path, provider, reask.StepReask())


def test_only_answer_rejections_are_recorded():
    from types import SimpleNamespace

    from pydantic import BaseModel, ValidationError

    from novelty_harness.runtime.semantic.reask import FactsUnreadable
    from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError

    def semantic(state):
        return SemanticOutputValidationError("x", SimpleNamespace(validation_state=state))

    class Strict(BaseModel):
        value: int

    try:
        Strict.model_validate({"value": "x"})
    except ValidationError as error:
        pydantic_error = error
    assert verifier_answer_rejected(semantic("INVALID"))
    assert not verifier_answer_rejected(semantic("PROVIDER_FAILURE"))
    assert verifier_answer_rejected(StepVerdictChanged())
    assert verifier_answer_rejected(
        VerificationValidationError("Verifier cited passages that were not supplied")
    )
    assert not verifier_answer_rejected(
        VerificationValidationError("Blinded input does not match the support claim")
    )
    assert not verifier_answer_rejected(VerificationValidationError("a future input check"))
    assert not verifier_answer_rejected(ValueError("Each commitment must be judged at most once"))
    assert not verifier_answer_rejected(PassageIntegrityError("Passage text is blank"))
    assert not verifier_answer_rejected(FactsUnreadable())
    assert not verifier_answer_rejected(pydantic_error)
    assert not verifier_answer_rejected(RuntimeError("reference re-ask audit binding failed"))


@pytest.mark.asyncio
async def test_a_provider_exception_still_ends_the_run(tmp_path):
    from novelty_harness.runtime.semantic.structured import SemanticOutputValidationError

    def down(context):
        raise RuntimeError("provider down")

    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"verify_support": [down]},
    )
    with pytest.raises((SemanticOutputValidationError, RuntimeError)):
        await run(tmp_path, provider, reask.StepReask())


@pytest.mark.asyncio
async def test_the_default_profile_records_the_first_rejection(tmp_path):
    """Without ``reask`` (default profile) there is no re-ask: the first rejection is
    the step's final rejection and is recorded the same way."""
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"verify_support": [invented]},
    )
    result, ledger, _ = await run(tmp_path, provider, None)
    failed = [c for c in result.candidate_assessments if c.status == "FAILED_VERIFICATION"]
    assert len(failed) == 1
    assert [r["decision"] for r in ledger].count("FAILED_VERIFICATION") == 1
