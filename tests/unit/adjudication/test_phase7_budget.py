"""Known mandatory work uses actual native first-pass receipts and the shared counter."""

import importlib
import importlib.util

import pytest

from novelty_harness.application.execution_budget import (
    AssessmentBudgetInfeasible,
    partition_targets,
)
from novelty_harness.application.phase7_batches import run_independent_batched_first_passes
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.unit.adjudication.test_batch_roles import adapters
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world


def budget_check():
    name = "novelty_harness.application.phase7_budget"
    assert importlib.util.find_spec(name) is not None, "native mandatory-work budget check missing"
    return importlib.import_module(name).check_phase7_budget


class Plans:
    def __init__(self):
        self.values = []

    def record(self, plan):
        self.values.append(plan)


@pytest.mark.asyncio
@pytest.mark.parametrize("remaining,required,reject", [(1, 2, True), (2, 2, False), (1, 1, False)])
async def test_new_mandatory_tail_is_reserved_after_actual_first_pass_completion(
    world, tmp_path, remaining, required, reject
):
    repository, run, packet = world
    plans = Plans()
    async with recorded_batch_transport(world, tmp_path, limit=2 + remaining) as transport:
        prosecutor, defender = adapters(transport, repository)
        partition = partition_targets(tuple(packet.target_ids))
        await run_independent_batched_first_passes(
            run.run_id,
            packet,
            prosecutor=prosecutor,
            defender=defender,
            repository=repository,
            budget=transport.budget,
            partition=partition,
        )
        kwargs = dict(
            run_id=run.run_id,
            packet=packet,
            repository=repository,
            partition=partition,
            budget=transport.budget,
            sink=plans,
            mandatory_work=tuple(
                ("REBUTTAL", "role:" + str(i), tuple(sorted(packet.target_ids)))
                for i in range(required)
            ),
        )
        if reject:
            with pytest.raises(AssessmentBudgetInfeasible):
                budget_check()(**kwargs)
        else:
            budget_check()(**kwargs)
        assert len(plans.values) == 1
        plan = plans.values[0]
        assert plan.first_pass_calls == 0
        assert plan.known_mandatory_calls == required
        assert plan.snapshot.reserved_count == 2
        assert plan.snapshot.remaining == remaining
        assert all(
            w.status == "COMPLETED" for w in plan.pending.obligations if w.stage == "FIRST_PASS"
        )
        assert len(transport.seen) == 2
        assert plan.pending.scope.case_id == packet.case_id
        assert plan.pending.scope.context_id == packet.assessment_context_id


@pytest.mark.asyncio
async def test_sealed_first_pass_floor_records_infeasibility_before_any_dispatch(world, tmp_path):
    repository, run, packet = world
    plans = Plans()
    async with recorded_batch_transport(world, tmp_path, limit=1) as transport:
        with pytest.raises(AssessmentBudgetInfeasible):
            budget_check()(
                run_id=run.run_id,
                packet=packet,
                repository=repository,
                partition=partition_targets(tuple(packet.target_ids)),
                budget=transport.budget,
                sink=plans,
                mandatory_work=(),
            )
        assert len(plans.values) == 1
        assert plans.values[0].known_mandatory_calls == 2
        assert plans.values[0].snapshot.reserved_count == 0
        assert plans.values[0].disposition == "KNOWN_INFEASIBLE"
        assert transport.seen == []


@pytest.mark.asyncio
async def test_foreign_packet_cannot_supply_native_budget_completion_receipts(world, tmp_path):
    repository, run, packet = world
    plans = Plans()
    async with recorded_batch_transport(world, tmp_path) as transport:
        foreign = packet.model_copy(update={"case_id": "p7case_foreign"})
        with pytest.raises(ValueError, match="foreign|resealed|scope|identity"):
            budget_check()(
                run_id=run.run_id,
                packet=foreign,
                repository=repository,
                partition=partition_targets(tuple(packet.target_ids)),
                budget=transport.budget,
                sink=plans,
                mandatory_work=(),
            )
        assert plans.values == [] and transport.seen == []


@pytest.mark.asyncio
async def test_batched_first_passes_record_every_before_phase7_plan_they_gate(world, tmp_path):
    repository, run, packet = world
    plans = Plans()
    async with recorded_batch_transport(world, tmp_path, limit=4) as transport:
        prosecutor, defender = adapters(transport, repository)
        await run_independent_batched_first_passes(
            run.run_id,
            packet,
            prosecutor=prosecutor,
            defender=defender,
            repository=repository,
            budget=transport.budget,
            partition=partition_targets(tuple(packet.target_ids)),
            sink=plans,
        )
    stages = [plan.pending.current_stage for plan in plans.values]
    # One initial gate plus one per role dispatch decision, all observed before work.
    assert stages and set(stages) == {"BEFORE_PHASE7"}
    assert len(stages) >= 1 + len(transport.seen)
    first = plans.values[0]
    assert first.snapshot.reserved_count == 0
    assert all(w.status != "COMPLETED" for w in first.pending.obligations)
    assert all(p.pending.scope.case_id == packet.case_id for p in plans.values)


@pytest.mark.asyncio
async def test_batched_first_pass_plan_is_recorded_before_dispatch_and_cannot_bypass_gate(
    world, tmp_path
):
    repository, run, packet = world
    async with recorded_batch_transport(world, tmp_path, limit=1) as transport:

        class Observed(Plans):
            def record(self, plan):
                # The sink sees each plan before any dispatch it could permit.
                assert len(transport.seen) == 0
                super().record(plan)

        plans = Observed()
        prosecutor, defender = adapters(transport, repository)
        with pytest.raises(AssessmentBudgetInfeasible):
            await run_independent_batched_first_passes(
                run.run_id,
                packet,
                prosecutor=prosecutor,
                defender=defender,
                repository=repository,
                budget=transport.budget,
                partition=partition_targets(tuple(packet.target_ids)),
                sink=plans,
            )
        assert len(plans.values) == 1
        assert plans.values[0].pending.current_stage == "BEFORE_PHASE7"
        assert plans.values[0].first_pass_calls > plans.values[0].snapshot.remaining
        assert transport.seen == []
