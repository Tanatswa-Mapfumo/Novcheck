"""ADR-150: which documents the follow-up round may add, and which may give way."""

import random
from datetime import UTC, datetime

import pytest

from novelty_harness.domain.enums import EvidenceFamily, TraceStatus
from novelty_harness.ports.models import ProviderCallMetadata, SourceRef
from novelty_harness.research.follow_up import (
    MAX_NEW_DOCUMENTS,
    PROTECTED_PER_UNIT,
    _has_term,
    _shown,
    merge_round,
)
from novelty_harness.research.retrieval.models import (
    RetrievalBatch,
    RetrievalCandidate,
    RetrievalStrategy,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def batch(provider, unit, query, documents) -> RetrievalBatch:
    """``documents``: numbers in rank order; a negative number has no text. The same
    number is the same work (one DOI) on both providers."""
    rows = []
    for rank, number in enumerate(documents, 1):
        doi = f"10.5555/x{abs(number)}"
        name = f"https://openalex.org/W{abs(number)}" if provider == "openalex" else doi
        rows.append(
            RetrievalCandidate(
                candidate_key=f"{provider}:{abs(number)}",
                source=SourceRef(
                    provider_name=provider,
                    provider_source_id=name,
                    title=f"t{abs(number)}",
                    canonical_url=f"https://doi.org/{doi}",
                ),
                mcu_id=unit,
                evidence_family=EvidenceFamily.SCHOLARLY,
                provider_name=provider,
                strategy=RetrievalStrategy.LEXICAL,
                query_id=query,
                local_rank=rank,
                discovered_at=NOW,
                raw_metadata={"doi": doi} | ({"abstract": f"text {number}"} if number > 0 else {}),
            )
        )
    return RetrievalBatch(
        strategy=RetrievalStrategy.LEXICAL,
        provider_name=provider,
        candidates=tuple(rows),
        exhausted=True,
        call=ProviderCallMetadata(
            provider_name=provider,
            provider_version="v",
            started_at=NOW,
            finished_at=NOW,
            request_hash="h" + query,
            status=TraceStatus.SUCCESS,
        ),
    )


def number(candidate) -> int:
    return int(candidate.source.provider_source_id.rsplit("/", 1)[-1].lstrip("Wx"))


def held(batches, unit) -> set[int]:
    return {
        number(c)
        for b in batches
        for c in b.candidates
        if c.mcu_id == unit and c.raw_metadata.get("abstract")
    }


def slots(batches) -> int:
    return sum(len(b.candidates) for b in batches)


def test_a_work_known_only_without_text_is_new_once_it_has_text() -> None:
    first = [batch("crossref", "mcu_a", "qry_1", [-1, -2])]
    second = [batch("openalex", "mcu_a", "qry_2", [1])]
    merged, counts = merge_round(first, second, capacity=2)
    assert held(merged, "mcu_a") == {1} and slots(merged) == 2
    assert counts["already_found"] == 0


def test_a_work_already_found_with_text_is_not_added_again() -> None:
    first = [batch("openalex", "mcu_a", "qry_1", [1])]
    merged, counts = merge_round(first, [batch("openalex", "mcu_a", "qry_2", [1])], capacity=9)
    assert slots(merged) == 1 and counts["already_found"] == 1


def test_when_every_slot_holds_text_the_worst_placed_beyond_the_third_give_way() -> None:
    first = [batch("openalex", "mcu_a", "qry_1", [1, 2, 3, 4, 5, 6])]
    second = [batch("openalex", "mcu_a", "qry_2", [21, 22])]
    merged, _ = merge_round(first, second, capacity=6)
    assert held(merged, "mcu_a") == {1, 2, 3, 4, 21, 22}


@pytest.mark.parametrize(
    ("term", "text", "found"),
    [
        ("Thermal  relay", "A thermal relay, tested", True),
        ("relay", "relays only", False),
        ("cat", "a catalyst", False),
        ("bi-metal", "the bi-metal strip", True),
        ("(NTC)", "a sensor (NTC) here", True),
        (" ", "any", False),
    ],
)
def test_a_field_term_is_whole_words(term, text, found) -> None:
    assert _has_term(term, text) is found


def test_a_long_abstract_is_cut_between_words() -> None:
    assert _shown("a relay") == "a relay"
    assert _shown("x" * 894 + " relays here") == "x" * 894
    assert _shown("x" * 893 + " relays here") == "x" * 893 + " relays"
    assert len(_shown("x" * 2000)) == 900


def test_with_only_protected_documents_nothing_changes() -> None:
    first = [
        batch("openalex", u, f"qry_{u}", [n, n + 1, n + 2])
        for u, n in (("mcu_a", 1), ("mcu_b", 11))
    ]
    merged, counts = merge_round(first, [batch("openalex", "mcu_a", "qry_2", [21])], capacity=6)
    assert merged[:2] == tuple(first) and slots(merged) == 6
    assert counts["added_sources"] == () and len(counts["not_added_sources"]) == 1


def test_documents_tied_with_the_third_are_kept() -> None:
    first = [batch("openalex", "mcu_a", f"qry_{i}", [i, 10 + i]) for i in range(1, 5)]
    second = [batch("openalex", "mcu_a", f"qry_f{i}", [30 + i, 40 + i]) for i in range(4)]
    merged, _ = merge_round(first, second, capacity=8)
    assert {1, 2, 3, 4} <= held(merged, "mcu_a")


def test_text_free_documents_go_before_any_with_text_even_if_found_twice() -> None:
    first = [
        batch("openalex", "mcu_a", "qry_1", [1, 2, 3, 4]),
        batch("crossref", "mcu_a", "qry_2", [-9]),
        batch("crossref", "mcu_b", "qry_3", [-9]),
    ]
    merged, _ = merge_round(first, [batch("openalex", "mcu_a", "qry_f", [21, 22])], capacity=6)
    assert held(merged, "mcu_a") == {1, 2, 3, 4, 21, 22}


def test_a_work_found_for_a_second_part_waits_for_other_new_works() -> None:
    first = [batch("crossref", "mcu_a", "qry_1", [-1, -2])]
    second = [
        batch("openalex", "mcu_a", "qry_2", [21]),
        batch("openalex", "mcu_b", "qry_3", [21]),
        batch("openalex", "mcu_b", "qry_4", [22]),
    ]
    merged, _ = merge_round(first, second, capacity=2)
    assert held(merged, "mcu_a") == {21} and held(merged, "mcu_b") == {22}


@pytest.mark.parametrize("block", range(4))
def test_slots_and_protected_documents_hold_for_random_rounds(block) -> None:
    for seed in range(block * 60, block * 60 + 60):
        rng = random.Random(seed)
        units = [f"mcu_{i}" for i in range(rng.randint(1, 4))]
        span = rng.choice([12, 40, 200])

        def some(provider, rng=rng, span=span):
            picked = rng.sample(range(1, span), rng.randint(0, 5))
            return [-n if provider == "crossref" or n % 5 == 0 else n for n in picked]

        first = [
            batch(p, u, f"qry_{u}_{i}_{p}", some(p))
            for u in units
            for i in range(rng.randint(1, 3))
            for p in ("openalex", "crossref")
        ]
        second = [
            batch("openalex", rng.choice(units), f"qry_f{i}", some("openalex"))
            for i in range(rng.randint(0, 16))
        ]
        before = slots(first)
        capacity = rng.choice([None, before, before + rng.randint(0, 12)])
        merged, counts = merge_round(first, second, capacity=capacity)
        assert slots(merged) >= before
        assert capacity is None or slots(merged) <= max(capacity, before)
        assert len(counts["added_sources"]) <= MAX_NEW_DOCUMENTS
        for unit in units:
            kept, had = held(merged, unit), held(first, unit)
            assert len(kept) >= min(len(had), PROTECTED_PER_UNIT)
            scores: dict[int, float] = {}
            for b in first:
                for c in b.candidates:
                    if c.mcu_id == unit:
                        scores[number(c)] = scores.get(number(c), 0) + 1 / (60 + c.local_rank)
            order = sorted((scores[n] for n in had), reverse=True)
            if order:
                third = order[:PROTECTED_PER_UNIT][-1]
                assert {n for n in had if scores[n] > third + 1e-9} <= kept
