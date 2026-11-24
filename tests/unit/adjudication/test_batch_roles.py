"""Actual native first-pass publication with independently scoped recorded roles."""

import asyncio
import importlib
import importlib.util

import pytest
from sqlalchemy import event

from novelty_harness.adjudication.models import Phase7RunState
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world


def api():
    name = "novelty_harness.application.phase7_batches"
    assert importlib.util.find_spec(name) is not None, "native same-role orchestration missing"
    return importlib.import_module(name)


def adapters(transport, repository):
    name = "novelty_harness.application.phase7_batch_model_adapter"
    assert importlib.util.find_spec(name) is not None, "single-attempt batch adapters missing"
    m = importlib.import_module(name)
    return m.BatchProsecutionModelAdapter(
        transport.runner, repository=repository
    ), m.BatchDefenseModelAdapter(transport.runner, repository=repository)


async def execute(world, transport, *, partition=None):
    repository, run, packet = world
    prosecutor, defender = adapters(transport, repository)
    return await api().run_independent_batched_first_passes(
        run.run_id,
        packet,
        prosecutor=prosecutor,
        defender=defender,
        repository=repository,
        budget=transport.budget,
        partition=partition or partition_targets(tuple(packet.target_ids)),
    )


@pytest.mark.asyncio
async def test_exact_target_set_once_per_role_and_complete_packet_not_clipped(world, tmp_path):
    api()
    repository, run, packet = world
    before = canonical_hash(packet)
    async with recorded_batch_transport(world, tmp_path) as t:
        partition = partition_targets(tuple(packet.target_ids), max_targets=2)
        items = await execute(world, t, partition=partition)
        assert len(t.seen) == 2 * len(partition.groups)
        for role in ("PROSECUTION", "DEFENSE"):
            assert sorted(
                target for x in t.seen if x["role"] == role for target in x["targets"]
            ) == sorted(packet.target_ids)
        assert t.budget.snapshot().reserved_count == len(t.seen)
        for seen in t.seen:
            assert {b["label"] for b in seen["blocks"]} == {"case_packet", "selected_target_ids"}
            import json

            display = json.loads(seen["blocks"][0]["text"])
            assert display["phase6_view"] == packet.phase6_view.model_dump(mode="json")
            assert display["manifest"] == packet.manifest.model_dump(mode="json")
        assert len(items) == 2 * len(packet.target_ids)
        assert repository.load_phase7_run(run.run_id).state == Phase7RunState.FIRST_PASSES_COMPLETE
        closure = repository.load_role_batch_closure(run.run_id)
        work = api().derive_role_work_obligations(run.run_id, packet, closure, partition)
        assert all(w.status == "COMPLETED" for w in work)
        assert canonical_hash(packet) == before


@pytest.mark.asyncio
async def test_observed_rejection_retries_only_failed_role_without_cross_role_or_group_context(
    world, tmp_path, monkeypatch
):
    m = api()
    original = m.plan_execution_budget
    plans = []

    def observe_plan(**kwargs):
        plan = original(**kwargs)
        plans.append(plan)
        return plan

    monkeypatch.setattr(m, "plan_execution_budget", observe_plan)

    def reject_once(value, seen, count):
        if count == 2:
            return {"items": []}
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=reject_once) as t:
        result = await execute(world, t)
        closure = world[0].load_role_batch_closure(world[1].run_id)
        assert len(result) == 2 * len(world[2].target_ids)
        assert len(t.seen) == 3
        rejected = [o for o in closure.outcomes if o.status == "REJECTED"]
        assert len(rejected) == 1
        retry = [a for a in closure.attempts if a.attempt_number == 2]
        assert len(retry) == 1
        assert retry[0].invocation_id != rejected[0].invocation_id
        assert all(
            {b["label"] for b in seen["blocks"]} == {"case_packet", "selected_target_ids"}
            for seen in t.seen
        )
        assert len({o.reservation_id for o in closure.outcomes}) == len(t.seen)
        assert any(
            plan.first_pass_calls == 1
            and any(
                w.role == "DEFENSE"
                and w.attempt_number == 2
                and w.status == "REQUIRED"
                and any(r.outcome == "REJECTED" for r in w.receipt_refs)
                for w in plan.pending.obligations
            )
            and any(
                w.role == "PROSECUTION" and w.status == "SATISFIED_SEALED"
                for w in plan.pending.obligations
            )
            for plan in plans
        )
        for seen in t.seen:
            import json

            display = json.loads(
                next(b["text"] for b in seen["blocks"] if b["label"] == "case_packet")
            )
            assert display["manifest"] == world[2].manifest.model_dump(mode="json")
            assert display["phase6_view"] == world[2].phase6_view.model_dump(mode="json")


@pytest.mark.asyncio
async def test_half_group_never_publishes_when_recovery_exhausted(world, tmp_path):
    api()

    def invalid_defense(value, seen, count):
        return {"items": []} if seen["role"] == "DEFENSE" else value

    async with recorded_batch_transport(world, tmp_path, mutate=invalid_defense) as t:
        with pytest.raises(ValueError):
            await execute(world, t)
        closure = world[0].load_role_batch_closure(world[1].run_id)
        assert closure.items == ()
        assert sorted(o.status for o in closure.outcomes) == ["ACCEPTED", "REJECTED", "REJECTED"]
        assert t.budget.snapshot().reserved_count == 3
        assert (
            world[0].load_phase7_run(world[1].run_id).state != Phase7RunState.FIRST_PASSES_COMPLETE
        )


@pytest.mark.asyncio
async def test_cancelled_response_is_durably_unknown_without_half_group_or_resume(world, tmp_path):
    api()

    def cancel(value, seen, count):
        if count == 2:
            raise asyncio.CancelledError()
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=cancel) as t:
        with pytest.raises(asyncio.CancelledError):
            await execute(world, t)
        closure = world[0].load_role_batch_closure(world[1].run_id)
        assert closure.items == ()
        assert sorted(o.status for o in closure.outcomes) == ["ACCEPTED", "UNKNOWN"]
        assert t.budget.snapshot().reserved_count == 2
        with pytest.raises(ValueError):
            await execute(world, t)
        assert len(t.seen) == 2


@pytest.mark.asyncio
async def test_pair_write_failure_preserves_actual_charged_parents_without_children(
    world, tmp_path
):
    api()
    repository, run, _ = world

    def fail(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO phase7_role_batch_items"):
            raise RuntimeError("pair write failure")

    async with recorded_batch_transport(world, tmp_path) as t:
        event.listen(repository.engine, "before_cursor_execute", fail)
        try:
            with pytest.raises(RuntimeError, match="pair write failure"):
                await execute(world, t)
        finally:
            event.remove(repository.engine, "before_cursor_execute", fail)
        closure = repository.load_role_batch_closure(run.run_id)
        assert len(closure.outcomes) == len(closure.reservations) == 2
        assert closure.items == ()
        assert t.budget.snapshot().reserved_count == 2


@pytest.mark.asyncio
async def test_known_infeasible_floor_fails_before_first_dispatch(world, tmp_path):
    api()
    async with recorded_batch_transport(world, tmp_path, limit=1) as t:
        with pytest.raises(ValueError, match="ASSESSMENT_BUDGET_INFEASIBLE"):
            await execute(world, t)
        assert t.seen == []
        assert world[0].load_role_batch_closure(world[1].run_id).attempts == ()


@pytest.mark.parametrize("change", ["packet_digest", "case_id", "assessment_context_id"])
def test_role_work_rejects_foreign_or_resealed_native_closure(world, change):
    m = api()
    repository, run, packet = world
    closure = repository.load_role_batch_closure(run.run_id)
    changed = closure.model_copy(update={change: "foreign"})
    with pytest.raises(Phase7AuthorityError):
        m.derive_role_work_obligations(
            run.run_id, packet, changed, partition_targets(tuple(packet.target_ids))
        )


@pytest.mark.asyncio
async def test_mutating_port_cannot_change_the_authoritative_input_snapshot(world, tmp_path):
    m = api()
    repository, run, packet = world
    before = canonical_hash(packet)
    async with recorded_batch_transport(world, tmp_path) as t:
        prosecutor, defender = adapters(t, repository)

        class MutatingRole:
            execution_configuration = prosecutor.execution_configuration

            async def propose(self, given, *, target_ids, attempt):
                given.manifest.upstream_artifact_ids["injected"] = "foreign"
                return await prosecutor.propose(given, target_ids=target_ids, attempt=attempt)

        with pytest.raises(ValueError):
            await m.run_independent_batched_first_passes(
                run.run_id,
                packet,
                prosecutor=MutatingRole(),
                defender=defender,
                repository=repository,
                budget=t.budget,
                partition=partition_targets(tuple(packet.target_ids)),
            )
        assert canonical_hash(packet) == before
        assert t.seen == []
        assert repository.load_role_batch_closure(run.run_id).items == ()
