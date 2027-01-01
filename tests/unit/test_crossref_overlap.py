"""ADR-155: the overlap lookup. Offline."""

import json

import httpx
import pytest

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
        "stopped": 0,
    }


def test_it_counts_the_shapes_of_the_abstracts_and_not_their_words() -> None:
    words = "the relay opens a gate when the heat is high"
    bodies = {
        "a": {"abstract": f"<jats:p>{words} 10<jats:sup>3</jats:sup></jats:p>"},
        "b": {"abstract": f"<p>{words} <jats:tex-math>x</jats:tex-math></p>"},
        "c": {"abstract": "<p><mml:math><mml:mi>x</mml:mi></mml:math></p>"},
        "d": {},
    }

    def respond(request: httpx.Request) -> httpx.Response:
        body = bodies.get(request.url.path.rsplit("/", 1)[-1])
        return (
            httpx.Response(200, json={"message": body}) if body is not None else httpx.Response(500)
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        counts = script.abstracts([f"10.5555/{n}" for n in "abcde"], client, pause=0)
    assert counts == {
        "asked": 5,
        "with_abstract": 3,
        "kept_as_text": 2,
        "latex_only_formula": 1,
        "mathml": 1,
        "sup": 1,
        "fraction": 0,
        "limits_or_fence": 0,
        "digit_after_sub": 0,
        "failed": 1,
        "stopped": 0,
    }


@pytest.mark.parametrize("step", [script.overlap, script.abstracts])
def test_it_follows_no_redirect_to_another_host_and_stops_at_a_429(step) -> None:
    sent: list[str] = []
    places = {"a": "https://elsewhere.test/a", "b": "/works/moved"}

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.host)
        name = request.url.path.rsplit("/", 1)[-1]
        if name in places:
            return httpx.Response(301, headers={"location": places[name]})
        if name in "de":
            return httpx.Response(304) if name == "d" else httpx.Response(200, json=[])
        if name == "c":
            return httpx.Response(429)
        return httpx.Response(200, json={"message": {}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        counts = step([f"10.5555/{n}" for n in "abdecf"], client, pause=0)
    assert (counts["asked"], counts["failed"], counts["stopped"]) == (5, 3, 1)
    assert len(sent) == 6 and len(set(sent)) == 1
