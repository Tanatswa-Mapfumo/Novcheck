"""ADR-161 (Proposed): the PAID sending of the frozen control for the web page sorter.

    python scripts/web_sorter_control_run.py template --jobs-dir JOBS --overall-cap N
    python scripts/web_sorter_control_run.py run --jobs-dir JOBS --overall-cap N \\
        --config ALPHA.env --evidence-root EVIDENCE --approval-record RECORD.json \\
        --probe-permission ID --i-approve-paid-control

Run it on the owner's machine only, after the owner's own card. It asks the sorter three
times, each time afresh, with the made-up pages of ``web_sorter_control.py`` and nothing
else: at most six model calls and 0.40 dollars. It goes through the code a run would use
(``sort_pages``, ``SemanticRunner``, ``DeepSeekProvider``) and applies the frozen marks.

Every gate of ``final_stage_probe.py`` applies: the record names the card, the calls, the
dollars, the prices and the ledger state; a permission is used once; no peak hours; each
call is in the live kit's ledger before it is sent; no call is sent that could pass the
ceiling at its worst price, for which the request's own size is taken and not the gates'
180,000 tokens. ``packet_digest`` in the record covers the frozen control, this file, the
code that reads the answers and guards the money, and the first request to the letter, with
the model and its settings. If the control is not the frozen one, nothing is sent.

The raw answers are kept as ``run-1.json`` to ``run-3.json``, in the form that
``web_sorter_control.py score`` reads, so anyone can score them again. The answer is
``passed``: true, false, or null for "cannot tell", when the service and not the sorter
left a run without its answers, or another model answered. The transport resends nothing; a
run's second call repeats the whole request when the first gave nothing. There is never a
fourth run.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # run as a file
    sys.path.insert(0, str(ROOT))

from novelty_harness.ports.llm import UnreadableAnswer  # noqa: E402
from novelty_harness.ports.models import LLMCallConfig, StructuredResult  # noqa: E402
from novelty_harness.providers.deepseek import (  # noqa: E402
    DeepSeekObservation,
    DeepSeekProvider,
)
from novelty_harness.research.web_sorting import Sorted, sort_pages  # noqa: E402
from novelty_harness.runtime.semantic.structured import SemanticRunner  # noqa: E402
from scripts import final_stage_probe as fsp  # noqa: E402
from scripts import live_smoke  # noqa: E402
from scripts import web_sorter_control as control  # noqa: E402

KIND = "web-sorter-control-v1"
FROZEN = "68589a1341fa9cd76123b58dc2bda68833f9632fc6f3c4c1b827ebad6f3f2918"
CALLS_A_RUN = 2  # one call for the thirty pages, one for what it left out
MAX_CALLS = control.RUNS * CALLS_A_RUN
MAX_USD = 0.40
DEADLINE_SECONDS = live_smoke.MIN_DEADLINE_SECONDS
ASSUMED_INPUT_TOKENS = fsp.DEFAULT_ASSUMED_INPUT_TOKENS  # the gates' own floor
# As the run's own steps that read and judge: the model thinks first, briefly.
SETTINGS = LLMCallConfig(
    model=live_smoke.MODEL,
    metadata={"deepseek_thinking": "enabled", "deepseek_reasoning_effort": "low"},
)
LIMITS = fsp.ApprovalLimits(KIND, MAX_CALLS, MAX_USD)
# An answer that the model finished, or wrote too long, but that cannot be read is the
# sorter's fault. With any other ending the same code speaks of the service.
UNREADABLE = "DEEPSEEK_INVALID_RESPONSE"
THE_MODELS_ENDINGS = frozenset({"stop", "length"})
# What decides the result beside the frozen control and this file.
READ_BY = (
    "src/novelty_harness/providers/deepseek.py",
    "src/novelty_harness/runtime/semantic/structured.py",
    "scripts/final_stage_probe.py",
    "scripts/live_smoke.py",
)


def provider_for(
    client: httpx.AsyncClient,
    key: str,
    on_observation: Callable[[DeepSeekObservation], None] | None = None,
    on_unreadable: Callable[[UnreadableAnswer], None] | None = None,
) -> DeepSeekProvider:
    return DeepSeekProvider(
        client,
        api_key=key,
        model=live_smoke.MODEL,
        max_calls=MAX_CALLS,
        max_output_tokens=live_smoke.MAX_OUTPUT_TOKENS,
        on_observation=on_observation,
        on_unreadable=on_unreadable,
    )


def first_request() -> bytes:
    """What the first call will send, made by the same code and caught before it leaves."""
    caught: list[bytes] = []

    def catch(request: httpx.Request) -> httpx.Response:
        caught.append(request.content)
        return httpx.Response(500)

    async def make() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(catch)) as client:
            runner = SemanticRunner(provider_for(client, "not-a-key"), config=SETTINGS)
            await sort_pages(runner, *control.asked())

    asyncio.run(make())
    return caught[0]


def packet_digest() -> str:
    """Of the frozen control, the first request, this file and what reads the answers."""
    found = control.digest()
    if found != FROZEN:
        raise fsp.ProbeRefused(f"the control is not the frozen one: {found}")
    files = (Path(__file__), *(ROOT / name for name in READ_BY))
    parts = (found.encode(), first_request(), *(f.read_bytes() for f in files))
    return hashlib.sha256(b"\0".join(hashlib.sha256(p).digest() for p in parts)).hexdigest()


def template(jobs_dir: Path, overall_cap: int) -> dict[str, Any]:
    """The record to fill in after the owner's card: status, permission and card id."""
    price_in, price_out = live_smoke.MODEL_PRICES[live_smoke.MODEL]["off_peak"]
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "kind": KIND,
        "probe_permission": None,
        "owner_card_id": None,
        "model": live_smoke.MODEL,
        "model_settings": SETTINGS.metadata,
        "maximum_output_tokens_per_call": live_smoke.MAX_OUTPUT_TOKENS,
        "method_set": fsp.METHOD_SET,  # the gates ask for it; the control does not use it
        "control_sha256": FROZEN,
        "packet_digest": packet_digest(),
        "prior_actual_calls": live_smoke.ledger_total(jobs_dir)[0],
        "overall_cap": overall_cap,
        "automatic_resubmission": False,
        "probe_call_cap": MAX_CALLS,
        "probe_max_spend_usd": MAX_USD,
        "price_input_per_mtok": price_in,
        "price_output_per_mtok": price_out,
    }


class Keeping:
    """Passes every call on and keeps its answer, or null for one that gave none."""

    def __init__(self, inner: DeepSeekProvider, path: Path) -> None:
        self.inner, self.path = inner, path
        self.answers: list[Any] = []
        self.failures: list[str] = []
        self.service: list[str] = []  # the failures that are not the sorter's
        self.models: set[str] = set()  # who gave the answers that count

    @property
    def name(self) -> str:
        return self.inner.name

    async def generate_structured(self, **call: Any) -> StructuredResult:
        result = await self.inner.generate_structured(**call)
        failed = result.call.failure_code
        self.answers.append(None if failed else result.data)
        ending = self.inner.diagnostics[-1].finish_reason
        if failed:
            self.failures.append(failed)
        if failed and (failed != UNREADABLE or ending not in THE_MODELS_ENDINGS):
            self.service.append(failed)
        else:
            self.models.add(result.call.provider_version or "unknown")
        live_smoke.dump(self.path, self.answers)
        return result


def judged(kept: Keeping, live: Sorted | None) -> dict[str, Any]:
    """One run against the frozen marks; ``live`` is None for a run that the time cut off.
    What was sorted live and what the kept answers give must be the same, or the score would
    speak of something else. "Cannot tell" only where the service's fault, or the time, left
    open what could still have made it a pass."""
    replayed = control.replay(kept.answers)
    score = control.score(replayed)
    broke_off = live.broke_off if live is not None else "TimeoutError"
    fits = {(p["address"], t) for p in control.control()["pages"] for t in p["fits"]}
    address = {p.ref: p.address for p in replayed.pages}
    still_open = sum(
        p.relation == "UNANSWERED" and (address[p.page], p.target_id) in fits
        for p in replayed.pairs
    )
    wrong = score["wrong_pages"] or score["wrong_names"] or score["wrong_makers"]
    same = live is None or live.pairs == replayed.pairs
    passed: bool | None = score["passed"] and live is not None
    if not same or kept.models - {live_smoke.MODEL}:
        passed = None
    elif not passed and (kept.service or broke_off is not None):
        if not wrong and score["right_pages"] + still_open >= control.LEAST_RIGHT:
            passed = None
    return score | {
        "passed": passed,
        "same_when_replayed": same,
        "calls": live.calls if live is not None else len(kept.answers),
        "answered_by": sorted(kept.models),
        "failed_calls": kept.failures,
        "of_these_the_services": kept.service,
        "broke_off": broke_off,
    }


def verdict(runs: Sequence[dict[str, Any]]) -> bool | None:
    """False as soon as one run fails; true only when all three passed."""
    each = [run["passed"] for run in runs]
    if False in each:
        return False
    return True if len(each) == control.RUNS and all(each) else None


async def three_runs(
    folder: Path,
    *,
    key: str,
    guard: Callable[[httpx.Request], None],
    observed: Callable[[DeepSeekObservation], None],
    transport: httpx.AsyncBaseTransport | None,
    unreadable: Callable[[UnreadableAnswer], None],
    done: list[tuple[Keeping, Sorted | None]],
) -> None:
    async def gate(request: httpx.Request) -> None:
        guard(request)  # the ceilings and the ledger's row, before anything is sent

    async with httpx.AsyncClient(
        transport=transport,
        follow_redirects=False,
        timeout=httpx.Timeout(fsp.CALL_TIMEOUT.total_seconds(), connect=30.0),
        event_hooks={"request": [gate]},
    ) as client:
        provider = provider_for(client, key, observed, unreadable)
        for number in range(1, control.RUNS + 1):
            kept = Keeping(provider, folder / f"run-{number}.json")
            done.append((kept, None))  # so that a run cut off by the time is judged too
            live = await sort_pages(SemanticRunner(kept, config=SETTINGS), *control.asked())
            done[-1] = (kept, live)
            if live.broke_off is not None or not any(kept.answers):
                break  # a ceiling, or a service that does not answer: the next would fail too


def run(
    args: argparse.Namespace,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    read_key: Callable[[Path], str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Refused (``ProbeRefused``, nothing sent, no key read) unless every gate passes."""
    if not args.i_approve_paid_control:
        raise fsp.ProbeRefused("the control is paid: it needs --i-approve-paid-control")
    digest = packet_digest()
    args.deadline_seconds = DEADLINE_SECONDS
    args.assumed_input_tokens_per_call = ASSUMED_INPUT_TOKENS

    def approved(*, locked: bool) -> fsp.Approved:
        checks, found = fsp.gates(args, packet_digest=digest, now=now, locked=locked, limits=LIMITS)
        if found is None:
            failed = "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok)
            raise fsp.ProbeRefused("pre-flight failed: " + failed)
        filled = template(args.jobs_dir, args.overall_cap) | {
            "status": "EXPLICITLY_APPROVED",
            "probe_permission": args.probe_permission,
            "owner_card_id": found.record.get("owner_card_id"),
        }
        if found.record != filled:
            raise fsp.ProbeRefused("the record is not this control's own template, filled in")
        return found

    first = approved(locked=False)
    lock = fsp._execution_lock(args.jobs_dir)  # pyright: ignore[reportPrivateUsage]
    try:
        if approved(locked=True) != first:
            raise fsp.ProbeRefused("the approval record changed")
        key = (read_key or fsp._read_key)(args.config)  # pyright: ignore[reportPrivateUsage]
        if re.fullmatch(r"[!-~]+", key) is None:  # seen before the permission is used
            raise fsp.ProbeRefused("the key is empty or not one plain word")
        started = now or datetime.now(UTC)
        folder = fsp.next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        folder.mkdir(parents=True, mode=0o700)
        (folder / "probe-approval.json").write_bytes(first.data)  # uses the permission
        ledger_dir = args.jobs_dir / f"probe-{args.probe_permission}"
        ledger_dir.mkdir(mode=0o700)
        record = first.record
        price_in = float(record["price_input_per_mtok"])
        price_out = float(record["price_output_per_mtok"])
        # No text has more tokens than bytes, and a second call asks for part of the first.
        worst = live_smoke.worst_call_cost(len(first_request()), price_in, price_out)
        ledger = fsp.ProbeLedger(
            directory=ledger_dir,
            permission=args.probe_permission,
            cap=MAX_CALLS,
            max_spend=MAX_USD,
            worst_call=worst,
            price_in=price_in,
            price_out=price_out,
            overall_cap=args.overall_cap,
            jobs_dir=args.jobs_dir,
            ends_at=started + timedelta(seconds=DEADLINE_SECONDS),
            clock=(lambda: now) if now is not None else (lambda: datetime.now(UTC)),
        )
        from novelty_harness.web.assessment import LiveUsageJournal, UnreadableAnswerJournal

        done: list[tuple[Keeping, Sorted | None]] = []
        stop: str | None = None
        try:
            asyncio.run(
                asyncio.wait_for(
                    three_runs(
                        folder,
                        key=key,
                        guard=ledger,
                        observed=LiveUsageJournal(ledger_dir / "model-usage-live.jsonl"),
                        unreadable=UnreadableAnswerJournal(folder / "unreadable.jsonl"),
                        transport=transport,
                        done=done,
                    ),
                    timeout=DEADLINE_SECONDS,
                )
            )
        except TimeoutError:
            stop = "the time is up"
        del key
        runs = [judged(kept, live) for kept, live in done]
        summary = {
            "passed": verdict(runs),
            "stop": stop,
            "runs": runs,
            "control_sha256": FROZEN,
            "packet_digest": digest,
            "model": live_smoke.MODEL,
            "model_settings": SETTINGS.metadata,
            "owner_card_id": record["owner_card_id"],
            "approval_sha256": hashlib.sha256(first.data).hexdigest(),
            "answers_sha256": {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(folder.glob("run-*.json"))
            },
            "spend": live_smoke.running_spend(
                ledger_dir, price_in=price_in, price_out=price_out, worst_call=worst
            ),
            "ledger_calls_before": record["prior_actual_calls"],
            "ledger_calls_after": live_smoke.ledger_total(args.jobs_dir)[0],
            "evidence": folder.name,
        }
        live_smoke.dump(folder / "summary.json", summary)
        return summary
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=("template", "run"))
    private = ROOT / ".novelty-harness"
    parser.add_argument("--config", type=Path, default=private / "alpha-private/alpha.env")
    parser.add_argument("--evidence-root", type=Path, default=private / "alpha-evidence")
    parser.add_argument("--jobs-dir", type=Path, required=True)
    parser.add_argument("--overall-cap", type=int, required=True)
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--probe-permission")
    parser.add_argument("--i-approve-paid-control", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.step == "template":
            print(json.dumps(template(args.jobs_dir, args.overall_cap), indent=1))
            return 0
        summary = run(args)
    except fsp.ProbeRefused as error:
        print(f"REFUSED: {error}")
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote the key file
        print(f"STOPPED: {type(error).__name__}")
        return 1
    print(json.dumps(summary, indent=1))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
