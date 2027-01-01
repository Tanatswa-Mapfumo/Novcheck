"""Has Crossref the abstracts OpenAlex lacks? Rules and marks, fixed before any lookup:
docs/evaluation/crossref-abstract-measure.md. Crossref only, no key, no model call.

    python scripts/crossref_abstract_measure.py --test-dir T --gold G --answers O --out S [--send]

T, G  as in scripts/deep_search_measures.py; only read.
O     the folder where that script saved OpenAlex's answers; only read.
S     another folder inside a ``.novelty-harness/yardstick``: Crossref's answers.

Without ``--send`` nothing is sent: it prints how many works would be asked, and the counts
of what is saved. Counts only, never a title, a DOI or a text. Exit 0 when every chosen work
is answered, 3 when something is left, 2 when it refuses.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parents[1]
for place in (ROOT, ROOT / "src"):
    if str(place) not in sys.path:
        sys.path.insert(0, str(place))

from scripts.deep_search_measures import (  # noqa: E402
    FOLLOW_UP,
    Idea,
    Refused,
    Work,
    in_turn,
    keep,
    needed,
    orders_of,
    private_folder,
    read_ideas,
    results,
    saved,
    through_a_link,
    write,
)

API = "https://api.crossref.org/works/"
FIRST, MOST_FIRST, MOST_KEPT = 10, 150, 50
MAX_REQUESTS = 220  # over all runs
PAUSE_SECONDS = 1.0
UNKNOWN = "resource not found."  # Crossref's own words; another 404 is a failure
LEAST_LETTERS = 100
LOW, HIGH, LEAST_HELD, LEAST_ANSWERED = 0.05, 0.15, 60, 0.9
FAILURES_IN_A_ROW = 5


# --- which works -------------------------------------------------------------------------


def doi_of(work: Work) -> str | None:
    found = sorted(n for n in work.names if re.fullmatch(r"10\.\d{4,9}/\S+", n))
    return found[0] if found else None


def order(doi: str) -> str:
    return hashlib.sha256(doi.encode()).hexdigest()


def groups(out: Path, ideas: Sequence[Idea]) -> dict[str, list[Work]]:
    first: list[Work] = []
    kept: list[Work] = []
    for idea in ideas:
        for query in dict.fromkeys(q for p in idea.parts for q in p.planned):
            first += results(out, query, idea)[:FIRST]
        plan = in_turn(idea, with_meaning=True)
        lists = {p.name: [results(out, r, idea) for r in plan[p.name]] for p in idea.parts}
        kept += keep([orders_of(p, lists[p.name])[0] for p in idea.parts])
    return {"kept": kept, "first ten": first}


def choose(works: Iterable[Work], most: int) -> tuple[list[str], dict[str, int]]:
    """The DOIs to ask, and how the group comes down to them."""
    every = {w.id: w for w in works}
    bare = [w for w in every.values() if not w.has_text]
    dois = sorted({d for w in bare if (d := doi_of(w)) is not None}, key=order)
    return dois[:most], {
        "works": len(every),
        "without_an_abstract_at_openalex": len(bare),
        "of_these_with_a_doi": len(dois),
        "chosen": len(dois[:most]),
    }


# --- Crossref -----------------------------------------------------------------------------


def file_of(out: Path, doi: str) -> Path:
    return out / "crossref" / f"{order(doi)}.json.gz"


def answer_of(out: Path, doi: str) -> dict[str, Any] | None:
    path = file_of(out, doi)
    if not path.exists():
        return None
    try:
        row = json.loads(gzip.decompress(path.read_bytes()))
        if row["doi"] != doi or not isinstance(row["held"], bool):
            raise ValueError
        return row
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        raise Refused(f"a saved answer cannot be read: {path.name}") from None


def sent_before(out: Path) -> Counter[str]:
    """How often each DOI, given by its hash, was asked in all runs."""
    path = out / "requests.log"
    lines = path.read_text(encoding="ascii").splitlines() if path.exists() else []
    return Counter(line.rpartition(" ")[2] for line in lines)


def note_request(out: Path, doi: str) -> None:
    """Before it is sent, so that the limit holds over a crash too."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    with os.fdopen(os.open(out / "requests.log", flags, 0o600), "a", encoding="ascii") as handle:
        handle.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} {order(doi)}\n")


def read(response: httpx.Response, doi: str) -> dict[str, Any] | str:
    """What is saved, or a failure's short name."""
    if response.status_code == 404 and response.text.strip().casefold() == UNKNOWN:
        return {"doi": doi, "held": False}
    if response.status_code != 200:
        return f"HTTP {response.status_code}"
    try:
        message = response.json()["message"]
        same = str(message["DOI"]).casefold() == doi
        kind, abstract = message.get("type"), message.get("abstract")
    except (ValueError, KeyError, TypeError, AttributeError):
        return "OTHER_FORM"
    if not same:
        return "ANOTHER_WORK"
    if not (abstract is None or isinstance(abstract, str)):
        return "OTHER_FORM"
    return {"doi": doi, "held": True, "type": kind, "abstract": abstract}


def send(
    out: Path,
    dois: Sequence[str],
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    out.mkdir(parents=True, mode=0o700, exist_ok=True)
    failed: Counter[str] = Counter()
    asked = in_a_row = 0
    stop: str | None = None
    with httpx.Client(
        transport=transport, timeout=httpx.Timeout(60), follow_redirects=False
    ) as client:
        tried = sent_before(out)  # old failures go last, so that they cannot block the rest
        for doi in sorted(dois, key=lambda d: tried[order(d)]):
            if answer_of(out, doi) is not None:
                continue
            if sent_before(out).total() >= MAX_REQUESTS:
                stop = f"{MAX_REQUESTS} requests sent in all"
                break
            note_request(out, doi)
            asked += 1
            sleep(PAUSE_SECONDS)
            try:
                response = client.get(API + quote(doi, safe="/"))
            except httpx.HTTPError as error:
                said: dict[str, Any] | str = type(error).__name__
            else:
                if response.status_code in {401, 403, 429}:
                    stop = f"HTTP {response.status_code}"
                    break
                said = read(response, doi)
            if isinstance(said, str):
                failed[said] += 1
                in_a_row += 1
                if in_a_row == FAILURES_IN_A_ROW:
                    stop = f"{FAILURES_IN_A_ROW} failures in a row"
                    break
                continue
            in_a_row = 0
            write(file_of(out, doi), gzip.compress(json.dumps(said).encode(), mtime=0))
    return {"sent": asked, "failed": dict(failed), "stopped": stop}


# --- counting -------------------------------------------------------------------------------


def text_of(abstract: str | None) -> str | None:
    """Its letters and digits, if there are enough."""
    plain = html.unescape(re.sub(r"<[^>]*>", " ", abstract or ""))
    letters = "".join(c for c in plain if c.isalnum()).casefold()
    return letters if len(letters) >= LEAST_LETTERS else None


def count(out: Path, dois: Sequence[str]) -> dict[str, Any]:
    rows = [row for d in dois if (row := answer_of(out, d)) is not None]
    held = [row for row in rows if row["held"]]
    texts: dict[str, dict[str, Any]] = {}
    readable = 0
    for row in held:
        if (text := text_of(row["abstract"])) is not None:
            readable += 1
            texts.setdefault(text, row)  # a publisher's notice repeats: it counts once
    with_text = list(texts.values())

    def kinds(found: list[dict[str, Any]]) -> dict[str, int]:
        names = (r["type"] if re.fullmatch(r"[a-z-]{1,40}", str(r["type"])) else "?" for r in found)
        return dict(sorted(Counter(names).items()))

    def prefixes(found: list[dict[str, Any]]) -> int:
        return len({r["doi"].split("/")[0] for r in found})

    return {
        "answered": len(rows),
        "held_by_crossref": len(held),
        "with_an_abstract": len(with_text),
        "share": round(len(with_text) / len(held), 3) if held else None,
        "same_text_again": readable - len(with_text),
        "abstract_too_short": sum(bool(r["abstract"]) for r in held) - readable,
        "held_by_type": kinds(held),
        "with_an_abstract_by_type": kinds(with_text),
        "doi_prefixes": prefixes(held),
        "doi_prefixes_with_an_abstract": prefixes(with_text),
    }


def verdict(chosen: int, counts: dict[str, Any]) -> str:
    held = counts["held_by_crossref"]
    if counts["answered"] < LEAST_ANSWERED * chosen:
        return "nothing decided: answers are missing"
    if held < LEAST_HELD:
        return "too few works held: the lead rules"
    share = counts["with_an_abstract"] / held
    if share < LOW:
        return "under 5%: not merging ADR-156 is recommended"
    return "over 15%: worth its card" if share > HIGH else "5% to 15%: the lead rules"


def run(
    args: argparse.Namespace,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    answers, out = private_folder(args.answers), private_folder(args.out)
    if through_a_link(args.test_dir) or through_a_link(args.gold):
        raise Refused("--test-dir and --gold must not pass through a link")
    for given in (answers, *(Path(os.path.abspath(p)) for p in (args.test_dir, args.gold))):
        if out == given or given in out.parents or out in given.parents:
            raise Refused("--out must be a folder of its own")
    ideas = read_ideas(args, answers)
    wanted = [r for r, kind in needed(ideas).items() if kind != FOLLOW_UP]
    if missing := sum(saved(answers, r) is None for r in wanted):
        raise Refused(f"{missing} of OpenAlex's answers are not saved yet")
    chosen, sizes = {}, {}
    for (name, works), most in zip(
        groups(answers, ideas).items(), (MOST_KEPT, MOST_FIRST), strict=True
    ):
        chosen[name], sizes[name] = choose(works, most)
    every = list(dict.fromkeys(d for dois in chosen.values() for d in dois))
    said = send(out, every, transport=transport, sleep=sleep) if args.send else None
    counts = {name: count(out, dois) for name, dois in chosen.items()}
    return {
        "to_ask": len(every),
        "left": sum(answer_of(out, d) is None for d in every),
        "requests_in_all": sent_before(out).total(),
        "this_run": said,
        "groups": {name: {**sizes[name], **counts[name]} for name in chosen},
        "mark": verdict(len(chosen["first ten"]), counts["first ten"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for name in ("--test-dir", "--gold", "--answers", "--out"):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--send", action="store_true")
    try:
        said = run(parser.parse_args(argv))
    except Refused as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    print(json.dumps(said, indent=1))
    return 3 if said["left"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
