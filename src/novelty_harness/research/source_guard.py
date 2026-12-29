"""ADR-137 (Proposed): source-guard-v1, for yardstick runs.

Applied to every provider page before any result reaches screening or retrieval:

- a result dated after the run's cut-off (its ``as_of``) is dropped, and so is a
  result with no publication date (a yardstick run must prove chronology);
- a result whose id, DOI or URL is on the run's exclusion list is dropped.

Off unless the run settings select it. Each drop is appended to
``source-guard-v1.jsonl`` in the job (provider, source id, reason; no idea text).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from novelty_harness.ports.models import SearchPage, SearchResult

RULE = "source-guard-v1"
RECORD = "source-guard-v1.jsonl"
_PREFIXES = (
    "https://www.doi.org/",
    "http://www.doi.org/",
    "https://api.openalex.org/works/",
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
    "https://openalex.org/",
    "http://openalex.org/",
)


def normalize_source_id(value: str) -> str:
    """One spelling per id: lower case, no DOI or OpenAlex prefix, no trailing slash."""
    text = unquote(value.strip()).lower()
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    return text.rstrip("/")


def parse_exclusions(raw: str) -> frozenset[str]:
    """Comma- or newline-separated ids; blank entries and lines starting "#" are ignored."""
    return frozenset(
        normalize_source_id(p)
        for p in re.split(r"[,\n]", raw)
        if p.strip() and not p.strip().startswith("#")
    )


def _publication_date(result: SearchResult) -> date | None:
    value = result.metadata.get("publication_date")
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


@dataclass
class SourceGuard:
    cutoff: date
    excluded: frozenset[str]
    record: Path | None = None
    dropped: list[dict[str, str]] = field(default_factory=list[dict[str, str]])

    def reason(self, result: SearchResult) -> str | None:
        names = {result.source.provider_source_id, result.source.canonical_url or ""}
        doi = result.metadata.get("doi")
        if isinstance(doi, str):
            names.add(doi)
        if {normalize_source_id(n) for n in names if n} & self.excluded:
            return "EXCLUDED"
        published = _publication_date(result)
        if published is None:
            return "UNDATED"
        if published > self.cutoff:
            return "AFTER_CUTOFF"
        return None

    def apply(self, page: SearchPage) -> SearchPage:
        kept: list[SearchResult] = []
        for result in page.results:
            why = self.reason(result)
            if why is None:
                kept.append(result)
                continue
            row = {
                "provider": result.source.provider_name,
                "source_id": result.source.provider_source_id,
                "reason": why,
            }
            self.dropped.append(row)
            if self.record is not None:
                with self.record.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, sort_keys=True) + "\n")
        if len(kept) == len(page.results):
            return page
        return page.model_copy(update={"results": kept})
