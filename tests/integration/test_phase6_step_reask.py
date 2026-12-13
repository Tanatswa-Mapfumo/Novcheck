"""ADR-056: a mapping still rejected after its one re-ask is dropped as before and stays
visible (ledger, trace, failures); a slip fixed by the re-ask is assessed normally."""

import json

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from novelty_harness.evidence.graph.sqlalchemy_models import Phase6AssessmentCandidateRow
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.evidence.phase6_pipeline import verify_evidence_against_mcus
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, wire
from tests.fixtures.phase6 import map_evidence_response, verify_support_response
from tests.fixtures.step_reask import QueuedLLM
from tests.integration.test_phase6_evidence_pipeline import NOW, graph_database, run_phase5

EMPTY = {"prompt_version": "evidence-mapper-v1", "dimensions": [], "unresolved": []}


async def run(tmp_path, provider, log):
    writer = RunArtifactWriter(tmp_path)
    database = graph_database(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        evidence = await run_phase5(writer, client, database)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    trace = InMemoryTraceSink()
    try:
        result = await verify_evidence_against_mcus(
            assessment_id="asm_research",
            evidence=evidence,
            mcus=make_fixture().graph.mcus,
            combinations=make_fixture().graph.combinations,
            as_of=assessment().request.as_of,
            runner=SemanticRunner(provider),
            repository=repository,
            writer=writer,
            trace_sink=trace,
            graph_ref="phase5/evidence_graph.sqlite3",
            clock=lambda: NOW,
            reask=log,
        )
        with Session(repository._engine) as session:
            rows = tuple(
                session.scalars(
                    select(Phase6AssessmentCandidateRow).where(
                        Phase6AssessmentCandidateRow.snapshot_id == result.snapshot_id
                    )
                )
            )
        return result, [json.loads(r.document_json) for r in rows], trace
    finally:
        repository.close()


@pytest.mark.asyncio
async def test_mapping_rejected_twice_is_dropped_visibly_after_two_calls(tmp_path):
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"map_evidence": [EMPTY, EMPTY]},
    )
    log = reask.StepReask()
    result, ledger, trace = await run(tmp_path, provider, log)
    tasks = [r[0] for r in provider.requests]
    assert tasks[:2] == ["map_evidence", "map_evidence"]
    failed = [c for c in result.candidate_assessments if c.status == "FAILED_MAPPING"]
    assert len(failed) == 1 and failed[0].failure in result.failures
    assert [r["decision"] for r in ledger].count("FAILED_MAPPING") == 1
    assert any(e.reason_code == "EVIDENCE_MAPPING_FAILED" for e in trace.events)
    assert [(r.category, r.will_retry) for r in log.records] == [
        ("MAP_NO_DIMENSION", True),
        ("MAP_NO_DIMENSION", False),
    ]
    assert any(c.status != "FAILED_MAPPING" for c in result.candidate_assessments)


@pytest.mark.asyncio
async def test_mapping_slip_fixed_by_the_reask_is_assessed(tmp_path):
    provider = QueuedLLM(
        {"map_evidence": map_evidence_response, "verify_support": verify_support_response},
        {"map_evidence": [EMPTY]},
    )
    result, ledger, _ = await run(tmp_path, provider, reask.StepReask())
    assert not [c for c in result.candidate_assessments if c.status == "FAILED_MAPPING"]
    assert "FAILED_MAPPING" not in [r["decision"] for r in ledger]
