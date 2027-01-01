"""ADR-153 (Proposed): ten PAID searches that show whether DeepSeek's web search finds
well-known products. Run it on the owner's machine only, after the owner's own card; the
same card may cover it and ``web_live_check.py``, each with its own record.

    python scripts/web_product_check.py template --evidence-root KIT/alpha-evidence
    python scripts/web_product_check.py run --approval-record RECORD.json --i-approve-paid-check

Everything that decides the answer stands in this file: the ten kinds of product, the four
well-known names expected for each, the counting rule and the line. The record holds the hash
of this file and of ``web_live_check.py``, whose helpers it uses, so a change in either needs
a new record. None of it comes from an idea, a test idea or a run. At the price of 29 December
2026 (0.75 dollars per 1,000 searches) it costs 0.0075 dollars.

THE COUNTING RULE. A name counts as found when it stands in the title or the page text of at
least one result of its own search. Its letters must be the same and in the same order, and it
must not be part of a longer word. Upper case, accents and trade marks make no difference, nor do
up to three signs between the parts of a name: "Magna-Tiles", "MagnaTiles" and "Magna Tiles" are
one. So a name can also match across the end of a sentence, which is rare. Two names have a
second spelling in the list. The service's snippet and summary do not count, because they may not
be the page's own words; what they alone would add is shown.

THE LINE. The service finds products well enough only if BOTH hold: at least 24 of the 40
names are found, and at least 8 of the 10 kinds have 2 or more of their 4. Below either, the
web step does not count products with this service. The answer is "cannot tell" (null), with
the reason, when a search went unanswered and could still change it, when results came but none
had page text, or when the line is met but more than 4 names turned up in searches for other
kinds, because the rule may then be too loose. Those names are shown.

What a yes does NOT show: that small, new or unnamed products are found. Most of the names are
brands, one page can name several, and famous ones are the easy case.

It prints counts and the names from this file only: no page text, no address, no key. The
card, the kit's own folders, the ceiling, the journal and the spend file work as in
``web_live_check.py``; the folder is alpha-evidence/web-product-check-v1-<card>/. There are no
retries.
"""

from __future__ import annotations

import argparse
import hashlib
import html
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

from scripts import web_live_check  # noqa: E402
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
    "turntable for vinyl records": ("Audio-Technica", "Technics", "Rega", "Thorens"),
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
SECOND_SPELLING = {"Märklin": "Maerklin", "Winsor & Newton": "Winsor and Newton"}
LEAST_FOUND = 24  # of the 40
LEAST_IN_A_KIND = 2  # of its 4
LEAST_KINDS = 8  # of the 10
MOST_STRAY = 4  # names found in searches for other kinds
MAX_USD = 0.008


def digest() -> str:
    """Of the code itself: the list, the rule, the line and the helpers."""
    files = (Path(__file__), Path(web_live_check.__file__))
    return hashlib.sha256(b"\0".join(path.read_bytes() for path in files)).hexdigest()


def template(evidence_root: Path) -> dict[str, Any]:
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "owner_card_id": None,
        "kind": KIND,
        "searches": len(PRODUCTS),
        "max_spend_usd": MAX_USD,
        "script_sha256": digest(),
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


def plain(text: object) -> str:
    """Without accents, trade marks, invisible or bold marks, codes for signs, wide gaps."""
    decoded = html.unescape(html.unescape(str(text or "")))
    folded = unicodedata.normalize("NFKD", re.sub("[\u2122\u00ae\u00a9*\\\\]", "", decoded))
    kept = (c for c in folded if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")
    return re.sub(r"\s+", " ", "".join(kept))


def pattern(name: str) -> re.Pattern[str]:
    """The name's parts in order, with at most three signs or spaces between them."""
    spellings = [name, *([SECOND_SPELLING[name]] if name in SECOND_SPELLING else [])]
    parts = [re.findall(r"[A-Z][a-z]+|[A-Z]+|[a-z]+", plain(s)) for s in spellings]
    either = "|".join("[^a-z0-9]{0,3}".join(p).casefold() for p in parts)
    letter = "[a-z0-9\u00df-\u024f]"  # Latin ones only: Chinese text may touch a name
    return re.compile(f"(?<!{letter})(?:{either})(?!{letter})")


def names_in(
    rows: list[dict[str, Any]], fields: tuple[str, ...], names: tuple[str, ...]
) -> set[str]:
    texts = [plain(row.get(field)).casefold() for row in rows for field in fields]
    return {n for n in names if any(pattern(n).search(text) for text in texts)}


def describe(kind: str, results: list[Any]) -> dict[str, Any]:
    if not all(isinstance(r, dict) for r in results):
        raise ValueError("a result in another form")  # unanswered, not "found nothing"
    names, own = PRODUCTS[kind], ("title", "content")
    others = tuple(n for k, four in PRODUCTS.items() if k != kind for n in four)
    found = names_in(results, own, names)
    return {
        "results": len(results),
        "with_page_text": sum(bool(str(r.get("content") or "").strip()) for r in results),
        "found": sorted(found),
        "in_a_title": len(names_in(results, ("title",), names)),
        "only_in_snippet_or_summary": sorted(
            names_in(results, ("snippet", "summary"), names) - found
        ),
        "names_of_other_kinds": sorted(names_in(results, own, others)),
    }


def verdict(found: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The line, applied to what was answered. A no stands when nothing still open could
    lift it; a yes needs every search."""
    got = [len(row["found"]) for row in found.values()]
    unanswered = len(PRODUCTS) - len(found)
    total, kinds = sum(got), sum(n >= LEAST_IN_A_KIND for n in got)
    stray = sum(len(row["names_of_other_kinds"]) for row in found.values())
    no_text = any(row["results"] for row in found.values()) and not any(
        row["with_page_text"] for row in found.values()
    )
    answer: bool | None = None
    reason: str | None = None
    if no_text:
        reason = "results came, but none had page text"
    elif total + 4 * unanswered < LEAST_FOUND or kinds + unanswered < LEAST_KINDS:
        answer = False
    elif unanswered:
        reason = "a search went unanswered"
    elif stray > MOST_STRAY:
        reason = "too many names of other kinds: the rule may be too loose"
    else:
        answer = True
    return {
        "finds products well enough": answer,
        "why it cannot tell": reason,
        "names_found": total,
        "of": sum(len(names) for names in PRODUCTS.values()),
        "kinds_with_two_or_more": kinds,
        "kinds": len(PRODUCTS),
        "searches_unanswered": unanswered,
        "names_of_other_kinds": stray,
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
