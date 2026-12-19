"""ADR-084: under named-items-v1 a rebuttal or judge attempt 2 also names the list
entries attempt 1's list rule refused, by position and packet IDs only."""

import pytest
from pydantic import ValidationError

from novelty_harness.adjudication.execution import validate_semantic_execution
from novelty_harness.adjudication.models import (
    SemanticExecutionRecord,
    StepRecoveryItemsRejected,
    StepRecoveryItemV1,
)
from novelty_harness.adjudication.prompts import (
    JUDGE_RUBRIC_VERSION,
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.roles import validate_rebuttal_case
from novelty_harness.adjudication.step_recovery import (
    ARGUMENT_RULE,
    BASIS_RULE,
    JUDGE_KEEP,
    REBUTTAL_KEEP,
    STEP_RECOVERY_KEY,
    allowed_citations,
    approved_invocation_texts,
    check_step_items,
    items_note,
    judge_items,
    named_step_note,
    packet_ids,
    rebuttal_items,
)
from novelty_harness.application.phase7_execution import invocation_configuration
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    RebuttalModelAdapter,
)
from novelty_harness.application.phase7_roles import make_phase7_artifact
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_roles import build_packet, valid_case
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup, rebuttal_case

ITEMS = {STEP_RECOVERY_KEY: "named-items-v1"}
RULE_ONLY = {STEP_RECOVERY_KEY: "named-rule-v1"}
PASSAGE_RULE = "Role passage ID is absent from its packet comparison"
CITATION_FIELDS = (
    "comparison_ids",
    "source_ids",
    "source_version_ids",
    "passage_ids",
    "graph_relation_ids",
)


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("phase7-step-items"))


def runner(provider, metadata):
    return SemanticRunner(provider, LLMCallConfig(metadata=dict(metadata)))


def texts(provider):
    return [request[2][0].text for request in provider.requests]


def target(packet):
    return rebuttal_case(packet).target_id


def comparison(packet):
    return rebuttal_case(packet).comparison_ids[0]


def foreign_passage(packet):
    """A packet passage the rebuttal's one comparison does not allow."""
    allowed = allowed_citations(packet, target(packet), "passage_ids", (comparison(packet),))
    return sorted(i for i in packet_ids(packet) if i.startswith("pass_") and i not in allowed)[0]


async def rebuttal_run(packet, first, metadata):
    good = dumped(rebuttal_case(packet))
    provider = QueuedLLM({"phase7_rebuttal": good}, {"phase7_rebuttal": [first]})
    adapter = RebuttalModelAdapter(runner(provider, metadata), reask=reask.StepReask())
    result = await adapter.propose(packet, ("p7dispute_step",), valid_case(packet))
    return adapter, result, provider


def bad_passages(packet):
    return dumped(rebuttal_case(packet)) | {
        "passage_ids": [foreign_passage(packet), "pass_model_written"]
    }


async def test_a_rebuttal_retry_names_the_refused_passages_and_the_allowed_set(packet):
    adapter, result, provider = await rebuttal_run(packet, bad_passages(packet), ITEMS)
    assert result.passage_ids == ()
    allowed = allowed_citations(packet, target(packet), "passage_ids", (comparison(packet),))
    items = (
        StepRecoveryItemV1(
            field="passage_ids",
            reason="NOT_ALLOWED",
            positions=(0, 1),
            named_ids=(foreign_passage(packet),),
            comparison_ids=(comparison(packet),),
            allowed_ids=allowed,
        ),
    )
    first, retry = texts(provider)
    assert retry == (
        first.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + named_step_note(REBUTTAL_KEEP, PASSAGE_RULE)
        + items_note(items)
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    assert "pass_model_written" not in retry
    assert "- passage_ids entries at positions 0, 1 are not allowed" in retry
    assert adapter.execution_for(result).recovery_items == items


async def test_named_rule_v1_keeps_its_bytes(packet):
    _, _, provider = await rebuttal_run(packet, bad_passages(packet), RULE_ONLY)
    first, retry = texts(provider)
    assert retry == (
        first.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + named_step_note(REBUTTAL_KEEP, PASSAGE_RULE)
        + UNTRUSTED_CONTEXT_SUFFIX
    )


def test_allowed_citations_mirror_the_rebuttal_validator(packet):
    """For every citation field and every packet ID, the validator accepts the ID
    exactly when allowed_citations lists it."""
    base = rebuttal_case(packet)
    for field in CITATION_FIELDS:
        allowed = set(allowed_citations(packet, target(packet), field, base.comparison_ids))
        for identity in sorted(packet_ids(packet)) + ["x_model_written"]:
            if field == "comparison_ids":
                case = base.model_copy(update={"comparison_ids": (identity,)})
            else:
                case = base.model_copy(update={field: (identity,)})
            try:
                validate_rebuttal_case(case, packet)
                accepted = True
            except ValueError:
                accepted = False
            assert accepted == (identity in allowed), (field, identity)


def test_rebuttal_items_per_rule(packet):
    t, cmp = target(packet), comparison(packet)
    data = dumped(rebuttal_case(packet))
    repeated = rebuttal_items(
        "Role citation IDs must be unique", data | {"comparison_ids": [cmp, cmp]}, packet, t
    )
    assert repeated == (
        StepRecoveryItemV1(field="comparison_ids", reason="REPEATED", positions=(1,)),
    )
    links = rebuttal_items(
        "Rebuttal links must be unique", data | {"argument_ids": ["a", "a", "a"]}, packet, t
    )
    assert links == (StepRecoveryItemV1(field="argument_ids", reason="REPEATED", positions=(1, 2)),)
    foreign = rebuttal_items(
        "Role comparison ID is absent from the packet target",
        data | {"comparison_ids": [cmp, "cls_model_written"]},
        packet,
        t,
    )
    assert foreign is not None and foreign[0].positions == (1,) and not foreign[0].named_ids
    assert foreign[0].allowed_ids == allowed_citations(packet, t, "comparison_ids", ())
    # Not a list rule, or an answer that cannot be read plainly: no items.
    assert rebuttal_items("Rebuttal must name a dispute and an argument", data, packet, t) is None
    assert rebuttal_items(PASSAGE_RULE, data | {"passage_ids": [1]}, packet, t) is None
    assert rebuttal_items(PASSAGE_RULE, [], packet, t) is None


def test_judge_items_name_arguments_by_position_only(packet):
    arguments, finding, bad = judge_setup(packet)
    supplied = frozenset(a.argument_id for a in arguments)
    t = arguments[0].target_id
    basis = judge_items(BASIS_RULE, bad, packet, t, supplied)
    assert basis == (
        StepRecoveryItemV1(
            field="phase6_basis_ids",
            reason="NOT_HELD",
            positions=(len(bad["phase6_basis_ids"]) - 1,),
        ),
    )
    first_arg = arguments[0].argument_id
    data = dumped(finding) | {
        "accepted_challenge_ids": [first_arg, "p7arg_model_written", first_arg],
        "rejected_challenge_ids": [first_arg],
    }
    named = judge_items(ARGUMENT_RULE, data, packet, t, supplied)
    assert named == (
        StepRecoveryItemV1(field="accepted_challenge_ids", reason="NOT_SUPPLIED", positions=(1,)),
        StepRecoveryItemV1(field="accepted_challenge_ids", reason="REPEATED", positions=(2,)),
        StepRecoveryItemV1(field="accepted_challenge_ids", reason="IN_TWO_GROUPS", positions=(0,)),
        StepRecoveryItemV1(field="rejected_challenge_ids", reason="IN_TWO_GROUPS", positions=(0,)),
    )
    assert "p7arg" not in items_note(named)


async def test_a_judge_retry_names_the_unheld_basis_entry(packet):
    arguments, finding, bad = judge_setup(packet)
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [bad]})
    adapter = EvidenceJudgeModelAdapter(runner(provider, ITEMS), reask=reask.StepReask())
    result = await adapter.judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    assert result == finding
    first, retry = texts(provider)
    items = adapter.execution_for(result).recovery_items
    assert items is not None and items[0].reason == "NOT_HELD"
    assert retry == (
        first.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + named_step_note(JUDGE_KEEP, BASIS_RULE)
        + items_note(items)
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    assert "cls_absent" not in retry


def stored(adapter, proposal, kind):
    config = invocation_configuration(adapter, kind, proposal)
    registration = make_phase7_artifact("review-run", "SEMANTIC_CONFIGURATION", config)
    execution = adapter.execution_for(proposal).model_copy(
        update={"configuration_id": registration.artifact_id}
    )
    return registration, execution


def check(registration, execution, proposal, kind="REBUTTAL"):
    artifact = make_phase7_artifact("review-run", kind, proposal, execution=execution)
    validate_semantic_execution(artifact, (registration,))


async def test_the_store_binds_the_items_to_the_instruction(packet):
    adapter, proposal, _ = await rebuttal_run(packet, bad_passages(packet), ITEMS)
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    check(registration, execution, proposal)
    (item,) = execution.recovery_items
    changed = item.model_copy(update={"positions": (0,)})
    with pytest.raises(ValueError, match="approved instruction/recovery"):
        check(registration, execution.model_copy(update={"recovery_items": (changed,)}), proposal)
    with pytest.raises(ValueError, match="approved instruction/recovery"):
        check(registration, execution.model_copy(update={"recovery_items": None}), proposal)
    # Items under a configuration that does not select them are refused.
    plain, plain_proposal, _ = await rebuttal_run(packet, bad_passages(packet), RULE_ONLY)
    plain_registration, plain_execution = stored(plain, plain_proposal, "REBUTTAL")
    check(plain_registration, plain_execution, plain_proposal)
    with pytest.raises(StepRecoveryItemsRejected, match="named-items configuration"):
        check(
            plain_registration,
            plain_execution.model_copy(update={"recovery_items": (item,)}),
            plain_proposal,
        )


def test_items_absent_keep_the_record_bytes(packet):
    record = SemanticExecutionRecord(
        invocation_prompt_hash="h",
        prompt_version="v",
        prompt_hash="p",
        model_config_id="m",
        provider_name="n",
        execution_mode="SEMANTIC_RUNNER",
        request_hash="r",
        response_hash="s",
        proposal_hash="q",
    )
    assert "recovery_items" not in record.model_dump(mode="json")


def test_the_store_checks_items_against_the_packet(packet):
    t, cmp = target(packet), comparison(packet)
    allowed = allowed_citations(packet, t, "passage_ids", (cmp,))
    good = StepRecoveryItemV1(
        field="passage_ids",
        reason="NOT_ALLOWED",
        positions=(0,),
        named_ids=(foreign_passage(packet),),
        comparison_ids=(cmp,),
        allowed_ids=allowed,
    )
    check_step_items("REBUTTAL", (good,), packet, t)
    for forged, message in (
        (good.model_copy(update={"allowed_ids": ()}), "allowed set"),
        (good.model_copy(update={"named_ids": ("pass_model_written",)}), "foreign ID"),
        (good.model_copy(update={"comparison_ids": ("cls_elsewhere",)}), "comparisons"),
    ):
        with pytest.raises(StepRecoveryItemsRejected, match=message):
            check_step_items("REBUTTAL", (forged,), packet, t)
    with pytest.raises(StepRecoveryItemsRejected, match="field differs"):
        check_step_items("JUDGE_RUN", (good,), packet, t)
    with pytest.raises(StepRecoveryItemsRejected, match="repeat a list"):
        check_step_items("REBUTTAL", (good, good), packet, t)
    held = StepRecoveryItemV1(
        field="phase6_basis_ids", reason="NOT_HELD", positions=(0,), named_ids=(cmp,)
    )
    with pytest.raises(StepRecoveryItemsRejected, match="held ID"):
        check_step_items("JUDGE_RUN", (held,), packet, t)
    with pytest.raises(StepRecoveryItemsRejected, match="empty"):
        check_step_items("REBUTTAL", (), packet, t)


@pytest.mark.parametrize(
    "fields",
    [
        {"field": "passage_ids", "reason": "NOT_HELD"},
        {"field": "passage_ids", "reason": "NOT_ALLOWED"},  # no allowed set
        {"field": "phase6_basis_ids", "reason": "NOT_HELD", "allowed_ids": ()},
        {"field": "argument_ids", "reason": "REPEATED", "named_ids": ("x",)},
        {"field": "passage_ids", "reason": "REPEATED", "positions": (2, 1)},
        {"field": "uncertain_challenge_ids", "reason": "IN_TWO_GROUPS"},
        {
            "field": "passage_ids",
            "reason": "NOT_ALLOWED",
            "allowed_ids": ("a",),
            "named_ids": ("a",),
            "comparison_ids": ("c",),
        },
        {
            "field": "comparison_ids",
            "reason": "NOT_ALLOWED",
            "allowed_ids": (),
            "comparison_ids": ("c",),
        },
    ],
)
def test_inconsistent_items_are_refused(fields):
    with pytest.raises(ValidationError, match="Step recovery item|Only a|names no IDs|refused ID"):
        StepRecoveryItemV1(**({"positions": (0,)} | fields))


def test_the_approved_items_text_needs_the_items_selector():
    item = StepRecoveryItemV1(field="argument_ids", reason="REPEATED", positions=(1,))
    approved = approved_invocation_texts("I", "REBUTTAL", ITEMS, (item,))
    assert all(text.endswith(items_note((item,)) + UNTRUSTED_CONTEXT_SUFFIX) for text in approved)
    assert len(approved) == 1  # only the rule the items answer
    for kind, metadata in (("REBUTTAL", RULE_ONLY), ("PROSECUTION_CASE", ITEMS)):
        with pytest.raises(StepRecoveryItemsRejected):
            approved_invocation_texts("I", kind, metadata, (item,))


def test_stored_items_must_answer_one_rule_of_the_kind():
    repeat = StepRecoveryItemV1(field="argument_ids", reason="REPEATED", positions=(1,))
    cited = StepRecoveryItemV1(field="comparison_ids", reason="REPEATED", positions=(1,))
    basis = StepRecoveryItemV1(field="phase6_basis_ids", reason="NOT_HELD", positions=(0,))
    for items, kind in (((repeat, cited), "REBUTTAL"), ((basis,), "REBUTTAL")):
        with pytest.raises(StepRecoveryItemsRejected, match="rule"):
            approved_invocation_texts("I", kind, ITEMS, items)
    (text,) = approved_invocation_texts("I", "REBUTTAL", ITEMS, (repeat,))
    assert "Rejected rule: Rebuttal links must be unique." in text
    with pytest.raises(ValidationError):
        SemanticExecutionRecord(
            invocation_prompt_hash="h",
            prompt_version="v",
            prompt_hash="p",
            model_config_id="m",
            provider_name="n",
            execution_mode="SEMANTIC_RUNNER",
            request_hash="r",
            response_hash="s",
            proposal_hash="q",
            recovery_items=(),
        )


def test_the_closing_line_permits_what_the_items_ask(packet):
    twice = StepRecoveryItemV1(
        field="accepted_challenge_ids", reason="IN_TWO_GROUPS", positions=(0,)
    )
    assert "named above and uncertain_challenge_ids." in items_note((twice,))
    t = target(packet)
    foreign = rebuttal_items(
        "Role comparison ID is absent from the packet target",
        dumped(rebuttal_case(packet)) | {"comparison_ids": ["cls_model_written"]},
        packet,
        t,
    )
    assert foreign is not None
    assert "graph relation list that must change to match" in items_note(foreign)


def test_items_for_an_answer_about_another_target_are_not_derived(packet):
    data = dumped(rebuttal_case(packet)) | {"target_id": "mcu_status", "passage_ids": ["x"]}
    assert rebuttal_items(PASSAGE_RULE, data, packet, target(packet)) is None


def test_an_argument_in_accepted_and_uncertain_moves_only_from_accepted(packet):
    arguments, finding, _ = judge_setup(packet)
    first_arg = arguments[0].argument_id
    data = dumped(finding) | {
        "accepted_challenge_ids": [first_arg],
        "uncertain_challenge_ids": [first_arg],
    }
    supplied = frozenset(a.argument_id for a in arguments)
    assert judge_items(ARGUMENT_RULE, data, packet, arguments[0].target_id, supplied) == (
        StepRecoveryItemV1(field="accepted_challenge_ids", reason="IN_TWO_GROUPS", positions=(0,)),
    )


def test_repeats_are_named_in_the_validator_order(packet):
    cmp = comparison(packet)
    data = dumped(rebuttal_case(packet)) | {
        "comparison_ids": [cmp, cmp],
        "passage_ids": ["a", "a"],
        "graph_relation_ids": ["b", "b"],
    }
    items = rebuttal_items("Role citation IDs must be unique", data, packet, target(packet))
    assert [item.field for item in items] == [
        "comparison_ids",
        "graph_relation_ids",
        "passage_ids",
    ]


def test_allowed_citations_mirror_the_validator_under_all_target_comparisons(packet):
    base = rebuttal_case(packet)
    every = allowed_citations(packet, target(packet), "comparison_ids", ())
    assert len(every) > 1
    relations = allowed_citations(packet, target(packet), "graph_relation_ids", every)
    assert relations  # a non-empty relation set is exercised
    for field in CITATION_FIELDS[1:]:
        allowed = set(allowed_citations(packet, target(packet), field, every))
        for identity in sorted(packet_ids(packet)):
            case = base.model_copy(update={"comparison_ids": every, field: (identity,)})
            try:
                validate_rebuttal_case(case, packet)
                accepted = True
            except ValueError:
                accepted = False
            assert accepted == (identity in allowed), (field, identity)


def test_a_non_packet_comparison_is_never_printed(packet):
    data = dumped(rebuttal_case(packet)) | {
        "comparison_ids": ["cls_model_written"],
        "passage_ids": ["x"],
    }
    assert rebuttal_items(PASSAGE_RULE, data, packet, target(packet)) is None


async def test_the_store_wrapper_refuses_forged_items(packet):
    """Mac review 19 Dec: a stored artifact whose items were forged (an allowed set the
    packet does not give) is refused by the store's record and freeze check."""
    from novelty_harness.evidence.graph.phase7_store import (
        Phase7AuthorityError,
        _check_step_items,  # pyright: ignore[reportPrivateUsage]
    )

    adapter, proposal, _ = await rebuttal_run(packet, bad_passages(packet), ITEMS)
    registration, execution = stored(adapter, proposal, "REBUTTAL")
    artifact = make_phase7_artifact("review-run", "REBUTTAL", proposal, execution=execution)
    _check_step_items(artifact, packet)
    (item,) = execution.recovery_items
    forged = execution.model_copy(
        update={"recovery_items": (item.model_copy(update={"allowed_ids": ("pass_forged",)}),)}
    )
    forged_artifact = make_phase7_artifact("review-run", "REBUTTAL", proposal, execution=forged)
    with pytest.raises(Phase7AuthorityError, match="allowed set"):
        _check_step_items(forged_artifact, packet)
    assert registration is not None


class _UnexpectedNamingFault(Exception):
    """An exception type the naming code is not written to raise."""


@pytest.mark.parametrize(
    "fault",
    [
        TypeError("unexpected shape"),
        RecursionError("deep"),
        ZeroDivisionError("odd"),
        _UnexpectedNamingFault("never planned for"),
    ],
)
async def test_a_fault_while_naming_entries_falls_back_to_the_rule_note(packet, monkeypatch, fault):
    """Mac review 19 Dec: naming entries is optional; a fault in it, of any Exception
    type (review fixes 19 Dec: not only the five planned types), never ends the step."""
    import novelty_harness.application.phase7_model_adapter as adapter_module

    def broken(*_args: object, **_kwargs: object) -> None:
        raise fault

    monkeypatch.setattr(adapter_module, "rebuttal_items", broken)
    adapter, result, provider = await rebuttal_run(packet, bad_passages(packet), ITEMS)
    first, retry = texts(provider)
    assert retry == (
        first.removesuffix(UNTRUSTED_CONTEXT_SUFFIX)
        + RECOVERY_INSTRUCTION
        + named_step_note(REBUTTAL_KEEP, PASSAGE_RULE)
        + UNTRUSTED_CONTEXT_SUFFIX
    )
    assert adapter.execution_for(result).recovery_items is None


def test_one_definition_of_the_judge_basis(packet):
    from novelty_harness.adjudication.reask_guard import judge_basis_ids
    from novelty_harness.adjudication.step_recovery import judge_basis

    for profile in packet.target_profiles:
        assert judge_basis(packet, profile.target_id) == judge_basis_ids(packet, profile.target_id)


async def test_a_base_exception_while_naming_entries_is_not_swallowed(
    packet, monkeypatch: pytest.MonkeyPatch
):
    """Review fixes 19 Dec: the fall-back catches Exception, not BaseException, so a
    cancellation or interrupt raised inside the naming code still propagates."""
    import novelty_harness.application.phase7_model_adapter as adapter_module

    def interrupted(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(adapter_module, "rebuttal_items", interrupted)
    with pytest.raises(KeyboardInterrupt):
        await rebuttal_run(packet, bad_passages(packet), ITEMS)
