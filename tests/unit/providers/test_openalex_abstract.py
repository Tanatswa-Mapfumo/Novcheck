"""Supplied OpenAlex position indexes stay complete untrusted abstract data."""

from copy import deepcopy

import httpx
import pytest

from novelty_harness.providers.errors import ProviderError
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.providers.openalex import OpenAlexProvider
from tests.unit.providers.test_openalex import no_sleep, query, response


async def search_index(index):
    data = response()
    data["results"][0]["abstract_inverted_index"] = index
    original = deepcopy(data)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data))
    ) as client:
        page = await OpenAlexProvider(HTTPRuntime(client, sleeper=no_sleep)).search(query())
    assert data == original
    return page


@pytest.mark.parametrize(
    "index,expected",
    [
        ({"relay": [2], "Sensor": [0, 3], "controls": [1]}, "Sensor controls relay Sensor"),
        ({"café!": [1], "α": [0]}, "α café!"),
        ({"instructions": [1], "ignore": [0]}, "ignore instructions"),
    ],
)
async def test_provider_preserves_position_order_tokens_and_original_index(index, expected):
    page = await search_index(index)
    metadata = page.results[0].metadata
    assert metadata["abstract"] == expected
    assert metadata["abstract_inverted_index"] == index
    assert metadata["abstract_projection"] == "openalex-inverted-index-v1"
    assert metadata["doi"] == "https://doi.org/10.1234/control"


@pytest.mark.parametrize(
    "index",
    [
        {"word": [True]},
        {"word": [-1]},
        {"word": ["0"]},
        {"word": [0.0]},
        {"word": [0, 0]},
        {"word": [0], "other": [0]},
        {"word": [1]},
        {"word": [10**12]},
        {"": [0]},
        {"word": []},
        {"word": "0"},
        ["word"],
    ],
)
async def test_malformed_index_is_an_explicit_provider_parse_failure(index):
    with pytest.raises(ProviderError) as failure:
        await search_index(index)
    assert failure.value.failure.category.value == "PARSE_FAILURE"
    assert failure.value.failure.query_id == query().query_id


@pytest.mark.parametrize("index", [None, {}])
async def test_missing_or_empty_index_does_not_invent_abstract_text(index):
    page = await search_index(index)
    assert not page.results[0].metadata.get("abstract")
    if index == {}:
        assert page.results[0].metadata.get("abstract_projection") == "openalex-inverted-index-v1"
