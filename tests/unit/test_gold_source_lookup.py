"""ADR-137: the yardstick gold-source lookup, offline against a mock transport."""

import httpx

from scripts import gold_source_lookup as lookup


def test_lookup_reports_reachable_and_late_sources(monkeypatch) -> None:
    monkeypatch.setattr(lookup, "PAUSE_SECONDS", 0)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "openalex" in request.url.host and "10.1/old" in str(request.url):
            return httpx.Response(200, json={"id": "W1", "publication_date": "2019-05-01"})
        if "openalex" in request.url.host and "w2" in str(request.url):
            return httpx.Response(200, json={"id": "W2", "publication_date": "2025-02-01"})
        if "crossref" in request.url.host and "10.1/old" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "message": {
                        "DOI": "10.1/old",
                        "published": {"date-parts": [[2019, 5, 3]]},
                        "issued": {"date-parts": [[2019, 5]]},
                    }
                },
            )
        return httpx.Response(404)

    gold = {
        "ideas": [
            {
                "idea": "Y01",
                "cutoff": "2024-01-01",
                "sources": ["https://doi.org/10.1/OLD", "W2", "10.9/none"],
            }
        ]
    }
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rows = lookup.lookup(gold, client)
    assert [r["reachable"] for r in rows] == [True, False, False]
    assert rows[0]["crossref"]["publication_date"] == "2019-05-03"
    assert rows[1]["openalex"]["before_cutoff"] is False
    assert rows[1]["crossref"]["found"] is None  # an OpenAlex id is not asked of Crossref
    assert all("openalex.org" in u or "crossref.org" in u for u in seen)


def test_a_partial_date_in_the_cut_off_year_is_not_before_it() -> None:
    """ADR-137 round 2: the lookup reads dates exactly as the guard does."""
    cutoff = __import__("datetime").date(2025, 6, 1)
    year_only = {"date_parts": {"published": {"date-parts": [[2025]]}}}
    assert lookup._before(year_only, cutoff) is False  # pyright: ignore[reportPrivateUsage]
    assert lookup._before({"publication_date": "2025-01-01"}, cutoff) is False  # pyright: ignore[reportPrivateUsage]
    assert lookup._before({"publication_date": "2025-05-20"}, cutoff) is True  # pyright: ignore[reportPrivateUsage]
    assert lookup._before({"publication_date": None}, cutoff) is None  # pyright: ignore[reportPrivateUsage]
