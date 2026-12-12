"""Native full Phase7 path, recorded batch HTTP and original deterministic judge ports."""

import asyncio
import importlib.util
from dataclasses import replace
from pathlib import Path

from novelty_harness.adjudication.roles import DefenseCase, DefensePoint
from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.application.phase7 import run_phase7
from novelty_harness.application.phase7_batch_model_adapter import (
    BatchDefenseModelAdapter,
    BatchProsecutionModelAdapter,
)
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports import adjudication
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.integration.test_phase6_evidence_pipeline import graph_database
from tests.integration.test_phase7_slice import _real_ports
from tests.unit.adjudication.test_roles import build_packet, scope, valid_case
from tests.unit.web.test_wire_dispatch_identity import recorded_post


def build_frozen_batch_case(directory: Path, *, projection_version=None):
    assert hasattr(adjudication, "Phase7BatchRoles"), "opt-in batch composition missing"
    assert importlib.util.find_spec("novelty_harness.adjudication.batch_frozen") is not None
    packet = build_packet(directory)
    database = graph_database(directory)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    if projection_version is not None:
        from novelty_harness.adjudication.packet import build_adjudication_case
        from novelty_harness.domain.enums import EvidenceFamily
        from novelty_harness.research.coverage import CoverageCell, CoverageState
        from novelty_harness.research.query_taxonomy import QueryFamily

        assert projection_version == "canonical-typed-v2"
        manifest = packet.manifest.model_copy(
            update={
                "coverage_cells": (
                    CoverageCell(
                        mcu_id=packet.manifest.mcu_graph.mcus[0].mcu_id,
                        evidence_family=EvidenceFamily.SCHOLARLY,
                        state=CoverageState.PLANNED,
                        planned_query_families=frozenset(QueryFamily),
                        configured_providers=("openalex", "crossref"),
                    ),
                )
            }
        )
        context = repository.seal_phase7_context(
            packet.assessment_id, snapshot_id=packet.phase6_snapshot_id, manifest=manifest
        )
        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(
                packet.assessment_id, snapshot_id=packet.phase6_snapshot_id
            ),
        )
    primary = valid_case(packet)

    def recorded_roles(value, seen, count):
        if count == 2:
            return {"items": []}
        for index, item in enumerate(value["items"]):
            if item["target_id"] != primary.target_id:
                continue
            if seen["role"] == "PROSECUTION":
                value["items"][index] = primary.model_dump(mode="json")
            else:
                value["items"][index] = DefenseCase(
                    **scope(packet, primary.target_id),
                    case_id="p7def_slice_" + primary.target_id,
                    points=(
                        DefensePoint(
                            **scope(packet, primary.target_id),
                            defense_id="p7def_slice_point",
                            disposition="CONCESSION",
                            thesis="The scoped precedent is conceded",
                            comparison_ids=primary.challenges[0].comparison_ids,
                        ),
                    ),
                ).model_dump(mode="json")
        return value

    async def execute():
        async with recorded_batch_transport(
            (repository, None, packet), directory, mutate=recorded_roles
        ) as t:
            if projection_version is not None:
                t.runner.config = t.runner.config.model_copy(
                    update={
                        "metadata": {
                            **t.runner.config.metadata,
                            "batch_packet_projection": projection_version,
                        }
                    }
                )
            sink = InMemoryTraceSink()
            ports = replace(
                _real_ports(packet),
                trace_sink=sink,
                batch_roles=adjudication.Phase7BatchRoles(
                    prosecutor=BatchProsecutionModelAdapter(t.runner, repository=repository),
                    defender=BatchDefenseModelAdapter(t.runner, repository=repository),
                    partition=partition_targets(tuple(packet.target_ids)),
                    budget=t.budget,
                ),
            )
            frozen = await run_phase7(
                packet.assessment_id,
                context_id=packet.assessment_context_id,
                repository=repository,
                ports=ports,
            )
            closure = repository.load_role_batch_closure(frozen.run_id)
            assert len(t.seen) == 3
            before_append = t.budget.snapshot()
            await recorded_post(t.budget, body=b"separate-post-freeze-report-reservation")
            after_append = t.budget.snapshot()
            journal = directory / "actual-model-journal.jsonl"
            saved = journal.with_suffix(".preserved-jsonl")
            journal.rename(saved)
            return {
                "frozen": frozen,
                "events": sink.events,
                "closure": closure,
                "before": before_append,
                "after": after_append,
                "journal": journal,
                "preserved_journal": saved,
            }

    try:
        data = asyncio.run(execute())
    finally:
        repository.close()
    return {**data, "database": database, "packet": packet}
