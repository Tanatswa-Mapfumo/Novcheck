"""ADR-156: a work only Crossref holds becomes text Phase 6 can compare, through Phase 5."""

from types import SimpleNamespace

import pytest

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
from novelty_harness.evidence.normalization.models import SourceAccessState
from novelty_harness.research.fusion.clustering import cluster_candidates
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from novelty_harness.web.assessment import MetadataOnlyResolver
from tests.fixtures.phase4 import assessment
from tests.unit.providers.test_crossref_abstracts import WORDS, crossref_candidates


@pytest.mark.parametrize("carry", [False, True])
async def test_the_abstract_becomes_a_passage_only_with_the_setting(tmp_path, carry) -> None:
    found = await crossref_candidates(carry, f"<jats:p>{WORDS} at p &lt; 0.05</jats:p>")
    evidence = await Phase5EvidenceComponents().execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=tuple(cluster_candidates(found))),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    assert [p.text for p in evidence.passages] == ([f"{WORDS} at p < 0.05"] if carry else [])
    (source,) = evidence.sources
    assert (source.access_state == SourceAccessState.ABSTRACT_ONLY) is carry
