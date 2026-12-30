"""ADR-152: which patent families belong to works that a dated test must not find. Free.
Run it on the owner's machine only, never in the cloud and never in a test.

    uv run python scripts/patent_family_lookup.py --credentials /path/to/epo-ops.env \\
        --works /private/works.json --out /private/families.json

``works.json`` is a private list of {"id", "title", "authors"}. For each work it sends two
searches: the title's words, and the authors' family names with any of the title's three
longest words. ``families.json`` lists the families found, for a person to check: a family
is a suggestion, not a match. Nothing from either file is printed: only counts.

After the check, the work's exclusion list gets one line ``family:<number>`` for each family
that is the same work, and the line ``patent-lookup:done``, also when there is none.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers.epo_ops import (
    FEWER_WORDS,
    MAX_WORDS,
    PAGE,
    SEARCH_URL,
    EpoOpsProvider,
    content_words,
    read_documents,
)
from novelty_harness.providers.errors import FailureCategory, ProviderError
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.web.patents import BadFile, read_credentials

QUERY_ID = "qry_family_lookup"
MAX_NAMES = 3
FINAL = {
    FailureCategory.RATE_LIMITED,
    FailureCategory.AUTHENTICATION_FAILURE,
    FailureCategory.AUTHORIZATION_FAILURE,
}


def queries(title: str, authors: list[str]) -> list[tuple[str, str]]:
    """(kind, query). The first and last authors come first: they are the likeliest
    inventors."""
    words = content_words(title)
    found: list[tuple[str, str]] = []
    if words:
        found.append(("title", f'ta all "{" ".join(words[:MAX_WORDS])}"'))
    ordered = [*authors[:1], *authors[-1:], *authors[1:-1]]
    names = [n[-1] for a in dict.fromkeys(ordered) if (n := content_words(family_name(a)))]
    if words and names:
        longest = sorted(words, key=lambda w: -len(w))[:FEWER_WORDS]
        found.append(
            (
                "authors",
                f'in any "{" ".join(dict.fromkeys(names[:MAX_NAMES]))}" '
                f'and ta any "{" ".join(longest)}"',
            )
        )
    return found


def family_name(author: str) -> str:
    """ "Family, Given" or "Given Family"."""
    return author.split(",")[0] if "," in author else author


async def look_up(
    works: list[dict[str, Any]],
    provider: EpoOpsProvider,
    runtime: HTTPRuntime,
    say: Callable[[str], None],
) -> tuple[list[dict[str, Any]], bool]:
    """One row a work; False when a search failed or the lookup stopped early."""
    rows: list[dict[str, Any]] = []
    whole = True
    stopped = False
    for number, work in enumerate(works, 1):
        families: dict[str, dict[str, Any]] = {}
        failed = 0
        asked = queries(work["title"], work["authors"])
        for kind, q in asked:
            if stopped:
                failed += 1
                continue
            start = len(runtime.attempts)
            try:
                await provider.authorize(QUERY_ID)
                result = await runtime.request(
                    provider=provider.name,
                    query_id=QUERY_ID,
                    method="GET",
                    endpoint=SEARCH_URL,
                    params={"q": q, "Range": f"1-{PAGE}"},
                    headers=provider.headers(),
                    min_interval=provider.min_interval(),
                )
                found = read_documents(
                    runtime.parse_xml(result, provider=provider.name, query_id=QUERY_ID)
                )
            except BudgetExhausted:
                stopped, failed = True, failed + 1
                continue
            except ProviderError as error:
                last = runtime.attempts[start:]
                if last and last[-1].status_code == 404:  # no patent matches: an answer
                    continue
                failed += 1
                stopped = error.failure.category in FINAL
                continue
            for d in found:
                family = str(d["family_id"] or "")
                if not family:
                    continue
                entry = families.setdefault(
                    family, {"family": family, "found_by": [], "patents": []}
                )
                if kind not in entry["found_by"]:
                    entry["found_by"].append(kind)
                shown = {k: d[k] for k in ("number", "title", "applicants", "published")}
                if shown not in entry["patents"]:
                    entry["patents"].append(shown)
        words = set(content_words(work["title"]))

        def shared(entry: dict[str, Any], words: set[str] = words) -> int:
            return max(
                len(words & set(content_words(str(p["title"] or "")))) for p in entry["patents"]
            )

        # Closest titles first, only so that a person reads the likely ones first.
        ordered = sorted(families.values(), key=lambda e: (-shared(e), e["family"]))
        done = bool(asked) and failed == 0
        whole = whole and done
        rows.append({"id": work["id"], "searched": done, "families": ordered})
        say(f"work {number} of {len(works)}: {len(ordered)} families, searched: {done}")
    return rows, whole


def read_works(path: Path) -> list[dict[str, Any]]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        works = [
            {
                "id": str(r["id"]),
                "title": str(r["title"]),
                "authors": [str(a) for a in r["authors"]],
            }
            for r in rows
        ]
    except (OSError, ValueError, KeyError, TypeError):  # their messages could quote the file
        raise BadFile("the works file must be a list of id, title and authors") from None
    if not works or len({w["id"] for w in works}) != len(works):
        raise BadFile("the works file must hold at least one work, and each id once")
    return works


async def run(args: argparse.Namespace) -> int:
    key, secret = read_credentials(args.credentials)
    works = read_works(args.works)
    if args.out.exists():
        raise BadFile("the output file exists already; name a new one")
    async with httpx.AsyncClient(follow_redirects=False, timeout=30) as client:
        runtime = HTTPRuntime(client, policy=RetryPolicy(max_attempts=2))
        provider = EpoOpsProvider(runtime, key=key, secret=secret)
        sent = 0

        def guard() -> None:
            nonlocal sent
            if sent >= args.max_requests:
                raise BudgetExhausted("request limit reached")
            sent += 1

        provider.set_request_guard(guard)
        rows, whole = await look_up(works, provider, runtime, print)
    descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump({"complete": whole, "works": rows}, stream, ensure_ascii=False, indent=1)
        stream.write("\n")
    print(f"requests sent: {sent}")
    print("COMPLETE" if whole else "NOT COMPLETE: works with searched false must be asked again")
    return 0 if whole else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--works", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, default=400)
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except BadFile as error:
        print(f"REFUSED: {error}")
    except Exception as error:  # noqa: BLE001 - only its kind: its text could quote a value
        print(f"STOPPED: {type(error).__name__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
