"""ADR-087 (option P): under the ``patch-v1`` selector, attempt 2 of a stated-rules batch
method rejected by the role passage rule asks only for the corrected passage_ids lists
of the named findings. The application applies them to the stored attempt-1 answer,
judges the applied answer as any attempt 2, and the batch store re-derives it."""

import json

import pytest

from novelty_harness.adjudication import batch_prompts
from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION
from novelty_harness.adjudication.repository import Phase7AuthorityError
from tests.contract.test_phase7_batch_named_retry import (
    NAMED_V4,
    _attempt_rows,
    _v5,
    instruction,
    two_attempts,
)
from tests.contract.test_phase7_batch_step_reask import fabricated
from tests.unit.adjudication.test_roles import valid_case
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world

PATCH_V4 = NAMED_V4 | {"batch_recovery_note": "patch-v1"}


def _index(world, items):
    target = valid_case(world[2]).target_id
    return next(i for i, item in enumerate(items) if item["target_id"] == target)


def _patch(world, *, passage_ids=(), entries=None):
    """Attempt 2's answer: a patch replacing the whole generated value."""

    def apply(value):
        index = _index(world, value["items"])
        value.clear()
        value["patches"] = (
            entries(index)
            if entries is not None
            else [{"item_index": index, "finding_index": 0, "passage_ids": list(passage_ids)}]
        )

    return apply


async def _patched(world, tmp_path, second, *, record=True):
    result, t, log, config = await two_attempts(
        world, tmp_path, second, metadata=PATCH_V4, first_case=_v5(fabricated(world))
    )
    if record:
        world[0].record_role_batch_outcome(world[1].run_id, result.outcome)
    return result, t, log, config


def _outcome_rows(world):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from novelty_harness.evidence.graph.phase7_batch_models import (
        RoleBatchAttemptRow,
        RoleBatchOutcomeRow,
    )

    with Session(world[0].engine) as session:
        numbers = {
            row.invocation_id: row.attempt_number
            for row in session.scalars(select(RoleBatchAttemptRow))
        }
        return {
            numbers[row.invocation_id]: json.loads(row.document_json)
            for row in session.scalars(select(RoleBatchOutcomeRow))
        }


@pytest.mark.asyncio
async def test_patch_is_applied_to_the_stored_answer_and_accepted(world, tmp_path):
    result, t, log, config = await _patched(world, tmp_path, _patch(world))
    assert config.prompt_version == "p7-batch-prosecution-v4"
    assert log.records[0].message == batch_prompts.PASSAGE_RULE
    assert result.outcome.status == "ACCEPTED"
    rows = _outcome_rows(world)
    first, second = rows[1]["response"], rows[2]
    # The observed wire response is the patch; the applied answer sits beside it.
    assert set(second["response"]) == {"patches"}
    applied = second["applied_response"]
    index = _index(world, first["items"])
    assert applied["items"][index]["challenges"][0]["passage_ids"] == []
    applied["items"][index]["challenges"][0]["passage_ids"] = ["pass_fabricated"]
    assert applied == first  # nothing else moved
    assert "applied_response" not in rows[1]
    # The request asked for the patch schema and showed the named finding.
    body = t.seen[1]["body"]
    sent = instruction(t.seen[1])
    assert batch_prompts.PATCH_NOTE_HEAD in sent and batch_prompts.PATCH_NOTE_TAIL in sent
    # None of the whole-answer recovery frames (review F3).
    assert RECOVERY_INSTRUCTION not in sent and batch_prompts.NAMED_RULE_KEEP not in sent
    assert "A retry may not add" not in sent
    assert "pass_fabricated" not in sent
    shown = json.loads(
        next(b["text"] for b in t.seen[1]["blocks"] if b["label"] == "rejected_findings")
    )
    assert shown[0]["item_index"] == index and shown[0]["finding_index"] == 0
    assert shown[0]["challenges"]["passage_ids"] == ["pass_fabricated"]
    assert "rejected_findings" not in json.dumps(t.seen[0]["blocks"])
    assert "patches" in json.dumps(body)
    # Bound: the closure re-derives the request (with the shown findings) and the merge.
    closure = world[0].load_role_batch_closure(world[1].run_id)
    assert len(closure.attempts) == 2 and len(closure.outcomes) == 2


@pytest.mark.asyncio
async def test_patch_naming_other_findings_is_a_native_rejection(world, tmp_path):
    def wrong(index):
        return [{"item_index": index, "finding_index": 1, "passage_ids": []}]

    result, _, _, _ = await _patched(world, tmp_path, _patch(world, entries=wrong))
    assert result.outcome.status == "REJECTED"
    assert result.outcome.failure_code == "NATIVE_REJECTED"
    assert result.outcome.applied_response is None
    assert len(world[0].load_role_batch_closure(world[1].run_id).outcomes) == 2


@pytest.mark.asyncio
async def test_patch_keeping_a_refused_passage_is_judged_on_the_applied_answer(world, tmp_path):
    result, _, _, _ = await _patched(
        world, tmp_path, _patch(world, passage_ids=("pass_fabricated",))
    )
    assert result.outcome.status == "REJECTED"
    assert result.outcome.failure_code == "NATIVE_REJECTED"
    assert result.outcome.applied_response is not None
    assert len(world[0].load_role_batch_closure(world[1].run_id).outcomes) == 2


@pytest.mark.asyncio
async def test_a_whole_answer_instead_of_a_patch_is_a_schema_rejection(world, tmp_path):
    whole = _v5(valid_case(world[2]).model_dump(mode="json"))
    result, _, _, _ = await _patched(world, tmp_path, whole)
    assert result.outcome.status == "REJECTED"
    assert result.outcome.failure_code == "SCHEMA_REJECTED"
    assert result.outcome.applied_response is None
    assert len(world[0].load_role_batch_closure(world[1].run_id).outcomes) == 2


@pytest.mark.asyncio
async def test_a_forged_applied_answer_is_refused(world, tmp_path):
    from sqlalchemy import update

    from novelty_harness.evidence.graph.phase7_batch_models import RoleBatchOutcomeRow

    result, _, _, _ = await _patched(world, tmp_path, _patch(world), record=False)
    forged = dict(result.outcome.applied_response)
    forged["items"] = list(reversed(forged["items"]))
    with pytest.raises(Phase7AuthorityError):
        world[0].record_role_batch_outcome(
            world[1].run_id, result.outcome.model_copy(update={"applied_response": forged})
        )
    world[0].record_role_batch_outcome(world[1].run_id, result.outcome)
    from novelty_harness.adjudication.batch_models import RoleBatchAttemptOutcomeV1
    from novelty_harness.evidence.graph.phase7_batch_store import _outcome_id

    document = _outcome_rows(world)[2]
    document["applied_response"] = forged
    # A consistent identity, so the re-derivation is what refuses it (review F7h).
    value = RoleBatchAttemptOutcomeV1.model_validate(document)
    document["outcome_id"] = _outcome_id(value)
    with world[0].engine.begin() as connection:
        connection.execute(
            update(RoleBatchOutcomeRow)
            .where(RoleBatchOutcomeRow.invocation_id == result.outcome.invocation_id)
            .values(document_json=json.dumps(document, sort_keys=True, separators=(",", ":")))
        )
    with pytest.raises(Phase7AuthorityError):
        world[0].load_role_batch_closure(world[1].run_id)


@pytest.mark.asyncio
async def test_an_applied_answer_on_a_whole_answer_attempt_is_refused(world, tmp_path):
    second = _v5(valid_case(world[2]).model_dump(mode="json"))
    result, _, _, _ = await two_attempts(
        world, tmp_path, second, metadata=NAMED_V4, first_case=_v5(fabricated(world))
    )
    assert result.outcome.status == "ACCEPTED" and result.outcome.applied_response is None
    with pytest.raises(Phase7AuthorityError):
        world[0].record_role_batch_outcome(
            world[1].run_id,
            result.outcome.model_copy(update={"applied_response": result.outcome.response}),
        )


@pytest.mark.asyncio
async def test_named_rule_v1_attempt_two_keeps_the_whole_answer_path(world, tmp_path):
    second = _v5(valid_case(world[2]).model_dump(mode="json"))
    _, t, _, _ = await two_attempts(
        world, tmp_path, second, metadata=NAMED_V4, first_case=_v5(fabricated(world))
    )
    sent = instruction(t.seen[1])
    assert batch_prompts.PATCH_NOTE_HEAD not in sent
    assert "rejected_findings" not in json.dumps(t.seen[1]["blocks"])
    assert '"patches"' not in json.dumps(t.seen[1]["body"])


@pytest.mark.asyncio
async def test_patch_v1_keeps_the_whole_answer_path_for_other_rules(world, tmp_path):
    from tests.contract.test_phase7_batch_step_reask import duplicated

    renamed = duplicated(world)
    renamed["challenges"][1]["argument_id"] = "p7arg_second"
    result, t, _, _ = await two_attempts(
        world, tmp_path, _v5(renamed), metadata=PATCH_V4, first_case=_v5(duplicated(world))
    )
    assert result.outcome.status == "ACCEPTED"
    assert "Rejected rule: Challenge IDs must be unique." in instruction(t.seen[1])
    assert batch_prompts.PATCH_NOTE_HEAD not in instruction(t.seen[1])
    assert "recovery_items" not in _attempt_rows(world)[2]


@pytest.mark.asyncio
async def test_a_relabelled_patch_outcome_is_refused(world, tmp_path):
    kept, _, _, _ = await _patched(
        world, tmp_path, _patch(world, passage_ids=("pass_fabricated",)), record=False
    )
    with pytest.raises(Phase7AuthorityError):  # an applied answer that fails, as ACCEPTED
        world[0].record_role_batch_outcome(
            world[1].run_id,
            kept.outcome.model_copy(update={"status": "ACCEPTED", "failure_code": None}),
        )


@pytest.mark.asyncio
async def test_a_valid_applied_answer_cannot_be_called_a_native_rejection(world, tmp_path):
    good, _, _, _ = await _patched(world, tmp_path, _patch(world), record=False)
    with pytest.raises(Phase7AuthorityError):
        world[0].record_role_batch_outcome(
            world[1].run_id,
            good.outcome.model_copy(
                update={"status": "REJECTED", "failure_code": "NATIVE_REJECTED"}
            ),
        )


@pytest.mark.asyncio
async def test_report_bundle_rederives_the_applied_answer(world, tmp_path):
    from novelty_harness.reporting.batch_bundle import _applied_answer_holds

    await _patched(world, tmp_path, _patch(world))
    closure = world[0].load_role_batch_closure(world[1].run_id)
    second = next(a for a in closure.attempts if a.attempt_number == 2)
    outcome = next(o for o in closure.outcomes if o.invocation_id == second.invocation_id)
    assert _applied_answer_holds(closure, second, outcome)
    forged = dict(outcome.applied_response)
    forged["items"] = list(reversed(forged["items"]))
    assert not _applied_answer_holds(
        closure, second, outcome.model_copy(update={"applied_response": forged})
    )
    first = next(a for a in closure.attempts if a.attempt_number == 1)
    stored = next(o for o in closure.outcomes if o.invocation_id == first.invocation_id)
    assert _applied_answer_holds(closure, first, stored)
    assert not _applied_answer_holds(
        closure, first, stored.model_copy(update={"applied_response": forged})
    )
