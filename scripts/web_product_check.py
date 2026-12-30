"""ADR-153 (Proposed): ten PAID searches that show whether DeepSeek's web search finds
well-known products. Run it on the owner's machine only, after the owner's own card; the
same card may cover it and ``web_live_check.py``, each with its own record.

    python scripts/web_product_check.py template --evidence-root KIT/alpha-evidence
    python scripts/web_product_check.py run --approval-record RECORD.json --i-approve-paid-check

Everything that decides the answer stands in this file and is part of the record: the ten
kinds of product, the four well-known products expected for each, the counting rule and the
line. None of it comes from an idea, a test idea or a run. At the price of 29 December 2026
(0.75 dollars per 1,000 searches) it costs 0.0075 dollars.

THE COUNTING RULE. A product counts as found when its name stands, word for word, in the
title or the page text of at least one result of its own search. Upper case, accents,
apostrophes and hyphens make no difference; a part of a longer word does not count. The
service's snippet and summary do not count, because they may not be the page's own words;
what they alone would add is shown beside it.

THE LINE. The service finds products well enough only if BOTH hold: at least 24 of the 40
products are found, and at least 8 of the 10 kinds have 2 or more of their 4. Below either,
the web step does not count products with this service. If a search went unanswered and
could still change the answer, it is "cannot tell" (null). So it is if the rule itself looks
too loose: when more than 2 of the 40 names turn up in the results of the next kind.

What a yes does NOT show: that small, new or unnamed products are found. Famous ones are the
easy case. A no is the stronger answer.

It prints counts and the names from this file only: no page text, no address, no key. The
card, the kit's own folders, the ceiling, the journal and the spend file work as in
``web_live_check.py``; the folder is alpha-evidence/web-product-check-v1-<card>/. There are no
retries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # run as a file: the first check's helpers are beside it
    sys.path.insert(0, str(ROOT))

from scripts.web_live_check import (  # noqa: E402
    PRICE_USD,
    URL,
    Refused,
    _read_key,
    keep,
    kit_of,
    real_places,
)

KIND = "web-product-check-v1"
COUNT = 20
PRODUCTS: dict[str, tuple[str, str, str, str]] = {
    "turntable for vinyl records": ("Audio-Technica", "Technics", "Rega", "Pro-Ject"),
    "model railway starter set": ("Hornby", "Märklin", "Bachmann", "Lionel"),
    "clip-on guitar tuner": ("Snark", "PolyTune", "Korg", "D'Addario"),
    "magnetic building tiles for children": (
        "Magna-Tiles",
        "PicassoTiles",
        "Connetix",
        "Playmags",
    ),
    "aquarium canister filter": ("Fluval", "Eheim", "Oase", "SunSun"),
    "fountain pen for beginners": ("Lamy Safari", "Pilot Metropolitan", "TWSBI", "Kaweco"),
    "telescope for beginners": ("Celestron", "Sky-Watcher", "Seestar", "Meade"),
    "sewing machine for home use": ("Janome", "Bernina", "Juki", "Husqvarna Viking"),
    "watercolour paint set": ("Winsor & Newton", "Schmincke", "Daniel Smith", "Sennelier"),
    "folding pocket multi-tool": ("Leatherman", "Victorinox", "Gerber", "SOG"),
}
LEAST_FOUND = 24  # of the 40
LEAST_IN_A_KIND = 2  # of its 4
LEAST_KINDS = 8  # of the 10
MOST_STRAY = 2  # names found in the results of the next kind
MAX_USD = 0.008


def digest() -> str:
    """Of all that decides the answer, the rule's own words included."""
    line = [LEAST_FOUND, LEAST_IN_A_KIND, LEAST_KINDS, MOST_STRAY]
    return hashlib.sha256(
        json.dumps([__doc__, URL, COUNT, list(PRODUCTS.items()), line]).encode()
    ).hexdigest()


def template(evidence_root: Path) -> dict[str, Any]:
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "owner_card_id": None,
        "kind": KIND,
        "searches": len(PRODUCTS),
        "max_spend_usd": MAX_USD,
        "searches_sha256": digest(),
        "kit_sha256": kit_of(evidence_root),
    }


def approved(path: Path, evidence_root: Path) -> tuple[bytes, str]:
    data = path.read_bytes()
    record = json.loads(data)
    card = record.get("owner_card_id") if isinstance(record, dict) else None
    wanted = template(evidence_root) | {"status": "EXPLICITLY_APPROVED", "owner_card_id": card}
    if (
        record != wanted
        or not isinstance(card, str)
        or re.fullmatch(r"cmsg_[A-Za-z0-9_]{4,100}", card) is None
    ):
        raise Refused("the record is not this check's own, approved with the owner's card")
    return data, card


def words(text: object) -> str:
    """The text's words in one form, with a space on both sides."""
    folded = unicodedata.normalize("NFKD", str(text or "")).casefold()
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return f" {' '.join(re.findall(r'[^\W_]+', re.sub(r"['\u2018\u2019]", '', plain)))} "


def names_in(
    rows: list[dict[str, Any]], fields: tuple[str, ...], names: tuple[str, ...]
) -> set[str]:
    texts = [words(row.get(field)) for row in rows for field in fields]
    return {name for name in names if any(words(name) in text for text in texts)}


def describe(kind: str, results: list[Any]) -> dict[str, Any]:
    rows = [r for r in results if isinstance(r, dict)]
    kinds = list(PRODUCTS)
    others = PRODUCTS[kinds[(kinds.index(kind) + 1) % len(kinds)]]
    names, own = PRODUCTS[kind], ("title", "content")
    found = names_in(rows, own, names)
    return {
        "results": len(rows),
        "with_page_text": sum(bool(str(r.get("content") or "").strip()) for r in rows),
        "found": sorted(found),
        "in_a_title": len(names_in(rows, ("title",), names)),
        "only_in_snippet_or_summary": sorted(names_in(rows, ("snippet", "summary"), names) - found),
        "names_of_the_next_kind": len(names_in(rows, own, others)),
    }


def verdict(found: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The line, applied to what was answered. An unanswered search leaves the answer open
    only if it could still change it."""
    got = [len(row["found"]) for row in found.values()]
    unanswered = len(PRODUCTS) - len(found)
    total, kinds = sum(got), sum(n >= LEAST_IN_A_KIND for n in got)
    stray = sum(row["names_of_the_next_kind"] for row in found.values())
    answer: bool | None = None
    if stray <= MOST_STRAY:
        if total >= LEAST_FOUND and kinds >= LEAST_KINDS:
            answer = True
        elif total + 4 * unanswered < LEAST_FOUND or kinds + unanswered < LEAST_KINDS:
            answer = False
    return {
        "finds products well enough": answer,
        "products_found": total,
        "of": sum(len(names) for names in PRODUCTS.values()),
        "kinds_with_two_or_more": kinds,
        "kinds": len(PRODUCTS),
        "searches_unanswered": unanswered,
        "names_of_the_next_kind": stray,
    }


def run(
    args: argparse.Namespace,
    *,
    transport: httpx.BaseTransport | None = None,
    read_key: Callable[[Path], str] | None = None,
    say: Callable[[str, Any], None] = lambda label, value: print(json.dumps({label: value})),
) -> bool:
    if not args.i_approve_paid_check:
        raise Refused("the check is paid: it needs --i-approve-paid-check")
    real_places(args.config, args.evidence_root)
    data, card = approved(args.approval_record, args.evidence_root)
    folder = args.evidence_root / f"{KIND}-{card}"
    if folder.exists():
        raise Refused("this card has been used")
    key = (read_key or _read_key)(args.config)
    try:
        folder.mkdir(mode=0o700)  # uses the card
    except FileExistsError:
        raise Refused("this card has been used") from None
    keep(folder / "approval.json", data.decode())
    found: dict[str, dict[str, Any]] = {}
    sent = paid = unknown = 0

    def note(**row: Any) -> None:
        line = json.dumps(row | {"at": datetime.now(UTC).isoformat()}) + "\n"
        keep(folder / "attempts.jsonl", line, add=True)
        spend = {
            "searches_sent": sent,
            "with_results": paid,
            "outcome_unknown": unknown,
            "cost_usd_if_every_search_is_charged": round(sent * PRICE_USD, 5),
            "cost_usd_if_only_those_with_results_are": round(paid * PRICE_USD, 5),
        }
        keep(folder / "spend.json", json.dumps(spend))

    headers = {"Authorization": f"Bearer {key}"}
    try:
        with httpx.Client(transport=transport, timeout=60, follow_redirects=False) as client:
            for kind in PRODUCTS:
                if (sent + 1) * PRICE_USD > MAX_USD:  # the record's own ceiling
                    say(kind, {"not_sent": "the ceiling"})
                    break
                sent, unknown = sent + 1, unknown + 1
                note(search=kind, state="sending")
                body = {"query": kind, "count": COUNT, "need_content": True}
                try:
                    response = client.post(URL, json=body, headers=headers)
                    if response.status_code != 200:
                        unknown -= 1
                        note(search=kind, state="refused", status=response.status_code)
                        say(kind, {"status": response.status_code})
                        if response.status_code in {401, 402}:  # the next ones would fail too
                            break
                        continue
                    results = response.json()["results"]
                    if not isinstance(results, list):
                        raise ValueError("results")
                    paid, unknown = paid + bool(results), unknown - 1
                    found[kind] = describe(kind, results)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                    note(search=kind, state="unreadable", error=type(error).__name__)
                    say(kind, {"error": type(error).__name__})
                    continue
                note(search=kind, state="answered", counts=found[kind])
                say(kind, found[kind])
    finally:  # also when the run is cut off
        if sent:
            say("spend", json.loads((folder / "spend.json").read_text()))
    said = verdict(found)
    say("answer", said)
    keep(folder / "summary.json", json.dumps({"searches": found, "answer": said}, indent=1))
    return len(found) == len(PRODUCTS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=("template", "run"))
    private = ROOT / ".novelty-harness"
    parser.add_argument("--config", type=Path, default=private / "alpha-private/alpha.env")
    parser.add_argument("--evidence-root", type=Path, default=private / "alpha-evidence")
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--i-approve-paid-check", action="store_true")
    args = parser.parse_args(argv)
    if args.step == "template":
        print(json.dumps(template(args.evidence_root), indent=1))
        return 0
    if args.approval_record is None:
        parser.error("--approval-record is required")
    try:
        return 0 if run(args) else 1
    except Refused as error:
        print(f"REFUSED: {error}")
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote the key file
        print(f"STOPPED: {type(error).__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
