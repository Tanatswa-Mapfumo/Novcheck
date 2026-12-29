"""ADR-154: which copy of a work found by two providers gives its text, through Phase 5."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.normalization.models import SourceAccessState
from novelty_harness.ports.models import SourceRef
from novelty_harness.research.fusion.clustering import cluster_candidates
from novelty_harness.research.retrieval.models import RetrievalCandidate, RetrievalStrategy
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from novelty_harness.web.assessment import MetadataOnlyResolver
from tests.fixtures.phase4 import assessment


def copy(provider: str, name: str, text: str | None) -> RetrievalCandidate:
    return RetrievalCandidate(
        candidate_key=provider,
        source=SourceRef(
            provider_name=provider,
            provider_source_id=name,
            title="One work",
            canonical_url="https://doi.org/10.5555/x1",
        ),
        mcu_id="mcu_a",
        evidence_family=EvidenceFamily.SCHOLARLY,
        provider_name=provider,
        strategy=RetrievalStrategy.LEXICAL,
        query_id="qry_1",
        local_rank=1,
        discovered_at=datetime(2026, 1, 1, tzinfo=UTC),
        raw_metadata={"doi": "10.5555/x1"} | ({"abstract": text} if text else {}),
    )


@pytest.mark.parametrize(
    ("crossref", "openalex", "off", "on"),
    [
        (None, "from openalex", None, "from openalex"),
        ("from crossref", "from openalex", "from crossref", "from crossref"),
        ("from crossref", None, "from crossref", "from crossref"),
        (None, None, None, None),
    ],
)
async def test_the_copy_with_text_is_read_and_provider_order_decides_the_rest(
    tmp_path, crossref, openalex, off, on
) -> None:
    clusters = cluster_candidates(
        [
            copy("crossref", "10.5555/x1", crossref),
            copy("openalex", "https://openalex.org/W1", openalex),
        ]
    )
    assert len(clusters) == 1
    ids = []
    for setting, expected in ((False, off), (True, on)):
        evidence = await Phase5EvidenceComponents(copy_with_text=setting).execute(
            assessment=assessment(),
            research=SimpleNamespace(candidate_clusters=tuple(clusters)),  # type: ignore[arg-type]
            resolver=MetadataOnlyResolver(),
            writer=RunArtifactWriter(tmp_path / str(setting)),
            trace_sink=InMemoryTraceSink(),
        )
        assert [p.text for p in evidence.passages] == ([expected] if expected else [])
        (source,) = evidence.sources  # one work, whichever copy is read
        ids.append(source.source_id)
        assert (source.access_state == SourceAccessState.ABSTRACT_ONLY) is (expected is not None)
    assert ids[0] == ids[1]
