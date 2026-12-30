"""ADR-153 (Proposed): nine or fewer PAID searches that check DeepSeek's web search before
anything is built on it. Run it on the owner's machine only, after the owner's own card.

    python scripts/web_live_check.py template --evidence-root KIT/alpha-evidence
    python scripts/web_live_check.py run --approval-record RECORD.json --i-approve-paid-check

Price on 29 December 2026: 0.75 dollars per 1,000 successful searches, so nine cost less
than 0.007 dollars. The searches are fixed general words, never an idea. It prints counts,
dates and yes, no or "cannot tell" (null): no page text, no address, no key.

A card is used once, in the one .novelty-harness folder that its record names (by the hash
of its place): its use is written, and every search is counted, before anything is sent. No
search is sent that could pass the ceiling. There are no retries. The kit's ledger counts
model calls only, so these searches do not appear in it. Their record is the folder
alpha-evidence/web-live-check-v1-<card>/: ``attempts.jsonl`` has a line before each search
and one after it, and ``spend.json`` holds the searches sent, those with results, and the
cost at the listed price both ways: if every search sent is charged, and if only those with
results are. It is written again after every search, so it stands even if the run is cut off.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
URL = "https://api.deepseek.com/v1/tools/search"
KIND = "web-live-check-v1"
PRICE_USD = 0.75 / 1000
COUNT = 10
LIMIT = "2016-01-01"
WORDS = (
    "robot that cleans solar panels",
    "water bottle that reminds you to drink",
    "folding bicycle helmet",
)
NOTHING = '"qzxvkjw wvkqzxj plombrak"'
SEARCHES: tuple[tuple[str, str, bool], ...] = (
    *((f"{n} plain", words, True) for n, words in enumerate(WORDS, 1)),
    *((f"{n} before", f"{words} before:{LIMIT}", True) for n, words in enumerate(WORDS, 1)),
    ("1 after", f"{WORDS[0]} after:{LIMIT}", False),
    ("1 one site", f"{WORDS[0]} site:wikipedia.org", False),
    ("nothing", NOTHING, False),
)
MAX_USD = 0.01


class Refused(RuntimeError):
    """Nothing was sent."""


def digest() -> str:
    return hashlib.sha256(json.dumps([URL, COUNT, SEARCHES]).encode()).hexdigest()


def kit_of(evidence_root: Path) -> str:
    """The place the card is for. Another folder, or a copy of this one, is another place."""
    return hashlib.sha256(os.path.realpath(evidence_root).encode()).hexdigest()


def template(evidence_root: Path) -> dict[str, Any]:
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "owner_card_id": None,
        "kind": KIND,
        "searches": len(SEARCHES),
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


def real_places(config: Path, evidence_root: Path) -> None:
    """The two paths must be the kit's own, in one private folder that is no link."""
    config, evidence = (Path(os.path.abspath(p)) for p in (config, evidence_root))
    home = config.parent.parent
    if (home.name, config, evidence) != (
        ".novelty-harness",
        home / "alpha-private" / "alpha.env",
        home / "alpha-evidence",
    ):
        raise Refused(
            "--config and --evidence-root must be alpha-private/alpha.env and alpha-evidence "
            "of one .novelty-harness folder"
        )
    if any(p.is_symlink() for p in (home, config.parent, evidence)):
        raise Refused("a private folder is a link")
    if not evidence.is_dir():
        raise Refused("--evidence-root: no such folder")
    try:
        info = config.lstat()
    except OSError:
        raise Refused("--config: no such file") from None
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise Refused("--config: not a private (0600) regular file")


def keep(path: Path, text: str, *, add: bool = False) -> None:
    """Write a file that only the owner can read."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_APPEND if add else os.O_TRUNC)
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as file:
        file.write(text)


def host_of(row: dict[str, Any]) -> str | None:
    try:
        return httpx.URL(str(row.get("url") or "")).host or None
    except (httpx.InvalidURL, ValueError):
        return None


def number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def describe(results: list[Any]) -> dict[str, Any]:
    """Counts only. Dates are the provider's, which gives one kind: "publication time"."""
    rows = [r for r in results if isinstance(r, dict)]
    found = [re.match(r"\d{4}-\d{2}-\d{2}(?!\d)", str(r.get("date") or "")) for r in rows]
    days = [m[0] if m else None for m in found]
    bodies = [" ".join(str(r.get("content") or "").split()) for r in rows]
    old = [b for d, b in zip(days, bodies, strict=True) if d is not None and d < LIMIT and b]
    known = [day for day in days if day is not None]
    hosts = [host for r in rows if (host := host_of(r)) is not None]

    def in_text(field: str) -> int:
        """In how many results the field's first 60 characters stand word for word."""
        starts = [" ".join(str(r.get(field) or "").split())[:60] for r in rows]
        return sum(bool(s) and s in b for s, b in zip(starts, bodies, strict=True))

    return {
        "results": len(rows),
        "sites": len(set(hosts)),
        "with_address": len(hosts),
        "on_wikipedia": sum(h == "wikipedia.org" or h.endswith(".wikipedia.org") for h in hosts),
        "without_a_date": sum(not r.get("date") for r in rows),
        "date_in_another_form": sum(bool(r.get("date")) for r in rows) - len(known),
        "dates": sorted(known),
        "with_date": len(known),
        "with_page_text": sum(bool(b) for b in bodies),
        "page_text_characters": sorted(len(b) for b in bodies),
        "snippet_is_page_text": in_text("snippet"),
        "summary_is_page_text": in_text("summary"),
        "old_pages_with_text": len(old),
        "old_pages_naming_a_later_year": sum(
            any(int(y) > int(LIMIT[:4]) for y in re.findall(r"\b20[0-3]\d\b", b)) for b in old
        ),
        "authority": sorted(n for r in rows if (n := number(r.get("authority"))) is not None),
        "score": sorted(
            round(n, 1) for r in rows if (n := number(r.get("rerank_score"))) is not None
        ),
    }


def answers(found: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per question true, false, or null for "cannot tell", and the counts it rests on.

    A filter is only said to hold if the same words without it gave a page it had to keep
    out. One page that slipped through is enough to say it does not hold. A page dated on the
    limit itself is on neither side, so the answer is null if one came and none slipped."""

    def rows(kind: str) -> list[dict[str, Any]]:
        return [found[k] for n in range(1, len(WORDS) + 1) if (k := f"{n} {kind}") in found]

    def total(kind: str, field: str) -> int:
        return sum(r[field] for r in rows(kind))

    def dated(kind: str, *, early: bool) -> int:
        days = [day for r in rows(kind) for day in r["dates"]]
        return sum(day < LIMIT if early else day > LIMIT for day in days)

    def equal(kind: str) -> int:
        return sum(day == LIMIT for r in rows(kind) for day in r["dates"])

    def holds(slipped: int, passed: int, to_keep_out: int, on_limit: int = 0) -> dict[str, Any]:
        value = False if slipped else True if passed and to_keep_out and not on_limit else None
        return {
            "answer": value,
            "slipped_through": slipped,
            "passed": passed,
            "to_keep_out": to_keep_out,
            "on_the_limit": on_limit,
        }

    def half(field: str) -> dict[str, Any]:
        have, of = total("plain", field), total("plain", "results")
        return {"answer": 2 * have >= of if of else None, "have": have, "of": of}

    # Only the first words are searched with after: and site:, so only they are compared.
    first = found.get("1 plain")
    first_early = sum(day < LIMIT for day in first["dates"]) if first else 0
    site = found.get("1 one site")
    other = site["with_address"] - site["on_wikipedia"] if site else 0
    elsewhere = first["with_address"] - first["on_wikipedia"] if first else 0
    old, later = (
        total("before", f) for f in ("old_pages_with_text", "old_pages_naming_a_later_year")
    )
    return {
        "before: keeps later dates out": holds(
            dated("before", early=False),
            dated("before", early=True),
            dated("plain", early=False),
            equal("before"),
        ),
        "before: keeps undated pages out": holds(
            total("before", "without_a_date"),
            dated("before", early=True),
            total("plain", "without_a_date"),
        ),
        "after: keeps earlier dates out": holds(
            dated("after", early=True), dated("after", early=False), first_early, equal("after")
        ),
        "site: keeps other sites out": holds(other, site["on_wikipedia"] if site else 0, elsewhere),
        "half of the plain results have a date": half("with_date"),
        "half of the plain results have page text": half("with_page_text"),
        "a page dated before the limit names a later year": {
            "answer": later > 0 if old else None,
            "have": later,
            "of": old,
        },
        "a search for nothing finds nothing": {
            "answer": found["nothing"]["results"] == 0 if "nothing" in found else None
        },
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
            # The price list says "successful searches". Whether that covers one without a
            # result is not known, so both figures stand. The ceiling uses the higher.
            "cost_usd_if_every_search_is_charged": round(sent * PRICE_USD, 5),
            "cost_usd_if_only_those_with_results_are": round(paid * PRICE_USD, 5),
        }
        keep(folder / "spend.json", json.dumps(spend))

    headers = {"Authorization": f"Bearer {key}"}
    try:
        with httpx.Client(transport=transport, timeout=60, follow_redirects=False) as client:
            for label, query, content in SEARCHES:
                if (sent + 1) * PRICE_USD > MAX_USD:  # the record's own ceiling
                    say(label, {"not_sent": "the ceiling"})
                    break
                sent, unknown = sent + 1, unknown + 1
                note(search=label, state="sending")
                body = {"query": query, "count": COUNT, "need_content": content}
                try:
                    response = client.post(URL, json=body, headers=headers)
                    if response.status_code != 200:
                        unknown -= 1
                        note(search=label, state="refused", status=response.status_code)
                        say(label, {"status": response.status_code})
                        if response.status_code in {401, 402}:  # the next ones would fail too
                            break
                        continue
                    results = response.json()["results"]
                    if not isinstance(results, list):
                        raise ValueError("results")
                    paid, unknown = paid + bool(results), unknown - 1
                    found[label] = describe(results)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                    note(search=label, state="unreadable", error=type(error).__name__)
                    say(label, {"error": type(error).__name__})
                    continue
                note(search=label, state="answered", counts=found[label])
                say(label, found[label])
    finally:  # also when the run is cut off
        if sent:
            say("spend", json.loads((folder / "spend.json").read_text()))
    said = answers(found)
    say("answers", said)
    keep(folder / "summary.json", json.dumps({"searches": found, "answers": said}, indent=1))
    return len(found) == len(SEARCHES)


def _read_key(config: Path) -> str:
    from novelty_harness.web.config import read_private_settings

    return read_private_settings(config).api_key.get_secret_value()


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
