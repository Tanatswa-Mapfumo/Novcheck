"""ADR-154: which copy of a work found by two providers gives its text, through Phase 5."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.application.evidence_phase5 import Phase5EvidenceComponents
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.normalization.models import SourceAccessState
from novelty_harness.evidence.verification.gates import assess_chronology
from novelty_harness.ports.models import SourceRef
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.research.fusion.clustering import cluster_candidates
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.retrieval.executor import strategy_for
from novelty_harness.research.retrieval.models import RetrievalCandidate, RetrievalStrategy
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from novelty_harness.web.assessment import MetadataOnlyResolver
from tests.fixtures.phase4 import assessment
from tests.unit.research.test_search_planning import plan_data


async def test_a_month_only_record_from_the_real_adapter_counts(tmp_path) -> None:
    path = Path(__file__).parents[1] / "fixtures/provider_responses/crossref/works.json"
    data = json.loads(path.read_text())
    month = {"date-parts": [[2026, 10]]}
    dates = dict.fromkeys(("published", "published-print", "published-online"), month)
    data["message"]["items"] = [data["message"]["items"][0] | {"DOI": "10.5555/x1"} | dates]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=data))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = CrossrefRetrievalProvider(HTTPRuntime(client))
        asked = SearchIntent.model_validate(plan_data()["intents"][0])
        batch = await provider.retrieve(
            intent=asked, strategy=strategy_for(asked), as_of=date(2027, 1, 1)
        )
    (month_only,) = batch.candidates
    # The legacy search pads such a date; the retrieval adapter leaves it out.
    assert month_only.raw_metadata["publication_date"] is None
    assert month_only.raw_metadata["date_parts"]["published"] == month
    full = copy("openalex", "https://openalex.org/W1", "text", "2026-09-01", month_only.mcu_id)
    (cluster,) = cluster_candidates([month_only, full])
    evidence = await Phase5EvidenceComponents(copy_with_text=True).execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=(cluster,)),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    (source,) = evidence.sources
    assert assess_chronology(source, as_of=assessment().request.as_of).state == "UNCERTAIN"


@pytest.mark.parametrize(
    ("dates", "state"),
    [
        # Earliest public dates on one side, but the version cited would be either one.
        ({"first_public_version": "2026-09-10", "publication_date": "2026-10-05"}, "UNCERTAIN"),
        ({"first_public_version": "2026-10-01", "publication_date": "2026-10-05"}, "UNCERTAIN"),
        ({"first_release_date": "2026-10-05"}, "UNCERTAIN"),
        ({"first_public_version": "2026-08-10"}, "PREDATES_CUTOFF"),
    ],
)
async def test_every_public_date_a_copy_carries_counts(tmp_path, dates, state) -> None:
    other = copy("crossref", "10.5555/x1", None)
    other = other.model_copy(update={"raw_metadata": other.raw_metadata | dates})
    full = copy("openalex", "https://openalex.org/W1", "text", "2026-09-01")
    (cluster,) = cluster_candidates([other, full])
    evidence = await Phase5EvidenceComponents(copy_with_text=True).execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=(cluster,)),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    (source,) = evidence.sources
    assert assess_chronology(source, as_of=assessment().request.as_of).state == state


def copy(
    provider: str, name: str, text: str | None, day: str | list[int] | None = None, mcu="mcu_a"
) -> RetrievalCandidate:
    return RetrievalCandidate(
        candidate_key=provider,
        source=SourceRef(
            provider_name=provider,
            provider_source_id=name,
            title="One work",
            canonical_url="https://doi.org/10.5555/x1",
        ),
        mcu_id=mcu,
        evidence_family=EvidenceFamily.SCHOLARLY,
        provider_name=provider,
        strategy=RetrievalStrategy.LEXICAL,
        query_id="qry_1",
        local_rank=1,
        discovered_at=datetime(2026, 1, 1, tzinfo=UTC),
        raw_metadata={"doi": "10.5555/x1"}
        | ({"abstract": text} if text else {})
        | (
            {"publication_date": day}
            if isinstance(day, str)
            else {"publication_date": None, "date_parts": {"issued": {"date-parts": [day]}}}
            if day
            else {}
        ),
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


@pytest.mark.parametrize("joined_in", ["one part", "two parts"])
@pytest.mark.parametrize(
    ("crossref", "openalex", "state"),
    [
        ("2026-09-01", "2026-10-01", "UNCERTAIN"),  # the assessment date is 26 September
        ("2026-10-01", "2026-09-01", "UNCERTAIN"),
        ("2026-08-01", "2026-09-01", "PREDATES_CUTOFF"),
        ("2026-10-01", "2026-10-02", "POST_CUTOFF"),
        (None, "2026-09-01", "PREDATES_CUTOFF"),
        ([2026, 10], "2026-09-01", "UNCERTAIN"),  # a month wholly after the date
        ([2027], "2026-09-01", "UNCERTAIN"),
        ([2026, 8], "2026-10-01", "UNCERTAIN"),
        ([2026, 9], "2026-09-01", "PREDATES_CUTOFF"),  # the month holds the date
        ([2026, 13], "2026-09-01", "PREDATES_CUTOFF"),  # no such month
    ],
)
async def test_the_choice_of_copy_never_moves_a_work_across_the_date(
    tmp_path, joined_in, crossref, openalex, state
) -> None:
    rows = [
        copy("crossref", "10.5555/x1", None, crossref),
        copy(
            "openalex",
            "https://openalex.org/W1",
            "from openalex",
            openalex,
            "mcu_a" if joined_in == "one part" else "mcu_b",
        ),
    ]
    clusters = (
        cluster_candidates(rows)
        if joined_in == "one part"
        else [c for r in rows for c in cluster_candidates([r])]
    )
    evidence = await Phase5EvidenceComponents(copy_with_text=True).execute(
        assessment=assessment(),
        research=SimpleNamespace(candidate_clusters=tuple(clusters)),  # type: ignore[arg-type]
        resolver=MetadataOnlyResolver(),
        writer=RunArtifactWriter(tmp_path),
        trace_sink=InMemoryTraceSink(),
    )
    (source,) = evidence.sources
    as_of = assessment().request.as_of
    version = next(iter(evidence.versions), None)
    assert assess_chronology(source, as_of=as_of, version=version).state == state
    assert assess_chronology(source, as_of=as_of).state == state
    withheld = any("date is withheld" in line for line in source.limitations)
    assert withheld is (state == "UNCERTAIN")
