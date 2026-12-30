"""ADR-153 (Proposed): nine or fewer PAID searches that check DeepSeek's web search before
anything is built on it. Run it on the owner's machine only, after the owner's own card.

    python scripts/web_live_check.py template
    python scripts/web_live_check.py run --approval-record RECORD.json --i-approve-paid-check

Price on 29 December 2026: 0.75 dollars per 1,000 successful searches, so nine cost less
than 0.007 dollars. The searches are fixed general words, never an idea. It prints counts,
dates and yes, no or "cannot tell" (null): no page text, no address, no key.

A record is used once: its use is written, and every search is counted, before anything is
sent. There are no retries. The kit's ledger counts model calls only, so these searches do
not appear in it; ``attempts.jsonl`` in the evidence folder is their record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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


def template() -> dict[str, Any]:
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "owner_card_id": None,
        "kind": KIND,
        "searches": len(SEARCHES),
        "max_spend_usd": MAX_USD,
        "searches_sha256": digest(),
    }


def approved(path: Path) -> bytes:
    data = path.read_bytes()
    record = json.loads(data)
    card = record.get("owner_card_id") if isinstance(record, dict) else None
    wanted = template() | {"status": "EXPLICITLY_APPROVED", "owner_card_id": card}
    if record != wanted or not isinstance(card, str) or not card.strip():
        raise Refused("the record is not this check's own, approved with the owner's card")
    return data


def describe(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts only. Dates are the provider's, which gives one kind: "publication time"."""
    days = sorted(str(r["date"])[:10] for r in results if r.get("date"))
    bodies = [str(r.get("content") or "") for r in results]
    squeezed = [" ".join(b.split()) for b in bodies]
    later = [any(int(y) > int(LIMIT[:4]) for y in re.findall(r"\b20[0-3]\d\b", b)) for b in bodies]

    def in_text(field: str) -> int:
        """In how many results the field's first 60 characters stand word for word."""
        starts = [" ".join(str(r.get(field) or "").split())[:60] for r in results]
        return sum(bool(s) and s in b for s, b in zip(starts, squeezed, strict=True))

    return {
        "results": len(results),
        "sites": len({httpx.URL(str(r["url"])).host for r in results if r.get("url")}),
        "with_date": len(days),
        "dates": days,
        "with_page_text": sum(bool(b.strip()) for b in bodies),
        "page_text_characters": sorted(len(b) for b in bodies),
        "snippet_is_page_text": in_text("snippet"),
        "summary_is_page_text": in_text("summary"),
        "page_text_names_a_year_after_the_limit": sum(later),
        "authority": sorted(int(r.get("authority", -1)) for r in results),
        "score": sorted(round(float(r.get("rerank_score", 0)), 1) for r in results),
    }


def answers(found: dict[str, dict[str, Any]]) -> dict[str, bool | None]:
    """true, false, or null for "cannot tell from these answers"."""
    plain = [found[f"{n} plain"] for n in range(1, len(WORDS) + 1) if f"{n} plain" in found]
    before = [found[f"{n} before"] for n in range(1, len(WORDS) + 1) if f"{n} before" in found]
    after, site = found.get("1 after"), found.get("1 one site")
    early = [day for row in before for day in row["dates"]]
    late = any(day >= LIMIT for row in plain for day in row["dates"])
    listed = sum(row["results"] for row in before)
    return {
        "before: keeps later dates out": None
        if not early or not late
        else all(day <= LIMIT for day in early),
        "before: keeps undated pages out": None if not listed else len(early) == listed,
        "after: keeps earlier dates out": None
        if not after or not after["dates"]
        else all(day >= LIMIT for day in after["dates"]),
        "site: keeps other sites out": None
        if not site or not site["results"]
        else site["other_sites"] == 0,
        "half of the plain results have a date": None
        if not plain
        else 2 * sum(r["with_date"] for r in plain) >= sum(r["results"] for r in plain) > 0,
        "half of the plain results have page text": None
        if not plain
        else 2 * sum(r["with_page_text"] for r in plain) >= sum(r["results"] for r in plain) > 0,
        "an old page can carry newer text": None
        if not listed
        else sum(r["page_text_names_a_year_after_the_limit"] for r in before) > 0,
        "a search for nothing finds nothing": None
        if "nothing" not in found
        else found["nothing"]["results"] == 0,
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
    if not args.evidence_root.is_dir():
        raise Refused("--evidence-root: no such folder")
    data = approved(args.approval_record)
    key = (read_key or _read_key)(args.config)
    folder = args.evidence_root / f"{KIND}-{hashlib.sha256(data).hexdigest()[:16]}"
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Refused("this record has been used") from None
    (folder / "approval.json").write_bytes(data)
    found: dict[str, dict[str, Any]] = {}
    paid = 0
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(transport=transport, timeout=60, follow_redirects=False) as client:
        for label, query, content in SEARCHES:
            row = {"search": label, "at": datetime.now(UTC).isoformat()}
            with (folder / "attempts.jsonl").open("a", encoding="utf-8") as journal:
                journal.write(json.dumps(row) + "\n")
            body = {"query": query, "count": COUNT, "need_content": content}
            try:
                response = client.post(URL, json=body, headers=headers)
                if response.status_code != 200:
                    say(label, {"status": response.status_code})
                    if response.status_code in {401, 402}:  # the next ones would fail too
                        break
                    continue
                results = response.json()["results"]
                paid += bool(results)
                found[label] = describe(results)
                if label == "1 one site":
                    hosts = [httpx.URL(str(r["url"])).host for r in results]
                    found[label]["other_sites"] = sum(
                        h != "wikipedia.org" and not h.endswith(".wikipedia.org") for h in hosts
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
                say(label, {"error": type(error).__name__})
                continue
            say(label, found[label])
    said = answers(found)
    summary = {
        "searches_answered": len(found),
        "searches_with_results": paid,
        "estimated_usd": round(paid * PRICE_USD, 5),
    }
    say("answers", said)
    say("summary", summary)
    (folder / "summary.json").write_text(
        json.dumps({"searches": found, "answers": said, "summary": summary}, indent=1)
    )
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
        print(json.dumps(template(), indent=1))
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
