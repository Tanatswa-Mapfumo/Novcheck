"""ADR-156 (Proposed): a Crossref record keeps its abstract, as plain text. Offline."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from novelty_harness.providers.crossref_pagination import (
    ABSTRACT_PROJECTION,
    CrossrefRetrievalProvider,
    abstract_text,
)
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.retrieval.executor import strategy_for
from tests.unit.providers.test_openalex import no_sleep
from tests.unit.research.test_search_planning import plan_data

WORDS = "the relay opens a gate when the heat is high"


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        (f"<jats:p>{WORDS}</jats:p>", WORDS),
        (f"<jats:title>Abstract</jats:title><jats:p>{WORDS}.</jats:p>", WORDS + "."),
        (
            f"<jats:sec><jats:title>Methods</jats:title><jats:p>{WORDS}</jats:p></jats:sec>",
            "Methods " + WORDS,
        ),
        (f"<p>CO<sub>2</sub> and H<jats:sub>2</jats:sub>O: {WORDS}</p>", f"CO2 and H2O: {WORDS}"),
        (f"{WORDS} at p &lt; 0.05 &amp; more", f"{WORDS} at p < 0.05 & more"),
        (f"{WORDS} if a&lt;b and c&gt;d", f"{WORDS} if a<b and c>d"),
        (f"&lt;p&gt;{WORDS} CO&lt;sub&gt;2&lt;/sub&gt;&lt;/p&gt;", f"{WORDS} CO2"),
        (f'<jats:p>{WORDS} <jats:xref ref-type="bibr">1</jats:xref></jats:p>', f"{WORDS} 1"),
        (f"<jats:p>{WORDS} <jats:tex-math>$x_1$</jats:tex-math></jats:p>", WORDS),
        ("<jats:p>Abstract not available.</jats:p>", None),
        ("", None),
        (None, None),
        ({"p": WORDS}, None),
    ],
)
def test_the_words_are_kept_and_the_markup_is_not(markup, text) -> None:
    assert abstract_text(markup) == text


async def crossref_candidates(carry: bool, *abstracts):
    path = Path(__file__).parents[2] / "fixtures/provider_responses/crossref/works.json"
    data = json.loads(path.read_text())
    first = data["message"]["items"][0]
    data["message"]["items"] = [
        first | {"DOI": f"10.5555/x{n}"} | ({} if a is ... else {"abstract": a})
        for n, a in enumerate(abstracts)
    ]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=data))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = CrossrefRetrievalProvider(HTTPRuntime(client, sleeper=no_sleep))
        if carry:
            provider.carry_abstracts = True
        asked = SearchIntent.model_validate(plan_data()["intents"][0])
        batch = await provider.retrieve(
            intent=asked, strategy=strategy_for(asked), as_of=date(2026, 1, 1)
        )
    return batch.candidates


async def test_each_record_gets_its_own_abstract_and_a_bad_one_costs_nothing_else() -> None:
    rows = await crossref_candidates(
        True, ..., f"<jats:p>{WORDS} one</jats:p>", 7, f"<p>{WORDS} two</p>"
    )
    assert [r.raw_metadata.get("abstract") for r in rows] == [
        None,
        f"{WORDS} one",
        None,
        f"{WORDS} two",
    ]
    assert [r.raw_metadata.get("abstract_projection") for r in rows] == [
        None,
        ABSTRACT_PROJECTION,
        None,
        ABSTRACT_PROJECTION,
    ]


async def test_off_by_default_and_then_nothing_changes() -> None:
    with_it = await crossref_candidates(False, f"<jats:p>{WORDS}</jats:p>")
    without = await crossref_candidates(False, ...)
    assert [c.raw_metadata for c in with_it] == [c.raw_metadata for c in without]
    assert "abstract" not in with_it[0].raw_metadata
