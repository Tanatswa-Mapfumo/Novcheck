from copy import deepcopy
from datetime import date

from pydantic import Field, FiniteFloat, JsonValue

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.ports.models import SearchPage, SearchQuery, SearchResult, SourceRef
from novelty_harness.providers._base import HTTPSearchAdapter, WireModel, validate_wire
from novelty_harness.providers.errors import FailureCategory, provider_error
from novelty_harness.providers.http import HTTPResult
from novelty_harness.providers.registry import ProviderDescriptor
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.provider_queries import CompiledProviderQuery


class OpenAlexCompiler:
    def compile(self, intent: SearchIntent, *, as_of: date) -> CompiledProviderQuery:
        if intent.evidence_family != EvidenceFamily.SCHOLARLY or intent.filters:
            raise provider_error(
                "openalex",
                FailureCategory.CAPABILITY_MISMATCH,
                "Only scholarly text screening without extra filters supported",
                intent.query_id,
            )
        return CompiledProviderQuery(
            query_id=intent.query_id,
            provider_name="openalex",
            evidence_family=intent.evidence_family,
            endpoint="https://api.openalex.org/works",
            method="GET",
            params={
                "search": intent.text,
                "filter": "to_publication_date:" + as_of.isoformat(),
                "per_page": 25,
                "cursor": "*",
            },
            compilation_notes=("Works text screening only; no semantic or citation expansion",),
        )


class Work(WireModel):
    id: NonBlankText
    title: str | None = None
    doi: str | None = None
    publication_date: str | None = None
    publication_year: int | None = None
    relevance_score: FiniteFloat | None = None
    authorships: list[JsonValue] = Field(default_factory=lambda: list[JsonValue]())
    # Validated per work by _decode_abstract_index so one bad index cannot fail the page.
    abstract_inverted_index: JsonValue = None


GAP_MARKER = "\u2026"
PROJECTION = "openalex-inverted-index-v1"
GAPPED_PROJECTION = "openalex-inverted-index-gapped-v1"


class MalformedAbstractIndex(ValueError):
    """The work keeps its record; only its abstract is dropped (reason is a fixed phrase)."""


def _decode_abstract_index(index: JsonValue) -> tuple[str | None, str | None]:
    """Reconstruct positioned tokens with single spaces, never original whitespace.

    Returns (text, gap_note). Positions are decoded in sorted order; OpenAlex indexes can
    skip positions, which is reported rather than fatal. Every gap (including a leading one
    when the first position is above 0) is shown as GAP_MARKER so words that were apart in
    the source are never joined into a phrase. Only supplied positions are stored, so a
    huge position never allocates the gap.
    """
    if not isinstance(index, dict):
        raise MalformedAbstractIndex("index not an object")
    ordered: dict[int, str] = {}
    for word, positions in index.items():
        if not word.strip():
            raise MalformedAbstractIndex("blank word")
        if not isinstance(positions, list):
            raise MalformedAbstractIndex("positions not a list")
        if not positions:
            raise MalformedAbstractIndex("word without positions")
        for position in positions:
            if type(position) is not int:
                raise MalformedAbstractIndex("non-integer position")
            if position < 0:
                raise MalformedAbstractIndex("negative position")
            if position in ordered:
                raise MalformedAbstractIndex("duplicate position")
            ordered[position] = word
    if not ordered:
        return None, None
    positions = sorted(ordered)
    if positions[-1] == len(positions) - 1:
        return " ".join(ordered[position] for position in positions), None
    tokens: list[str] = []
    previous = -1
    for position in positions:
        if position != previous + 1:
            tokens.append(GAP_MARKER)
        tokens.append(ordered[position])
        previous = position
    gap = f"abstract positions gapped: {len(positions)} tokens, max position {positions[-1]}"
    return " ".join(tokens), gap


class WorksMeta(WireModel):
    next_cursor: str | None = None
    count: int = Field(ge=0)


class WorksResponse(WireModel):
    meta: WorksMeta
    results: list[Work]


class OpenAlexProvider(HTTPSearchAdapter):
    name = "openalex"
    openalex_abstract_positions = True
    compiler = OpenAlexCompiler()
    descriptor = ProviderDescriptor(
        name=name,
        evidence_families=frozenset({EvidenceFamily.SCHOLARLY}),
        search_capabilities=frozenset({"works-text", "publication-cutoff"}),
        auth_mode="optional-bearer",
        supports_pagination=True,
    )

    def parse(
        self, data: JsonValue, result: HTTPResult, query: SearchQuery, cutoff: date
    ) -> tuple[SearchPage, tuple[str, ...]]:
        wire = validate_wire(
            WorksResponse, data, provider=self.name, query_id=query.query_id, result=result
        )
        hits: list[SearchResult] = []
        notes: list[str] = []
        for rank, work in enumerate(wire.results, 1):
            published: date | None = None
            if work.publication_date:
                try:
                    published = date.fromisoformat(work.publication_date)
                except ValueError:
                    notes.append("Invalid publication date; chronology unresolved")
            if published is not None and published > cutoff:
                notes.append("Post-cutoff record omitted from screening results")
                continue
            if published is None:
                notes.append("Publication date unavailable; chronology unresolved")
            metadata: dict[str, JsonValue] = {
                "doi": work.doi,
                "publication_date": work.publication_date,
                "publication_year": work.publication_year,
                "authors": work.authorships,
                "abstract_available": work.abstract_inverted_index is not None,
                "provider_local_score": work.relevance_score,
            }
            if work.abstract_inverted_index is not None:
                label = "OpenAlex " + work.id.removeprefix("https://openalex.org/") + ": "
                try:
                    abstract, gap = _decode_abstract_index(work.abstract_inverted_index)
                except MalformedAbstractIndex as error:
                    # Keep the work without abstract text, so it cannot map to a passage.
                    issue = f"abstract index malformed ({error}); abstract dropped"
                    metadata.update(abstract_available=False, abstract_index_note=issue)
                    notes.append(label + issue)
                else:
                    metadata.update(
                        abstract=abstract,
                        abstract_inverted_index=deepcopy(work.abstract_inverted_index),
                        abstract_projection=PROJECTION if gap is None else GAPPED_PROJECTION,
                    )
                    if gap is not None:
                        metadata["abstract_index_note"] = gap
                        notes.append(label + gap + "; gaps marked with \u2026")
                    if abstract is None:
                        notes.append("OpenAlex supplied an empty abstract index; no abstract text")
            hits.append(
                SearchResult(
                    source=SourceRef(
                        provider_name=self.name,
                        provider_source_id=work.id,
                        title=work.title,
                        canonical_url=work.id,
                    ),
                    rank=rank,
                    metadata=metadata,
                )
            )
        return SearchPage(results=hits, next_cursor=wire.meta.next_cursor, call=result.call), tuple(
            notes
        )
