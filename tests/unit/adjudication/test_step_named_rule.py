"""ADR-083: a rebuttal or judge attempt 2 names attempt 1's rule under named-rule-v1.

Absent the selector every attempt keeps its exact bytes; prosecution and defence
single-target calls keep the generic recovery under it too. The store admits a named
recovery only for a named rebuttal or judge configuration, and only with an allowed
rule.
"""

import pytest

from novelty_harness.adjudication.batch_prompts import ALLOWED_RULES, SCHEMA_RULE, UNNAMED_RULE
from novelty_harness.adjudication.execution import validate_semantic_execution
from novelty_harness.adjudication.prompts import (
    JUDGE_RUBRIC_VERSION,
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.step_recovery import (
    JUDGE_KEEP,
    REBUTTAL_KEEP,
    STEP_RECOVERY_KEY,
    approved_invocation_texts,
    named_step_note,
    step_recovery_note,
)
from novelty_harness.application.phase7_execution import invocation_configuration
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    ProsecutionModelAdapter,
    RebuttalModelAdapter,
)
from novelty_harness.application.phase7_roles import make_phase7_artifact
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_roles import build_packet, valid_case
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup, rebuttal_case

NAMED = {STEP_RECOVERY_KEY: "named-rule-v1"}
DISPUTE_RULE = "Rebuttal must name a dispute and an argument"
BASIS_RULE = "Judge proposal cites Phase 6 ID absent from target packet"


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("phase7-step-named"))


def runner(provider, metadata=None):
    return SemanticRunner(provider, LLMCallConfig(metadata=dict(metadata or {})))


def system_texts(provider):
    return [request[2][0].text for request in provider.requests]


async def rebuttal_run(packet, first, metadata=None):
    rebuttal = dumped(rebuttal_case(packet))
    provider = QueuedLLM({"phase7_rebuttal": rebuttal}, {"phase7_rebuttal": [first]})
    adapter = RebuttalModelAdapter(runner(provider, metadata), reask=reask.StepReask())
    result = await adapter.propose(packet, ("p7dispute_step",), valid_case(packet))
    return adapter, result, provider


async def judge_run(packet, *queued, metadata=None):
    arguments, finding, _ = judge_setup(packet)
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": list(queued)})
    adapter = EvidenceJudgeModelAdapter(runner(provider, metadata), reask=reask.StepReask())
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    return adapter, result, provider


async def test_a_named_rebuttal_retry_names_the_rule_and_what_it_keeps(packet):
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    _, result, provider = await rebuttal_run(packet, first, NAMED)
    assert result.dispute_ids == ("p7dispute_step",)
    first_text, retry_text = system_texts(provider)
    instruction = first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    assert retry_text == (
        instruction
        + RECOVERY_INSTRUCTION
        + "\nRejected rule: "
        + DISPUTE_RULE
        + ". A retry may not add, remove or change any finding."
        + REBUTTAL_KEEP
        + UNTRUSTED_CONTEXT_SUFFIX
    )


async def test_a_named_judge_retry_names_the_rule_and_what_it_keeps(packet):
    _, finding, bad = judge_setup(packet)
    _, result, provider = await judge_run(packet, bad, metadata=NAMED)
    assert result == finding
    first_text, retry_text = system_texts(provider)
    instruction = first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    assert retry_text == (
        instruction
        + RECOVERY_INSTRUCTION
        + named_step_note(JUDGE_KEEP, BASIS_RULE)
        + UNTRUSTED_CONTEXT_SUFFIX
    )


async def test_a_schema_rejection_is_named_only_by_the_fixed_phrase(packet):
    _, finding, _ = judge_setup(packet)
    first = dumped(finding) | {"reason": 5}
    _, _, provider = await judge_run(packet, first, metadata=NAMED)
    assert "\nRejected rule: " + SCHEMA_RULE + "." in system_texts(provider)[1]
    assert "reason" not in system_texts(provider)[1].split("Rejected rule:")[1]


async def test_without_the_selector_every_attempt_keeps_its_bytes(packet):
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    _, _, legacy = await rebuttal_run(packet, first)
    first_text, retry_text = system_texts(legacy)
    assert retry_text == (
        first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    _, _, named = await rebuttal_run(packet, first, NAMED)
    assert system_texts(named)[0] == first_text  # the first request is unchanged


async def test_role_calls_keep_the_generic_recovery_under_the_selector(packet):
    case = dumped(valid_case(packet))
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [{}]})
    await ProsecutionModelAdapter(runner(provider, NAMED)).propose(packet)
    first_text, retry_text = system_texts(provider)
    assert retry_text == (
        first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + UNTRUSTED_CONTEXT_SUFFIX
    )


def test_the_selector_refuses_unknown_values():
    assert step_recovery_note({}) == "generic-v1"
    assert step_recovery_note(NAMED) == "named-rule-v1"
    with pytest.raises(ValueError, match="unsupported"):
        step_recovery_note({STEP_RECOVERY_KEY: "named-rule-v2"})


def test_only_allowed_rules_can_be_named():
    assert {SCHEMA_RULE, UNNAMED_RULE} <= ALLOWED_RULES
    with pytest.raises(ValueError, match="allowed"):
        named_step_note(JUDGE_KEEP, "free model text")


def test_approved_texts_per_configuration():
    generic = approved_invocation_texts("I", "JUDGE_RUN", {})
    assert generic == {
        "I" + UNTRUSTED_CONTEXT_SUFFIX,
        "I" + RECOVERY_INSTRUCTION + UNTRUSTED_CONTEXT_SUFFIX,
    }
    assert approved_invocation_texts("I", "PROSECUTION_CASE", NAMED) == generic
    named = approved_invocation_texts("I", "JUDGE_RUN", NAMED)
    assert "I" + RECOVERY_INSTRUCTION + UNTRUSTED_CONTEXT_SUFFIX not in named
    assert len(named) == 1 + len(ALLOWED_RULES)


def stored(adapter, proposal, kind):
    config = invocation_configuration(adapter, kind, proposal)
    registration = make_phase7_artifact("review-run", "SEMANTIC_CONFIGURATION", config)
    execution = adapter.execution_for(proposal).model_copy(
        update={"configuration_id": registration.artifact_id}
    )
    return registration, execution


def check(registration, execution, proposal, kind):
    artifact = make_phase7_artifact("review-run", kind, proposal, execution=execution)
    validate_semantic_execution(artifact, (registration,))


async def test_the_store_admits_a_named_recovery_only_where_it_is_selected(packet):
    first = dumped(rebuttal_case(packet)) | {"dispute_ids": []}
    adapter, proposal, provider = await rebuttal_run(packet, first, NAMED)
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    check(registration, execution, proposal, "REBUTTAL")
    instruction = system_texts(provider)[0].removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    for forged in (
        instruction + RECOVERY_INSTRUCTION + UNTRUSTED_CONTEXT_SUFFIX,  # generic under named
        instruction
        + RECOVERY_INSTRUCTION
        + "\nRejected rule: free model text. A retry may not add, remove or change any finding."
        + REBUTTAL_KEEP
        + UNTRUSTED_CONTEXT_SUFFIX,
        instruction
        + RECOVERY_INSTRUCTION
        + named_step_note(JUDGE_KEEP, DISPUTE_RULE)
        + UNTRUSTED_CONTEXT_SUFFIX,  # another task's keep text
    ):
        wrong = execution.model_copy(update={"invocation_prompt_hash": canonical_hash(forged)})
        with pytest.raises(ValueError, match="approved instruction/recovery"):
            check(registration, wrong, proposal, "REBUTTAL")
    # A generic configuration refuses the named text.
    plain, plain_proposal, _ = await rebuttal_run(packet, first)
    plain_registration, plain_execution = stored(plain, plain_proposal, "REBUTTAL")
    check(plain_registration, plain_execution, plain_proposal, "REBUTTAL")
    named_hash = execution.invocation_prompt_hash
    with pytest.raises(ValueError, match="approved instruction/recovery"):
        check(
            plain_registration,
            plain_execution.model_copy(update={"invocation_prompt_hash": named_hash}),
            plain_proposal,
            "REBUTTAL",
        )


async def test_a_named_judge_execution_carries_an_approved_text(packet):
    """The judge's stored execution is checked by the same approved_invocation_texts
    (a stored judge document wraps the finding; the rebuttal test covers the check)."""
    _, _, bad = judge_setup(packet)
    adapter, proposal, provider = await judge_run(packet, bad, metadata=NAMED)
    config = invocation_configuration(adapter, "JUDGE_RUN", proposal)
    instruction = system_texts(provider)[0].removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    assert config.prompt_hash == canonical_hash(instruction)
    metadata = config.configuration["config"]["metadata"]
    approved = {
        canonical_hash(text)
        for text in approved_invocation_texts(instruction, "JUDGE_RUN", metadata)
    }
    assert adapter.execution_for(proposal).invocation_prompt_hash in approved
    assert canonical_hash(system_texts(provider)[1]) in approved
