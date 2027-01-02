"""The two small PAID tests of a better search: a model reads the titles (1b), and a model
names earlier works (3). Rules, marks and settings: docs/evaluation/search-paid-tests.md.

    python scripts/search_paid_tests.py template --test TEST WHERE
    python scripts/search_paid_tests.py run --test TEST WHERE --config ALPHA.env \\
        --approval-record RECORD.json --probe-permission ID --i-approve-paid-test
    python scripts/search_paid_tests.py lookups --evidence FOLDER WHERE [--credentials F]

TEST   1b-flash, 1b-pro (only after a whole 1b-flash that did not pass: --after its
       evidence folder) or 3.
WHERE  --test-dir T --gold G --saved S --out O as in ``read_titles_test.py``, and for the two
       paid steps --jobs-dir JOBS --overall-cap N --evidence-root EVIDENCE.

On the owner's machine only, after the owner's own card. Every gate of
``final_stage_probe.py`` applies: one record and one permission a test, used once; no peak
hours; each call stands in the live kit's ledger before it is sent; no call is sent that
could pass the ceiling at its worst price, for which the largest request's own size is taken.
``packet_digest`` in the record covers this file, the marks, the code that asks, reads and
counts, and every request to the letter, with the model and its settings.

The model's answers are kept in the evidence folder. Printed are counts, tokens and cost.
``lookups`` is free and asks OpenAlex only.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import html
import json
import math
import os
import re
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import httpx
from pydantic import BaseModel, WithJsonSchema

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # run as a file
    sys.path.insert(0, str(ROOT))

from novelty_harness.ports.llm import UnreadableAnswer  # noqa: E402
from novelty_harness.ports.models import (  # noqa: E402
    ContextBlock,
    LLMCallConfig,
    StructuredResult,
)
from novelty_harness.providers.deepseek import (  # noqa: E402
    DeepSeekObservation,
    DeepSeekProvider,
)
from novelty_harness.runtime.semantic.structured import (  # noqa: E402
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from scripts import deep_search_measures as base  # noqa: E402
from scripts import final_stage_probe as fsp  # noqa: E402
from scripts import live_smoke  # noqa: E402
from scripts import read_titles_test as titles  # noqa: E402

Refused = base.Refused
RUNS = (1, 2)  # 1b: also the orders of the lists
ALL_1B_USD = 1.20
KEPT, AMONG_THREE, NOT_KEPT = 5, 3, 3  # 1b: passed from 5 and 3 on, failed at 3 or fewer
FOUND, NEW, NOWHERE = 3, 1, 7  # 3: 3 found, 1 of them from the 7 that are in no list
NAMES = 20
RESEND_AFTER = 20.0
EXPECTED_OUT = 3_000
DEADLINE_SECONDS = live_smoke.MAX_DEADLINE_SECONDS
FLASH = "deepseek-flash"
# Other names that DeepSeek's price page gives the model behind "deepseek-flash" (read on
# 2 January 2027): the version now served, and the old name that leads to it.
ALSO_FLASH = frozenset({"deepseek-v4.1-flash-1214", "deepseek-v4-flash"})
# An answer that the model finished, or wrote too long, but that cannot be read is the
# model's fault. With any other ending the same code speaks of the service.
UNREADABLE = "DEEPSEEK_INVALID_RESPONSE"
THE_MODELS_ENDINGS = frozenset({"stop", "length"})
COVERED = (
    "scripts/search_paid_tests.py",
    "docs/evaluation/search-paid-tests.md",
    "docs/evaluation/read-titles-marks.md",
    "scripts/read_titles_test.py",
    "scripts/deep_search_measures.py",
    "scripts/final_stage_probe.py",
    "scripts/live_smoke.py",
    "src/novelty_harness/providers/deepseek.py",
    "src/novelty_harness/providers/openalex.py",
    "src/novelty_harness/research/source_guard.py",
    "src/novelty_harness/runtime/semantic/structured.py",
)

NAMER = """\
You name earlier works that already show or describe the parts of an idea.

Below are the parts. Name up to {names} research works (papers, theses, reports), published up \
to {cutoff}, that most probably already show or describe one or more of them.

- Name only works that you know to exist. Each title is looked up in a catalogue; one that is \
invented or not exact finds nothing and is dropped.
- Give the whole title as it was published, with its subtitle.
- A little-known work that shows the very thing is worth more than a famous one on the general \
subject.
- Think of the other words, fields and countries in which the same thing was studied.
- Cover every part as far as you can. One work may serve several parts.

Answer with {{"titles": ["...", "..."]}}, the most fitting work first."""


def many(kind: str) -> Any:
    """The model is asked for one kind of entry. Code drops what is of another kind, one by
    one, as the marks say, so the form alone never throws an answer away."""
    return WithJsonSchema({"type": "array", "items": {"type": kind}})


class ReaderAnswer(BaseModel):
    sheet: Annotated[Any, WithJsonSchema({"type": "string"})] = None
    last: Annotated[Any, WithJsonSchema({"type": "integer"})] = None
    best: Annotated[list[Any], many("integer")]


class NamerAnswer(BaseModel):
    titles: Annotated[list[Any], many("string")]


@dataclass(frozen=True)
class Plan:
    kind: str
    model: str
    calls: int
    resends: int
    usd: float
    max_output_tokens: int

    @property
    def most_calls(self) -> int:
        return self.calls + self.resends

    @property
    def limits(self) -> fsp.ApprovalLimits:
        return fsp.ApprovalLimits(
            self.kind, self.most_calls, self.usd, self.model, self.max_output_tokens
        )

    @property
    def settings(self) -> LLMCallConfig:
        return LLMCallConfig(
            model=self.model,
            metadata={"deepseek_thinking": "enabled", "deepseek_reasoning_effort": "low"},
        )

    def cost(self, tokens_in: float, tokens_out: float) -> float:
        price_in, price_out = live_smoke.MODEL_PRICES[self.model]["off_peak"]
        return (tokens_in * price_in + tokens_out * price_out) / 1_000_000

    def worst(self, bodies: Sequence[bytes]) -> float:
        """No text has more tokens than bytes."""
        return self.cost(max(map(len, bodies)), self.max_output_tokens)

    def expected(self, bodies: Sequence[bytes]) -> float:
        """Of all calls: four bytes a token, and what thinking briefly may take."""
        return sum(self.cost(len(b) / 4, EXPECTED_OUT) for b in bodies)


PLANS = {
    "1b-flash": Plan("search-read-flash-v1", FLASH, 30, 4, 0.40, 16_384),
    "1b-pro": Plan("search-read-pro-v1", live_smoke.MODEL, 30, 4, ALL_1B_USD, 16_384),
    "3": Plan("search-name-v1", live_smoke.MODEL, 6, 2, 0.10, 12_000),
}


@dataclass(frozen=True)
class Ask:
    """One call, and for 1b the list that its numbers speak of."""

    run: int
    idea: str
    part: str
    instruction: str
    text: str
    entries: tuple[titles.Entry, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.run}-{self.idea}-{self.part}"

    @property
    def spec(self) -> SemanticTaskSpec[Any]:
        if self.entries:
            return SemanticTaskSpec("choose_from_titles", "read-titles-v1", ReaderAnswer)
        return SemanticTaskSpec("name_earlier_works", "name-works-v1", NamerAnswer)


def reading(args: argparse.Namespace, ideas: Sequence[base.Idea]) -> list[Ask]:
    """The sheets of ``read_titles_test.py``, letter for letter: its rules as the
    instruction, its feature and list as the data."""
    asks: list[Ask] = []
    for run in RUNS:
        for idea in ideas:
            for part in idea.parts:
                name = titles.sheet_name(run, idea.name, part.name)
                works = titles.pool(args.saved, idea, titles.first_round(part))
                entries = titles.mixed(works, run, idea.name, part.name)
                sheet = titles.reader_sheet(name, part, entries)
                titles.put_sheet(args.out, name, sheet)
                rules, mark, rest = sheet.partition("\nFEATURE\n")
                asks.append(
                    Ask(run, idea.name, part.name, rules, mark.lstrip() + rest, tuple(entries))
                )
    return asks


def naming(ideas: Sequence[base.Idea]) -> list[Ask]:
    return [
        Ask(
            run,
            idea.name,
            "all",
            NAMER.format(names=NAMES, cutoff=idea.cutoff.isoformat()),
            "".join(f"{p.name}: {titles.one_line(p.words)}\n" for p in idea.parts),
        )
        for run in RUNS
        for idea in ideas
    ]


def in_no_list(saved: Path, idea: base.Idea) -> list[set[str]]:
    """The known works that no saved list holds, the follow-up round's included."""
    requests = [r for p in idea.parts for r in (p.meaning, *p.planned, *p.later)]
    there = [
        work
        for r in requests
        if base.saved(saved, r) is not None
        for work in base.results(saved, r, idea)
    ]
    return [k for k in titles.known_works(saved, idea) if not titles.hits([k], there)]


def passed_1a(args: argparse.Namespace, ideas: Sequence[base.Idea]) -> bool:
    """Counted again from the answers of 1a, which lie in --out."""
    given = argparse.Namespace(saved=args.saved, out=args.out, order=0)
    return titles.score(given, [i for i in ideas if i.name == "D06"])["test 1a"] == "passed"


def prepared(test: str, args: argparse.Namespace, ideas: Sequence[base.Idea]) -> list[Ask]:
    """The calls of a test, once the marks can say something about it."""
    if test == "3":
        if (found := sum(len(in_no_list(args.saved, i)) for i in ideas)) != NOWHERE:
            raise Refused(f"{found} known works are in no list, not the {NOWHERE} of the marks")
        return naming(ideas)
    if not passed_1a(args, ideas):
        raise Refused("1b is asked for only after 1a has passed")
    if sum(titles.held(args.saved, i) for i in ideas) < KEPT:
        raise Refused("cannot tell: the lists hold too few known works")
    return reading(args, ideas)


# --- asking ---------------------------------------------------------------------------------


class Keeping:
    """Passes every call on and notes what failed, whose fault it was, and who answered."""

    def __init__(self, inner: DeepSeekProvider) -> None:
        self.inner = inner
        self.failures: list[str] = []
        self.service = False  # whether the last call failed by the service's fault
        self.models: set[str] = set()

    @property
    def name(self) -> str:
        return self.inner.name

    async def generate_structured(self, **call: Any) -> StructuredResult:
        result = await self.inner.generate_structured(**call)
        failed = result.call.failure_code
        ending = self.inner.diagnostics[-1].finish_reason
        self.service = bool(failed) and (failed != UNREADABLE or ending not in THE_MODELS_ENDINGS)
        if failed:
            self.failures.append(failed)
        if not self.service:
            self.models.add(result.call.provider_version or "unknown")
        return result


Answers = dict[str, dict[str, Any] | None]


async def ask_all(
    plan: Plan,
    asks: Sequence[Ask],
    *,
    client: httpx.AsyncClient,
    key: str,
    answers: Answers,
    failures: list[str],
    models: set[str],
    keep: Callable[[], None] = lambda: None,
    settled: Callable[[], bool] = lambda: False,
    observed: Callable[[DeepSeekObservation], None] | None = None,
    unreadable: Callable[[UnreadableAnswer], None] | None = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> str | None:
    """Every call in turn. An answer of the model's that cannot be used is None. Returns why
    it ended early: the service gave no answer, a ceiling, or the result is settled."""
    provider = DeepSeekProvider(
        client,
        api_key=key,
        model=plan.model,
        max_calls=plan.most_calls,
        max_output_tokens=plan.max_output_tokens,
        on_observation=observed,
        on_unreadable=unreadable,
        transport_retry_wait_seconds=RESEND_AFTER,
        sleep=sleep,
    )
    kept = Keeping(provider)
    kept.failures, kept.models = failures, models
    for n, ask in enumerate(asks):
        if n and ask.run != asks[n - 1].run and settled():
            return "the first run has settled it"
        runner = SemanticRunner(kept, config=plan.settings)
        try:
            said = await runner.run(
                ask.spec, ask.instruction, [ContextBlock(label="sheet", text=ask.text)]
            )
        except SemanticOutputValidationError:
            if kept.service:
                return "the service gave no answer"
            answers[ask.name] = None
        except Exception as error:  # noqa: BLE001 - what was paid for is kept
            return type(error).__name__
        else:
            answers[ask.name] = said.model_dump()
        keep()
        if strangers(plan.model, models):
            return "another model answered"  # the test can decide nothing any more
    return None


def strangers(asked: str, names: Iterable[str]) -> list[str]:
    """The reported names that are not the asked model: neither its name, nor its name with
    a version or date behind it, nor a name that DeepSeek gives the same model."""
    own = re.compile(re.escape(asked) + r"(-v?\d[\d.-]*)?")
    also = ALSO_FLASH if asked == FLASH else frozenset[str]()
    return sorted(
        n for n in names if own.fullmatch(n.casefold()) is None and n.casefold() not in also
    )


def requests(plan: Plan, asks: Sequence[Ask]) -> list[bytes]:
    """What will be sent, made by the same code and caught before it leaves."""
    caught: list[bytes] = []

    def catch(request: httpx.Request) -> httpx.Response:
        caught.append(request.content)
        choice = {"finish_reason": "stop", "message": {"content": "{}"}}
        return httpx.Response(200, json={"model": plan.model, "choices": [choice]})

    async def make() -> str | None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(catch)) as client:
            return await ask_all(
                plan, asks, client=client, key="not-a-key", answers={}, failures=[], models=set()
            )

    if asyncio.run(make()) is not None or len(caught) != len(asks) or len(asks) != plan.calls:
        raise Refused(f"{len(caught)} requests, not the {plan.calls} of the plan")
    return caught


def lists_digest(asks: Sequence[Ask]) -> str:
    """Of what is asked, whichever model is asked."""
    return hashlib.sha256(json.dumps([[a.instruction, a.text] for a in asks]).encode()).hexdigest()


def packet_digest(bodies: Iterable[bytes]) -> str:
    files = [(ROOT / name).read_bytes() for name in COVERED]
    parts = [hashlib.sha256(p).digest() for p in (*files, *bodies)]
    return hashlib.sha256(b"".join(parts)).hexdigest()


# --- the marks ------------------------------------------------------------------------------


def one_run(
    args: argparse.Namespace,
    ideas: Sequence[base.Idea],
    asks: Sequence[Ask],
    answers: Answers,
    run: int,
) -> dict[str, Any] | None:
    """1b: what one run keeps; None unless every call of it was answered."""
    mine = [a for a in asks if a.run == run]
    if any(a.name not in answers for a in mine):
        return None
    said = {"kept": 0, "among_the_best_three": 0, "named": 0, "unusable_answers": 0}
    for idea in ideas:
        orders: list[list[base.Work]] = []
        for ask in (a for a in mine if a.idea == idea.name):
            row = answers[ask.name]
            try:
                # Code knows which list it sent whole, so only the numbers are needed.
                works = titles.chosen((row or {}) | {"last": len(ask.entries)}, ask.entries)[0]
            except Refused:
                works = []
                said["unusable_answers"] += 1
            orders.append(works)
        known = titles.known_works(args.saved, idea)
        said["kept"] += titles.hits(known, base.keep(orders))
        first = [w for works in orders for w in works[: base.COMPARED]]
        said["among_the_best_three"] += titles.hits(known, first)
        said["named"] += titles.hits(known, [w for works in orders for w in works])
    return said


def verdict_1b(runs: Sequence[dict[str, Any] | None]) -> bool | None:
    if any(r is not None and r["kept"] <= NOT_KEPT for r in runs):
        return False
    good = [
        r is not None and r["kept"] >= KEPT and r["among_the_best_three"] >= AMONG_THREE
        for r in runs
    ]
    return True if len(good) == len(RUNS) and all(good) else None


def verdict_3(runs: Sequence[dict[str, int]]) -> bool | None:
    if all(r["of_these_in_no_list"] == 0 for r in runs):
        return False
    good = [r["found"] >= FOUND and r["of_these_in_no_list"] >= NEW for r in runs]
    return True if all(good) else None


# --- the paid steps ---------------------------------------------------------------------------


def evidence_of(folder: Path, test: str) -> tuple[dict[str, Any], Answers]:
    """A finished test's summary and answers, unchanged."""
    summary = base.load(folder / "summary.json")
    data = (folder / "answers.json").read_bytes() if (folder / "answers.json").exists() else b""
    if summary["test"] != test or hashlib.sha256(data).hexdigest() != summary["answers_sha256"]:
        raise Refused(f"this is not the evidence of a test {test} as it ended")
    return summary, json.loads(data)


@dataclass(frozen=True)
class Terms:
    """What a test may cost, and for Pro the Flash test that this rests on."""

    usd: float
    after: dict[str, Any]


def terms(test: str, after: Path | None, asks: Sequence[Ask], bodies: Sequence[bytes]) -> Terms:
    """Pro gets what Flash left of 1.20 dollars, and only if Flash itself, asked the same in
    full, did not pass."""
    plan = PLANS[test]
    found = Terms(plan.usd, {})
    if test == "1b-pro":
        if after is None:
            raise Refused("1b-pro needs --after, the evidence folder of 1b-flash")
        flash, _ = evidence_of(after, "1b-flash")
        if strangers(FLASH, flash["answered_by"]) or flash["lists_sha256"] != lists_digest(asks):
            raise Refused("another model answered, or Flash was asked other lists")
        if flash["passed"] is True:
            raise Refused("Flash passed, so Pro is not asked")
        if flash["passed"] is None and not flash["every_call_answered"]:
            raise Refused("Flash was not asked in full, so nothing is known about it")
        left = ALL_1B_USD - flash["spend"]["committed_cost_bound"]
        digest = hashlib.sha256((after / "summary.json").read_bytes()).hexdigest()
        found = Terms(math.floor(left * 100) / 100, {"flash_summary_sha256": digest})
    elif after is not None:
        raise Refused("--after belongs to 1b-pro")
    # The last call must still fit when one before it failed with an unknown cost.
    share = (plan.calls - 1) / plan.calls
    needed = plan.expected(bodies) * share + 2 * plan.worst(bodies)
    if needed > found.usd:
        raise Refused(f"{found.usd:.2f} dollars may not reach to the end: {needed:.2f} are needed")
    return found


def template(args: argparse.Namespace, bodies: Sequence[bytes], agreed: Terms) -> dict[str, Any]:
    """The record to fill in after the owner's card: status, permission and card id."""
    plan = PLANS[args.test]
    price_in, price_out = live_smoke.MODEL_PRICES[plan.model]["off_peak"]
    return {
        "status": "NOT_APPROVED",  # EXPLICITLY_APPROVED only after the owner's card
        "kind": plan.kind,
        "probe_permission": None,
        "owner_card_id": None,
        "model": plan.model,
        "model_settings": plan.settings.metadata,
        "maximum_output_tokens_per_call": plan.max_output_tokens,
        "method_set": fsp.METHOD_SET,  # the gates ask for it; these tests do not use it
        "packet_digest": packet_digest(bodies),
        "prior_actual_calls": live_smoke.ledger_total(args.jobs_dir)[0],
        "overall_cap": args.overall_cap,
        "automatic_resubmission": False,
        "probe_call_cap": plan.most_calls,
        "transport_resends": plan.resends,
        "probe_max_spend_usd": agreed.usd,
        "expected_usd": round(plan.expected(bodies), 2),
        "price_input_per_mtok": price_in,
        "price_output_per_mtok": price_out,
        **agreed.after,
    }


def each_call(path: Path, price_in: float, price_out: float) -> list[dict[str, Any]]:
    """Tokens and cost of every call, from the journal written as each one ended."""
    rows: list[dict[str, Any]] = []
    for line in path.read_text().splitlines() if path.exists() else []:
        row = json.loads(line)
        tokens = row.get("input_tokens"), row.get("output_tokens")
        known = None not in tokens
        cost = (tokens[0] * price_in + tokens[1] * price_out) / 1_000_000 if known else None
        rows.append(
            {
                "model": row.get("actual_model"),
                "input_tokens": tokens[0],
                "output_tokens": tokens[1],
                "usd": None if cost is None else round(cost, 5),
                "outcome": row.get("outcome"),
            }
        )
    return rows


def run(
    args: argparse.Namespace,
    ideas: Sequence[base.Idea],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    read_key: Callable[[Path], str] | None = None,
    now: datetime | None = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> dict[str, Any]:
    """Refused (nothing sent, no key read) unless every gate passes."""
    if not args.i_approve_paid_test:
        raise Refused("the test is paid: it needs --i-approve-paid-test")
    plan = PLANS[args.test]
    asks = prepared(args.test, args, ideas)
    bodies = requests(plan, asks)
    agreed = terms(args.test, args.after, asks, bodies)
    args.deadline_seconds = DEADLINE_SECONDS
    args.assumed_input_tokens_per_call = fsp.DEFAULT_ASSUMED_INPUT_TOKENS  # the gates' floor

    def approved(*, locked: bool) -> fsp.Approved:
        digest = packet_digest(bodies)
        checks, found = fsp.gates(
            args, packet_digest=digest, now=now, locked=locked, limits=plan.limits
        )
        if found is None:
            failed = "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok)
            raise Refused("pre-flight failed: " + failed)
        filled = template(args, bodies, agreed) | {
            "status": "EXPLICITLY_APPROVED",
            "probe_permission": args.probe_permission,
            "owner_card_id": found.record.get("owner_card_id"),
        }
        if found.record != filled:
            raise Refused("the record is not this test's own template, filled in")
        return found

    first = approved(locked=False)
    lock = fsp._execution_lock(args.jobs_dir)  # pyright: ignore[reportPrivateUsage]
    try:
        if approved(locked=True) != first:
            raise Refused("the approval record changed")
        key = (read_key or fsp._read_key)(args.config)  # pyright: ignore[reportPrivateUsage]
        if re.fullmatch(r"[!-~]+", key) is None:  # seen before the permission is used
            raise Refused("the key is empty or not one plain word")
        started = now or datetime.now(UTC)
        folder = fsp.next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        folder.mkdir(parents=True, mode=0o700)
        (folder / "probe-approval.json").write_bytes(first.data)  # uses the permission
        ledger_dir = args.jobs_dir / f"probe-{args.probe_permission}"
        ledger_dir.mkdir(mode=0o700)
        price_in, price_out = live_smoke.MODEL_PRICES[plan.model]["off_peak"]
        worst = plan.worst(bodies)
        guard = fsp.ProbeLedger(
            directory=ledger_dir,
            permission=args.probe_permission,
            cap=plan.most_calls,
            max_spend=agreed.usd,
            worst_call=worst,
            price_in=price_in,
            price_out=price_out,
            overall_cap=args.overall_cap,
            jobs_dir=args.jobs_dir,
            ends_at=started + timedelta(seconds=DEADLINE_SECONDS),
            clock=(lambda: now) if now is not None else (lambda: datetime.now(UTC)),
        )
        from novelty_harness.web.assessment import LiveUsageJournal, UnreadableAnswerJournal

        answers: Answers = {}
        failures: list[str] = []
        models: set[str] = set()
        journal = ledger_dir / "model-usage-live.jsonl"

        async def gate(request: httpx.Request) -> None:
            guard(request)  # the ceilings and the ledger's row, before anything is sent

        async def send() -> str | None:
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                timeout=httpx.Timeout(fsp.CALL_TIMEOUT.total_seconds(), connect=30.0),
                event_hooks={"request": [gate]},
            ) as client:
                return await ask_all(
                    plan,
                    asks,
                    client=client,
                    key=key,
                    answers=answers,
                    failures=failures,
                    models=models,
                    keep=lambda: live_smoke.dump(folder / "answers.json", answers),
                    settled=lambda: (
                        args.test != "3"
                        and verdict_1b([one_run(args, ideas, asks, answers, RUNS[0])]) is False
                    ),
                    observed=LiveUsageJournal(journal),
                    unreadable=UnreadableAnswerJournal(folder / "unreadable.jsonl"),
                    sleep=sleep,
                )

        try:
            ended = asyncio.run(asyncio.wait_for(send(), timeout=DEADLINE_SECONDS))
        except TimeoutError:
            ended = "the time is up"
        live_smoke.dump(folder / "answers.json", answers)
        said: dict[str, Any] = {}
        passed: bool | None = None
        if args.test != "3":
            runs = [one_run(args, ideas, asks, answers, n) for n in RUNS]
            said = {"runs": runs, "lists_hold": sum(titles.held(args.saved, i) for i in ideas)}
            passed = verdict_1b(runs)
        if strangers(plan.model, models):
            passed = None
        summary = {
            "test": args.test,
            "passed": passed,  # null: cannot tell, or for test 3: the lookups decide
            **said,
            "ended_early": ended,
            "every_call_answered": len(answers) == len(asks),
            "answers_that_cannot_be_used": sum(a is None for a in answers.values()),
            "failed_calls": failures,
            "answered_by": sorted(models),  # as reported, word for word
            "model": plan.model,
            "model_settings": plan.settings.metadata,
            "calls": each_call(journal, price_in, price_out),
            "spend": live_smoke.running_spend(
                ledger_dir, price_in=price_in, price_out=price_out, worst_call=worst
            ),
            "ceiling_usd": agreed.usd,
            "lists_sha256": lists_digest(asks),
            "packet_digest": first.record["packet_digest"],
            "owner_card_id": first.record["owner_card_id"],
            "approval_sha256": hashlib.sha256(first.data).hexdigest(),
            "answers_sha256": hashlib.sha256((folder / "answers.json").read_bytes()).hexdigest(),
            "ledger_calls_before": first.record["prior_actual_calls"],
            "ledger_calls_after": live_smoke.ledger_total(args.jobs_dir)[0],
            "evidence": folder.name,
        }
        live_smoke.dump(folder / "summary.json", summary)
        return summary
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


# --- 3: are the named works there? --------------------------------------------------------------


def plain(title: str) -> str:
    """Without tags and codes, which catalogues may hold."""
    return re.sub(r"</?[A-Za-z][^<>]*>", "", html.unescape(title)).casefold()


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", re.sub(r"['\u2019]s\b", "", text))


def main_parts(title: str) -> list[str]:
    """What may stand before a subtitle, if it has four words or more. A full stop may also
    end an abbreviation, so every sign is tried."""
    cuts = [m.start() for m in re.finditer(r":|[.?!]\s|\s[-\u2013\u2014]\s", title)]
    return [title[:n] for n in cuts if len(words(title[:n])) >= 4]


def same_title(one: str, other: str) -> bool:
    """The same words in the same order, whatever their accents and hyphens. A subtitle may
    be missing on one side, if what is left has four words or more."""

    def joined(text: str) -> str:
        letters = unicodedata.normalize("NFKD", text.replace("&", " and "))
        return "".join(words("".join(c for c in letters if not unicodedata.combining(c))))

    a, b = plain(one), plain(other)
    if joined(a) == joined(b):
        return bool(joined(a))
    return joined(b) in map(joined, main_parts(a)) or joined(a) in map(joined, main_parts(b))


def ways(title: str, cutoff: date) -> list[base.Request]:
    """The whole title, then only what stands before its subtitle. A title may hold any sign,
    so only its words are sent, in small letters."""
    title = plain(title)
    colon = [t for t in main_parts(title) if title[len(t)] == ":"]
    texts = [title, *(colon or main_parts(title))[:1]]
    limits = (("filter", f"to_publication_date:{cutoff.isoformat()}"), ("per_page", "100"))
    return [
        base.Request("", (("search.title", " ".join(found[:40])), *limits))
        for found in map(words, texts)
        if len(found) >= 2
    ]


@dataclass(frozen=True)
class Named:
    """One title of an answer, and where its lookups are kept."""

    place: Path
    idea: base.Idea
    title: str

    def works(self, request: base.Request) -> list[base.Work]:
        return [
            work
            for r in (base.saved(self.place, request) or {"results": []})["results"]
            if same_title(self.title, r.get("title") or r.get("display_name") or "")
            and (work := base.work_of(r, self.idea)).refused is None
            and work.has_text
        ]

    def state(self) -> tuple[list[base.Work], base.Request | None, bool]:
        """The works found, else what to ask next, and whether a lookup stays open."""
        is_open = False
        for request in ways(self.title, self.idea.cutoff):
            if works := self.works(request):
                return works, None, False
            if base.saved(self.place, request) is None:
                if not titles.given_up(self.place, request):
                    return [], request, is_open
                is_open = True
        return [], None, is_open


def lookups(
    args: argparse.Namespace,
    ideas: Sequence[base.Idea],
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    today: date | None = None,
) -> dict[str, Any]:
    """Looks every named title up, then counts. Exit 3 while some are left. A title that
    OpenAlex refuses, or answers with a fault on two days, is open: then the test can still
    pass, but not fail."""
    paid, answers = evidence_of(args.evidence, "3")
    nowhere = {i.name: in_no_list(args.saved, i) for i in ideas}
    if sum(map(len, nowhere.values())) != NOWHERE:
        raise Refused("the works in no list are not the ones of the marks")
    if not paid["every_call_answered"] or strangers(PLANS["3"].model, paid["answered_by"]):
        return {"test 3": titles.CANNOT, "left": 0}
    day = (today or datetime.now(UTC).date()).isoformat()
    place = args.out / "named"
    named = {
        (run, idea.name): [
            Named(place, idea, title)
            for title in (answers[f"{run}-{idea.name}-all"] or {"titles": []})["titles"][:NAMES]
            if isinstance(title, str)
        ]
        for run in RUNS
        for idea in ideas
    }
    every = list({(n.idea.name, n.title): n for rows in named.values() for n in rows}.values())
    headers = {}
    if args.credentials is not None:
        headers["Authorization"] = "Bearer " + base.read_key(args.credentials)
    stop: str | None = None
    in_a_row = 0
    with httpx.Client(
        transport=transport, headers=headers, timeout=httpx.Timeout(60), follow_redirects=False
    ) as client:
        todo = list(every)
        failed: set[base.Request] = set()  # not asked again today
        while todo:
            if (request := todo[0].state()[1]) is None or request in failed:
                todo.pop(0)
                continue
            try:
                answer = base.ask(client, request, sleep)
            except base.Stop as error:
                stop = str(error)
                break
            if isinstance(answer, str):
                # OpenAlex said something: twice on two days is enough. A lost connection or
                # a time-out says nothing, however often.
                if answer.startswith(("HTTP ", *titles.REFUSALS)):
                    days = json.dumps(sorted({*titles.failed_days(place, request), day}))
                    base.write(place / "failed" / f"{request.name}.json", days.encode())
                in_a_row += 1
                if in_a_row == base.TRIES:
                    stop = "three faults in a row"
                    break
                failed.add(request)
                continue
            in_a_row = 0
            data = json.dumps({"params": request.params, "answer": answer}, ensure_ascii=False)
            base.write(
                place / "answers" / f"{request.name}.json.gz",
                gzip.compress(data.encode(), mtime=0),
            )
    left = len({n.state()[1] for n in every} - {None})
    still = sum(n.state()[2] for n in every)
    if left:
        return {"left": left, "stopped": stop}
    runs: list[dict[str, int]] = []
    for run in RUNS:
        row = {"named": 0, "there": 0, "found": 0, "of_these_in_no_list": 0}
        for idea in ideas:
            each = [n.state()[0] for n in named[run, idea.name]]
            works = [work for found in each for work in found]
            row["named"] += len(each)
            row["there"] += sum(map(bool, each))
            row["found"] += titles.hits(titles.known_works(args.saved, idea), works)
            row["of_these_in_no_list"] += titles.hits(nowhere[idea.name], works)
        runs.append(row)
    passed = verdict_3(runs)
    if passed is False and still:
        passed = None
    return {
        "left": 0,
        "runs": runs,
        "titles_without_an_answer": still,
        "test 3": titles.CANNOT if passed is None else "passed" if passed else "failed",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=("template", "run", "lookups"))
    parser.add_argument("--test", choices=tuple(PLANS))
    for name in ("--test-dir", "--gold", "--saved", "--out"):
        parser.add_argument(name, type=Path, required=True)
    private = ROOT / ".novelty-harness"
    parser.add_argument("--config", type=Path, default=private / "alpha-private/alpha.env")
    parser.add_argument("--evidence-root", type=Path, default=private / "alpha-evidence")
    parser.add_argument("--jobs-dir", type=Path)
    parser.add_argument("--overall-cap", type=int)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--probe-permission")
    parser.add_argument("--i-approve-paid-test", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--credentials", type=Path)
    args = parser.parse_args(argv)
    paid = args.step != "lookups"
    if paid and None in (args.test, args.jobs_dir, args.overall_cap):
        parser.error("this step needs --test, --jobs-dir and --overall-cap")
    if not paid and args.evidence is None:
        parser.error("lookups needs --evidence")
    try:
        args.out = base.private_folder(args.out)
        if not all(titles.apart(args.out, p) for p in (args.test_dir, args.gold, args.saved)):
            raise Refused("--out must be a folder of its own, apart from the three others")
        ideas = base.read_ideas(args, args.saved)
        if args.step == "template":
            asks = prepared(args.test, args, ideas)
            bodies = requests(PLANS[args.test], asks)
            agreed = terms(args.test, args.after, asks, bodies)
            print(json.dumps(template(args, bodies, agreed), indent=1))
            return 0
        said = run(args, ideas) if paid else lookups(args, ideas)
    except (Refused, fsp.ProbeRefused) as error:
        print("REFUSED:", error)
        return 2
    except Exception as error:  # noqa: BLE001 - its text could quote a file
        print("STOPPED:", type(error).__name__)
        return 1
    print(json.dumps(said, indent=1))
    return 3 if said.get("left") else 0


if __name__ == "__main__":
    raise SystemExit(main())
