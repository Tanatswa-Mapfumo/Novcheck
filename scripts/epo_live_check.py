"""ADR-151: ten or fewer free requests that check the patent adapter against the live EPO
service. Run it on the owner's machine only, never in the cloud and never in a test.

    uv run python scripts/epo_live_check.py --credentials /path/to/epo-ops.env

The credentials file holds EPO_OPS_KEY and EPO_OPS_SECRET, is owned by the user and is
readable by nobody else. The searches are fixed general words, never an idea. It prints
counts, dates, header values and yes/no answers: no patent text, no key, no token.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import stat
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.normalization.identifiers import normalize_patent_number
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers.epo_ops import (
    PAGE,
    SEARCH_URL,
    EpoOpsProvider,
    read_documents,
)
from novelty_harness.providers.errors import ProviderError
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.retrieval.executor import strategy_for

NAMES = ("EPO_OPS_KEY", "EPO_OPS_SECRET")
MAX_REQUESTS = 10
TOTAL_CEILING = 10_000  # OPS reports no total above this
WORDS = "solar panel cleaning robot"
CUT_OFF = date(2015, 6, 30)


class BadFile(ValueError):
    """Its text is one of the fixed ones below, so it can be printed."""


class PrivateValue:
    def __init__(self, value: str) -> None:
        self._value = value

    def resolve(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "PrivateValue(hidden)"


def read_credentials(path: Path) -> tuple[PrivateValue, PrivateValue]:
    """Exactly the two names, in a private file. No message ever holds a value."""
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) & 0o077
        or info.st_uid != os.getuid()
    ):
        raise BadFile("credentials file must be your own plain file, readable by you alone")
    found: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # its message would quote a byte of the file
        raise BadFile("credentials file must be plain UTF-8 text") from None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if name not in NAMES or name in found or not value:
            raise BadFile(f"credentials file must hold exactly {' and '.join(NAMES)}")
        found[name] = value
    if set(found) != set(NAMES):
        raise BadFile(f"credentials file must hold exactly {' and '.join(NAMES)}")
    return PrivateValue(found[NAMES[0]]), PrivateValue(found[NAMES[1]])


def describe(runtime: HTTPRuntime, result: Any) -> dict[str, Any]:
    root = runtime.parse_xml(result, provider="epo_ops", query_id="qry_live_check")
    total = next(
        (e.get("total-result-count") for e in root.iter() if e.get("total-result-count")), None
    )
    rows = read_documents(root)
    days = [str(r["published"]) for r in rows if r["published"]]
    return {
        "status": result.response.status_code,
        "content_type": result.response.headers.get("content-type"),
        "throttling": result.response.headers.get("x-throttling-control"),
        "hour_quota_used": result.response.headers.get("x-individualquotaperhour-used"),
        "week_quota_used": result.response.headers.get("x-registeredquotaperweek-used"),
        "total_matches": total,
        "documents": len(rows),
        "with_title": sum(bool(r["title"]) for r in rows),
        "with_abstract": sum(bool(r["abstract"]) for r in rows),
        "with_date": len(days),
        "with_priority": sum(bool(r["priority"]) for r in rows),
        "with_applicant": sum(bool(r["applicants"]) for r in rows),
        "families": len({r["family_id"] for r in rows}),
        "dates_in_order": days,
        "newest_first": days == sorted(days, reverse=True) if len(days) > 1 else None,
    }


async def check(
    provider: EpoOpsProvider, runtime: HTTPRuntime, say: Callable[[str, Any], None]
) -> bool:
    async def raw(label: str, q: str, span: str = f"1-{PAGE}") -> dict[str, Any] | None:
        start = len(runtime.attempts)
        try:
            await provider.authorize("qry_live_check")
            result = await runtime.request(
                provider=provider.name,
                query_id="qry_live_check",
                method="GET",
                endpoint=SEARCH_URL,
                params={"q": q, "Range": span},
                headers=provider.headers(),
                min_interval=provider.min_interval(),
            )
            found = describe(runtime, result)
        except ProviderError as error:
            last = runtime.attempts[start:]
            say(label, {"error": error.failure.category.value,
                        "status": last[-1].status_code if last else None})  # fmt: skip
            return None
        say(label, found)
        return found

    full = await raw("1 all words", f'ta all "{WORDS}"')
    each = await raw(
        "2 the same words joined by AND, in reverse",
        " and ".join(f"ta={w}" for w in reversed(WORDS.split())),
    )
    cut = await raw("3 all words, cut-off", f'ta all "{WORDS}" and pd<={CUT_OFF:%Y%m%d}')
    second = await raw("4 all words, second page", f'ta all "{WORDS}"', f"{PAGE + 1}-{2 * PAGE}")
    start = len(runtime.attempts)
    none = await raw("5 nothing to find", 'ta all "qzxvkjw wvkqzxj"')
    empty_status = runtime.attempts[-1].status_code if len(runtime.attempts) > start else None

    intent = SearchIntent(
        query_id="qry_live_check",
        mcu_id="mcu_live_check",
        evidence_family=EvidenceFamily.PATENT,
        query_family=QueryFamily.DIRECT_CANONICAL,
        text=WORDS,
        rationale="Live check",
        concepts=(WORDS,),
    )
    try:
        batch = await provider.retrieve(intent=intent, strategy=strategy_for(intent), as_of=CUT_OFF)
        adapter: dict[str, Any] = {
            "kept": len(batch.candidates),
            "with_abstract": sum(bool(c.raw_metadata.get("abstract")) for c in batch.candidates),
            "words_matched": [c.provider_score for c in batch.candidates],
            "usable_numbers": sum(
                normalize_patent_number(c.source.provider_source_id) is not None
                for c in batch.candidates
            ),
            "notes": list(batch.limitations),
        }
    except ProviderError as error:
        adapter = {"kept": 0, "error": error.failure.category.value}
    say("6 the adapter itself", adapter)

    def total(row: dict[str, Any] | None) -> int | None:
        """The number of matches, or None when it is absent or at the service's ceiling."""
        found = str(row["total_matches"]) if row else ""
        return int(found) if found.isdecimal() and int(found) < TOTAL_CEILING else None

    all_words, joined, limited = total(full), total(each), total(cut)
    dates = cut["dates_in_order"] if cut else []
    # true, false, or null for "cannot tell from this answer"
    answers: dict[str, bool | None] = {
        "words are joined by AND under 'all'": None
        if all_words is None or joined is None
        else 0 < all_words == joined,
        "every patent is dated within the limit": bool(dates)
        and len(dates) == (cut or {})["documents"]
        and max(dates) <= CUT_OFF.isoformat(),
        "without the limit there are later ones": True
        if any(d > CUT_OFF.isoformat() for d in (full or {}).get("dates_in_order", []))
        else None
        if all_words is None or limited is None
        else limited < all_words,
        "a page holds at most what was asked": bool(full and 0 < full["documents"] <= PAGE),
        "the second page differs": bool(
            full and second and full["dates_in_order"] != second["dates_in_order"]
        ),
        "an empty search answers 404 or zero": empty_status == 404
        or bool(none and none["documents"] == 0),
        "abstracts come with the search": bool(full and full["with_abstract"] > 0),
        "the adapter keeps patents with abstracts": bool(adapter.get("with_abstract")),
        "every number is read as a patent": bool(adapter.get("kept"))
        and adapter.get("usable_numbers") == adapter["kept"],
    }
    say("answers", answers)
    return all(value is True for value in answers.values())


async def run(path: Path) -> int:
    key, secret = read_credentials(path)
    async with httpx.AsyncClient(follow_redirects=False) as client:
        runtime = HTTPRuntime(client, policy=RetryPolicy(max_attempts=1))
        provider = EpoOpsProvider(runtime, key=key, secret=secret)
        sent = 0

        def guard() -> None:
            nonlocal sent
            if sent >= MAX_REQUESTS:
                raise BudgetExhausted("request limit of the live check reached")
            sent += 1

        provider.set_request_guard(guard)

        def say(label: str, value: Any) -> None:
            # Nothing is printed before every known secret is blanked.
            print(json.dumps({label: runtime.redact(value)}, ensure_ascii=False))

        try:
            good = await check(provider, runtime, say)
        except BudgetExhausted:
            say("stopped", "the request limit was reached before the end")
            good = False
        say("requests sent", sent)
    print("PASS" if good else "NOT ALL AS EXPECTED: send this output to the build thread")
    return 0 if good else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args.credentials))
    except BadFile as error:
        print(f"REFUSED: {error}")
    except Exception as error:  # noqa: BLE001 - only its kind: its text could quote a value
        print(f"STOPPED: {type(error).__name__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
