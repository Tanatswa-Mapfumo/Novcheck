"""ADR-137 (Proposed): source-guard-v1, for yardstick runs.

Applied to every provider page before any result reaches screening or retrieval:

- a result is kept only when its whole publication period lies on or before the
  run's cut-off (its ``as_of``): a Crossref date keeps the precision the provider
  gave (a year or a month is its last day), and a date on the first of a month,
  which OpenAlex also uses for month-only and (on 1 January) year-only records, is
  read the same way; a result with no publication date is dropped (a yardstick run
  must prove chronology);
- a result whose id, DOI or URL is on the run's exclusion list is dropped.

Off unless the run settings select it. Each drop is appended to
``source-guard-v1.jsonl`` in the job (provider, source id, reason; no idea text).
"""

from __future__ import annotations

import calendar
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from novelty_harness.evidence.normalization.identifiers import (
    normalize_patent_number,
    same_patent,
)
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


# ADR-152: how a list names a whole patent family, and says its patent lookup was done.
FAMILY = "family:"
LOOKUP_DONE = "patent-lookup:done"


def patent_list_refusal(excluded: frozenset[str]) -> str | None:
    """ADR-152: why a yardstick run may not search patents with this exclusion list."""
    if LOOKUP_DONE not in excluded:
        return f"the exclusion list has no line {LOOKUP_DONE!r}: the patent lookup was not done"
    if any(normalize_patent_number(name) is not None for name in excluded):
        return "the exclusion list names a patent by number; it must name its family instead"
    if any(n.startswith(FAMILY) and not re.fullmatch(r"family:\d+", n) for n in excluded):
        return "the exclusion list holds a family number that is not a number"
    return None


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


_DATE_FIELDS = ("published", "published-online", "published-print", "issued")


def _period_end(parts: list[int]) -> date | None:
    """The last day a Crossref date-part can mean, at the precision the provider gave."""
    try:
        if len(parts) == 3:
            return date(parts[0], parts[1], parts[2])
        if len(parts) == 2:
            return date(parts[0], parts[1], calendar.monthrange(parts[0], parts[1])[1])
        if len(parts) == 1:
            return date(parts[0], 12, 31)
    except (ValueError, OverflowError, TypeError, calendar.IllegalMonthError):
        return None
    return None


def _crossref_latest(date_parts: object) -> date | None:
    """Latest possible first-publication day from Crossref date-parts, or None."""
    if not isinstance(date_parts, dict):
        return None
    ends: list[date] = []
    for key in _DATE_FIELDS:
        entry = date_parts.get(key)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(entry, dict):
            continue
        listed = entry.get("date-parts")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(listed, list):
            continue
        for item in listed:  # pyright: ignore[reportUnknownVariableType]
            if isinstance(item, list) and all(isinstance(v, int) for v in item):  # pyright: ignore[reportUnknownVariableType]
                end = _period_end([int(v) for v in item])  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
                if end is not None:
                    ends.append(end)
    return min(ends) if ends else None


def _latest_publication(result: SearchResult) -> date | None:
    return latest_publication_day(result.metadata)


def latest_publication_day(metadata: Mapping[str, object]) -> date | None:
    """The last day the result's publication period can end on, or None if undated.

    Crossref results carry ``date_parts``; their precision is kept. Any other date
    is a full day, except that a date on the first of a month may be a padded
    month-only record, and 1 January a padded year-only record, so its period runs
    to the end of that month or year.
    """
    if "date_parts" in metadata:
        return _crossref_latest(metadata["date_parts"])
    value = metadata.get("publication_date")
    if not isinstance(value, str) or not value:
        return None
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return None
    if day.day != 1:
        return day
    if day.month == 1:
        return date(day.year, 12, 31)
    return _period_end([day.year, day.month])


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
        if self._excludes_patent(result.metadata.get("patent_number")):
            return "EXCLUDED"
        family = result.metadata.get("family_id")
        if isinstance(family, str) and FAMILY + family in self.excluded:  # ADR-152
            return "EXCLUDED"
        published = _latest_publication(result)
        if published is None:
            return "UNDATED"
        if published > self.cutoff:
            return "AFTER_CUTOFF"
        return None

    def _excludes_patent(self, number: object) -> bool:
        """ADR-151: an excluded patent is excluded in every form of its number."""
        found = normalize_patent_number(number) if isinstance(number, str) else None
        if found is None:
            return False
        listed = (normalize_patent_number(name) for name in self.excluded)
        return any(same_patent(found, other) for other in listed if other is not None)

    def excludes_family(self, family_id: str | None, numbers: Iterable[str]) -> bool:
        """ADR-152: whether the family, or any of its known members, is on the list."""
        return (family_id is not None and FAMILY + family_id in self.excluded) or any(
            self._excludes_patent(number) for number in numbers
        )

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
