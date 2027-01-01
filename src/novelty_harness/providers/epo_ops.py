"""ADR-151 (Proposed): patents from the EPO's Open Patent Services (OPS 3.2).

Not registered on any live path. Built from the EPO's published description of the
service; nothing here has met the live service yet (``scripts/epo_live_check.py``).

One search request returns title, abstract, applicants and dates, so every patent kept
can be compared. OPS documents no relevance order, so a page is ordered here by how many
of the query's own words a patent's title and abstract hold.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Final, Literal, Protocol
from xml.etree import ElementTree

from pydantic import JsonValue

from novelty_harness.domain.enums import EvidenceFamily, TraceStatus
from novelty_harness.domain.ids import MCUId
from novelty_harness.ports.models import SearchPage, SearchQuery, SearchResult, SourceRef
from novelty_harness.ports.retrieval_audit import BudgetExhausted, RetrievalRequestEvent
from novelty_harness.providers._retrieval import NativeRequests
from novelty_harness.providers.errors import FailureCategory, ProviderError, provider_error
from novelty_harness.providers.http import HTTPResult, HTTPRuntime
from novelty_harness.providers.registry import ProviderDescriptor
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.provider_queries import BOOLEAN_OR_PROXIMITY, CompiledProviderQuery
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.retrieval.executor import strategy_for
from novelty_harness.research.retrieval.models import (
    RetrievalBatch,
    RetrievalCapabilities,
    RetrievalStrategy,
)

SEARCH_URL: Final = "https://ops.epo.org/3.2/rest-services/published-data/search/biblio,abstract"
TOKEN_URL: Final = "https://ops.epo.org/3.2/auth/accesstoken"
PAGE: Final = 25  # patents read per request; the caller's share is cut after ordering
MAX_WORDS: Final = 6
FEWER_WORDS: Final = 3
SECONDS_BETWEEN: Final = 6.0  # the EPO asks for no more than ten searches a minute
ORDER_RULE: Final = "query-word-overlap-v1"
LONGEST_WAIT: Final = 120.0  # a suspension can be told as Retry-After: 60000
UNAVAILABLE: Final = "not available through ops"  # the text of a withheld record
_TOKEN_SECONDS: Final = 1200
_WORD: Final = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
_PLAIN: Final = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_COMMON: Final = frozenset(
    "a an and are as at based be been between by can comprising device each for from has have "
    "having in including into is it its means method more of on one or other over said same "
    "such system than that the their then thereof these this to two under use used using "
    "via when where wherein which while with within without apparatus".split()
)


class SecretSource(Protocol):
    """Anything that can hand over one private value, such as ``CredentialRef``."""

    def resolve(self) -> str | None: ...


def split_words(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The text's distinct words that carry meaning, in order, and those left out.

    Accents are folded. A word of one or two letters counts only when written in capitals
    or with a digit (UV, AI, 3D). A word in another script is left out, and said to be."""
    kept: list[str] = []
    left: list[str] = []
    shouted = text.isupper()
    for word in _WORD.findall(unicodedata.normalize("NFC", text)):
        folded = unicodedata.normalize("NFKD", word)
        plain = "".join(c for c in folded if not unicodedata.combining(c)).casefold()
        if plain in _COMMON and (shouted or len(word) < 2 or not word.isupper()):
            continue  # but CAN and IT, in capitals within ordinary text, are terms
        short = len(plain) < 3 and not (
            len(plain) == 2 and (word.isupper() or any(c.isdigit() for c in word))
        )
        (left if short or not _PLAIN.fullmatch(plain) else kept).append(
            word if short or not _PLAIN.fullmatch(plain) else plain
        )
    return tuple(dict.fromkeys(kept)), tuple(dict.fromkeys(left))


def content_words(text: str) -> tuple[str, ...]:
    return split_words(text)[0]


def has_fewer_words(text: str) -> bool:
    """Whether a search with fewer words than the query's own is possible."""
    return min(len(content_words(text)), MAX_WORDS) > FEWER_WORDS


def _cql(words: Sequence[str], as_of: date) -> str:
    return f'ta all "{" ".join(words)}" and pd<={as_of:%Y%m%d}'


class EpoOpsCompiler:
    def compile(self, intent: SearchIntent, *, as_of: date) -> CompiledProviderQuery:
        words, left = split_words(intent.text)
        if (
            intent.evidence_family != EvidenceFamily.PATENT
            or intent.filters
            or BOOLEAN_OR_PROXIMITY.search(intent.text)
            or not words
        ):
            raise provider_error(
                "epo_ops",
                FailureCategory.CAPABILITY_MISMATCH,
                "Only plain-word patent searches without extra filters supported",
                intent.query_id,
            )
        notes = ["Patent title and abstract words only; no claims, classes or full text"]
        if left:
            notes.append(f"Query words not searchable and left out: {len(left)}")
        if len(words) > MAX_WORDS:
            notes.append(f"Query cut to its first {MAX_WORDS} content words")
        return CompiledProviderQuery(
            query_id=intent.query_id,
            provider_name="epo_ops",
            evidence_family=intent.evidence_family,
            endpoint=SEARCH_URL,
            method="GET",
            params={"q": _cql(words[:MAX_WORDS], as_of), "Range": f"1-{PAGE}"},
            compilation_notes=tuple(notes),
        )


def _name(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _all(element: ElementTree.Element, *path: str) -> list[ElementTree.Element]:
    """Descendants reached by child steps of these local names, whatever the namespace."""
    found = [element]
    for step in path:
        found = [child for parent in found for child in parent if _name(child) == step]
    return found


def _text(element: ElementTree.Element) -> str:
    """The text with a space at paragraph and line breaks, and none at other tags (CO2)."""

    def walk(node: ElementTree.Element) -> str:
        inside = (node.text or "") + "".join(walk(child) + (child.tail or "") for child in node)
        return f" {inside} " if _name(node) in {"p", "br"} else inside

    return " ".join(walk(element).split())


def _day(value: str) -> date | None:
    if not re.fullmatch(r"\d{8}", value):
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError:
        return None


def _first_day(ids: Sequence[ElementTree.Element]) -> date | None:
    days = [d for i in ids for e in _all(i, "date") if (d := _day(_text(e))) is not None]
    return min(days, default=None)


def _english(elements: Sequence[ElementTree.Element]) -> str | None:
    """The English text, or else the first there is."""
    texts = [(e.get("lang", "").casefold() != "en", _text(e)) for e in elements if _text(e)]
    return min(texts, key=lambda t: t[0])[1] if texts else None


def read_documents(
    root: ElementTree.Element, notes: list[str] | None = None
) -> list[dict[str, JsonValue]]:
    """One plain record per patent document on the page, in the service's own order. How
    many could not be used is added to ``notes``."""
    empty = foreign = 0
    rows: list[dict[str, JsonValue]] = []
    for document in (e for e in root.iter() if _name(e) == "exchange-document"):
        country, number = document.get("country", ""), document.get("doc-number", "")
        if not country or not number:
            continue
        data = _all(document, "bibliographic-data")
        published = _first_day(
            [i for d in data for i in _all(d, "publication-reference", "document-id")]
        )
        priority = _first_day(
            [i for d in data for i in _all(d, "priority-claims", "priority-claim", "document-id")]
        )
        names = [
            (a.get("data-format", "") != "epodoc", _text(n))
            for d in data
            for a in _all(d, "parties", "applicants", "applicant")
            for n in _all(a, "applicant-name", "name")
            if _text(n)
        ]
        one_format = [n for other, n in names if other == min(o for o, _ in names)]
        title = _english([t for d in data for t in _all(d, "invention-title")])
        abstracts = _all(document, "abstract")
        abstract = _english([a for a in abstracts if a.get("lang", "").casefold() == "en"])
        shown = f"{title or ''} {abstract or ''}".casefold()
        if not shown.strip() or UNAVAILABLE in shown:
            empty += 1  # nothing in it to compare, or a placeholder for a withheld record
            continue
        foreign += abstract is None and _english(abstracts) is not None
        rows.append(
            {
                "number": f"{country}{number}{document.get('kind', '')}",
                "family_id": document.get("family-id"),
                "title": title,
                "abstract": abstract,
                "applicants": list[JsonValue](dict.fromkeys(one_format)),
                "published": published.isoformat() if published else None,
                "priority": priority.isoformat() if priority else None,
            }
        )
    if empty and notes is not None:
        notes.append(f"{empty} records without title and abstract, or withheld, left out")
    if foreign and notes is not None:  # ADR-152: only an English abstract is compared
        notes.append(f"{foreign} records with an abstract in another language only")
    return rows


def family_numbers(root: ElementTree.Element) -> dict[str, str | None]:
    """ADR-152: every patent number on the page and its family, whatever else is missing."""
    found: dict[str, str | None] = {}
    for e in (e for e in root.iter() if _name(e) == "exchange-document"):
        number = f"{e.get('country', '')}{e.get('doc-number', '')}{e.get('kind', '')}"
        found[number] = e.get("family-id") or found.get(number)
    return found


def _fullness(row: dict[str, JsonValue]) -> tuple[bool, bool, bool]:
    return bool(row["abstract"]), bool(row["published"]), bool(row["title"])


def one_per_family(
    rows: Sequence[dict[str, JsonValue]],
) -> list[tuple[dict[str, JsonValue], list[str]]]:
    """An invention filed in several countries takes one place on a page: its earliest
    publication that has an abstract, or its earliest if none has. With each, the numbers
    of the others."""
    distinct: dict[str, dict[str, JsonValue]] = {}
    for row in rows:  # of a number listed twice, the fuller record; the first if equal
        number = str(row["number"])
        known = distinct.get(number)
        if known is None or _fullness(row) > _fullness(known):
            distinct[number] = row
    groups: dict[str, list[dict[str, JsonValue]]] = {}
    for row in distinct.values():
        groups.setdefault(str(row["family_id"] or row["number"]), []).append(row)
    chosen: list[tuple[dict[str, JsonValue], list[str]]] = []
    for group in groups.values():
        best = min(
            group, key=lambda r: (not r["abstract"], r["published"] is None, str(r["published"]))
        )
        chosen.append((best, [str(r["number"]) for r in group if r is not best]))
    return chosen


class _Token:
    """The access token. Printed, copied into text or pickled, it shows nothing."""

    __slots__ = ("_value", "until")

    def __init__(self, value: str, until: float) -> None:
        self._value, self.until = value, until

    def header(self) -> str:
        return "Bearer " + self._value

    def __repr__(self) -> str:
        return "Token(hidden)"

    def __reduce__(self) -> str:
        raise TypeError("the access token is not written anywhere")


class EpoOpsProvider(NativeRequests):
    name = "epo_ops"
    compiler = EpoOpsCompiler()
    descriptor = ProviderDescriptor(
        name=name,
        evidence_families=frozenset({EvidenceFamily.PATENT}),
        search_capabilities=frozenset({"title-abstract-words", "publication-cutoff"}),
        auth_mode="required-oauth-client-credentials",
        supports_pagination=False,
    )

    def __init__(self, runtime: HTTPRuntime, *, key: SecretSource, secret: SecretSource) -> None:
        if runtime.attempts or runtime.request_guards or runtime.reserved_for is not None:
            raise ValueError("the EPO provider needs an HTTP runtime of its own")
        runtime.reserved_for = self.name
        super().__init__(runtime)
        self._key, self._secret = key, secret
        self._token: _Token | None = None
        self._pace = SECONDS_BETWEEN
        # ADR-152: every patent number seen on any page and its family, noted before any
        # record is left out, so that a family can be excluded by any of its members.
        self.families_seen: dict[str, str | None] = {}
        # ADR-152: a caller with few requests asks for one of the two searches at a time.
        self.words: Literal["all, then fewer", "all", "fewer"] = "all, then fewer"
        runtime.longest_waits[self.name] = LONGEST_WAIT

    def min_interval(self) -> float:
        return self._pace

    def headers(self) -> dict[str, str]:
        headers = {"User-Agent": "novcheck/0.1", "Accept": "application/xml"}
        if self._token is not None:
            headers["Authorization"] = self._token.header()
        return headers

    async def retrieval_capabilities(self) -> RetrievalCapabilities:
        return RetrievalCapabilities(
            strategies=frozenset(
                {
                    RetrievalStrategy.LEXICAL,
                    RetrievalStrategy.RELATIONAL,
                    RetrievalStrategy.HISTORICAL_TERM,
                    RetrievalStrategy.ADJACENT_DOMAIN,
                }
            ),
            paginated_strategies=frozenset(),
            max_requests_per_action=6,  # two searches, one repeated, each with a new token
            limitations=(
                "Title and abstract words only; the service documents no relevance order, so "
                f"the first {PAGE} matches are ordered here ({ORDER_RULE})",
            ),
        )

    async def authorize(self, query_id: str) -> None:
        """Fetch an access token when there is none or it is about to run out. This is one
        wire request like any other: guarded, counted and recorded, without its secrets."""
        now = self.runtime.clock().timestamp()
        if self._token is not None and now < self._token.until:
            return
        self._token = None
        key, secret = self._key.resolve(), self._secret.resolve()
        if not key or not secret:
            raise provider_error(
                self.name,
                FailureCategory.AUTHENTICATION_FAILURE,
                "EPO key and secret are not configured",
                query_id,
            )
        basic = base64.b64encode(f"{key}:{secret}".encode()).decode()
        start, call, failure = len(self.runtime.attempts), None, None
        try:
            result = await self.runtime.request(
                provider=self.name,
                query_id=query_id,
                method="POST",
                endpoint=TOKEN_URL,
                headers={
                    "User-Agent": "novcheck/0.1",
                    "Accept": "application/json",
                    "Authorization": "Basic " + basic,
                },
                form={"grant_type": "client_credentials"},
                min_interval=1,
            )
            call = result.call
        except ProviderError as error:
            call, failure = error.failure.call, error.failure.category.value
            raise
        except BudgetExhausted:
            failure = "BUDGET_STOPPED"
            raise
        except BaseException as error:
            failure = type(error).__name__
            raise
        finally:
            events: list[RetrievalRequestEvent] = getattr(self, "_request_events", [])
            events.append(
                RetrievalRequestEvent(
                    compiled_query=CompiledProviderQuery(
                        query_id=query_id,
                        provider_name=self.name,
                        evidence_family=EvidenceFamily.PATENT,
                        endpoint=TOKEN_URL,
                        method="POST",
                        compilation_notes=("Access token request; it searches nothing",),
                    ),
                    call=call,
                    attempts=tuple(
                        a.model_dump(mode="json") for a in self.runtime.attempts[start:]
                    ),
                    failure_code=failure,
                )
            )
            self._request_events = events
        # Read here, not through parse_json, which would blank the token. Never recorded.
        try:
            answer: object = json.loads(result.response.content)
        except ValueError:
            answer = None
        token = answer.get("access_token") if isinstance(answer, Mapping) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        lasts = answer.get("expires_in") if isinstance(answer, Mapping) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]+", token):
            raise provider_error(
                self.name,
                FailureCategory.PARSE_FAILURE,
                "Access token answer not understood",
                query_id,
                result.call,
            )
        seconds = int(str(lasts)) if re.fullmatch(r"\d{1,6}", str(lasts)) else _TOKEN_SECONDS  # pyright: ignore[reportUnknownArgumentType]
        self._token = _Token(token, now + max(0, seconds - 60))

    def _read_throttle(self, result: HTTPResult) -> None:
        """OPS says after each answer how many searches a minute it now accepts."""
        found = re.search(
            r"\bsearch=[a-z]+:(\d+)", result.response.headers.get("x-throttling-control", "")
        )
        if found and int(found[1]) > 0:
            self._pace = min(60.0, max(SECONDS_BETWEEN, 60 / int(found[1])))
        elif found:
            self._pace = 60.0
        self.runtime.hold(self.name, self._pace)  # from this answer on, not from the next

    async def _find(
        self, intent: SearchIntent, *, as_of: date
    ) -> tuple[SearchPage, list[HTTPResult], list[CompiledProviderQuery], tuple[str, ...]]:
        """At most two searches: the query's words, then, if nothing matches, fewer."""
        compiled = self.compiler.compile(intent, as_of=as_of)
        words = content_words(intent.text)
        tries = [compiled]
        if self.words != "all" and has_fewer_words(intent.text):
            longest = sorted(words[:MAX_WORDS], key=lambda w: -len(w))[:FEWER_WORDS]
            fewer = [w for w in words if w in longest]
            tries.append(
                compiled.model_copy(update={"params": {**compiled.params, "q": _cql(fewer, as_of)}})
            )
        if self.words == "fewer":
            tries = tries[1:] or tries
        notes = [*compiled.compilation_notes]
        results: list[HTTPResult] = []
        sent: list[CompiledProviderQuery] = []
        page: SearchPage | None = None
        loosened = f"No match for all words; searched the {FEWER_WORDS} longest"
        renewed = False
        index = 0
        while index < len(tries):
            attempt = tries[index]
            before = self._token
            await self.authorize(intent.query_id)
            fresh = self._token is not before
            start = len(self.runtime.attempts)
            try:
                result = await self.native_request(attempt)
            except ProviderError as error:
                last = self.runtime.attempts[start:]
                call = error.failure.call
                if last and last[-1].status_code == 404 and call is not None:
                    # OPS answers 404 when a search matches nothing. That is an answer.
                    page = SearchPage(
                        results=[],
                        call=call.model_copy(
                            update={"status": TraceStatus.SUCCESS, "failure_code": None}
                        ),
                    )
                    notes.append("The service reported no matching patent")
                    index += 1
                    if index < len(tries):
                        notes.append(loosened)
                    continue
                if last and last[-1].status_code in {400, 401}:
                    self._token = None  # it may have run out early: renew it, once
                    if not renewed and not fresh:
                        renewed = True
                        continue
                raise
            index += 1
            self._read_throttle(result)
            results.append(result)
            sent.append(attempt)
            page, more = self.parse(None, result, _query(intent), as_of)
            notes += more
            if page.results:
                break
            if index < len(tries):
                notes.append(loosened)
        assert page is not None
        return page, results, sent, tuple(dict.fromkeys(notes))

    def parse(
        self, data: JsonValue, result: HTTPResult, query: SearchQuery, cutoff: date
    ) -> tuple[SearchPage, tuple[str, ...]]:
        """``data`` is unused: the answer is XML and is read from ``result``."""
        root = self.runtime.parse_xml(result, provider=self.name, query_id=query.query_id)
        notes: list[str] = []
        rows: list[dict[str, JsonValue]] = []
        for number, family in family_numbers(root).items():
            # A later sighting without a family does not undo an earlier one with it.
            self.families_seen[number] = family or self.families_seen.get(number)
        for row in read_documents(root, notes):
            if row["published"] is None:
                notes.append("Publication date unavailable; chronology unresolved")
            elif date.fromisoformat(str(row["published"])) > cutoff:
                notes.append("Post-cutoff record omitted from screening results")
                continue
            rows.append(row)
        words = content_words(query.text)

        def overlap(row: dict[str, JsonValue]) -> int:
            title = set(content_words(str(row["title"] or "")))
            abstract = set(content_words(str(row["abstract"] or "")))
            return sum(2 * (w in title) + (w in abstract) for w in words)

        ordered = sorted(one_per_family(rows), key=lambda r: -overlap(r[0]))  # stable
        notes += [
            f"Same invention as {row['number']}, folded into it: {', '.join(others)}"
            for row, others in ordered
            if others
        ]
        hits: list[SearchResult] = []
        for rank, (row, _) in enumerate(ordered, 1):
            number, published = str(row["number"]), row["published"]
            day = date.fromisoformat(str(published)) if published else None
            metadata = self.runtime.redact(
                {
                    "type": "patent",
                    "patent_number": number,
                    "family_id": row["family_id"],
                    "authors": row["applicants"],
                    "abstract": row["abstract"],
                    "publication_date": published,
                    "patent_publication_date": published,
                    "patent_priority_date": row["priority"],
                    "date_parts": {"published": {"date-parts": [[day.year, day.month, day.day]]}}
                    if day
                    else {},
                    "result_order": ORDER_RULE,
                    # This adapter's own score. Clustering ignores this field, so the same
                    # patent found by two queries is not read as a disagreement.
                    "provider_local_score": overlap(row),
                }
            )
            assert isinstance(metadata, dict)
            title = self.runtime.redact(row["title"])
            hits.append(
                SearchResult(
                    source=SourceRef(
                        provider_name=self.name,
                        provider_source_id=number,
                        title=str(title) if title else None,
                        canonical_url="https://worldwide.espacenet.com/patent/search?q=pn%3D"
                        + number,
                    ),
                    rank=rank,
                    metadata=metadata,
                )
            )
        return SearchPage(results=hits, next_cursor=None, call=result.call), tuple(notes)

    def _share(self, page: SearchPage) -> SearchPage:
        """The caller's share of documents, cut after ordering and never before."""
        limit = getattr(self, "_document_limit", None)
        remaining = limit() if limit else None
        if remaining is None or len(page.results) <= max(1, remaining):
            return page
        return page.model_copy(update={"results": page.results[: max(1, remaining)]})

    async def retrieve(
        self,
        *,
        intent: SearchIntent,
        strategy: RetrievalStrategy,
        as_of: date,
        cursor: str | None = None,
        rank_offset: int = 0,
    ) -> RetrievalBatch:
        strategy = RetrievalStrategy(strategy)
        if strategy != strategy_for(intent) or cursor is not None:
            raise provider_error(
                self.name,
                FailureCategory.CAPABILITY_MISMATCH,
                "Plain word search only, one page",
                intent.query_id,
            )
        page, results, sent, notes = await self._find(intent, as_of=as_of)
        return self.native_batch(
            page=self._share(self.guarded(page)),
            strategy=strategy,
            family=intent.evidence_family,
            mcu_id=intent.mcu_id,
            query_id=intent.query_id,
            seed=None,
            cursor=None,
            rank_offset=rank_offset,
            calls=tuple(results),
            compiled=tuple(sent),
            limitations=notes,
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
            self.name, FailureCategory.CAPABILITY_MISMATCH, "No citation or family expansion"
        )

    async def search(self, query: SearchQuery, cursor: str | None = None) -> SearchPage:
        try:
            as_of = date.fromisoformat(str(query.filters.get("as_of")))
        except ValueError:
            raise provider_error(
                self.name, FailureCategory.BAD_REQUEST, "Explicit as_of required", query.query_id
            ) from None
        intent = SearchIntent(
            query_id=query.query_id,
            mcu_id="mcu_transport",
            evidence_family=query.evidence_family,
            query_family=QueryFamily.DIRECT_CANONICAL,
            text=query.text,
            rationale=query.purpose,
            concepts=(query.text,),
            filters={k: v for k, v in query.filters.items() if k != "as_of"},
        )
        page, _, _, notes = await self._find(intent, as_of=as_of)
        self._limitations[query.query_id] = notes
        return self.guarded(page)


def _query(intent: SearchIntent) -> SearchQuery:
    return SearchQuery(
        query_id=intent.query_id,
        text=intent.text,
        purpose=intent.rationale,
        evidence_family=intent.evidence_family,
    )
