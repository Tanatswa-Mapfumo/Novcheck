"""A gapped or malformed OpenAlex abstract index stays visible on the Phase 5 source."""

import httpx
import pytest

from novelty_harness.evidence.graph.sqlalchemy_repository import (
    SqlAlchemyEvidenceGraphRepository,
)
from novelty_harness.evidence.normalization.models import SourceAccessState
from novelty_harness.evidence.pipeline import run_evidence_normalization
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase4 import wire
from tests.fixtures.phase5 import SyntheticContentResolver
from tests.integration.test_phase4_retrieval_pipeline import run as run_phase4

W100 = "https://openalex.org/W100"
GAPPED = {"Earlier": [0], "relay": [1], "timer": [3], "control": [4]}
MALFORMED = {"Earlier": [0], "relay": [0]}


def wire_with(index):
    def respond(request):
        response = wire(request)
        if request.url.host == "api.openalex.org" and str(
            request.url.params.get("filter", "")
        ).startswith("openalex:"):
            data = response.json()
            data["results"][0]["abstract_inverted_index"] = index
            return httpx.Response(200, json=data)
        return response

    return respond


@pytest.mark.parametrize(
    "index,note,state",
    [
        (
            GAPPED,
            "abstract positions gapped: 4 tokens, max position 4",
            SourceAccessState.ABSTRACT_ONLY,
        ),
        (
            MALFORMED,
            "abstract index malformed (duplicate position); abstract dropped",
            SourceAccessState.BLOCKED,
        ),
    ],
)
async def test_abstract_index_note_reaches_source_limitations(tmp_path, index, note, state):
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire_with(index))) as client:
        research, _, _ = await run_phase4(client)
    candidates = [
        c
        for cluster in research.candidate_clusters
        for c in cluster.discoveries
        if c.source.provider_source_id == W100
    ]
    assert candidates
    assert all(c.raw_metadata["abstract_index_note"] == note for c in candidates)

    repository = SqlAlchemyEvidenceGraphRepository()
    result = await run_evidence_normalization(
        assessment_id="asm_research",
        research=research,
        resolver=SyntheticContentResolver(blocked=frozenset({("openalex", W100)})),
        repository=repository,
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
        graph_ref="phase5/evidence_graph.sqlite3",
    )
    repository.close()
    source = next(s for s in result.sources if s.identifiers.doi == "10.1234/predecessor")
    assert source.access_state == state
    assert f"Provider abstract (openalex): {note}" in source.limitations
    assert f"Provider abstract (openalex): {note}" in result.limitations
    passages = [p for p in result.passages if p.source_id == source.source_id]
    if state == SourceAccessState.ABSTRACT_ONLY:
        text = " ".join(p.text for p in passages)
        assert "Earlier relay … timer control" in text
        assert "relay timer" not in text
    else:
        assert passages == []
