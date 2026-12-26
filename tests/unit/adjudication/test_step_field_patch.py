"""ADR-098: under patch-fields-v1 a rebuttal or judge answer that failed the schema only
in top-level enum fields gets a retry that asks only for those fields; the application
writes the returned values into attempt 1's answer."""

import json
from typing import Literal, get_args

import pytest
from pydantic import BaseModel, ValidationError

from novelty_harness.adjudication.execution import validate_semantic_execution
from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.models import (
    SemanticExecutionRecord,
    StepFieldName,
    StepFieldPatchV1,
    StepListPatchV1,
    StepRecoveryItemsRejected,
)
from novelty_harness.adjudication.prompts import (
    JUDGE_RUBRIC_VERSION,
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.reask_guard import judge_guard, keep_field_correction
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.adjudication.roles import RebuttalCase
from novelty_harness.adjudication.step_recovery import (
    JUDGE_KEEP,
    SCHEMA_RULE,
    STEP_FIELD_PATCH_HEAD,
    STEP_PATCH_HEAD,
    STEP_RECOVERY_KEY,
    StepPatchMismatch,
    apply_field_patch,
    approved_invocation_texts,
    field_choices,
    field_faults,
    field_patch_instruction,
    named_step_note,
    step_recovery_note,
)
from novelty_harness.application.phase7_execution import invocation_configuration
from novelty_harness.application.phase7_model_adapter import (
    STEP_FIELD_PATCH_REJECTED,
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
)
from novelty_harness.application.phase7_roles import make_phase7_artifact
from novelty_harness.evidence.graph.phase7_store import (
    _check_step_items as check_step_items_on_load,  # pyright: ignore[reportPrivateUsage]
)
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.reask import StepVerdictChanged
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_step_named_items import (
    packet as packet,  # noqa: F401  (module fixture)
)
from tests.unit.adjudication.test_step_named_items import runner, texts
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup

FIELDS = {STEP_RECOVERY_KEY: "patch-fields-v1"}
OLD_SELECTORS = ("generic-v1", "named-rule-v1", "named-items-v1", "patch-items-v1")
GATE_C = [
    "DIRECT_ESTABLISHED",
    "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA",
    "NO_DIRECT_IN_REVIEWED_SCOPE",
    "DISPUTED",
    "UNASSESSABLE",
    None,
]


def field_patch(**values):
    return {"fields": [{"field": f, "value": v} for f, v in values.items()]}


def live_first(packet):
    """The 19 Dec live case: gate C holds a gate D value; everything else is valid."""
    _, finding, _ = judge_setup(packet)
    return finding, dumped(finding) | {"proposed_gate_c": "UNRESOLVED"}


async def judge_run(packet, replies, metadata=FIELDS, first=None):
    arguments, finding, _ = judge_setup(packet)
    first = live_first(packet)[1] if first is None else first
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [first, *replies]})
    log = reask.StepReask()
    adapter = EvidenceJudgeModelAdapter(runner(provider, metadata), reask=log)
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    return adapter, result, provider, log


def test_the_selector_value_is_known_and_the_old_values_are_unchanged():
    assert step_recovery_note(FIELDS) == "patch-fields-v1"
    for value in OLD_SELECTORS:
        assert step_recovery_note({STEP_RECOVERY_KEY: value}) == value


def test_the_patchable_fields_are_exactly_the_answers_enum_fields():
    found = set(field_choices(JudgeFinding)) | set(field_choices(RebuttalCase))
    assert found == set(get_args(StepFieldName))
    assert list(field_choices(JudgeFinding)["proposed_gate_c"]) == GATE_C
    assert field_choices(RebuttalCase) == {"role": ("PROSECUTOR", "DEFENDER")}


# --- The live case ---


async def test_the_live_case_asks_only_for_gate_c_with_its_allowed_values(packet):
    finding, first = live_first(packet)
    adapter, result, provider, log = await judge_run(packet, [field_patch(proposed_gate_c=None)])
    assert len(provider.requests) == 2
    first_text, retry = texts(provider)
    instruction = first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    assert retry == (
        field_patch_instruction(instruction, "JUDGE_RUN", ("proposed_gate_c",))
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    note = retry.removeprefix(instruction)
    assert RECOVERY_INSTRUCTION not in note and STEP_FIELD_PATCH_HEAD in note
    assert "Rejected rule: " + SCHEMA_RULE + "." in note
    allowed = ", ".join(canonical_json(v) for v in GATE_C)
    assert "- proposed_gate_c: allowed values are " + allowed + "." in note
    assert "proposed_gate_d" not in note and '"UNRESOLVED"' not in note  # model text
    task, schema, context, _ = provider.requests[1]
    assert task == "phase7_judge" and schema == StepFieldPatchV1.model_json_schema()
    shown = context[-1]
    assert shown.label == "rejected_fields" and not shown.trusted_instruction
    assert json.loads(shown.text) == {"proposed_gate_c": "UNRESOLVED"}
    # The merged answer is attempt 1 except the named field.
    assert dumped(result) == first | {"proposed_gate_c": None}
    assert result == finding.model_copy(update={"proposed_gate_c": None})
    execution = adapter.execution_for(result)
    assert execution.recovery_fields == ("proposed_gate_c",)
    assert execution.recovery_field_patch == StepFieldPatchV1.model_validate(
        field_patch(proposed_gate_c=None)
    )
    assert execution.recovery_items is None and execution.recovery_patch is None
    assert execution.recovery_first_response == first
    assert execution.recovery_first_response_hash == adapter.audits[0].response_hash
    assert [(r.attempt, r.will_retry) for r in log.records] == [(1, True)]


async def test_a_valid_value_is_accepted(packet):
    finding, first = live_first(packet)
    _, result, _, _ = await judge_run(packet, [field_patch(proposed_gate_c="DIRECT_ESTABLISHED")])
    assert result == finding
    assert dumped(result) == first | {"proposed_gate_c": "DIRECT_ESTABLISHED"}


async def test_another_invalid_value_is_refused_after_one_retry(packet):
    with pytest.raises(Phase7ModelOutputError, match=STEP_FIELD_PATCH_REJECTED):
        await judge_run(packet, [field_patch(proposed_gate_c="UNRESOLVED")])


async def test_a_patch_adding_another_field_is_refused(packet):
    extra = field_patch(proposed_gate_c="DIRECT_ESTABLISHED", proposed_gate_d="UNRESOLVED")
    with pytest.raises(Phase7ModelOutputError, match=STEP_FIELD_PATCH_REJECTED):
        await judge_run(packet, [extra])
    with pytest.raises(Phase7ModelOutputError, match=STEP_FIELD_PATCH_REJECTED):
        await judge_run(packet, [field_patch(proposed_gate_d="UNRESOLVED")])


async def test_a_whole_answer_instead_of_a_patch_is_refused(packet):
    finding, _ = live_first(packet)
    with pytest.raises(Phase7ModelOutputError, match=STEP_FIELD_PATCH_REJECTED):
        await judge_run(packet, [dumped(finding)])


async def test_two_faulty_fields_are_asked_for_in_schema_order(packet):
    finding, first = live_first(packet)
    both = first | {"proposed_gate_d": "DIRECT_ESTABLISHED"}
    patch = field_patch(proposed_gate_c="DIRECT_ESTABLISHED", proposed_gate_d=None)
    adapter, result, provider, _ = await judge_run(packet, [patch], first=both)
    assert result == finding
    assert adapter.execution_for(result).recovery_fields == ("proposed_gate_c", "proposed_gate_d")
    assert json.loads(provider.requests[1][2][-1].text) == {
        "proposed_gate_c": "UNRESOLVED",
        "proposed_gate_d": "DIRECT_ESTABLISHED",
    }
    reversed_order = field_patch(proposed_gate_d=None, proposed_gate_c="DIRECT_ESTABLISHED")
    with pytest.raises(Phase7ModelOutputError, match=STEP_FIELD_PATCH_REJECTED):
        await judge_run(packet, [reversed_order], first=both)


# --- The guard ---


def _guard(packet):
    (argument, second), _, _ = judge_setup(packet)
    from novelty_harness.adjudication.reask_guard import judge_basis_ids

    return judge_guard(
        frozenset({argument.argument_id, second.argument_id}),
        judge_basis_ids(packet, argument.target_id),
    )


def test_the_guard_accepts_invalid_to_valid_and_refuses_everything_else(packet):
    guard = _guard(packet)
    _, first = live_first(packet)
    gate_c = {"proposed_gate_c": field_choices(JudgeFinding)["proposed_gate_c"]}
    for value in ("DIRECT_ESTABLISHED", None):
        keep_field_correction(guard, first, first | {"proposed_gate_c": value}, gate_c)
    # The task guard itself is not weakened: it still calls this a verdict change.
    with pytest.raises(StepVerdictChanged):
        facts = guard.facts(first)
        guard.keep(facts, guard.facts(first | {"proposed_gate_c": None}))
    refused = [
        first | {"proposed_gate_c": "UNRESOLVED"},  # still invalid
        first | {"proposed_gate_c": None, "proposed_gate_d": "UNRESOLVED"},  # another field
        first | {"proposed_gate_c": None, "reason": "another reason"},
        first | {"proposed_gate_c": None, "accepted_challenge_ids": []},
        {k: v for k, v in first.items() if k != "proposed_gate_c"},  # field dropped
    ]
    for merged in refused:
        with pytest.raises(StepVerdictChanged):
            keep_field_correction(guard, first, merged, gate_c)
    valid_first = first | {"proposed_gate_c": "DISPUTED"}  # valid to valid: a change
    with pytest.raises(StepVerdictChanged):
        keep_field_correction(
            guard, valid_first, first | {"proposed_gate_c": "DIRECT_ESTABLISHED"}, gate_c
        )


# --- Faults that are not field-level keep today's behaviour ---


def test_only_top_level_enum_faults_are_field_faults(packet):
    finding, first = live_first(packet)
    assert field_faults(JudgeFinding, first) == ("proposed_gate_c",)
    assert field_faults(JudgeFinding, dumped(finding)) is None  # valid
    assert field_faults(JudgeFinding, first | {"zz_extra": 1}) is None
    assert field_faults(JudgeFinding, first | {"reason": 5}) is None  # not an enum field
    missing = {k: v for k, v in dumped(finding).items() if k != "reason"}
    assert field_faults(JudgeFinding, missing) is None
    nested = dumped(finding) | {"counterfactual": {"removed_element": 5}}
    assert field_faults(JudgeFinding, nested) is None
    assert field_faults(JudgeFinding, ["not", "an", "object"]) is None


def test_more_than_three_faulty_fields_keep_the_whole_answer_retry():
    class Four(BaseModel):
        a: Literal["A", "Z"]
        b: Literal["B", "Z"]
        c: Literal["C", "Z"]
        d: Literal["D", "Z"]

    assert field_faults(Four, {"a": "x", "b": "x", "c": "x", "d": "D"}) == ("a", "b", "c")
    assert field_faults(Four, {"a": "x", "b": "x", "c": "x", "d": "x"}) is None


async def test_a_non_field_fault_keeps_the_named_whole_answer_retry(packet):
    finding, _ = live_first(packet)
    broken = dumped(finding) | {"zz_unknown_field": 1}
    adapter, result, provider, _ = await judge_run(packet, [], first=broken)
    assert result == finding
    retry = texts(provider)[1]
    assert RECOVERY_INSTRUCTION in retry and STEP_FIELD_PATCH_HEAD not in retry
    assert provider.requests[1][1] == JudgeFinding.model_json_schema()
    execution = adapter.execution_for(result)
    assert execution.recovery_fields is None and execution.recovery_field_patch is None


async def test_a_list_rule_still_gets_the_list_patch(packet):
    """patch-fields-v1 is a superset of patch-items-v1."""
    _, finding, bad = judge_setup(packet)
    patch = {"lists": [{"field": "phase6_basis_ids", "ids": list(finding.phase6_basis_ids)}]}
    adapter, result, provider, _ = await judge_run(packet, [patch], first=bad)
    assert result == finding
    assert STEP_PATCH_HEAD in texts(provider)[1]
    assert provider.requests[1][1] == StepListPatchV1.model_json_schema()
    assert adapter.execution_for(result).recovery_patch is not None


@pytest.mark.parametrize("selector", OLD_SELECTORS)
async def test_old_selectors_keep_the_whole_answer_retry_for_the_live_case(packet, selector):
    """Under every earlier value the live case's attempt 2 is the request it was before:
    the whole-answer retry (named, except under generic-v1), the answer schema, no
    rejected_fields block; and a whole answer that corrects gate C is still refused by
    the guard, as it was live."""
    arguments, finding, _ = judge_setup(packet)
    _, first = live_first(packet)
    provider = QueuedLLM(
        {"phase7_judge": dumped(finding)}, {"phase7_judge": [first, dumped(finding)]}
    )
    adapter = EvidenceJudgeModelAdapter(
        runner(provider, {STEP_RECOVERY_KEY: selector}), reask=reask.StepReask()
    )
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        await adapter.judge(
            packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
        )
    first_text, retry = texts(provider)
    instruction = first_text.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
    expected = instruction + RECOVERY_INSTRUCTION
    if selector != "generic-v1":
        expected += named_step_note(JUDGE_KEEP, SCHEMA_RULE)
    assert retry == expected + UNTRUSTED_CONTEXT_SUFFIX
    assert provider.requests[1][1] == JudgeFinding.model_json_schema()
    assert [b.label for b in provider.requests[1][2]] == [b.label for b in provider.requests[0][2]]
    # Accepted without a guard (reask off), the record carries no field patch.
    provider = QueuedLLM(
        {"phase7_judge": dumped(finding)}, {"phase7_judge": [first, dumped(finding)]}
    )
    adapter = EvidenceJudgeModelAdapter(runner(provider, {STEP_RECOVERY_KEY: selector}))
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    execution = adapter.execution_for(result)
    assert execution.recovery_fields is None and execution.recovery_first_response is None
    assert "recovery_fields" not in execution.model_dump(mode="json")


# --- The store ---


async def _stored_live(packet, value=None):
    adapter, result, _, _ = await judge_run(packet, [field_patch(proposed_gate_c=value)])
    config = invocation_configuration(adapter, "JUDGE_RUN", result)
    registration = make_phase7_artifact("review-run", "SEMANTIC_CONFIGURATION", config)
    execution = adapter.execution_for(result).model_copy(
        update={"configuration_id": registration.artifact_id}
    )
    return registration, execution, result


def _judge_check(registration, execution, result):
    document = {
        "finding": result.model_dump(mode="json"),
        "rubric_version": execution.prompt_version,
        "model_config_id": execution.model_config_id,
    }
    artifact = make_phase7_artifact(
        "review-run", "JUDGE_RUN", result, execution=execution
    ).model_copy(update={"document_json": canonical_json(document)})
    validate_semantic_execution(artifact, (registration,))


async def test_the_store_binds_the_field_patch(packet):
    registration, execution, result = await _stored_live(packet)
    _judge_check(registration, execution, result)
    other = StepFieldPatchV1.model_validate(field_patch(proposed_gate_c="DISPUTED"))
    with pytest.raises(ValueError, match="differs from its field patch"):
        _judge_check(
            registration, execution.model_copy(update={"recovery_field_patch": other}), result
        )
    # The approved text is bound to the named fields.
    with pytest.raises(ValueError, match="approved instruction/recovery"):
        _judge_check(
            registration,
            execution.model_copy(
                update={
                    "recovery_fields": ("proposed_gate_d",),
                    "recovery_field_patch": StepFieldPatchV1.model_validate(
                        field_patch(proposed_gate_d=None)
                    ),
                }
            ),
            result.model_copy(update={"proposed_gate_d": None}),
        )


async def test_a_field_patch_is_refused_under_another_selector(packet):
    _, execution, _ = await _stored_live(packet)
    for selector in OLD_SELECTORS:
        with pytest.raises(StepRecoveryItemsRejected, match="patch-fields configuration"):
            approved_invocation_texts(
                "instr",
                "JUDGE_RUN",
                {STEP_RECOVERY_KEY: selector},
                prompt_version=execution.prompt_version,
                fields=("proposed_gate_c",),
            )
    (text,) = approved_invocation_texts("instr", "JUDGE_RUN", FIELDS, fields=("proposed_gate_c",))
    assert text == (
        field_patch_instruction("instr", "JUDGE_RUN", ("proposed_gate_c",))
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    with pytest.raises(StepPatchMismatch):
        field_patch_instruction("instr", "JUDGE_RUN", ("reason",))


async def test_the_store_re_derives_the_merged_answer(packet):
    _, execution, result = await _stored_live(packet, "DIRECT_ESTABLISHED")
    artifact = make_phase7_artifact("review-run", "JUDGE_RUN", result, execution=execution)
    check_step_items_on_load(artifact, packet)

    def stored(update):
        record = SemanticExecutionRecord.model_validate(execution.model_dump(mode="json") | update)
        return make_phase7_artifact("review-run", "JUDGE_RUN", result, execution=record)

    _, first = live_first(packet)
    forged = first | {"reason": "a reason attempt 1 never gave"}
    with pytest.raises(Phase7AuthorityError, match="does not re-derive"):
        check_step_items_on_load(
            stored(
                {
                    "recovery_first_response": forged,
                    "recovery_first_response_hash": canonical_hash(forged),
                }
            ),
            packet,
        )
    valid_first = first | {"proposed_gate_c": "DISPUTED"}  # no fault: nothing to patch
    with pytest.raises(Phase7AuthorityError, match="names other fields"):
        check_step_items_on_load(
            stored(
                {
                    "recovery_first_response": valid_first,
                    "recovery_first_response_hash": canonical_hash(valid_first),
                }
            ),
            packet,
        )
    with pytest.raises(ValidationError, match="differs from its hash"):
        stored({"recovery_first_response": forged})
    with pytest.raises(ValidationError, match="needs attempt 1's answer"):
        stored({"recovery_first_response": None, "recovery_first_response_hash": None})
    with pytest.raises(ValidationError, match="needs its named fields"):
        stored({"recovery_fields": None})
    with pytest.raises(ValidationError, match="differs from its named fields"):
        stored({"recovery_fields": ["proposed_gate_d"]})


def test_absent_fields_keep_the_record_bytes_and_apply_is_mechanical():
    record = SemanticExecutionRecord(
        invocation_prompt_hash="h",
        prompt_version="v",
        prompt_hash="p",
        model_config_id="m",
        provider_name="x",
        execution_mode="SEMANTIC_RUNNER",
        request_hash="r",
        response_hash="s",
        proposal_hash="q",
    )
    dumped_record = record.model_dump(mode="json")
    assert "recovery_fields" not in dumped_record and "recovery_field_patch" not in dumped_record
    first = {"proposed_gate_c": "UNRESOLVED", "reason": "kept", "nested": {"a": [1]}}
    patch = StepFieldPatchV1.model_validate(field_patch(proposed_gate_c=None))
    merged = apply_field_patch(("proposed_gate_c",), first, patch)
    assert merged == {"proposed_gate_c": None, "reason": "kept", "nested": {"a": [1]}}
    assert first["proposed_gate_c"] == "UNRESOLVED"
    with pytest.raises(StepPatchMismatch):
        apply_field_patch(("proposed_gate_d",), first, patch)
    with pytest.raises(ValidationError, match="twice"):
        StepFieldPatchV1.model_validate(
            field_patch(proposed_gate_c=None) | {"fields": [{"field": "role", "value": None}] * 2}
        )


def test_the_patch_schema_carries_no_description():
    schema = json.dumps(StepFieldPatchV1.model_json_schema())
    assert "description" not in schema and "ADR" not in schema
