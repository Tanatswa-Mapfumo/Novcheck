"""ADR-158 (Proposed): fetch many results, rank them without a model, keep few.

The order of a part's works joins two lists by reciprocal rank fusion: their places in the
part's result lists, and the share of the part's own words in title and abstract, rare words
counting more. Nothing here sends a request or reads a clock, so the same answers always
give the same order.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.research.fusion.rrf import RRF_K, stream_identity
from novelty_harness.research.retrieval.models import RetrievalBatch, RetrievalCandidate

ORDER: Final = "places-and-words-v1"
_COMMON: Final = frozenset(
    "a an and are as at be been by can do does each for from has have if in into is it its may "
    "more most no not of on one only or other over same so some such than that the their them "
    "then there these they this those through to under up use used uses using via was what "
    "when where which while who will with within without".split()
)


class DeepSearch(ContractModel):
    """The setting. What is kept stays the run's document limit; this is what one text
    request fetches."""

    model_config = ConfigDict(frozen=True)
    results_per_request: int = Field(ge=1, le=100, strict=True)


# --- the order --------------------------------------------------------------------------


class Ranked(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def words(self) -> frozenset[str]: ...
    @property
    def has_text(self) -> bool: ...


def stem(word: str) -> str:
    for ending in ("ings", "ing", "ers", "er", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def words_of(text: str) -> frozenset[str]:
    found = re.findall(r"[^\W_]+", text.casefold())
    return frozenset(stem(w) for w in found if w not in _COMMON)


def orders_of[W: Ranked](
    words: str, lists: Sequence[Sequence[W]]
) -> tuple[list[W], list[W], list[W]]:
    """A part's pool, best first: joined, by places alone, by words alone. ``words`` is the
    part's name and statement; each list holds a work once. Works without text go last."""
    pool: dict[str, W] = {}
    places: dict[str, float] = {}
    for rows in lists:
        for place, work in enumerate(rows, 1):
            pool.setdefault(work.id, work)
            places[work.id] = places.get(work.id, 0.0) + 1 / (RRF_K + place)
    asked = sorted(words_of(words))
    weight = {
        w: math.log((len(pool) + 1) / (1 + sum(w in x.words for x in pool.values()))) for w in asked
    }
    share = {i: math.fsum(weight[w] for w in asked if w in x.words) for i, x in pool.items()}
    by_place = sorted(pool, key=lambda i: (-places[i], i))
    first = {i: n for n, i in enumerate(by_place, 1)}
    by_words = sorted(pool, key=lambda i: (-share[i], first[i]))
    second = {i: n for n, i in enumerate(by_words, 1)}
    joined = {i: 1 / (RRF_K + first[i]) + 1 / (RRF_K + second[i]) for i in pool}
    ranked = sorted(pool, key=lambda i: (not pool[i].has_text, -joined[i], first[i]))
    return [pool[i] for i in ranked], [pool[i] for i in by_place], [pool[i] for i in by_words]


def keep[W: Ranked](orders: Sequence[Sequence[W]], limit: int) -> list[W]:
    """Each part in turn gives its best work not yet kept, until ``limit``."""
    kept: dict[str, W] = {}
    left = [list(rows) for rows in orders]
    while any(left) and len(kept) < limit:
        for rows in left:
            while rows and rows[0].id in kept:
                rows.pop(0)
            if rows and len(kept) < limit:
                work = rows.pop(0)
                kept[work.id] = work
    return list(kept.values())


# --- a run's batches ----------------------------------------------------------------------


@dataclass(frozen=True)
class FoundWork:
    id: str  # the key of its cluster: one work from two providers is one
    words: frozenset[str]
    has_text: bool


class PoolEntry(ContractModel):
    """One work of one part's pool; ids only, no text."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["deep-search-pool-v1"] = "deep-search-pool-v1"
    mcu_id: MCUId
    place: int = Field(ge=1)
    candidate_key: NonBlankText
    sources: tuple[tuple[NonBlankText, NonBlankText], ...]
    has_text: bool
    kept: bool


class DeepSearchRecord(ContractModel):
    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["deep-search-v1"] = "deep-search-v1"
    order: Literal["places-and-words-v1"] = ORDER
    results_per_request: int = Field(ge=1)
    fetched_results: int = Field(ge=0)  # every row of every answer, after the source guard
    fetched_works: int = Field(ge=0)
    kept_works: int = Field(ge=0)
    kept_limit: int = Field(ge=0)


@dataclass(frozen=True)
class Selection:
    batches: tuple[RetrievalBatch, ...]
    record: DeepSearchRecord
    pool: tuple[PoolEntry, ...]


def select(
    setting: DeepSearch,
    batches: Sequence[RetrievalBatch],
    parts: Sequence[tuple[MCUId, str]],
    key_of: dict[tuple[str, str], str],
    limit: int,
) -> Selection:
    """Keep the best ``limit`` works. A kept work stays in every part that found it, with its
    place; the other rows go. ``parts``: id and words, in the run's order; ``key_of``: the
    cluster key of a provider's source id."""

    def name(row: RetrievalCandidate) -> tuple[str, str]:
        return row.provider_name, row.source.provider_source_id

    orders: dict[MCUId, list[FoundWork]] = {}
    for part, words in parts:
        found: dict[str, tuple[set[str], bool]] = {}
        lists: dict[tuple[str, ...], dict[str, None]] = {}
        for batch in batches:
            for row in batch.candidates:
                if row.mcu_id != part:
                    continue
                key = key_of[name(row)]
                lists.setdefault(stream_identity(row), {}).setdefault(key)
                abstract = row.raw_metadata.get("abstract")
                abstract = abstract.strip() if isinstance(abstract, str) else ""
                seen, text = found.get(key, (set[str](), False))
                seen |= words_of(f"{row.source.title or ''} {abstract}")
                found[key] = (seen, text or bool(abstract))
        works = {k: FoundWork(k, frozenset(w), t) for k, (w, t) in found.items()}
        orders[part] = orders_of(words, [[works[k] for k in rows] for rows in lists.values()])[0]
    kept = {w.id for w in keep(list(orders.values()), limit)}
    sources: dict[str, set[tuple[str, str]]] = {}
    for batch in batches:
        for row in batch.candidates:
            sources.setdefault(key_of[name(row)], set()).add(name(row))
    return Selection(
        batches=tuple(
            b.model_copy(
                update={"candidates": tuple(c for c in b.candidates if key_of[name(c)] in kept)}
            )
            for b in batches
        ),
        record=DeepSearchRecord(
            results_per_request=setting.results_per_request,
            fetched_results=sum(len(b.candidates) for b in batches),
            fetched_works=len(sources),
            kept_works=len(kept),
            kept_limit=limit,
        ),
        pool=tuple(
            PoolEntry(
                mcu_id=part,
                place=place,
                candidate_key=work.id,
                sources=tuple(sorted(sources[work.id])),
                has_text=work.has_text,
                kept=work.id in kept,
            )
            for part, order in orders.items()
            for place, work in enumerate(order, 1)
        ),
    )
