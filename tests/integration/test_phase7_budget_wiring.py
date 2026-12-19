"""Real native factory/Phase7 budget callbacks stop before mandatory model work."""

from dataclasses import replace

import pytest

from novelty_harness.adjudication.roles import DefenseCase, DefensePoint
from novelty_harness.application.execution_budget import (
    AssessmentBudgetInfeasible,
    partition_targets,
)
from novelty_harness.application.phase7 import run_phase7
from novelty_harness.application.phase7_batch_model_adapter import (
    BatchDefenseModelAdapter,
    BatchProsecutionModelAdapter,
)
from novelty_harness.ports.adjudication import Phase7BatchRoles
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.integration.test_phase7_factory import factory_world as factory_world
from tests.integration.test_phase7_factory import native_source as native_source
from tests.integration.test_phase7_slice import _real_ports
from tests.unit.adjudication.test_roles import scope, valid_case


class Plans:
    def __init__(self):
        self.values = []

    def record(self, plan):
        self.values.append(plan)


@pytest.mark.asyncio
@pytest.mark.parametrize("stage,limit", [("FIRST_PASS", 1), ("REBUTTAL", 3)])
async def test_actual_orchestrator_records_native_infeasible_plan_before_any_required_dispatch(
    factory_world, tmp_path, stage, limit
):
    repository, packet = factory_world
    primary = valid_case(packet)
    plans = Plans()
    calls = []

    def material_dispute(value, seen, count):
        for index, item in enumerate(value["items"]):
            if item["target_id"] != primary.target_id:
                continue
            if seen["role"] == "PROSECUTION":
                value["items"][index] = primary.model_dump(mode="json")
            else:
                value["items"][index] = DefenseCase(
                    **scope(packet, primary.target_id),
                    case_id="p7def_budget_scope",
                    points=(
                        DefensePoint(
                            **scope(packet, primary.target_id),
                            defense_id="p7def_budget_point",
                            disposition="OBJECTION",
                            thesis="The comparison scope differs",
                            comparison_ids=primary.challenges[0].comparison_ids,
                        ),
                    ),
                ).model_dump(mode="json")
        return value

    class NeverRebuttal:
        async def propose(self, *args, **_kwargs):
            calls.append(args)
            pytest.fail("infeasible mandatory rebuttal reached semantic work")

    async with recorded_batch_transport(
        (repository, None, packet), tmp_path, mutate=material_dispute, limit=limit
    ) as transport:

        class Factory:
            def bind(self, *, repository, packet):
                return Phase7BatchRoles(
                    BatchProsecutionModelAdapter(transport.runner, repository=repository),
                    BatchDefenseModelAdapter(transport.runner, repository=repository),
                    partition_targets(tuple(packet.target_ids)),
                    transport.budget,
                )

        ports = replace(
            _real_ports(packet),
            batch_roles_factory=Factory(),
            execution_budget=plans,
            prosecutor_rebuttal=NeverRebuttal(),
            defender_rebuttal=NeverRebuttal(),
        )
        with pytest.raises(AssessmentBudgetInfeasible):
            await run_phase7(
                packet.assessment_id,
                context_id=packet.assessment_context_id,
                repository=repository,
                ports=ports,
            )
        assert plans.values
        final = plans.values[-1]
        assert final.disposition == "KNOWN_INFEASIBLE"
        assert final.known_mandatory_calls == 2
        assert final.snapshot.remaining == 1
        assert final.first_pass_calls == (2 if stage == "FIRST_PASS" else 0)
        assert final.snapshot.reserved_count == (0 if stage == "FIRST_PASS" else 2)
        assert len(transport.seen) == (0 if stage == "FIRST_PASS" else 2)
        assert calls == []
