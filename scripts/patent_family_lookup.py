"""ADR-152: which patent families belong to works that a dated test must not find. Free.
Run it on the owner's machine only, never in the cloud and never in a test.

    uv run python scripts/patent_family_lookup.py --credentials /path/to/epo-ops.env \\
        --works /private/works.json --out /private/families.json

``works.json`` is a private list of {"id", "title", "authors"}, every author written
"Family, Given", one
person an entry. For each work it searches the title's words, and all the authors' family
names (in groups) with any of the title's three longest words. When an author search finds
more than can be read, it is asked again with two of those words required. ``families.json``
lists the families found, for a person to check: a family is a suggestion, not a match.
Nothing from either file is printed: only counts.

A work is "searched" only when every author's name could be used and every search was sent,
answered and read to the end. "problems" says what was missing, such as a name in another
script or without a comma; a person then looks by hand, or corrects the works file.
"answers" keeps each query with how many patents matched and how many were received. After
the check, the work's exclusion list gets one line ``family:<number>`` for each family that
is the same work, and the line ``patent-lookup:done``, also when there is none.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers.epo_ops import (
    FEWER_WORDS,
    MAX_WORDS,
    SEARCH_URL,
    EpoOpsProvider,
    content_words,
    family_numbers,
    read_documents,
)
from novelty_harness.providers.errors import FailureCategory, ProviderError
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.web.patents import BadFile, read_credentials

QUERY_ID = "qry_family_lookup"
MAX_NAMES = 8  # spellings in one query; the service takes ten words for one field
# Letters that lose no accent when folded, and the second way offices write some letters.
LETTERS = str.maketrans(
    {"\u0142": "l", "\u00f8": "o", "\u0111": "d", "\u00f0": "d", "\u0131": "i"}
    | {"\u00e6": "ae", "\u0153": "oe", "\u00df": "ss", "\u00fe": "th"}
)
SPELLED = str.maketrans(
    {"\u00e4": "ae", "\u00f6": "oe", "\u00fc": "ue", "\u00f8": "oe", "\u00e5": "aa"}
)
SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}
# Parts of a family name too common to search by; used only when there is nothing else.
PARTICLES = set("al bin da de del den der des di do dos du el la le ten ter van von y".split())
SEVERAL = re.compile(r"[;&/]|\b(?:and|et|with)\b", re.IGNORECASE)
READ = 100  # the most the service returns in one answer
FINAL = {
    FailureCategory.RATE_LIMITED,
    FailureCategory.AUTHENTICATION_FAILURE,
    FailureCategory.AUTHORIZATION_FAILURE,
}


def queries(title: str, authors: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Per search its query, and a narrower one to use if it finds too much; and what
    cannot be searched."""
    words = content_words(title)
    if not words:
        return {}, ["title: cannot be searched", "authors: cannot be searched"]
    found = {"title": [f'ta all "{" ".join(words[:MAX_WORDS])}"']}
    problems = [] if authors else ["authors: none given"]
    spellings: dict[str, None] = {}
    for author in authors:
        names = family_names(author)
        spellings.update(dict.fromkeys(names))
        if not names:
            problems.append(f'authors: "{author}" is not a searchable "Family, Given"')
    longest = sorted(words, key=lambda w: -len(w))
    listed = list(spellings)
    for start in range(0, len(listed), MAX_NAMES):
        who = f'in any "{" ".join(listed[start : start + MAX_NAMES])}"'
        found["authors" if not start else f"authors {start // MAX_NAMES + 1}"] = [
            f'{who} and ta any "{" ".join(longest[:FEWER_WORDS])}"',
            f'{who} and ta all "{" ".join(longest[:2])}"',
        ]
    return found, problems


def family_names(author: str) -> tuple[str, ...]:
    """The spellings of each word of the family name, however short. None when there is
    no comma, because "Smith J" and "Wei Li" cannot be told apart, when the entry may hold
    several people, or when a word is not in Latin letters."""
    family, *given = (part.strip() for part in author.split(","))
    given = [g for g in given if g.casefold() not in SUFFIXES]
    words = [w for w in family.casefold().split() if w not in SUFFIXES]
    if len(given) != 1 or not given[0] or not words or SEVERAL.search(author):
        return ()
    found: dict[str, None] = {}
    for word in [w for w in words if w not in PARTICLES] or words[-1:]:
        plain = unicodedata.normalize("NFC", re.sub(r"['\u2019]", "", word))
        for spelled in (plain, plain.translate(SPELLED)):
            folded = unicodedata.normalize("NFKD", spelled.translate(LETTERS))
            name = "".join(c for c in folded if not unicodedata.combining(c))
            if not re.fullmatch(r"[a-z]+(?:-[a-z]+)*", name):
                return ()
            found[name] = None
    return tuple(found)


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
    for position, work in enumerate(works, 1):
        families: dict[str, dict[str, Any]] = {}
        answers: list[dict[str, Any]] = []
        read: dict[str, bool] = {}  # per search, whether its last answer was read to the end
        asked, problems = queries(work["title"], work["authors"])
        for kind, q in ((kind, q) for kind, tries in asked.items() for q in tries):
            if read.get(kind):
                continue
            if stopped:
                problems.append(f"{kind}: not sent")
                continue
            start = len(runtime.attempts)
            try:
                await provider.authorize(QUERY_ID)
                result = await runtime.request(
                    provider=provider.name,
                    query_id=QUERY_ID,
                    method="GET",
                    endpoint=SEARCH_URL,
                    params={"q": q, "Range": f"1-{READ}"},
                    headers=provider.headers(),
                    min_interval=provider.min_interval(),
                )
                root = runtime.parse_xml(result, provider=provider.name, query_id=QUERY_ID)
            except BudgetExhausted:
                stopped = True
                problems.append(f"{kind}: request limit reached")
                continue
            except ProviderError as error:
                last = runtime.attempts[start:]
                if last and last[-1].status_code == 404:  # no patent matches: an answer
                    read[kind] = True
                    answers.append({"search": kind, "query": q, "matches": 0, "received": 0})
                    continue
                stopped = error.failure.category in FINAL
                problems.append(f"{kind}: {error.failure.category.value}")
                continue
            told = [t for e in root.iter() if (t := e.get("total-result-count"))]
            total = int(told[0]) if told and told[0].isdecimal() else None
            members = family_numbers(root)
            received = len(members)
            # Without a total this may be no search result at all.
            read[kind] = total is not None and total <= received
            answers.append({"search": kind, "query": q, "matches": total, "received": received})
            shown = {str(d["number"]): d for d in read_documents(root)}
            # Also the patents without a usable title or text: a person can look them up.
            for number, family in members.items():
                if not family:
                    problems.append(f"{kind}: a patent without a family number")
                    continue
                entry = families.setdefault(
                    family, {"family": family, "found_by": [], "patents": {}}
                )
                if kind not in entry["found_by"]:
                    entry["found_by"].append(kind)
                d = shown.get(number, {})
                patent = {k: d.get(k) for k in ("title", "applicants", "published")}
                if d or number not in entry["patents"]:
                    entry["patents"][number] = {"number": number} | patent
        problems += [
            f"{kind}: not read to the end" for kind, all_read in read.items() if not all_read
        ]
        for entry in families.values():
            entry["patents"] = list(entry["patents"].values())
        words = set(content_words(work["title"]))

        def shared(entry: dict[str, Any], words: set[str] = words) -> int:
            return max(
                len(words & set(content_words(str(p["title"] or "")))) for p in entry["patents"]
            )

        # Closest titles first, only so that a person reads the likely ones first.
        ordered = sorted(families.values(), key=lambda e: (-shared(e), e["family"]))
        done = not problems
        whole = whole and done
        rows.append(
            {
                "id": work["id"],
                "searched": done,
                "problems": list(dict.fromkeys(problems)),
                "answers": answers,
                "families": ordered,
            }
        )
        say(f"work {position} of {len(works)}: {len(ordered)} families, searched: {done}")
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
    print(
        "COMPLETE" if whole else "NOT COMPLETE: see the problems of the works with searched false"
    )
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
