"""What the first k searches of a part find, for k = 0 to 4. Rules and the choice of k:
docs/evaluation/first-k-searches.md. Reads the answers that deep_search_measures.py saved;
sends nothing and writes nothing.

    python scripts/deep_search_first_k.py --test-dir T --gold G --out O

T, G and O are the folders given to deep_search_measures.py. It prints ids and counts only:
no title, no query, no statement.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import deep_search_measures as base  # noqa: E402

TOP = 3  # measure 1: the results a run reads of a query today
MOST, LEAST = 4, 2  # the largest k, and the smallest that may be chosen
MAY_LOSE = 1  # known works fewer than with the largest k
ONE, TWO, THREE = "1 in the first 3", "2 in the first 100", "3 kept by the design"


def one_idea(out: Path, idea: base.Idea) -> dict[str, Any]:
    # A known work is found under its listed id, the id it was merged into, or its DOI;
    # two listed works that are one by now count once. As in the first script.
    known = {s: {s} for s in idea.gold}
    for s in idea.gold:
        page = base.saved(out, base.lookup(s))
        if "missing" not in page:
            known[s] |= base.work_of(page, idea).names
    for _ in idea.gold:
        known = {s: set().union(*(n for n in known.values() if n & known[s])) for s in idea.gold}
    same = {s: next(t for t in idea.gold if known[t] & known[s]) for s in idea.gold}

    def hit(works: Iterable[base.Work]) -> list[str]:
        names = base.names_of(works)
        return sorted({same[s] for s in idea.gold if known[s] & names})

    lists = {
        q: base.results(out, q, idea) for p in idea.parts for q in (p.meaning, *p.planned[:MOST])
    }
    rows: dict[str, Any] = {}
    for k in range(MOST + 1):
        first = [lists[q] for p in idea.parts for q in p.planned[:k]]
        sent = {p.name: [p.meaning, *p.planned[:k]] for p in idea.parts}
        kept = base.keep(
            [base.orders_of(p, [lists[q] for q in sent[p.name]])[0] for p in idea.parts]
        )
        rows[str(k)] = {
            ONE: hit(w for found in first for w in found[:TOP]) if k else None,
            TWO: hit(w for found in first for w in found) if k else None,
            THREE: hit(w for w in kept if w.has_text),
            "searches_of_the_design": (n := len({q for asked in sent.values() for q in asked})),
            "above_the_limit_of_24": n > base.MAX_REQUESTS,
        }
    return {
        "parts": len(idea.parts),
        "parts_with_fewer_than_4_queries": sum(len(p.planned) < MOST for p in idea.parts),
        "k": rows,
    }


def choose(kept: Sequence[int]) -> int:
    """The smallest k, at least 2, that keeps at most one known work fewer than k = 4."""
    return next(k for k in range(LEAST, MOST + 1) if kept[MOST] - kept[k] <= MAY_LOSE)


def measure(args: argparse.Namespace) -> dict[str, Any]:
    out = base.private_folder(args.out)
    ideas = base.read_ideas(args, out)
    missing = {
        i.name: sum(
            base.saved(out, request) is None
            for request, kind in base.needed([i]).items()
            if kind != base.FOLLOW_UP
        )
        for i in ideas
    }
    if any(missing.values()):
        return {"answers_missing": missing, "k_to_try": None}
    per_idea = {i.name: one_idea(out, i) for i in ideas}
    total = {
        name: [
            None
            if (rows := [r["k"][str(k)][name] for r in per_idea.values()])[0] is None
            else sum(map(len, rows))
            for k in range(MOST + 1)
        ]
        for name in (ONE, TWO, THREE)
    }
    return {
        "ideas": per_idea,
        "known_works": sum(len(i.gold) for i in ideas),
        "all_ideas_for_k_0_to_4": total,
        "k_to_try": choose(total[THREE]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="What the first k searches of a part find")
    for name in ("--test-dir", "--gold", "--out"):
        parser.add_argument(name, type=Path, required=True)
    try:
        said = measure(parser.parse_args(argv))
    except base.Refused as error:
        print("REFUSED:", error)
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote a file
        print("FAILED:", type(error).__name__)
        return 2
    print(json.dumps(said, indent=1))
    return 0 if said["k_to_try"] is not None else 3


if __name__ == "__main__":
    raise SystemExit(main())
