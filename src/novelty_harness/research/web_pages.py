"""ADR-153 (Proposed): which web pages a run may use, and which words of them are read.

Pure functions. Dates on a dated test run follow ADR-137 and are stricter: a page whose
text names a later year is left out as well, because it may have been edited since. A page
without one can still have been edited, so on such a run no page is ever proof.
"""

from __future__ import annotations

import html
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
_TITLE_START: Final = 6  # a longer title is also found by its first words: pages cut titles
_ARXIV: Final = re.compile(
    r"(?:(?:https?://)?arxiv(?:\.org/(?:abs|pdf)/|[:./]*))?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?"
)
_DOI: Final = re.compile(r"(10\.\d{4,9})/(\S+)")
_PATENT: Final = re.compile(r"[a-z]{2}[\s/]*(\d[\d\s,./-]*?)\s*(?:[a-z]\d?)?")


def readable(text: str) -> str:
    """Lower case, without accents, invisible signs, and codes for signs or letters."""
    for _ in range(2):
        text = html.unescape(unquote(text))
    folded = unicodedata.normalize("NFKD", text)
    return "".join(
        c for c in folded if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    ).casefold()


def words_of(text: str) -> list[str]:
    """Lower-case words without accents or signs."""
    return re.findall(r"[^\W_]+", readable(text))


def stem(word: str) -> str:
    for ending in ("ing", "ers", "er", "es", "ed", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def _number_pattern(listed: str) -> str:
    """How one listed number may stand in a page. Where in doubt it finds too much."""
    number = normalize_source_id(listed)
    if (work := _ARXIV.fullmatch(number)) or (
        work := _ARXIV.fullmatch(number.removeprefix("10.48550/"))
    ):
        return rf"(?<![\d.]){re.escape(work[1])}(?!\d)"
    if doi := _DOI.fullmatch(number):
        whole = re.escape(number)
        # Publishers' addresses often hold only the part after the slash.
        alone = len(doi[2]) >= 8 and any(c.isdigit() for c in doi[2])
        either = f"(?:{whole}|{re.escape(doi[2])})" if alone else whole
        return rf"(?<![a-z0-9]){either}(?![a-uw-z0-9]|v(?!\d))"
    if patent := _PATENT.fullmatch(number):
        digits = re.sub(r"\D", "", patent[1]).lstrip("0")
        if len(digits) >= 6:
            return r"(?<!\d)0*" + r"[\s,./-]{0,3}".join(digits) + r"(?!\d)"
    if len(number) < 6:
        raise ValueError("an excluded number is too short to look for")
    return rf"(?<![a-z0-9]){re.escape(number)}(?![a-z0-9])"


def _title_words(text: str) -> str:
    return " ".join(w for w in words_of(text) if w != "and")  # "&" and "and" are one


@dataclass(frozen=True)
class Exclusions:
    """The test idea's own source: its numbers (DOI, preprint, patent) and its titles."""

    numbers: tuple[re.Pattern[str], ...]
    titles: tuple[str, ...]

    @classmethod
    def of(cls, numbers: Iterable[str], titles: Iterable[str]) -> Exclusions:
        """At least one title is needed: every source has one. What cannot be looked for
        is refused, because leaving it out silently would let the source through."""
        found = [re.compile(_number_pattern(n)) for n in numbers if n.strip()]
        kept: list[str] = []
        for title in titles:
            whole = _title_words(title)
            if len(whole.split()) < _LEAST_TITLE_WORDS:
                raise ValueError("an excluded title needs at least four words")
            main = _title_words(title.split(":")[0])
            kept += [whole, " ".join(whole.split()[:_TITLE_START])]
            kept += [main] if len(main.split()) >= _LEAST_TITLE_WORDS else []
        if not kept:
            raise ValueError("an exclusion list needs the title of the idea's own source")
        return cls(tuple(found), tuple(dict.fromkeys(kept)))

    def name(self, text: str) -> bool:
        """Whether the text names the excluded work. For pages, and for search phrases."""
        raw, plain = readable(text), f" {_title_words(text)} "
        return any(number.search(raw) for number in self.numbers) or any(
            f" {title} " in plain for title in self.titles
        )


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
        if exclusions is not None and exclusions.name(_all(page)):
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
    wanted = {stem(w) for phrase in phrases for w in words_of(phrase) if len(w) > 2}
    blocks = _blocks(text, max(80, limit // 6))
    hits = [len(wanted & {stem(w) for w in words_of(text[a:b])}) for a, b in blocks]
    best = sorted((n for n, hit in enumerate(hits) if hit), key=lambda n: (-hits[n], n))
    # The start, the best places, what follows each of them, and then the page in order.
    order = [0, 1, *best, *(n + 1 for n in best), *range(len(blocks))]
    chosen: set[int] = set()
    for n in order:
        if n < len(blocks) and _length(text, blocks, chosen | {n}) <= limit:
            chosen.add(n)
    return GAP.join(_runs(text, blocks, chosen))


def _blocks(text: str, size: int) -> list[tuple[int, int]]:
    """Blocks of at most ``size`` letters that end with a sentence where they can, else
    with a word: a cut inside a sentence could take away its "not"."""
    blocks: list[tuple[int, int]] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start:end]
            ends = [m.end() for m in re.finditer(r"[.!?]\s|[。！？]", window)]
            space = window.rfind(" ") + 1
            end = start + (ends[-1] if ends else space or size)
        blocks.append((start, end))
        start = end
    return blocks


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
