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


@pytest.mark.parametrize("copy_with_text", [False, True])
@pytest.mark.parametrize("openalex_text", ["the abstract itself", None])
async def test_a_publishers_notice_never_replaces_another_providers_text(
    tmp_path, copy_with_text, openalex_text
) -> None:
    (crossref,) = await crossref_candidates(True, f"<p>Notice: {WORDS}</p>")
    row = crossref.model_dump(mode="json")
    kept = {k: v for k, v in row["raw_metadata"].items() if not k.startswith("abstract")}
    row |= {"provider_name": "openalex", "candidate_key": "openalex:1"}
    row["source"] |= {"provider_name": "openalex", "provider_source_id": "https://openalex.org/W1"}
    row["raw_metadata"] = kept | {"doi": "10.5555/x0"}
    if openalex_text:
        row["raw_metadata"]["abstract"] = openalex_text
    (cluster,) = cluster_candidates([crossref, type(crossref).model_validate(row)])
    evidence = await Phase5EvidenceComponents(copy_with_text=copy_with_text).execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=(cluster,)),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    assert [p.text for p in evidence.passages] == [openalex_text or f"Notice: {WORDS}"]
