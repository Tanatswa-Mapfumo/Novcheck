"""OpenAlex pages survive abstract words named like secrets and gapped/malformed indexes.

Fixtures under tests/fixtures/openalex_parse are trimmed public OpenAlex responses captured
for the 2026-12-15 PARSE_FAILURE diagnosis (affected work plus one normal work per page).
"""

import json
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from novelty_harness.ports.models import SearchQuery, SourceRef
from novelty_harness.providers.errors import ProviderError
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.providers.openalex import OpenAlexProvider
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import CredentialRef
from novelty_harness.research.retrieval.executor import strategy_for
from tests.unit.providers.test_openalex import no_sleep
from tests.unit.research.test_strategist import build

MARK = "\u2026"
FIXTURES = Path(__file__).parents[2] / "fixtures/openalex_parse"
SECRET = "private-secret-value@example.org"
AS_OF = date(2026, 11, 29)


def captured(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def by_id(results, work: str):
    return next(r for r in results if r.provider_source_id.endswith("/" + work))


def search_query() -> SearchQuery:
    return SearchQuery(
        query_id="qry_parse",
        text="sensor relay",
        purpose="screening",
        evidence_family="SCHOLARLY",
        filters={"as_of": AS_OF.isoformat()},
    )


async def via_search(body):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    ) as client:
        provider = OpenAlexProvider(HTTPRuntime(client, sleeper=no_sleep))
        page = await provider.search(search_query())
    hits = [(hit.source, hit.metadata) for hit in page.results]
    return hits, provider.limitations("qry_parse")


async def via_retrieve(body, *, semantic: bool = False, secret_env=None):
    intent = (await build())[0].intents[0]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    ) as client:
        provider = OpenAlexRetrievalProvider(
            HTTPRuntime(client, sleeper=no_sleep),
            credential=CredentialRef(env_name=secret_env) if secret_env else None,
        )
        batch = await provider.retrieve(
            intent=intent,
            strategy="SEMANTIC" if semantic else strategy_for(intent),
            as_of=AS_OF,
        )
        events = provider.retrieval_request_events()
    hits = [(c.source, c.raw_metadata) for c in batch.candidates]
    return hits, batch.limitations, batch, events


def hit(hits, work: str):
    return next(meta for source, meta in hits if source.provider_source_id.endswith("/" + work))


REDACTION_PAGES = [
    ("redaction_token", "W4391590962", "token", "pre-trained by next token prediction and adapted"),
    (
        "redaction_authorization",
        "W2043108579",
        "authorization",
        "responsible to make authorization decisions by",
    ),
    ("redaction_email", "W3003856850", "email", "engineering staff through email or text."),
]


@pytest.mark.parametrize("name,work,word,phrase", REDACTION_PAGES)
@pytest.mark.parametrize("path", ["search", "retrieve", "semantic"])
async def test_secret_named_abstract_words_no_longer_lose_the_page(
    name, work, word, phrase, path, monkeypatch
):
    monkeypatch.setenv("NOVCHECK_TEST_OPENALEX_KEY", SECRET)
    fixture = captured(name)
    body = fixture["body"]
    original_index = deepcopy(next(r for r in body["results"] if r["id"].endswith(work)))[
        "abstract_inverted_index"
    ]
    if path == "search":
        hits, limitations = await via_search(body)
    else:
        hits, limitations, batch, events = await via_retrieve(
            body, semantic=path == "semantic", secret_env="NOVCHECK_TEST_OPENALEX_KEY"
        )
        assert SECRET not in batch.model_dump_json()
        assert SECRET not in "".join(e.model_dump_json() for e in events)
    assert {s.provider_source_id.rsplit("/", 1)[1] for s, _ in hits} == {
        fixture["capture"]["affected_work"],
        fixture["capture"]["normal_work"],
    }
    metadata = hit(hits, work)
    abstract = metadata["abstract"]
    assert phrase in abstract
    [position] = original_index[word]
    assert abstract.split(" ")[position] == word
    assert metadata["abstract_inverted_index"][word] == [position]
    assert metadata["abstract_inverted_index"] == original_index
    assert not any("gapped" in n or "malformed" in n for n in limitations)


async def test_single_work_response_index_is_exempt_for_expansion_seed():
    page = captured("redaction_token")["body"]
    seed_work = deepcopy(next(r for r in page["results"] if r["id"].endswith("W4391590962")))
    seed_work.update(related_works=["https://openalex.org/W570961173"])

    def respond(request):
        if request.url.path == "/works/W4391590962":
            return httpx.Response(200, json=seed_work)
        listing = deepcopy(page)
        listing["results"] = [r for r in listing["results"] if r["id"].endswith("W570961173")]
        return httpx.Response(200, json=listing)

    seed = SourceRef(
        provider_name="openalex", provider_source_id="https://openalex.org/W4391590962"
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        batch = await OpenAlexRetrievalProvider(HTTPRuntime(client, sleeper=no_sleep)).expand(
            source=seed, strategy="RELATED_WORK", as_of=AS_OF
        )
    assert [c.source.provider_source_id for c in batch.candidates] == [
        "https://openalex.org/W570961173"
    ]


GAPPED = [
    ("gapped_W3185616298", "W3185616298", 201, 202),
    ("gapped_W2908536026", "W2908536026", 146, 161),
    ("gapped_W2990403733", "W2990403733", 294, 299),
]


@pytest.mark.parametrize("name,work,tokens,max_position", GAPPED)
@pytest.mark.parametrize("path", ["search", "retrieve"])
async def test_gapped_index_decodes_in_position_order_and_is_recorded(
    name, work, tokens, max_position, path
):
    fixture = captured(name)
    body = fixture["body"]
    index = next(r for r in body["results"] if r["id"].endswith(work))["abstract_inverted_index"]
    expected = marked(index)
    if path == "search":
        hits, limitations = await via_search(body)
    else:
        hits, limitations, _, _ = await via_retrieve(body)
    assert len(hits) == 2
    metadata = hit(hits, work)
    assert metadata["abstract"] == expected
    assert len([t for t in expected.split(" ") if t != MARK]) == tokens
    assert MARK in expected
    assert metadata["abstract_inverted_index"] == index
    assert metadata["abstract_projection"] == "openalex-inverted-index-gapped-v1"
    note = f"abstract positions gapped: {tokens} tokens, max position {max_position}"
    assert metadata["abstract_index_note"] == note
    assert any(work in n and note in n for n in limitations)
    normal = hit(hits, fixture["capture"]["normal_work"])
    assert "abstract_index_note" not in normal and normal["abstract"]
    assert MARK not in normal["abstract"]
    assert normal["abstract_projection"] == "openalex-inverted-index-v1"


def marked(index) -> str:
    """Independent reference: a marker wherever position p+1 is missing (and a leading gap)."""
    words = dict(sorted((p, w) for w, positions in index.items() for p in positions))
    out, previous = [], -1
    for position, word in words.items():
        if position != previous + 1:
            out.append(MARK)
        out.append(word)
        previous = position
    return " ".join(out)


def by_position(index) -> dict[int, str]:
    return {p: w for w, positions in index.items() for p in positions}


async def test_quote_spanning_a_gap_cannot_match_the_joined_words():
    body = captured("gapped_W3185616298")["body"]
    index = body["results"][1]["abstract_inverted_index"]
    words = by_position(index)
    hits, _ = await via_search(body)
    abstract = hit(hits, "W3185616298")["abstract"]
    # Positions 154 and 169 are missing in the captured index.
    joined = f"{words[153]} {words[155]}"
    assert joined not in abstract
    assert f"{words[153]} {MARK} {words[155]}" in abstract
    # A quote spanning no gap is still found verbatim, exactly once.
    contiguous = " ".join(words[p] for p in range(20, 40))
    assert abstract.count(contiguous) == 1
    assert " ".join(words[p] for p in range(155, 169)) in abstract


def single_work_page(index):
    page = deepcopy(captured("gapped_W3185616298")["body"])
    page["results"][0]["abstract_inverted_index"] = index
    return page, page["results"][0]["id"].rsplit("/", 1)[1]


@pytest.mark.parametrize(
    "index,reason",
    [
        ({"word": [True]}, "non-integer position"),
        ({"word": [-1]}, "negative position"),
        ({"word": ["0"]}, "non-integer position"),
        ({"word": [0.0]}, "non-integer position"),
        ({"word": [[0]]}, "non-integer position"),
        ({"word": [0, 0]}, "duplicate position"),
        ({"word": [0], "other": [0]}, "duplicate position"),
        ({"": [0]}, "blank word"),
        ({" ": [0]}, "blank word"),
        ({"word": []}, "word without positions"),
        ({"word": "0"}, "positions not a list"),
        (["word"], "index not an object"),
        ("word", "index not an object"),
        ({"token": ["leak"]}, "positions not a list"),
    ],
)
@pytest.mark.parametrize("path", ["search", "retrieve"])
async def test_malformed_index_drops_only_that_abstract_and_keeps_the_page(index, reason, path):
    body, work = single_work_page(index)
    if path == "search":
        hits, limitations = await via_search(body)
    else:
        hits, limitations, _, _ = await via_retrieve(body)
    assert len(hits) == 2
    metadata = hit(hits, work)
    assert metadata.get("abstract") is None
    assert metadata["abstract_available"] is False
    assert "abstract_inverted_index" not in metadata
    assert "abstract_projection" not in metadata
    assert (
        metadata["abstract_index_note"] == f"abstract index malformed ({reason}); abstract dropped"
    )
    assert any(work in n and reason in n for n in limitations)
    assert "leak" not in json.dumps([m for _, m in hits]) + json.dumps(list(limitations))


@pytest.mark.parametrize(
    "index,expected,note",
    [
        ({"word": [1]}, "\u2026 word", "abstract positions gapped: 1 tokens, max position 1"),
        (
            {"word": [10**12]},
            "\u2026 word",
            "abstract positions gapped: 1 tokens, max position 1000000000000",
        ),
        ({"b": [2], "a": [0]}, "a \u2026 b", "abstract positions gapped: 2 tokens, max position 2"),
        (
            {"c": [5], "a": [0], "b": [1], "d": [9]},
            "a b \u2026 c \u2026 d",
            "abstract positions gapped: 4 tokens, max position 9",
        ),
    ],
)
async def test_synthetic_gaps_decode_without_allocating_the_gap(index, expected, note):
    body, work = single_work_page(index)
    hits, _ = await via_search(body)
    metadata = hit(hits, work)
    assert metadata["abstract"] == expected
    assert metadata["abstract_index_note"] == note


# --- Redaction scope: the exemption is narrow and everything else is unchanged ---


async def runtime_parse(body, *, positions: bool):
    raw = json.dumps(body).encode()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))
    ) as client:
        runtime = HTTPRuntime(client, sleeper=no_sleep)
        result = await runtime.request(
            provider="openalex",
            query_id="qry_scope",
            method="GET",
            endpoint="https://api.openalex.org/works",
            params={"mailto": SECRET, "search": "x"},
            headers={"Authorization": "Bearer " + SECRET},
        )
        parsed = runtime.parse_json(
            result,
            provider="openalex",
            query_id="qry_scope",
            openalex_abstract_positions=positions,
        )
        assert SECRET not in str(runtime.attempts)
        return parsed, runtime.redact(json.loads(raw))


def work(**fields):
    return {"meta": {"count": 1}, "results": [{"id": "https://openalex.org/W1", **fields}]}


NOT_EXEMPT = [
    work(abstract_inverted_index={"token": "0"}),
    work(abstract_inverted_index={"token": [0, "x"]}),
    work(abstract_inverted_index={"token": [-1]}),
    work(abstract_inverted_index={"token": [[0]]}),
    work(abstract_inverted_index={"token": [True]}),
    work(abstract_inverted_index={"token": [0.0]}),
    work(abstract_inverted_index={"token": {"0": 0}}),
    work(abstract_inverted_index={"token": None}),
    work(related={"abstract_inverted_index": {"token": [0]}}),
    {"meta": {"abstract_inverted_index": {"token": [0]}}, "results": []},
    {"results": [{"results": [{"abstract_inverted_index": {"token": [0]}}]}]},
    [{"abstract_inverted_index": {"token": [0]}}],
    work(abstract_inverted_index=[{"token": [0]}]),
    work(token=[0], email=[1], authorization=[2]),
]


@pytest.mark.parametrize("body", NOT_EXEMPT)
async def test_non_position_values_are_redacted_exactly_as_before(body):
    exempt, baseline = await runtime_parse(body, positions=True)
    default, _ = await runtime_parse(body, positions=False)
    assert exempt == default == baseline
    assert "[REDACTED]" in json.dumps(exempt)


async def test_exemption_keeps_only_position_lists_and_redacts_everything_else():
    body = {
        "meta": {"count": 1, "token": "meta-token", "note": "uses " + SECRET},
        "results": [
            {
                "id": "https://openalex.org/W1",
                "email": "author@example.org",
                "authorships": [{"author": {"token": "t"}, "raw": SECRET}],
                "abstract_inverted_index": {
                    "token": [0, 3],
                    "Authorization": [1],
                    "EMAIL": [],
                    "password": ["hunter2"],
                    SECRET: [2],
                    "plain": [4],
                },
                "title": "token " + SECRET,
            }
        ],
        "token": [0],
        "abstract_inverted_index": {"email": [0], "api_key": "k"},
    }
    exempt, baseline = await runtime_parse(body, positions=True)
    default, _ = await runtime_parse(body, positions=False)
    assert default == baseline
    expected = deepcopy(baseline)
    expected["results"][0]["abstract_inverted_index"].update(
        token=[0, 3], Authorization=[1], EMAIL=[]
    )
    expected["abstract_inverted_index"]["email"] = [0]
    assert exempt == expected
    assert list(exempt["results"][0]["abstract_inverted_index"]) == [
        "token",
        "Authorization",
        "EMAIL",
        "password",
        "plain",
    ]
    assert list(exempt["results"][0]) == list(body["results"][0])
    assert exempt["results"][0]["abstract_inverted_index"]["password"] == "[REDACTED]"
    assert exempt["abstract_inverted_index"]["api_key"] == "[REDACTED]"
    assert exempt["token"] == "[REDACTED]"
    assert SECRET not in json.dumps(exempt)


@pytest.mark.parametrize("name", [n for n, *_ in REDACTION_PAGES] + [n for n, *_ in GAPPED])
async def test_default_parse_of_captured_pages_is_unchanged(name):
    body = captured(name)["body"]
    default, baseline = await runtime_parse(body, positions=False)
    assert default == baseline


async def test_crossref_and_other_bodies_are_not_exempted():
    from novelty_harness.providers.crossref import CrossrefProvider

    seen = []
    body = {
        "status": "ok",
        "message": {
            "items": [{"DOI": "10.1/x", "abstract_inverted_index": {"token": [0]}, "email": "e"}]
        },
    }

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    ) as client:
        runtime = HTTPRuntime(client, sleeper=no_sleep)
        original = runtime.parse_json

        def spy(*args, **kwargs):
            parsed = original(*args, **kwargs)
            seen.append(parsed)
            return parsed

        runtime.parse_json = spy  # type: ignore[method-assign]
        query = search_query()
        try:
            await CrossrefProvider(runtime).search(query)
        except ProviderError:
            pass
    item = seen[0]["message"]["items"][0]
    assert item["abstract_inverted_index"] == {"token": "[REDACTED]"}
    assert item["email"] == "[REDACTED]"
