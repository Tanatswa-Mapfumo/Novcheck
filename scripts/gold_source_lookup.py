"""ADR-137 (Proposed): look up yardstick gold sources by id in the providers the search uses.

Zero model calls; no key; no idea text. For each gold id it asks OpenAlex and Crossref
(the two providers the live search registers) whether the work exists, and its
publication date against the idea's cut-off. Run on the Mac (the cloud cannot reach
these hosts):

    .venv/bin/python scripts/gold_source_lookup.py --gold GOLD.json --out RESULT.json

GOLD.json: {"ideas": [{"idea": "Y01", "cutoff": "2024-01-01",
                        "sources": ["10.1234/abc", "W2741809807", ...]}, ...]}
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from novelty_harness.research.source_guard import normalize_source_id  # noqa: E402

USER_AGENT = "novcheck-yardstick-lookup/1"
PAUSE_SECONDS = 1.0


def _is_openalex_id(source: str) -> bool:
    return re.fullmatch(r"w\d+", source) is not None


def _openalex(client: httpx.Client, source: str) -> dict[str, Any]:
    key = source if _is_openalex_id(source) else "doi:" + source
    response = client.get("https://api.openalex.org/works/" + quote(key, safe=":/"))
    if response.status_code == 404:
        return {"found": False}
    response.raise_for_status()
    work = response.json()
    return {
        "found": True,
        "id": work.get("id"),
        "doi": work.get("doi"),
        "title": work.get("display_name"),
        "publication_date": work.get("publication_date"),
    }


def _crossref(client: httpx.Client, source: str) -> dict[str, Any]:
    if _is_openalex_id(source):
        return {"found": None, "note": "an OpenAlex id; Crossref holds DOIs only"}
    response = client.get("https://api.crossref.org/works/" + quote(source, safe="/"))
    if response.status_code == 404:
        return {"found": False}
    response.raise_for_status()
    message: dict[str, Any] = response.json().get("message", {})
    # As the search's Crossref parser does: the earliest FULL date of published,
    # published-online and published-print; a partial date counts as undated.
    full: list[str] = []
    for key in ("published", "published-online", "published-print"):
        dated: dict[str, Any] = message.get(key) or {}
        listed: list[Any] = dated.get("date-parts") or []
        for item in listed:
            parts: list[Any] = item if isinstance(item, list) else []  # pyright: ignore[reportUnknownVariableType]
            head: list[Any] = parts[:3]
            if len(head) == 3 and all(isinstance(p, int) for p in head):
                full.append(f"{head[0]:04d}-{head[1]:02d}-{head[2]:02d}")
    published = min(full) if full else ""
    return {
        "found": True,
        "doi": message.get("DOI"),
        "title": (message.get("title") or [None])[0],
        "publication_date": published or None,
    }


def _before(published: str | None, cutoff: date) -> bool | None:
    if not published:
        return None
    padded = (published + "-01-01")[:10] if len(published) < 10 else published[:10]
    try:
        return date.fromisoformat(padded) <= cutoff
    except ValueError:
        return None


def lookup(gold: dict[str, Any], client: httpx.Client) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for idea in gold["ideas"]:
        cutoff = date.fromisoformat(idea["cutoff"])
        for raw in idea["sources"]:
            source = normalize_source_id(raw)
            row: dict[str, Any] = {"idea": idea["idea"], "source": source}
            for name, ask in (("openalex", _openalex), ("crossref", _crossref)):
                try:
                    found: dict[str, Any] = ask(client, source)
                except (httpx.HTTPError, ValueError) as error:
                    found = {"found": None, "error": type(error).__name__}
                found["before_cutoff"] = _before(found.get("publication_date"), cutoff)
                row[name] = found
                time.sleep(PAUSE_SECONDS)
            row["reachable"] = any(
                row[n].get("found") and row[n].get("before_cutoff")
                for n in ("openalex", "crossref")
            )
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    gold = json.loads(args.gold.read_text())
    with httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        rows = lookup(gold, client)
    args.out.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    missing = [f"{r['idea']} {r['source']}" for r in rows if not r["reachable"]]
    print(f"{len(rows) - len(missing)} of {len(rows)} gold sources reachable before their cut-off")
    for item in missing:
        print("NOT REACHABLE: " + item)
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
