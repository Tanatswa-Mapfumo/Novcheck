"""ADR-137 (Proposed): source-guard-v1 for yardstick runs. Offline."""

import json
from datetime import date

from novelty_harness.ports.models import SearchPage, SearchResult, SourceRef
from novelty_harness.research.source_guard import (
    SourceGuard,
    normalize_source_id,
    parse_exclusions,
)


def _page(*results: SearchResult) -> SearchPage:
    from novelty_harness.ports.models import ProviderCallMetadata

    fields = ProviderCallMetadata.model_fields
    call = ProviderCallMetadata.model_construct(**{k: None for k in fields})
    return SearchPage.model_construct(results=list(results), next_cursor=None, call=call)


def _hit(source_id: str, published: str | None, *, doi: str | None = None, url=None):
    return SearchResult(
        source=SourceRef(provider_name="openalex", provider_source_id=source_id, canonical_url=url),
        rank=1,
        metadata={"publication_date": published, "doi": doi},
    )


def test_ids_have_one_spelling() -> None:
    for spelling in ("https://doi.org/10.1/ABC", "doi:10.1/abc", "10.1/abc/", " 10.1/ABC "):
        assert normalize_source_id(spelling) == "10.1/abc"
    assert normalize_source_id("https://openalex.org/W123") == "w123"
    assert normalize_source_id("https://api.openalex.org/works/W123") == "w123"
    assert normalize_source_id("https://www.doi.org/10.1%2FABC") == "10.1/abc"
    assert parse_exclusions("# gold for Y01\nW1") == {"w1"}
    assert parse_exclusions("W1, 10.2/x\n\nhttps://doi.org/10.3/Y") == {"w1", "10.2/x", "10.3/y"}


def test_the_guard_drops_late_undated_and_excluded_results(tmp_path) -> None:
    record = tmp_path / "source-guard-v1.jsonl"
    guard = SourceGuard(date(2024, 1, 1), parse_exclusions("W9, 10.5/gold"), record)
    kept = _hit("W1", "2023-12-31")
    page = _page(
        kept,
        _hit("W2", "2024-01-02"),
        _hit("W3", None),
        _hit("W4", "not a date"),
        _hit("https://openalex.org/W9", "2001-01-01"),
        _hit("W5", "2001-01-01", doi="https://doi.org/10.5/GOLD"),
        _hit("W6", "2001-01-01", url="https://doi.org/10.5/gold"),
    )
    out = guard.apply(page)
    assert [r.source.provider_source_id for r in out.results] == ["W1"]
    reasons = [json.loads(line)["reason"] for line in record.read_text().splitlines()]
    assert reasons == ["AFTER_CUTOFF", "UNDATED", "UNDATED", "EXCLUDED", "EXCLUDED", "EXCLUDED"]
    assert guard.apply(_page(kept)).results == [kept]  # nothing dropped: unchanged
    assert "abstract" not in record.read_text()  # ids and reasons only


def test_the_cut_off_day_itself_is_kept() -> None:
    guard = SourceGuard(date(2024, 3, 15), frozenset())
    assert guard.reason(_hit("W1", "2024-03-15")) is None


def _crossref(parts: dict[str, list[list[int]]], padded: str | None) -> SearchResult:
    return SearchResult(
        source=SourceRef(provider_name="crossref", provider_source_id="10.9/x"),
        rank=1,
        metadata={
            "publication_date": padded,
            "date_parts": {k: {"date-parts": v} for k, v in parts.items()},
        },
    )


def test_a_partial_date_counts_to_the_end_of_its_period() -> None:
    """Mac finding (ADR-137): a year-only date padded to 1 January must not pass."""
    guard = SourceGuard(date(2025, 6, 1), frozenset())
    assert guard.reason(_crossref({"published": [[2025]]}, "2025-01-01")) == "AFTER_CUTOFF"
    assert guard.reason(_crossref({"published": [[2025, 6]]}, "2025-06-01")) == "AFTER_CUTOFF"
    assert guard.reason(_crossref({"published": [[2025, 5]]}, None)) is None
    assert guard.reason(_crossref({"published": [[2024]]}, None)) is None
    both = {"published-print": [[2025]], "published-online": [[2025, 3, 9]]}
    assert guard.reason(_crossref(both, None)) is None  # first published 9 March
    assert guard.reason(_crossref({"published": [[2025, 13]]}, None)) == "UNDATED"
    assert guard.reason(_crossref({}, "2020-05-05")) == "UNDATED"  # padded day not trusted
    # OpenAlex pads too: 1 January may be year-only, the 1st of a month month-only.
    assert guard.reason(_hit("W1", "2025-01-01")) == "AFTER_CUTOFF"
    assert guard.reason(_hit("W1", "2025-06-01")) == "AFTER_CUTOFF"
    assert guard.reason(_hit("W1", "2025-05-01")) is None
    assert guard.reason(_hit("W1", "2024-01-01")) is None
    assert guard.reason(_hit("W1", "2025-05-31")) is None


async def test_crossref_gives_the_guard_its_date_parts_only_when_guarded() -> None:
    import httpx

    from novelty_harness.providers.crossref import CrossrefProvider
    from novelty_harness.providers.http import HTTPRuntime
    from tests.unit.providers.test_crossref import response
    from tests.unit.providers.test_openalex import no_sleep, query

    def handle(request: httpx.Request) -> httpx.Response:
        data = response()
        for item in data["message"]["items"]:
            for key in ("published-online", "published-print"):
                item.pop(key, None)
            item["published"] = {"date-parts": [[2020]]}
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = CrossrefProvider(HTTPRuntime(client, sleeper=no_sleep))
        plain = await provider.search(query())
        assert plain.results and all("date_parts" not in r.metadata for r in plain.results)
        provider.set_source_guard(SourceGuard(date(2020, 6, 30), frozenset()))
        assert (await provider.search(query())).results == []  # all of 2020 is not before
        provider.set_source_guard(SourceGuard(date(2020, 12, 31), frozenset()))
        kept = (await provider.search(query())).results
        assert kept and all(r.metadata["date_parts"] for r in kept)


async def test_crossref_search_reads_issued_as_the_native_path_does() -> None:
    """Mac minor (round 3): a work dated only by "issued" is kept on search too."""
    import httpx

    from novelty_harness.providers.crossref import CrossrefProvider
    from novelty_harness.providers.http import HTTPRuntime
    from tests.unit.providers.test_crossref import response
    from tests.unit.providers.test_openalex import no_sleep, query

    def handle(request: httpx.Request) -> httpx.Response:
        data = response()
        for item in data["message"]["items"]:
            for key in ("published", "published-online", "published-print"):
                item.pop(key, None)
            item["issued"] = {"date-parts": [[2020, 5]]}
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = CrossrefProvider(HTTPRuntime(client, sleeper=no_sleep))
        plain = await provider.search(query())
        provider.set_source_guard(SourceGuard(date(2020, 5, 31), frozenset()))
        kept = (await provider.search(query())).results
        assert kept and len(kept) == len(plain.results)
        assert all(r.metadata["date_parts"]["issued"] for r in kept)  # type: ignore[index]
        provider.set_source_guard(SourceGuard(date(2020, 5, 30), frozenset()))
        assert (await provider.search(query())).results == []  # May counts to the 31st
