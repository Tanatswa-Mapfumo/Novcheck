"""ADR-155 and ADR-156: how many Crossref works that OpenAlex did not return in a run does
it hold, and what do their Crossref abstracts look like?

Zero model calls, no key, no idea text. It reads the saved first round of a run, takes the
first ten different DOIs that came from Crossref and from no OpenAlex answer, and asks
OpenAlex and then Crossref for each (two free requests a work). It prints counts only,
and stops at the first 429 of a provider ("stopped": 1).
Run it on the Mac (the cloud cannot reach the hosts):

    .venv/bin/python scripts/crossref_overlap.py <run>/phase4/retrieval_batches.jsonl
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from novelty_harness.providers.crossref_abstract import abstract_text

LOOKUPS = 10
PAUSE_SECONDS = 1.0


def crossref_dois(lines: Iterable[str], limit: int = LOOKUPS) -> list[str]:
    found: dict[str, None] = {}
    both: set[str] = set()
    for line in lines:
        if not line.strip():
            continue
        batch: dict[str, Any] = json.loads(line)
        if batch["provider_name"] == "crossref":
            for row in batch["candidates"]:
                found.setdefault(str(row["source"]["provider_source_id"]).casefold())
        else:
            for row in batch["candidates"]:
                doi = str(row.get("raw_metadata", {}).get("doi") or "").casefold()
                both.add(doi.removeprefix("https://doi.org/"))
    return [doi for doi in found if doi not in both][:limit]


class Stop(RuntimeError):
    """This provider asked to slow down: nothing more is sent to it."""


def ask(client: httpx.Client, url: str) -> httpx.Response:
    """The answer; a redirect is followed once, and only to the same host."""
    response = client.get(url)
    if response.has_redirect_location:
        place = response.url.join(response.headers["location"])
        if (place.scheme, place.netloc) != (response.url.scheme, response.url.netloc):
            raise httpx.TooManyRedirects("another host", request=response.request)
        response = client.get(place)
    if response.status_code == 429:
        raise Stop
    return response


def overlap(dois: list[str], client: httpx.Client, pause: float = PAUSE_SECONDS) -> dict[str, int]:
    counts = {"asked": 0, "held_by_openalex": 0, "with_abstract": 0, "not_held": 0, "failed": 0}
    counts["stopped"] = 0
    for doi in dois:
        counts["asked"] += 1
        try:
            response = ask(client, "https://api.openalex.org/works/doi:" + quote(doi, safe="/"))
            if response.status_code == 404:
                counts["not_held"] += 1
            else:
                response.raise_for_status()
                words = response.json().get("abstract_inverted_index")
                counts["held_by_openalex"] += 1
                counts["with_abstract"] += bool(words)
        except Stop:
            counts["stopped"] = 1
            break
        except (httpx.HTTPError, ValueError, AttributeError):
            counts["failed"] += 1
        time.sleep(pause)
    return counts


def abstracts(
    dois: list[str], client: httpx.Client, pause: float = PAUSE_SECONDS
) -> dict[str, int]:
    names = ("asked", "with_abstract", "kept_as_text", "latex_only_formula", "mathml", "sup")
    shapes = {
        "fraction": r"<(?:\w+:)?mfrac\b",
        "limits_or_fence": r"<(?:\w+:)?(?:munderover|munder|mfenced)\b",
        "digit_after_sub": r"</(?:\w+:)?sub>\d",
    }
    counts = dict.fromkeys((*names, *shapes, "failed", "stopped"), 0)
    for doi in dois:
        counts["asked"] += 1
        try:
            response = ask(client, "https://api.crossref.org/works/" + quote(doi, safe="/"))
            response.raise_for_status()
            markup = response.json()["message"].get("abstract")
            if isinstance(markup, str):
                counts["with_abstract"] += 1
                counts["kept_as_text"] += abstract_text(markup) is not None
                mathml = re.search(r"<(?:\w+:)?math\b", markup) is not None
                counts["latex_only_formula"] += "tex-math" in markup and not mathml
                counts["mathml"] += mathml
                for name, pattern in shapes.items():
                    counts[name] += re.search(pattern, markup) is not None
                counts["sup"] += re.search(r"<(?:\w+:)?sup\b", markup) is not None
        except Stop:
            counts["stopped"] = 1
            break
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            counts["failed"] += 1
        time.sleep(pause)
    return counts


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    dois = crossref_dois(Path(argv[0]).read_text(encoding="utf-8").splitlines())
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        counts = {"openalex": overlap(dois, client), "crossref": abstracts(dois, client)}
    print(json.dumps(counts))
    return 0 if dois and not any(c["failed"] or c["stopped"] for c in counts.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
