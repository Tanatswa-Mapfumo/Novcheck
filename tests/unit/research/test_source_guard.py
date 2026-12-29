"""ADR-137 (Proposed): source-guard-v1 for yardstick runs. Offline."""

import json
from datetime import date

import pytest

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
    guard = SourceGuard(date(2024, 1, 1), frozenset())
    assert guard.reason(_hit("W1", "2024-01-01")) is None


def test_every_provider_page_passes_the_guard() -> None:
    from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider

    provider = object.__new__(OpenAlexRetrievalProvider)
    provider._source_guard = None  # type: ignore[attr-defined]
    page = _page(_hit("W2", "2030-01-01"))
    assert provider.guarded(page) is page  # off by default: unchanged
    provider.set_source_guard(SourceGuard(date(2024, 1, 1), frozenset()))
    assert provider.guarded(page).results == []


def test_settings_bound_the_guard() -> None:
    from novelty_harness.web.config import AlphaSettings

    secrets = {"DEEPSEEK_API_KEY": "recorded-only-key", "password": "recorded-only-password"}
    with pytest.raises(ValueError, match="need source-guard-v1"):
        AlphaSettings(**secrets, excluded_sources="W1", _env_file=None)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="reference-profile live smoke"):
        AlphaSettings(**secrets, source_guard="source-guard-v1", _env_file=None)  # type: ignore[call-arg]
    assert AlphaSettings(**secrets, _env_file=None).source_guard == "off"  # type: ignore[call-arg]
