import html
import re
from datetime import date
from typing import Final

from pydantic import Field, JsonValue

from novelty_harness.domain.ids import MCUId
from novelty_harness.ports.models import SearchPage, SearchQuery, SourceRef
from novelty_harness.providers._base import WireModel, validate_wire
from novelty_harness.providers._retrieval import NativeRequests
from novelty_harness.providers.crossref import CrossrefProvider, CrossrefWork, DateParts
from novelty_harness.providers.errors import FailureCategory, provider_error
from novelty_harness.providers.http import HTTPResult
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.retrieval.models import (
    RetrievalBatch,
    RetrievalCapabilities,
    RetrievalStrategy,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash

ABSTRACT_PROJECTION: Final = "crossref-jats-text-v1"
# Fewer words than this are a placeholder ("Abstract not available"), not an abstract.
MIN_ABSTRACT_WORDS: Final = 8
_TAG: Final = r"</?(?:[A-Za-z][\w.-]*:)?{names}(?:\s[^<>]*)?/?>"
_HEADING: Final = re.compile(
    r"<((?:jats:)?title)(?:\s[^<>]*)?>\s*(?:abstract|summary)\s*[.:]?\s*</\1>", re.IGNORECASE
)
_LATEX: Final = re.compile(r"<((?:jats:)?tex-math)(?:\s[^<>]*)?>.*?</\1>", re.DOTALL)
_INLINE: Final = re.compile(
    _TAG.format(names="(?:italic|bold|sup|sub|sc|underline|monospace|i|b|em|strong|mi|mn|mo)")
)
_ANY: Final = re.compile(_TAG.format(names=r"[A-Za-z][\w.-]*"))
# Some publishers send their markup escaped a second time. Only plain marks are taken there,
# and only when one is closed: "a<b and c>d" is then a comparison, not a tag.
_ESCAPED_INLINE: Final = re.compile(r"</?(?:jats:)?(?:italic|bold|sup|sub|i|b|em|strong)>")
_ESCAPED: Final = re.compile(r"</?(?:jats:)?(?:p|sec|title|div|br)\s*/?>")


def abstract_text(markup: JsonValue) -> str | None:
    """A Crossref abstract as plain text (ADR-156): the markup removed, every word kept.

    Inline marks leave no gap (CO<sub>2</sub> is CO2); any other tag is a space. The
    heading "Abstract" and LaTeX copies of a formula go. A bare "<" in the text stays."""
    if not isinstance(markup, str):
        return None
    text = _LATEX.sub(" ", _HEADING.sub(" ", markup))
    text = html.unescape(_ANY.sub(" ", _INLINE.sub("", text)))
    if "</" in text:
        text = _ESCAPED.sub(" ", _ESCAPED_INLINE.sub("", text))
    text = " ".join(text.split())
    return text if len(text.split()) >= MIN_ABSTRACT_WORDS else None


def _raw_abstracts(data: JsonValue) -> dict[str, JsonValue]:
    """The abstract of each item by DOI, read beside the wire model so it stays unchanged."""
    message = data.get("message") if isinstance(data, dict) else None
    items = message.get("items") if isinstance(message, dict) else None
    return {
        str(item["DOI"]): item["abstract"]
        for item in (items if isinstance(items, list) else ())
        if isinstance(item, dict) and item.get("DOI") and "abstract" in item
    }


class RichWork(CrossrefWork):
    issued: DateParts | None = None
    created: DateParts | None = None
    deposited: DateParts | None = None
    indexed: DateParts | None = None


class RichMessage(WireModel):
    items: list[RichWork]
    next_cursor: str | None = Field(default=None, alias="next-cursor")


class RichResponse(WireModel):
    status: str
    message: RichMessage


class CrossrefRetrievalProvider(CrossrefProvider, NativeRequests):
    # ADR-156 (Proposed): off keeps every record as it was, without its abstract.
    carry_abstracts: bool = False

    def min_interval(self) -> float:
        return 1 / 3 if self.mailto and self.mailto.resolve() else 1

    async def retrieval_capabilities(self) -> RetrievalCapabilities:
        strategies = frozenset(
            {
                RetrievalStrategy.LEXICAL,
                RetrievalStrategy.RELATIONAL,
                RetrievalStrategy.HISTORICAL_TERM,
                RetrievalStrategy.ADJACENT_DOMAIN,
            }
        )
        return RetrievalCapabilities(
            strategies=strategies,
            paginated_strategies=strategies,
            limitations=(
                "Bibliographic matching only; changing cursor result sets may omit/repeat records",
            ),
        )

    def parse(
        self, data: JsonValue, result: HTTPResult, query: SearchQuery, cutoff: date
    ) -> tuple[SearchPage, tuple[str, ...]]:
        wire = validate_wire(
            RichResponse, data, provider=self.name, query_id=query.query_id, result=result
        )
        page, notes = super().parse(data, result, query, cutoff)
        by_id = {
            w.doi
            or "metadata_"
            + canonical_hash(
                CrossrefWork.model_validate(w.model_dump(by_alias=True)).model_dump(mode="json")
            ): w
            for w in wire.message.items
        }
        for hit in page.results:
            work = by_id.get(hit.source.provider_source_id)
            if work:
                full_dates: list[date] = []
                for field in (work.published, work.published_print, work.published_online):
                    for parts in field.parts if field is not None else ():
                        if len(parts) != 3:
                            continue
                        try:
                            full_dates.append(date(*parts))
                        except (ValueError, OverflowError):
                            continue
                # The legacy screening projection pads partial dates; native chronology must not.
                hit.metadata["publication_date"] = (
                    min(full_dates).isoformat() if full_dates else None
                )
                hit.metadata["date_parts"] = {
                    k: v
                    for k, v in work.model_dump(mode="json", by_alias=True).items()
                    if k
                    in {
                        "published",
                        "published-online",
                        "published-print",
                        "issued",
                        "created",
                        "deposited",
                        "indexed",
                    }
                }
        if self.carry_abstracts:
            abstracts = _raw_abstracts(data)
            for hit in page.results:
                text = abstract_text(abstracts.get(hit.source.provider_source_id))
                if text is not None:
                    hit.metadata["abstract"] = text
                    hit.metadata["abstract_projection"] = ABSTRACT_PROJECTION
        requested = result.response.request.url.params.get("rows", "25")
        if len(wire.message.items) < int(requested):
            page.next_cursor = None
        return page, notes

    async def retrieve(
        self,
        *,
        intent: SearchIntent,
        strategy: RetrievalStrategy,
        as_of: date,
        cursor: str | None = None,
        rank_offset: int = 0,
    ) -> RetrievalBatch:
        return await self.text_retrieve(
            intent=intent, strategy=strategy, as_of=as_of, cursor=cursor, rank_offset=rank_offset
        )

    async def expand(
        self,
        *,
        source: SourceRef,
        strategy: RetrievalStrategy,
        as_of: date,
        mcu_id: MCUId | None = None,
        cursor: str | None = None,
        rank_offset: int = 0,
    ) -> RetrievalBatch:
        raise provider_error(
            self.name,
            FailureCategory.CAPABILITY_MISMATCH,
            "Crossref has no native citation/entity expansion",
        )
