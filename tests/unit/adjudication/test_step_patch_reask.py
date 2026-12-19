"""ADR-089: under patch-items-v1 a rebuttal or judge retry for a list rule asks only for
the corrected lists; the application writes them into attempt 1's answer."""

import json

import pytest
from pydantic import ValidationError

from novelty_harness.adjudication.execution import validate_semantic_execution
from novelty_harness.adjudication.models import (
    SemanticExecutionRecord,
    StepListPatchV1,
    StepRecoveryItemsRejected,
    StepRecoveryItemV1,
)
from novelty_harness.adjudication.prompts import (
    JUDGE_RUBRIC_VERSION,
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.step_recovery import (
    _CITATION_ORDER as CITATION_ORDER,  # pyright: ignore[reportPrivateUsage]
)
from novelty_harness.adjudication.step_recovery import (
    ARGUMENT_RULE,
    BASIS_RULE,
    STEP_PATCH_HEAD,
    STEP_RECOVERY_KEY,
    StepPatchMismatch,
    allowed_citations,
    apply_step_patch,
    approved_invocation_texts,
    check_step_patch,
    packet_ids,
    patch_fields,
    patch_instruction,
    step_recovery_note,
)
from novelty_harness.application.phase7_execution import invocation_configuration
from novelty_harness.application.phase7_model_adapter import (
    STEP_PATCH_REJECTED,
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
)
from novelty_harness.application.phase7_roles import make_phase7_artifact
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.tracing.hashing import canonical_json
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_step_named_items import (
    ITEMS,
    PASSAGE_RULE,
    bad_passages,
    check,
    foreign_passage,
    rebuttal_run,
    runner,
    stored,
    texts,
)
from tests.unit.adjudication.test_step_named_items import (
    packet as packet,  # noqa: F401  (module fixture)
)
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup, rebuttal_case

PATCH = {STEP_RECOVERY_KEY: "patch-items-v1"}


def rebuttal_patch(ids=()):
    return {"lists": [{"field": "passage_ids", "ids": list(ids)}]}


async def patched_rebuttal(packet, patch_reply, first=None):
    """Attempt 1 (default: cites a refused passage); attempt 2 answers ``patch_reply``."""
    good = dumped(rebuttal_case(packet))
    first = bad_passages(packet) if first is None else first
    provider = QueuedLLM({"phase7_rebuttal": good}, {"phase7_rebuttal": [first, patch_reply]})
    from novelty_harness.application.phase7_model_adapter import RebuttalModelAdapter
    from tests.unit.adjudication.test_roles import valid_case

    log = reask.StepReask()
    adapter = RebuttalModelAdapter(runner(provider, PATCH), reask=log)
    result = await adapter.propose(packet, ("p7dispute_step",), valid_case(packet))
    return adapter, result, provider, log


def test_the_selector_value_is_known():
    assert step_recovery_note(PATCH) == "patch-items-v1"


async def test_a_rebuttal_patch_empties_only_the_named_list(packet):
    adapter, result, provider, _ = await patched_rebuttal(packet, rebuttal_patch())
    first_answer = bad_passages(packet)
    # Every field but the patched list is attempt 1's, byte for byte.
    assert dumped(result) == first_answer | {"passage_ids": []}
    first, retry = texts(provider)
    execution = adapter.execution_for(result)
    items = execution.recovery_items
    assert items is not None and execution.recovery_patch == StepListPatchV1.model_validate(
        rebuttal_patch()
    )
    assert retry == (
        patch_instruction(first.removesuffix(UNTRUSTED_CONTEXT_SUFFIX), PASSAGE_RULE, items)
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    assert RECOVERY_INSTRUCTION not in retry and STEP_PATCH_HEAD in retry
    assert "pass_model_written" not in retry  # model text only in the untrusted block
    # The patch request asks for the patch schema and shows the list as written.
    task, schema, context, _ = provider.requests[1]
    assert task == "phase7_rebuttal" and schema == StepListPatchV1.model_json_schema()
    shown = context[-1]
    assert shown.label == "rejected_lists" and not shown.trusted_instruction
    assert json.loads(shown.text) == {"passage_ids": first_answer["passage_ids"]}


async def test_a_patch_keeping_a_refused_passage_ends_the_step(packet):
    with pytest.raises(Phase7ModelOutputError, match="packet membership"):
        await patched_rebuttal(packet, rebuttal_patch([foreign_passage(packet)]))


async def test_a_whole_answer_instead_of_a_patch_is_refused(packet):
    with pytest.raises(Phase7ModelOutputError, match=STEP_PATCH_REJECTED):
        await patched_rebuttal(packet, dumped(rebuttal_case(packet)))


async def test_a_patch_of_another_list_is_refused(packet):
    other = {"lists": [{"field": "source_ids", "ids": []}]}
    with pytest.raises(Phase7ModelOutputError, match=STEP_PATCH_REJECTED):
        await patched_rebuttal(packet, other)


async def test_a_judge_patch_removes_the_unheld_basis_entry(packet):
    arguments, finding, bad = judge_setup(packet)
    patch = {"lists": [{"field": "phase6_basis_ids", "ids": list(finding.phase6_basis_ids)}]}
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [bad, patch]})
    adapter = EvidenceJudgeModelAdapter(runner(provider, PATCH), reask=reask.StepReask())
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    assert result == finding
    items = adapter.execution_for(result).recovery_items
    assert items is not None and items[0].reason == "NOT_HELD"
    assert "cls_absent" not in texts(provider)[1]


async def test_a_judge_patch_cannot_drop_a_held_basis_id(packet):
    """The judge guard still pins the held basis IDs: removing one ends the step."""
    arguments, finding, bad = judge_setup(packet)
    patch = {"lists": [{"field": "phase6_basis_ids", "ids": []}]}
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [bad, patch]})
    adapter = EvidenceJudgeModelAdapter(runner(provider, PATCH), reask=reask.StepReask())
    with pytest.raises(Phase7ModelOutputError):
        await adapter.judge(
            packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
        )


async def test_a_rule_without_items_keeps_the_named_whole_answer_retry(packet):
    """A schema fault names no items, so patch-items-v1 falls back to the named retry."""
    _, finding, _ = judge_setup(packet)
    broken = dumped(finding) | {"zz_unknown_field": 1}
    arguments, _, _ = judge_setup(packet)
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [broken]})
    adapter = EvidenceJudgeModelAdapter(runner(provider, PATCH), reask=reask.StepReask())
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    assert result == finding
    assert RECOVERY_INSTRUCTION in texts(provider)[1]
    execution = adapter.execution_for(result)
    assert execution.recovery_items is None and execution.recovery_patch is None


async def test_the_store_binds_the_patch(packet):
    adapter, proposal, _, _ = await patched_rebuttal(packet, rebuttal_patch())
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    check(registration, execution, proposal)
    with pytest.raises(ValueError, match="list patch differs"):
        check(registration, execution.model_copy(update={"recovery_patch": None}), proposal)
    wrong = StepListPatchV1.model_validate({"lists": [{"field": "source_ids", "ids": []}]})
    with pytest.raises(StepPatchMismatch):
        check(registration, execution.model_copy(update={"recovery_patch": wrong}), proposal)
    # Under named-items-v1 the same items admit only the ADR-084 text, never a patch.
    named, named_proposal, _ = await rebuttal_run(packet, bad_passages(packet), ITEMS)
    named_registration, named_execution = stored(named, named_proposal, "REBUTTAL")
    with pytest.raises(ValueError, match="list patch differs"):
        check(
            named_registration,
            named_execution.model_copy(
                update={"recovery_patch": StepListPatchV1.model_validate(rebuttal_patch())}
            ),
            named_proposal,
        )


def test_a_patch_needs_items_and_absent_keeps_the_record_bytes():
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
    assert "recovery_patch" not in record.model_dump(mode="json")
    with pytest.raises(ValidationError, match="needs its recovery items"):
        SemanticExecutionRecord.model_validate(
            record.model_dump(mode="json") | {"recovery_patch": rebuttal_patch()}
        )


def test_patch_fields_follow_the_items():
    passage = StepRecoveryItemV1(
        field="passage_ids",
        reason="NOT_ALLOWED",
        positions=(0,),
        comparison_ids=("cls_a",),
        allowed_ids=(),
    )
    assert patch_fields((passage,)) == ("passage_ids",)
    comparisons = StepRecoveryItemV1(
        field="comparison_ids", reason="NOT_ALLOWED", positions=(1,), allowed_ids=("cls_a",)
    )
    assert patch_fields((comparisons,)) == (
        "comparison_ids",
        "graph_relation_ids",
        "source_ids",
        "source_version_ids",
        "passage_ids",
    )
    two = StepRecoveryItemV1(field="accepted_challenge_ids", reason="IN_TWO_GROUPS", positions=(0,))
    assert patch_fields((two,)) == ("accepted_challenge_ids", "uncertain_challenge_ids")


def test_apply_writes_only_the_asked_lists_and_checks_them():
    item = StepRecoveryItemV1(field="phase6_basis_ids", reason="NOT_HELD", positions=(1,))
    first = {"phase6_basis_ids": ["cls_a", "x"], "reason": "kept", "nested": {"a": [1]}}
    patch = StepListPatchV1.model_validate(
        {"lists": [{"field": "phase6_basis_ids", "ids": ["cls_a"]}]}
    )
    merged = apply_step_patch((item,), first, patch)
    assert merged == {"phase6_basis_ids": ["cls_a"], "reason": "kept", "nested": {"a": [1]}}
    assert first["phase6_basis_ids"] == ["cls_a", "x"]  # the first answer is not changed
    with pytest.raises(StepPatchMismatch):
        apply_step_patch((item,), {"phase6_basis_ids": "not a list"}, patch)
    with pytest.raises(StepPatchMismatch):
        check_step_patch(
            (item,),
            StepListPatchV1.model_validate({"lists": [{"field": "source_ids", "ids": []}]}),
        )
    with pytest.raises(ValidationError, match="twice"):
        StepListPatchV1.model_validate(
            {"lists": [{"field": "source_ids", "ids": []}, {"field": "source_ids", "ids": []}]}
        )


def test_the_approved_text_is_the_patch_text_only_under_the_patch_selector(packet):
    item = StepRecoveryItemV1(field="phase6_basis_ids", reason="NOT_HELD", positions=(0,))
    (text,) = approved_invocation_texts("instr", "JUDGE_RUN", PATCH, (item,))
    assert text == patch_instruction("instr", BASIS_RULE, (item,)) + UNTRUSTED_CONTEXT_SUFFIX
    (named,) = approved_invocation_texts("instr", "JUDGE_RUN", ITEMS, (item,))
    assert named != text and RECOVERY_INSTRUCTION in named
    with pytest.raises(StepRecoveryItemsRejected):
        patch_instruction("instr", ARGUMENT_RULE, (item,))


async def judge_patch(packet, first, patch):
    arguments, finding, _ = judge_setup(packet)
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [first, patch]})
    adapter = EvidenceJudgeModelAdapter(runner(provider, PATCH), reask=reask.StepReask())
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    return adapter, result, provider


def lists(**fields):
    return {"lists": [{"field": f, "ids": list(v)} for f, v in fields.items()]}


async def test_a_judge_patch_moves_an_argument_in_two_groups_to_uncertain(packet):
    (argument, _), finding, _ = judge_setup(packet)
    aid = argument.argument_id
    first = dumped(finding) | {"rejected_challenge_ids": [aid]}  # accepted and rejected
    patch = lists(
        accepted_challenge_ids=[], rejected_challenge_ids=[], uncertain_challenge_ids=[aid]
    )
    adapter, result, provider = await judge_patch(packet, first, patch)
    assert result.uncertain_challenge_ids == (aid,) and result.accepted_challenge_ids == ()
    items = adapter.execution_for(result).recovery_items
    assert items is not None and {i.reason for i in items} == {"IN_TWO_GROUPS"}
    assert aid not in texts(provider)[1]  # argument IDs are model text: never named


async def test_a_judge_patch_cannot_settle_a_two_group_argument_as_rejected(packet):
    (argument, _), finding, _ = judge_setup(packet)
    aid = argument.argument_id
    first = dumped(finding) | {"rejected_challenge_ids": [aid]}
    patch = lists(
        accepted_challenge_ids=[], rejected_challenge_ids=[aid], uncertain_challenge_ids=[]
    )
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        await judge_patch(packet, first, patch)


async def test_a_judge_patch_removes_an_unsupplied_argument(packet):
    (argument, _), finding, _ = judge_setup(packet)
    first = dumped(finding) | {"accepted_challenge_ids": [argument.argument_id, "p7arg_ghost"]}
    patch = lists(accepted_challenge_ids=[argument.argument_id])
    _, result, _ = await judge_patch(packet, first, patch)
    assert result == finding


async def test_a_refused_comparison_asks_for_every_citation_list_in_order(packet):
    case = rebuttal_case(packet)
    allowed = allowed_citations(packet, case.target_id, "comparison_ids", ())
    foreign = sorted(i for i in packet_ids(packet) if i.startswith("cls_") and i not in allowed)[0]
    first = dumped(case) | {"comparison_ids": [*case.comparison_ids, foreign]}
    good = dumped(case)
    patch = lists(**{f: good.get(f, []) for f in CITATION_ORDER})
    adapter, result, provider, _ = await patched_rebuttal(packet, patch, first=first)
    assert result == case
    assert tuple(e.field for e in adapter.execution_for(result).recovery_patch.lists) == (
        CITATION_ORDER
    )
    assert json.loads(provider.requests[1][2][-1].text)["comparison_ids"] == first["comparison_ids"]


async def test_a_repeated_dispute_is_patched(packet):
    case = rebuttal_case(packet)
    first = dumped(case) | {"dispute_ids": ["p7dispute_step", "p7dispute_step"]}
    _, result, _, _ = await patched_rebuttal(
        packet, lists(dispute_ids=["p7dispute_step"]), first=first
    )
    assert result == case


async def test_the_store_binds_the_proposal_to_the_patch(packet):
    adapter, proposal, _, _ = await patched_rebuttal(packet, rebuttal_patch())
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    other = StepListPatchV1.model_validate(rebuttal_patch(["pass_other"]))
    with pytest.raises(ValueError, match="differs from its list patch"):
        check(registration, execution.model_copy(update={"recovery_patch": other}), proposal)


def test_the_patch_schema_carries_no_description():
    schema = json.dumps(StepListPatchV1.model_json_schema())
    assert "description" not in schema and "ADR" not in schema


async def test_the_store_binds_a_judge_patch(packet):
    (argument, _), finding, _ = judge_setup(packet)
    aid = argument.argument_id
    first = dumped(finding) | {"rejected_challenge_ids": [aid]}
    patch = lists(
        accepted_challenge_ids=[], rejected_challenge_ids=[], uncertain_challenge_ids=[aid]
    )
    adapter, result, _ = await judge_patch(packet, first, patch)
    config = invocation_configuration(adapter, "JUDGE_RUN", result)
    registration = make_phase7_artifact("review-run", "SEMANTIC_CONFIGURATION", config)
    execution = adapter.execution_for(result).model_copy(
        update={"configuration_id": registration.artifact_id}
    )
    document = {
        "finding": result.model_dump(mode="json"),
        "rubric_version": execution.prompt_version,
        "model_config_id": execution.model_config_id,
    }

    def judge_check(stored_execution):
        # A JUDGE_RUN artifact stores {finding, rubric_version, model_config_id}.
        artifact = make_phase7_artifact(
            "review-run", "JUDGE_RUN", result, execution=stored_execution
        ).model_copy(update={"document_json": canonical_json(document)})
        validate_semantic_execution(artifact, (registration,))

    judge_check(execution)
    other = StepListPatchV1.model_validate(
        lists(accepted_challenge_ids=[], rejected_challenge_ids=[aid], uncertain_challenge_ids=[])
    )
    with pytest.raises(ValueError, match="differs from its list patch"):
        judge_check(execution.model_copy(update={"recovery_patch": other}))
