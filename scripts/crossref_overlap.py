"""ADR-155: how many Crossref works that OpenAlex did not return in a run does it hold?

Zero model calls, no key, no idea text. It reads the saved first round of a run, takes the
first ten different DOIs that came from Crossref and from no OpenAlex answer, and asks
OpenAlex for each. It prints counts only. Run it on the Mac (the cloud cannot reach the
host):

    .venv/bin/python scripts/crossref_overlap.py <run>/phase4/retrieval_batches.jsonl
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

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


def overlap(dois: list[str], client: httpx.Client, pause: float = PAUSE_SECONDS) -> dict[str, int]:
    counts = {"asked": 0, "held_by_openalex": 0, "with_abstract": 0, "not_held": 0, "failed": 0}
    for doi in dois:
        counts["asked"] += 1
        try:
            response = client.get("https://api.openalex.org/works/doi:" + quote(doi, safe="/"))
            if response.status_code == 404:
                counts["not_held"] += 1
            else:
                response.raise_for_status()
                counts["held_by_openalex"] += 1
                counts["with_abstract"] += bool(response.json().get("abstract_inverted_index"))
        except (httpx.HTTPError, ValueError):
            counts["failed"] += 1
        time.sleep(pause)
    return counts


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    dois = crossref_dois(Path(argv[0]).read_text(encoding="utf-8").splitlines())
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        counts = overlap(dois, client)
    print(json.dumps(counts))
    return 0 if counts["asked"] and not counts["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
