"""ADR-076 (run 13): a verification that cites no passage must not end the run.

Run 13 (16 Dec 2026) failed in Phase 6 when the verifier judged every commitment
NOT_SUPPORTED and cited nothing while the mapper had matched passages: the comparison
copied the edge's mapper passages, and its validator requires the verifier's own
citations. Synthetic fixtures only.
"""

import httpx
import pytest

from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.evidence.phase6_pipeline import verify_evidence_against_mcus
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase6 import StubLLMProvider, context_json, map_evidence_response
from tests.integration import test_phase6_evidence_pipeline as base


def uncited(state):
    def answer(context):
        payload = context_json(context, "verification_input")
        assert isinstance(payload, dict)
        return {
            "prompt_version": "support-verifier-v1",
            "judgments": [
                {
                    "commitment_id": c["commitment_id"],
                    "state": state,
                    "rationale": "the passages do not address this",
                    "passage_ids": [],
                }
                for c in payload["commitments"]
            ],
            "context_needed": [],
        }

    return answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("judged", "state", "relation"),
    [
        ("NOT_SUPPORTED", "NOT_SUPPORTED", "NO_DIRECT_PRECEDENT_IDENTIFIED"),
        ("INSUFFICIENT", "INSUFFICIENT_CONTEXT", "UNRESOLVED"),
    ],
)
async def test_uncited_verification_is_assessed_with_no_cited_passage(
    tmp_path, judged, state, relation
):
    writer = base.RunArtifactWriter(tmp_path)
    database = base.graph_database(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(base.wire)) as client:
        evidence = await base.run_phase5(writer, client, database)
    llm = StubLLMProvider(
        {"map_evidence": map_evidence_response, "verify_support": uncited(judged)}
    )
    result = await verify_evidence_against_mcus(
        assessment_id="asm_research",
        evidence=evidence,
        mcus=make_fixture().graph.mcus,
        combinations=make_fixture().graph.combinations,
        as_of=base.assessment().request.as_of,
        runner=SemanticRunner(llm),
        repository=SqlAlchemyEvidenceGraphRepository(database),
        writer=writer,
        trace_sink=base.InMemoryTraceSink(),
        graph_ref="phase5/evidence_graph.sqlite3",
        clock=lambda: base.NOW,
    )
    assert result.verifications and result.edges
    assert all(v.state.value == state for v in result.verifications)
    assert all(not v.relied_on_passage_ids for v in result.verifications)
    # The edge still records the passages examined; nothing becomes citable.
    assert all(edge.passage_ids and not edge.decisive for edge in result.edges)
    assert {c.relation.value for c in result.classifications} == {relation}
    assessed = [c for c in result.candidate_assessments if c.status == "ASSESSED"]
    assert assessed and all(c.chain is not None and c.chain.passage_ids == () for c in assessed)


@pytest.mark.asyncio
async def test_cited_non_support_bearing_comparison_is_unchanged(tmp_path):
    """A NOT_SUPPORTED judgment beside a cited one: comparison, edge and reliance agree."""

    def mixed(context):
        payload = context_json(context, "verification_input")
        assert isinstance(payload, dict)
        first = payload["passages"][0]["passage_id"]
        rows = payload["commitments"]
        return {
            "prompt_version": "support-verifier-v1",
            "judgments": [
                {
                    "commitment_id": c["commitment_id"],
                    "state": "CONTRADICTED" if i == 0 else "NOT_SUPPORTED",
                    "rationale": "fixture",
                    "passage_ids": [first] if i == 0 else [],
                }
                for i, c in enumerate(rows)
            ],
            "context_needed": [],
        }

    writer = base.RunArtifactWriter(tmp_path)
    database = base.graph_database(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(base.wire)) as client:
        evidence = await base.run_phase5(writer, client, database)
    llm = StubLLMProvider({"map_evidence": map_evidence_response, "verify_support": mixed})
    result = await verify_evidence_against_mcus(
        assessment_id="asm_research",
        evidence=evidence,
        mcus=make_fixture().graph.mcus,
        combinations=make_fixture().graph.combinations,
        as_of=base.assessment().request.as_of,
        runner=SemanticRunner(llm),
        repository=SqlAlchemyEvidenceGraphRepository(database),
        writer=writer,
        trace_sink=base.InMemoryTraceSink(),
        graph_ref="phase5/evidence_graph.sqlite3",
        clock=lambda: base.NOW,
    )
    assessed = [c for c in result.candidate_assessments if c.status == "ASSESSED"]
    assert assessed
    for item in assessed:
        chain = item.chain
        assert chain is not None and chain.passage_ids
        assert chain.passage_ids == chain.chain.edge.passage_ids
        assert chain.passage_ids == chain.chain.verification.relied_on_passage_ids
