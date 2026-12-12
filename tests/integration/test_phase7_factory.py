"""Repository-bound batch factories freeze real native findings across both reseal paths."""

import json
import sqlite3
from dataclasses import replace

import pytest

from novelty_harness.adjudication.batch_frozen import FrozenAdjudicationV2
from novelty_harness.adjudication.needs import ResearchEscalationOutcome, ResearchGapRequest
from novelty_harness.adjudication.roles import DefenseCase, DefensePoint
from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.application.phase7 import run_phase7
from novelty_harness.application.phase7_batch_model_adapter import (
    BatchDefenseModelAdapter,
    BatchProsecutionModelAdapter,
)
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.adjudication import Phase7BatchRoles
from novelty_harness.runtime.budgets.controller import BudgetUsage
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.integration.test_phase7_slice import _real_ports
from tests.unit.adjudication.test_judge import _scripted_judge
from tests.unit.adjudication.test_roles import scope, valid_case
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source


@pytest.fixture
def factory_world(tmp_path, native_source):
    packet, original = native_source
    database = tmp_path / "factory.db"
    with sqlite3.connect(original) as source, sqlite3.connect(database) as destination:
        source.backup(destination)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        yield repository, packet
    finally:
        repository.close()


def gap_for(packet, stage):
    return ResearchGapRequest(
        **scope(packet, "mcu_control"),
        request_id="p7gap_factory_reseal_" + stage,
        requesting_stage=stage,
        gap_type="CHRONOLOGY",
        reason="The publication date requires a reviewed search",
        research_hypothesis="A historical publication may establish chronology",
        material_gate="C",
        stop_condition="Verify the date or retain the limitation",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", [None, "FIRST_PASS", "ADJUDICATION"])
async def test_factory_binds_actual_repository_and_each_resealed_packet_before_native_freeze(
    factory_world, tmp_path, stage
):
    repository, original = factory_world
    bindings = []
    plans = []

    class Plans:
        def record(self, plan):
            plans.append(plan)

    def recorded_roles(value, seen, count):
        packet = bindings[-1][1]
        display = json.loads(next(b["text"] for b in seen["blocks"] if b["label"] == "case_packet"))
        assert display["case_id"] == packet.case_id
        assert display["manifest"] == packet.manifest.model_dump(mode="json")
        assert display["phase6_view"] == packet.phase6_view.model_dump(mode="json")
        primary = valid_case(packet)
        for index, item in enumerate(value["items"]):
            target = item["target_id"]
            if seen["role"] == "PROSECUTION":
                if target == primary.target_id:
                    proposed = primary
                    if stage == "FIRST_PASS" and packet.case_id == original.case_id:
                        gap = gap_for(packet, stage)
                        proposed = proposed.model_copy(
                            update={"research_gaps": (gap,), "research_gap_ids": (gap.request_id,)}
                        )
                    value["items"][index] = proposed.model_dump(mode="json")
                else:
                    item.update(scope(packet, target))
            else:
                value["items"][index] = DefenseCase(
                    **scope(packet, target),
                    case_id="p7def_factory_" + target,
                    points=(
                        DefensePoint(
                            **scope(packet, target),
                            defense_id="p7def_factory_point",
                            disposition="CONCESSION",
                            thesis="The scoped precedent is conceded",
                            comparison_ids=primary.challenges[0].comparison_ids,
                        ),
                    )
                    if target == primary.target_id
                    else (),
                ).model_dump(mode="json")
        return value

    class Research:
        calls = 0

        async def execute(self, request, context):
            self.calls += 1
            updated = context.manifest.model_copy(
                update={
                    "query_history": (*context.manifest.query_history, "qry_factory_zero_yield"),
                    "stop_reason": "NO_NEW_YIELD",
                }
            )
            return ResearchEscalationOutcome(
                request_id=request.request_id,
                assessment_id=context.assessment_id,
                assessment_context_id=context.context_id,
                phase6_snapshot_id=context.snapshot_id,
                updated_snapshot_id=context.snapshot_id,
                updated_manifest=updated,
                stop_reason="NO_NEW_YIELD",
                budget_usage=context.manifest.budget_usage or BudgetUsage(),
                cost=BudgetUsage(),
            )

    class Judge:
        model_config_id = "recorded-factory-judge"

        async def judge(self, packet, arguments, *, order, rubric_version):
            result = await _scripted_judge(packet, valid_case(packet)).judge(
                packet, arguments, order=order, rubric_version=rubric_version
            )
            if stage == "ADJUDICATION" and packet.case_id == original.case_id:
                gap = gap_for(packet, stage)
                result = result.model_copy(
                    update={"research_gaps": (gap,), "research_gap_ids": (gap.request_id,)}
                )
            return result

    async with recorded_batch_transport(
        (repository, None, original), tmp_path, mutate=recorded_roles
    ) as transport:

        class Factory:
            def bind(self, *, repository, packet):
                bindings.append((repository, packet, transport.budget.snapshot()))
                return Phase7BatchRoles(
                    BatchProsecutionModelAdapter(transport.runner, repository=repository),
                    BatchDefenseModelAdapter(transport.runner, repository=repository),
                    partition_targets(tuple(packet.target_ids)),
                    transport.budget,
                )

        research = Research()
        ports = replace(
            _real_ports(original),
            batch_roles_factory=Factory(),
            judge=Judge(),
            research_escalation=research if stage else None,
            execution_budget=Plans(),
        )
        frozen = await run_phase7(
            original.assessment_id,
            context_id=original.assessment_context_id,
            repository=repository,
            ports=ports,
        )
        assert isinstance(frozen, FrozenAdjudicationV2)
        assert len(bindings) == (2 if stage else 1)
        assert all(bound_repository is repository for bound_repository, _, _ in bindings)
        assert bindings[0][1] == original
        assert bindings[-1][1].assessment_context_id == frozen.assessment_context_id
        assert bindings[-1][1].target_ids == original.target_ids
        assert {p.pending.scope.context_id for p in plans} == {
            bound_packet.assessment_context_id for _, bound_packet, _ in bindings
        }
        for _, bound_packet, snapshot in bindings:
            assert any(
                p.pending.scope.case_id == bound_packet.case_id
                and p.first_pass_calls == 2
                and p.snapshot.reserved_count == snapshot.reserved_count
                for p in plans
            )
        if stage:
            assert research.calls == 1
            assert bindings[0][1].case_id != bindings[1][1].case_id
            assert bindings[1][2].reserved_count == 2
            assert original.assessment_context_id in frozen.superseded_context_ids
        assert len(transport.seen) == 2 * len(bindings)
        assert transport.budget.snapshot().reserved_count == len(transport.seen)
        assert (
            repository.load_frozen_adjudication(
                original.assessment_id, adjudication_id=frozen.adjudication_id
            )
            == frozen
        )
        closure = repository.load_role_batch_closure(frozen.run_id)
        assert closure.packet_digest == bindings[-1][1].digest
        assert {c.packet_digest for c in closure.configurations} == {bindings[-1][1].digest}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["exception", "invalid_return"])
async def test_factory_failure_cannot_silently_fall_back_to_legacy_roles(factory_world, failure):
    repository, packet = factory_world

    class Factory:
        def bind(self, **kwargs):
            if failure == "exception":
                raise ValueError("factory binding failed")
            return None

    ports = replace(_real_ports(packet), batch_roles_factory=Factory())
    with pytest.raises(ValueError, match="factory|binding"):
        await run_phase7(
            packet.assessment_id,
            context_id=packet.assessment_context_id,
            repository=repository,
            ports=ports,
        )
    assert ports.prosecutor.calls == ports.defender.calls == []
