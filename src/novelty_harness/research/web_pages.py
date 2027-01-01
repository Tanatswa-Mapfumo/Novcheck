"""ADR-153 (Proposed): which web pages a run may use, and which words of them are read.

Pure functions. Dates on a dated test run follow ADR-137 and are stricter: a page whose
text names a later year is left out as well, because it may have been edited since. A page
without one can still have been edited, so on such a run no page is ever proof.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from novelty_harness.ports.web import WebPage
from novelty_harness.research.source_guard import latest_publication_day, normalize_source_id

Reason = Literal["undated", "after_cutoff", "names_a_later_year", "excluded"]
_YEAR: Final = re.compile(r"(?<!\d)20[0-3]\d(?!\d)")
_LEAST_TITLE_WORDS: Final = 4


def words_of(text: str) -> list[str]:
    """Lower-case words without accents or signs."""
    folded = unicodedata.normalize("NFKD", text).casefold()
    return re.findall(r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c)))


@dataclass(frozen=True)
class Exclusions:
    """The test idea's own source: its numbers (DOI, preprint, patent) and its titles."""

    numbers: frozenset[str]
    titles: tuple[str, ...]

    @classmethod
    def of(cls, numbers: Iterable[str], titles: Iterable[str]) -> Exclusions:
        """A short title is refused: it would stand in many pages, and a title that was
        left out silently would let the idea's own source through."""
        ids = frozenset(normalize_source_id(n) for n in numbers if n.strip())
        if any(len(number) < 6 for number in ids):
            raise ValueError("an excluded number is too short to look for")
        kept: list[str] = []
        for title in titles:
            forms = [title, *([title.split(":")[0]] if ":" in title else [])]
            whole, *parts = [" ".join(words_of(form)) for form in forms]
            if len(whole.split()) < _LEAST_TITLE_WORDS:
                raise ValueError("an excluded title needs at least four words")
            kept += [whole, *(p for p in parts if len(p.split()) >= _LEAST_TITLE_WORDS)]
        return cls(ids, tuple(dict.fromkeys(kept)))

    def name(self, page: WebPage) -> bool:
        """Whether the page's address, title or text names the excluded work."""
        raw = _all(page).casefold()
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(number)}(?![a-z0-9])", raw)
            for number in self.numbers
        ):
            return True
        plain = f" {' '.join(words_of(raw))} "
        return any(f" {title} " in plain for title in self.titles)


@dataclass(frozen=True)
class Admitted:
    page: WebPage
    day: str | None  # "stated by the service" when there is one; None: seen on the run's day


@dataclass(frozen=True)
class Admission:
    pages: tuple[Admitted, ...]
    dropped: dict[Reason, int]


def admit(
    pages: Iterable[WebPage], *, cutoff: date, dated_run: bool, exclusions: Exclusions | None
) -> Admission:
    """``dated_run``: the cut-off lies in the past (a test run). Then exclusions are needed.

    On an ordinary run the cut-off is today. The page exists today, so an undated page is
    used, and a date after today can only be wrong: the page is shown as undated."""
    if dated_run and exclusions is None:
        raise ValueError("a dated run needs its exclusion list")
    kept: list[Admitted] = []
    dropped: dict[Reason, int] = {}
    for page in pages:
        day = _day(page.stated_date)
        latest = latest_publication_day({"publication_date": day}) if day else None
        reason: Reason | None = None
        if exclusions is not None and exclusions.name(page):
            reason = "excluded"
        elif dated_run:
            if latest is None:
                reason = "undated"
            elif latest > cutoff:
                reason = "after_cutoff"
            elif any(int(y) > cutoff.year for y in _YEAR.findall(_all(page))):
                reason = "names_a_later_year"
        elif day is not None and date.fromisoformat(day) > cutoff:
            day = None
        if reason is None:
            kept.append(Admitted(page, day))
        else:
            dropped[reason] = dropped.get(reason, 0) + 1
    return Admission(tuple(kept), dropped)


def _all(page: WebPage) -> str:
    return " ".join((unquote(page.address), page.title, page.text))


def _day(stated: str | None) -> str | None:
    found = re.match(r"\d{4}-\d{2}-\d{2}(?!\d)", stated or "")
    if found is None:
        return None
    try:
        return date.fromisoformat(found[0]).isoformat()
    except ValueError:
        return None


def site_of(address: str) -> str:
    host = (urlsplit(address).hostname or "").casefold().rstrip(".")
    return host.removeprefix("www.")


def same_address(address: str) -> str:
    """One spelling per page, so that a page found by two searches is read once."""
    parts = urlsplit(address)
    asked = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.casefold().startswith("utm_") and k.casefold() not in {"gclid", "fbclid", "ref"}
    ]
    port = f":{parts.port}" if parts.port not in {None, 80, 443} else ""
    path = unquote(parts.path).rstrip("/")
    return f"{site_of(address)}{port}{path}" + (f"?{urlencode(sorted(asked))}" if asked else "")


GAP: Final = " […] "


def extract(text: str, phrases: Iterable[str], *, limit: int) -> str:
    """The words of the page that are read: its start, then the places where the searched
    words stand closest together. Quotes are checked against exactly this text, and a quote
    cannot cross a gap, because the gap's sign is no part of any page's words."""
    text = text.replace(GAP.strip(), "...")
    if len(text) <= limit:
        return text
    wanted = {w for phrase in phrases for w in words_of(phrase) if len(w) > 2}
    size = max(80, limit // 6)
    blocks = [(n, min(n + size, len(text))) for n in range(0, len(text), size)]
    first = 2  # blocks of the page's start
    scored = sorted(
        range(first, len(blocks)),
        key=lambda n: (-len(wanted & set(words_of(text[slice(*blocks[n])]))), n),
    )
    places = [n for n in scored if wanted & set(words_of(text[slice(*blocks[n])]))] or list(
        range(first, len(blocks))
    )
    chosen: set[int] = {0, 1}
    for n in places:
        if _length(text, blocks, chosen | {n}) > limit:
            break
        chosen.add(n)
    return GAP.join(_runs(text, blocks, chosen))


def _runs(text: str, blocks: list[tuple[int, int]], chosen: set[int]) -> list[str]:
    runs: list[list[int]] = []
    for n in sorted(chosen):
        if runs and runs[-1][1] == blocks[n][0]:
            runs[-1][1] = blocks[n][1]
        else:
            runs.append(list(blocks[n]))
    return [text[a:b].strip() for a, b in runs]


def _length(text: str, blocks: list[tuple[int, int]], chosen: set[int]) -> int:
    return len(GAP.join(_runs(text, blocks, chosen)))
