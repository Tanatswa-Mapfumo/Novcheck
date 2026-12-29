"""ADR-155: the overlap lookup. Offline."""

import json

import httpx

from scripts import crossref_overlap as script


def test_it_asks_for_ten_different_dois_and_prints_only_counts() -> None:
    def batch(name: str, *ids: str) -> str:
        rows = [{"source": {"provider_source_id": i}} for i in ids]
        return json.dumps({"provider_name": name, "candidates": rows})

    dois = script.crossref_dois(
        [
            json.dumps(
                {
                    "provider_name": "openalex",
                    "candidates": [{"raw_metadata": {"doi": "https://doi.org/10.5555/X1"}}],
                }
            ),
            "",
            batch("crossref", "10.5555/A", "10.5555/a"),
            batch("crossref", *(f"10.5555/x{n}" for n in range(20))),
        ]
    )
    assert len(dois) == 10 and dois[:2] == ["10.5555/a", "10.5555/x0"]
    answers = {
        "a": httpx.Response(200, json={"abstract_inverted_index": {"x": [0]}}),
        "x0": httpx.Response(200, json={"abstract_inverted_index": None}),
        "x2": httpx.Response(500),
    }

    def respond(request: httpx.Request) -> httpx.Response:
        return answers.get(request.url.path.rsplit("/", 1)[-1], httpx.Response(404))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        counts = script.overlap(dois, client, pause=0)
    assert counts == {
        "asked": 10,
        "held_by_openalex": 2,
        "with_abstract": 1,
        "not_held": 7,
        "failed": 1,
    }
