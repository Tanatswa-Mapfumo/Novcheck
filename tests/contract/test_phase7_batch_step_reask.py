"""ADR-056: batch-role attempt 2 is guarded against attempt 1 on the reference profile.

Before ADR-056 attempt 2 could drop or change a first-pass challenge and still be
accepted. The attempt-2 request bytes (bound in the batch store) are unchanged.
"""

import pytest

from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.runtime.semantic import reask
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.unit.adjudication.test_roles import valid_case
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world


def fabricated(world):
    case = valid_case(world[2]).model_dump(mode="json")
    case["challenges"][0]["passage_ids"] = ["pass_fabricated"]
    return case


def with_case(items, case):
    index = next(i for i, item in enumerate(items) if item["target_id"] == case["target_id"])
    items[index] = case


async def two_attempts(world, tmp_path, second, *, log, first_case=None, first_only=False):
    from novelty_harness.application.phase7_batch_model_adapter import (
        BatchProsecutionModelAdapter,
        RoleBatchModelOutputError,
    )

    def mutate(value, seen, count):
        if count == 1 and callable(first_case):
            first_case(value)
        elif count == 1:
            with_case(value["items"], first_case or fabricated(world))
        elif second is not None:
            with_case(value["items"], second)
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=mutate) as t:
        port = BatchProsecutionModelAdapter(t.runner, repository=world[0], reask=log)
        partition = partition_targets(tuple(world[2].target_ids))
        group = next(g for g in partition.groups if valid_case(world[2]).target_id in g)
        config = native.batch_api().make_role_batch_configuration(
            world[1],
            world[2],
            role="PROSECUTION",
            target_ids=group,
            partition=partition,
            configuration=port.execution_configuration,
        )
        first = native.begin(world, config)
        with pytest.raises(RoleBatchModelOutputError) as caught:
            await port.propose(world[2], target_ids=group, attempt=first)
        if first_only:
            return caught.value, t
        world[0].record_role_batch_outcome(world[1].run_id, caught.value.outcome)
        attempt = world[0].begin_role_batch_attempt(world[1].run_id, config.configuration_id)
        assert attempt.attempt_number == 2
        try:
            return await port.propose(world[2], target_ids=group, attempt=attempt), t
        except RoleBatchModelOutputError as error:
            return error, t


@pytest.mark.asyncio
async def test_attempt_two_that_drops_the_challenge_is_terminal(world, tmp_path):
    log = reask.StepReask()
    result, t = await two_attempts(world, tmp_path, None, log=log)  # default: no challenges
    assert len(t.seen) == 2
    assert isinstance(result.__cause__, reask.StepVerdictChanged)
    assert [r.category for r in log.records][-1] == reask.STEP_VERDICT_CATEGORY


@pytest.mark.asyncio
async def test_attempt_two_keeping_the_challenge_is_accepted(world, tmp_path):
    fixed = valid_case(world[2]).model_dump(mode="json")
    log = reask.StepReask()
    result, t = await two_attempts(world, tmp_path, fixed, log=log)
    assert result.outcome.status == "ACCEPTED"
    assert [(r.attempt, r.will_retry) for r in log.records] == [(1, True)]


@pytest.mark.asyncio
async def test_legacy_adapter_without_reask_keeps_the_old_acceptance(world, tmp_path):
    result, t = await two_attempts(world, tmp_path, None, log=None)
    assert result.outcome.status == "ACCEPTED"


def duplicated(world):
    """'Challenge IDs must be unique' (a nested validator: a schema error)."""
    case = valid_case(world[2]).model_dump(mode="json")
    case["challenges"] = [case["challenges"][0], dict(case["challenges"][0])]
    return case


@pytest.mark.asyncio
async def test_schema_rejected_attempt_one_is_still_guarded(world, tmp_path):
    log = reask.StepReask()
    fixed = valid_case(world[2]).model_dump(mode="json")  # one challenge, not two
    result, t = await two_attempts(world, tmp_path, fixed, log=log, first_case=duplicated(world))
    assert len(t.seen) == 2
    assert isinstance(result.__cause__, reask.StepVerdictChanged)


@pytest.mark.asyncio
async def test_schema_rejected_attempt_one_can_be_repaired(world, tmp_path):
    renamed = duplicated(world)
    renamed["challenges"][1]["argument_id"] = "p7arg_second"
    log = reask.StepReask()
    result, _ = await two_attempts(world, tmp_path, renamed, log=log, first_case=duplicated(world))
    assert reask.STEP_VERDICT_CATEGORY not in [r.category for r in log.records]
    assert result.outcome.status == "ACCEPTED"


@pytest.mark.asyncio
async def test_unreadable_attempt_one_is_terminal(world, tmp_path):
    case = valid_case(world[2]).model_dump(mode="json")
    case["challenges"][0]["effect"] = "MAYBE"
    log = reask.StepReask()
    error, t = await two_attempts(world, tmp_path, None, log=log, first_case=case, first_only=True)
    assert isinstance(error.__cause__, reask.FactsUnreadable)
    assert [r.will_retry for r in log.records] == [False]


@pytest.mark.asyncio
async def test_batch_that_omits_a_selected_target_is_repaired(world, tmp_path):
    """Third review: like families, a retry may add a selected target's case that the
    first answer omitted ("Batch must cover each exact selected target once")."""
    target = valid_case(world[2]).target_id

    def omit(value):
        value["items"] = [item for item in value["items"] if item["target_id"] != target]

    fixed = valid_case(world[2]).model_dump(mode="json")
    log = reask.StepReask()
    result, t = await two_attempts(world, tmp_path, fixed, log=log, first_case=omit)
    assert len(t.seen) == 2
    assert result.outcome.status == "ACCEPTED"
    assert [r.message for r in log.records] == ["Batch must cover each exact selected target once"]


# --- run 11: a guard rejection of a natively valid retry is stored, store-derived ---


def guarded_target(world):
    case = valid_case(world[2])
    own = str(case.challenges[0].comparison_ids[0])
    return case.target_id, own


@pytest.mark.asyncio
async def test_guard_rejection_of_a_valid_retry_is_recorded_as_its_own_outcome(world, tmp_path):
    from novelty_harness.adjudication.batch_models import RoleBatchGuardDifferenceV1
    from novelty_harness.runtime.tracing.hashing import canonical_hash

    log = reask.StepReask()
    result, t = await two_attempts(world, tmp_path, None, log=log)  # drops the challenge
    target, own = guarded_target(world)
    outcome = result.outcome
    assert isinstance(result.__cause__, reask.StepVerdictChanged)
    assert outcome.status == "REJECTED"
    assert outcome.failure_code == "GUARD_REJECTED"
    assert outcome.guard_difference == RoleBatchGuardDifferenceV1(
        target_id=target, fact="DIRECT_CHALLENGE comparisons", before=[[own]], after=[]
    )
    assert outcome.response_hash == canonical_hash(outcome.response)
    # The store re-derives the guard rejection and records it (before: authority error).
    outcome_id = world[0].record_role_batch_outcome(world[1].run_id, outcome)
    stored = {
        o.invocation_id: o for o in world[0].load_role_batch_closure(world[1].run_id).outcomes
    }
    assert stored[outcome.invocation_id].outcome_id == outcome_id
    assert stored[outcome.invocation_id].guard_difference == outcome.guard_difference
    # Recording is idempotent and still immutable.
    assert world[0].record_role_batch_outcome(world[1].run_id, outcome) == outcome_id


def relabelled(outcome, world, **update):
    from novelty_harness.adjudication.batch_models import RoleBatchGuardDifferenceV1

    target, own = guarded_target(world)
    difference = RoleBatchGuardDifferenceV1(
        target_id=target, fact="DIRECT_CHALLENGE comparisons", before=[[own]], after=[]
    )
    values = {
        "status": "REJECTED",
        "failure_code": "GUARD_REJECTED",
        "guard_difference": difference,
        **update,
    }
    return outcome.model_copy(update=values)


@pytest.mark.asyncio
async def test_store_refuses_a_guard_rejection_its_own_guard_does_not_find(world, tmp_path):
    from novelty_harness.adjudication.repository import Phase7AuthorityError

    fixed = valid_case(world[2]).model_dump(mode="json")
    result, _ = await two_attempts(world, tmp_path, fixed, log=reask.StepReask())
    assert result.outcome.status == "ACCEPTED"  # the guard keeps every verdict
    forged = relabelled(result.outcome, world)
    with pytest.raises(Phase7AuthorityError, match="guard"):
        world[0].record_role_batch_outcome(world[1].run_id, forged)


@pytest.mark.asyncio
async def test_store_refuses_a_guard_rejection_with_another_difference(world, tmp_path):
    from novelty_harness.adjudication.batch_models import RoleBatchGuardDifferenceV1
    from novelty_harness.adjudication.repository import Phase7AuthorityError

    result, _ = await two_attempts(world, tmp_path, None, log=reask.StepReask())
    target, _ = guarded_target(world)
    wrong = RoleBatchGuardDifferenceV1(target_id=target, fact="needs", before=[], after=[])
    forged = result.outcome.model_copy(update={"guard_difference": wrong})
    with pytest.raises(Phase7AuthorityError, match="guard"):
        world[0].record_role_batch_outcome(world[1].run_id, forged)


@pytest.mark.asyncio
async def test_store_refuses_a_guard_rejection_on_a_first_attempt(world, tmp_path):
    from novelty_harness.adjudication.repository import Phase7AuthorityError

    error, _ = await two_attempts(world, tmp_path, None, log=reask.StepReask(), first_only=True)
    assert error.outcome.failure_code == "NATIVE_REJECTED"  # attempt 1
    forged = relabelled(error.outcome, world)
    with pytest.raises(Phase7AuthorityError, match="guard"):
        world[0].record_role_batch_outcome(world[1].run_id, forged)


@pytest.mark.asyncio
async def test_store_refuses_a_guard_rejection_without_a_rejected_attempt_one(world, tmp_path):
    from sqlalchemy import delete
    from sqlalchemy.orm import Session

    from novelty_harness.adjudication.repository import Phase7AuthorityError
    from novelty_harness.evidence.graph.phase7_batch_models import RoleBatchOutcomeRow

    result, _ = await two_attempts(world, tmp_path, None, log=reask.StepReask())
    assert result.outcome.failure_code == "GUARD_REJECTED"
    # Remove attempt 1's stored rejection (test database only): nothing to guard against.
    closure = world[0].load_role_batch_closure(world[1].run_id)
    first = next(a for a in closure.attempts if a.attempt_number == 1)
    with Session(world[0].engine) as session, session.begin():
        session.execute(
            delete(RoleBatchOutcomeRow).where(
                RoleBatchOutcomeRow.invocation_id == first.invocation_id
            )
        )
    with pytest.raises(Phase7AuthorityError, match="guard"):
        world[0].record_role_batch_outcome(world[1].run_id, result.outcome)


def test_older_outcome_records_keep_their_exact_bytes():
    """Additive field: an outcome without a guard difference serializes as before
    (no new key), so stored v1 outcome IDs and document bytes reverify unchanged."""
    from novelty_harness.adjudication.batch_models import RoleBatchAttemptOutcomeV1

    legacy = {
        "schema_version": "0.1",
        "contract_kind": "phase7-role-batch-attempt-outcome-v1",
        "outcome_id": "pending",
        "invocation_id": "p7batchinvoke_x",
        "status": "UNKNOWN",
        "reservation_id": None,
        "semantic_request_hash": "a" * 64,
        "wire_request_digest": None,
        "response": None,
        "response_hash": None,
        "audit": None,
        "failure_code": "UNOBSERVED",
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
    }
    value = RoleBatchAttemptOutcomeV1.model_validate(legacy, strict=True)
    assert value.guard_difference is None
    assert value.model_dump(mode="json") == legacy
    with pytest.raises(ValueError):
        RoleBatchAttemptOutcomeV1.model_validate({**legacy, "failure_code": "GUARD_REJECTED"})
