"""Final-stage probe: run 11's Phase 7 first passes under the ADR-065 method set.

Rebuilds run 11's final-stage packet from the saved state (``tests/fixtures/run11``:
the Phase 6 graph, the attempt token and calls 1-30 of its wire journal), then drives
the production batch composition (``_ReferenceBatchRolesFactory`` with the reference
profile's compact batch metadata, so the compact set's current p7-batch-* methods
under p7-validators-v2) and the
production ``DeepSeekProvider``. The production validators and the ADR-056 guard judge
every answer; nothing here re-implements them.

Two modes, mutually exclusive:

``--render`` (no credential, no network): the requests are made by the production path
and captured by an in-process transport, which answers each role's first request with
run 11's saved answer restated as the current role version and refuses any further request.
Writes the exact request bodies (``rendered/*.json``) and the packet digest an approval
record must name. Run 11's first passes are independent, so the first request of each
role does not depend on any answer.

``--i-approve-paid-probe`` (paid, DeepSeek): refused unless every gate passes, before
the credential file is read. An owner approval record must carry an explicit probe
permission: ``probe_permission`` (equal to ``--probe-permission``), the owner's decision
card id, a call cap (1..6) and a dollar cap (at most 0.60), the prices the spend stop
uses, the packet digest, the model and the ledger state. The permission is used once.
Each call is counted in the live kit's ledger (``<jobs>/probe-<permission>/``, which
``live_smoke.ledger_total`` sums) BEFORE it is sent; per-call usage is journalled as
each call finishes; before every call the kit's ``running_spend`` stops the probe if
the next worst-case call could pass the dollar cap. The live kit's execution lock is
held for the whole probe, so no job can run beside it.

The script never prints or stores the credential. Tests use an injected mock
transport only.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple, cast

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `python scripts/final_stage_probe.py` from the repo
    sys.path.insert(0, str(ROOT))

from novelty_harness.adjudication.method_registry import current_method  # noqa: E402
from scripts import live_smoke  # noqa: E402  (the live kit's ledger, spend and lock rules)

PROBE_KIND = "final-stage-probe-v1"
PROBE_HARD_CALL_CAP = 6  # the most the owner was asked for (15 Dec 2026)
PROBE_HARD_MAX_SPEND_USD = 0.60  # the most the owner was asked for (15 Dec 2026)


class ApprovalLimits(NamedTuple):
    """An approval record's kind, the hard caps its call cap and spend must be within, and
    the model and output limit that it must name (this kit's own unless given)."""

    kind: str
    hard_call_cap: int
    hard_max_spend_usd: float
    model: str = live_smoke.MODEL
    max_output_tokens: int = live_smoke.MAX_OUTPUT_TOKENS


PROBE_LIMITS = ApprovalLimits(PROBE_KIND, PROBE_HARD_CALL_CAP, PROBE_HARD_MAX_SPEND_USD)
MODEL = live_smoke.MODEL
MAX_OUTPUT_TOKENS = live_smoke.MAX_OUTPUT_TOKENS
METHOD_SET = "compact-role-display-v1"
# The reference profile's batch metadata (web.assessment runner(batch=True)).
BATCH_METADATA: dict[str, Any] = {
    "batch_packet_projection": METHOD_SET,
    "batch_recovery_note": "named-rule-v1",
}
ENDPOINT = "https://api.deepseek.com/chat/completions"
PLACEHOLDER_KEY = "final-stage-probe-render-placeholder-not-a-credential"
DEFAULT_STATE = ROOT / "tests/fixtures/run11"
CALL_TIMEOUT = timedelta(seconds=600)
DEFAULT_ASSUMED_INPUT_TOKENS = 180_000  # run 11's Phase 7 requests were 135-180k tokens
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
CARD_PATTERN = re.compile(r"^cmsg_[A-Za-z0-9]{8,64}$")
# The item version the compact set's current batch methods ask for (p7-*-v5 since the
# stated output rules; the name V4 is kept for existing callers).
V4 = {
    "phase7_batch_prosecution": current_method("PROSECUTION_CASE", METHOD_SET).version,
    "phase7_batch_defense": current_method("DEFENSE_CASE", METHOD_SET).version,
}


class ProbeRefused(RuntimeError):
    """A gate refused the probe; nothing was sent."""


class ProbeSpendStop(RuntimeError):
    """The next call could pass the approved dollar cap; it was not sent."""


class ProbeCallCap(RuntimeError):
    """The approved call cap is used up; the next call was not sent."""


# --- saved state -----------------------------------------------------------------


@dataclass(frozen=True)
class SavedState:
    directory: Path
    expected: dict[str, Any]

    @classmethod
    def load(cls, directory: Path) -> SavedState:
        return cls(directory, json.loads((directory / "answers.json").read_text()))

    def restore(self, workdir: Path) -> tuple[Path, Path]:
        """A fresh copy of the Phase 6 graph and of calls 1-30 of the wire journal."""
        workdir.mkdir(parents=True, mode=0o700, exist_ok=True)
        database = workdir / "phase6.sqlite3"
        with (
            gzip.open(self.directory / "phase6.sqlite3.gz", "rb") as packed,
            database.open("wb") as raw,
        ):
            shutil.copyfileobj(packed, raw)
        journal = workdir / "model-attempts.jsonl"
        shutil.copyfile(self.directory / "attempts-prefix.jsonl", journal)
        return database, journal

    def v4_answer(self, task: str) -> str:
        """Run 11's first saved answer for ``task``, its items restated as the current item
        version of the compact method set."""
        answer = next(a for a in self.expected["answers"] if a["task"] == task)
        items = [
            item | {"prompt_version": V4[task]} for item in json.loads(answer["raw_text"])["items"]
        ]
        return json.dumps({"items": items}, ensure_ascii=False, separators=(",", ":"))


def _sse(raw_text: str, model: str = MODEL, chunk: int = 2048) -> bytes:
    def event(delta: dict[str, Any], finish: str | None, **extra: Any) -> str:
        body = {
            "id": "final-stage-probe",
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            **extra,
        }
        return "data: " + json.dumps(body, ensure_ascii=False) + "\n\n"

    pieces = [event({"role": "assistant", "content": ""}, None)]
    pieces += [
        event({"content": raw_text[i : i + chunk]}, None) for i in range(0, len(raw_text), chunk)
    ]
    pieces.append(event({"content": ""}, "stop", usage=None))
    pieces.append("data: [DONE]\n\n")
    return "".join(pieces).encode("utf-8")


def task_of(body: dict[str, Any]) -> str:
    instruction: str = body["messages"][0]["content"]
    return instruction.split("Task: ", 1)[1].split("\n", 1)[0]


# --- the production composition ------------------------------------------------------


@dataclass
class Sent:
    task: str
    body_sha256: str
    body: bytes


@dataclass
class Drive:
    packet_digest: str
    run_id: str
    sent: list[Sent] = field(default_factory=list[Sent])
    outcomes: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    stop: str | None = None


async def drive(
    state: SavedState,
    workdir: Path,
    *,
    transport: httpx.AsyncBaseTransport | None,
    api_key: str,
    call_limit: int,
    guard: Callable[[httpx.Request], Any] | None = None,
    usage_journal: Path | None = None,
    observe: Callable[[Any], None] | None = None,
) -> Drive:
    """Phase 7 first passes of run 11 through the production path. ``transport`` None
    means the real network (paid mode only). ``observe`` replaces the usage journal
    observer (the job-folder probe filters its offline answers out of the spend stop)."""
    from novelty_harness.adjudication.packet import build_adjudication_case
    from novelty_harness.application.phase7_batches import run_independent_batched_first_passes
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from novelty_harness.ports.models import LLMCallConfig
    from novelty_harness.providers.deepseek import DeepSeekProvider
    from novelty_harness.runtime.semantic.reask import StepReask
    from novelty_harness.runtime.semantic.structured import SemanticRunner
    from novelty_harness.web import assessment
    from novelty_harness.web.assessment import LiveUsageJournal, WireBudget

    # The reference profile's own batch composition (no parallel pipeline).
    roles_factory = assessment._ReferenceBatchRolesFactory  # pyright: ignore[reportPrivateUsage]

    database, journal = state.restore(workdir)
    prefix = sum(1 for line in journal.read_text().splitlines() if line.strip())
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        run = repository.begin_phase7_run(
            state.expected["assessment_context_id"], attempt_token=state.expected["attempt_token"]
        )
        context = repository.load_phase7_context(
            run.assessment_id, context_id=run.assessment_context_id
        )
        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(run.assessment_id, snapshot_id=context.snapshot_id),
        )
        if packet.digest != state.expected["packet_digest"]:
            raise ValueError("rebuilt packet differs from run 11's saved packet")
        result = Drive(packet_digest=packet.digest, run_id=run.run_id)
        # The production wire hook reserves each attempt; prefix + cap is its limit.
        budget = WireBudget(journal, limit=prefix + call_limit, category="model")

        async def gate(request: httpx.Request) -> None:
            if guard is not None:
                guard(request)  # spend stop, call cap and ledger row, before the wire hook

        async def record(request: httpx.Request) -> None:  # after the wire hook reserved it
            body = request.content
            result.sent.append(
                Sent(task_of(json.loads(body)), hashlib.sha256(body).hexdigest(), body)
            )

        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(CALL_TIMEOUT.total_seconds(), connect=30.0),
            event_hooks={"request": [gate, budget.before_request, record]},
        ) as client:
            provider = DeepSeekProvider(
                client,
                api_key=api_key,
                model=MODEL,
                max_calls=call_limit,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                on_observation=observe
                if observe is not None
                else None
                if usage_journal is None
                else LiveUsageJournal(usage_journal),
            )

            def runner() -> SemanticRunner:  # as web.assessment's runner(batch=True)
                return SemanticRunner(
                    provider,
                    config=LLMCallConfig(model=MODEL, temperature=0, metadata=dict(BATCH_METADATA)),
                )

            roles = roles_factory(
                runner, budget, StepReask(workdir / "step-recoveries.jsonl")
            ).bind(repository=repository, packet=packet)
            try:
                await run_independent_batched_first_passes(
                    run.run_id,
                    packet,
                    prosecutor=roles.prosecutor,
                    defender=roles.defender,
                    repository=repository,
                    budget=roles.budget,
                    partition=roles.partition,
                )
            except Exception as error:  # the run's own stop, recorded, never hidden
                result.stop = f"{type(error).__name__}: {error}"
        closure = repository.load_role_batch_closure(run.run_id)
        result.outcomes = [
            outcome.model_dump(
                mode="json",
                include={
                    "invocation_id",
                    "status",
                    "failure_code",
                    "guard_difference",
                    "input_tokens",
                    "output_tokens",
                    "cost_usd",
                },
            )
            for outcome in closure.outcomes
        ]
        return result
    finally:
        repository.close()


# --- render mode -------------------------------------------------------------------------


class RenderStop(RuntimeError):
    """Render mode refuses every request after each role's first one."""


@dataclass
class RenderTransport(httpx.AsyncBaseTransport):
    state: SavedState
    seen: list[str] = field(default_factory=list[str])

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != ENDPOINT or request.method != "POST":
            raise RenderStop(f"render refuses {request.url}")
        task = task_of(json.loads(request.content))
        if task not in V4 or task in self.seen:
            raise RenderStop("render captures only each role's first request")
        self.seen.append(task)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse(self.state.v4_answer(task)),
        )


def render(state: SavedState, out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, mode=0o700, exist_ok=True)
    result = asyncio.run(
        drive(
            state,
            out / "work",
            transport=RenderTransport(state),
            api_key=PLACEHOLDER_KEY,
            call_limit=PROBE_HARD_CALL_CAP,
        )
    )
    rendered = out / "rendered"
    rendered.mkdir(mode=0o700, exist_ok=True)
    first: dict[str, Sent] = {}
    for sent in result.sent:
        first.setdefault(sent.task, sent)
    for task, sent in first.items():
        (rendered / f"{task}.json").write_bytes(sent.body)
    summary = {
        "mode": "render",
        "packet_digest": result.packet_digest,
        "method_set": METHOD_SET,
        "requests": {
            task: {"body_sha256": s.body_sha256, "bytes": len(s.body)} for task, s in first.items()
        },
        "credential_read": False,
        "network": False,
    }
    live_smoke.dump(out / "render.json", summary)
    return summary


# --- paid mode gates ---------------------------------------------------------------------


def _positive(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, int | float)
        and math.isfinite(value)
        and value > 0
    )


def validate_probe_approval(
    record: dict[str, Any],
    *,
    permission: str,
    packet_digest: str,
    prior_calls: int,
    overall_cap: int = live_smoke.OVERALL_CALL_CAP,
    limits: ApprovalLimits | None = None,
) -> list[str]:
    """Every mismatch between the owner's probe approval record and this probe.
    ``limits`` None is this probe's own kind and hard caps (a continuation passes its own)."""
    kind, hard_cap, hard_spend, model, max_output_tokens = limits or PROBE_LIMITS
    expected: dict[str, Any] = {
        "status": "EXPLICITLY_APPROVED",
        "kind": kind,
        "probe_permission": permission,
        "model": model,
        "maximum_output_tokens_per_call": max_output_tokens,
        "method_set": METHOD_SET,
        "packet_digest": packet_digest,
        "prior_actual_calls": prior_calls,
        "automatic_resubmission": False,
        "overall_cap": overall_cap,  # the owner-approved ledger ceiling, as the kit's
    }
    problems = [
        f"{key}: expected {value!r}, found {record.get(key)!r}"
        for key, value in expected.items()
        if record.get(key) != value
    ]
    card = record.get("owner_card_id")
    if not isinstance(card, str) or CARD_PATTERN.fullmatch(card) is None:
        problems.append(f"owner_card_id: the owner's decision card id is required, found {card!r}")
    cap = record.get("probe_call_cap")
    if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= hard_cap:
        problems.append(f"probe_call_cap: 1..{hard_cap} required, found {cap!r}")
    spend: Any = record.get("probe_max_spend_usd")
    if not _positive(spend) or spend > hard_spend:
        problems.append(f"probe_max_spend_usd: positive, at most {hard_spend}, found {spend!r}")
    for key in ("price_input_per_mtok", "price_output_per_mtok"):
        if not _positive(record.get(key)):
            problems.append(
                f"{key}: a finite positive price is required, found {record.get(key)!r}"
            )
    if isinstance(cap, int) and prior_calls + cap > overall_cap:
        problems.append(f"{prior_calls}+{cap} exceeds overall cap {overall_cap}")
    return problems


def probe_permission_uses(
    jobs_dir: Path, evidence_root: Path, permission: str, digest: str
) -> list[str]:
    """Every earlier use of this permission or of this exact record (one use only)."""
    used: list[str] = []
    if (jobs_dir / f"probe-{permission}").exists():
        used.append(str(jobs_dir / f"probe-{permission}"))
    for path in sorted(evidence_root.glob("*/probe-*/probe-approval.json")):
        try:
            data = path.read_bytes()
            record: Any = json.loads(data)
        except (OSError, ValueError):
            used.append(str(path))  # an unreadable record counts as a use
            continue
        if (
            not isinstance(record, dict)
            or cast(dict[str, Any], record).get("probe_permission") == permission
            or hashlib.sha256(data).hexdigest() == digest
        ):
            used.append(str(path))
    return used


@dataclass(frozen=True)
class Gate:
    name: str
    ok: bool
    detail: str


def _admission_under_lock(jobs_dir: Path) -> live_smoke.Check:
    """The kit's admission rule for a caller that already holds the execution lock."""
    if (jobs_dir / "execution.blocked").exists():
        return live_smoke.Check("admission_free", False, "execution.blocked fence present")
    active = live_smoke.active_jobs(jobs_dir)
    if active:
        return live_smoke.Check("admission_free", False, "queued/running jobs: " + ",".join(active))
    return live_smoke.Check("admission_free", True, "lock held by the probe, no active job")


@dataclass(frozen=True)
class Approved:
    record: dict[str, Any]
    data: bytes  # the exact bytes validated, copied as the use marker


def gates(
    args: argparse.Namespace,
    *,
    packet_digest: str,
    now: datetime | None = None,
    locked: bool = False,
    limits: ApprovalLimits | None = None,
) -> tuple[list[Gate], Approved | None]:
    """All paid-mode gates; reads no credential, sends nothing. ``locked``: the caller
    holds the kit's execution lock (the final, authoritative pass)."""
    checks: list[Gate] = []
    record: dict[str, Any] | None = None
    data = b""
    deadline = args.deadline_seconds
    if not live_smoke.MIN_DEADLINE_SECONDS <= deadline <= live_smoke.MAX_DEADLINE_SECONDS:
        checks.append(
            Gate(
                "deadline",
                False,
                f"--deadline-seconds must be {live_smoke.MIN_DEADLINE_SECONDS}.."
                f"{live_smoke.MAX_DEADLINE_SECONDS}",
            )
        )
    if args.assumed_input_tokens_per_call < DEFAULT_ASSUMED_INPUT_TOKENS:
        checks.append(
            Gate(
                "assumed_input_tokens",
                False,
                f"the spend stop assumes at least {DEFAULT_ASSUMED_INPUT_TOKENS} input "
                "tokens a call",
            )
        )
    permission: str | None = args.probe_permission
    if permission is None or ID_PATTERN.fullmatch(permission) is None:
        checks.append(Gate("probe_permission", False, "--probe-permission ID is required"))
        permission = None
    else:
        checks.append(Gate("probe_permission", True, permission))
    jobs_dir: Path = args.jobs_dir
    if not jobs_dir.is_dir():
        checks.append(Gate("ledger", False, f"jobs ledger missing: {jobs_dir}"))
        return checks, None
    prior, _jobs = live_smoke.ledger_total(jobs_dir)
    admission = _admission_under_lock(jobs_dir) if locked else live_smoke.admission_free(jobs_dir)
    checks.append(Gate(admission.name, admission.ok, admission.detail))
    if args.approval_record is None:
        checks.append(Gate("approval_record", False, "--approval-record is required"))
    else:
        try:
            data = bytes(args.approval_record.read_bytes())
            loaded: Any = json.loads(data)
            if not isinstance(loaded, dict):
                raise ValueError("not an object")
            record = cast(dict[str, Any], loaded)
        except (OSError, ValueError) as error:
            checks.append(Gate("approval_record", False, f"unreadable: {type(error).__name__}"))
        else:
            problems = validate_probe_approval(
                record,
                permission=permission or "",
                packet_digest=packet_digest,
                prior_calls=prior,
                overall_cap=args.overall_cap,
                limits=limits,
            )
            digest = hashlib.sha256(data).hexdigest()
            if permission is not None:
                uses = probe_permission_uses(jobs_dir, args.evidence_root, permission, digest)
                if uses:
                    problems.append("probe permission or record already used: " + ", ".join(uses))
            checks.append(Gate("approval_record", not problems, "; ".join(problems) or digest))
    window = live_smoke.off_peak_check(
        now or datetime.now(UTC),
        int(deadline) + live_smoke.SUPERVISOR_GRACE_SECONDS,
        permission=None,  # a probe never runs in peak hours
        record=None,
        price_in=None,
        price_out=None,
    )
    checks.append(Gate(window.name, window.ok, window.detail))
    if record is None or not all(c.ok for c in checks):
        return checks, None
    return checks, Approved(record, data)


# --- paid mode -------------------------------------------------------------------------


@dataclass
class ProbeLedger:
    """The probe's rows in the live kit's ledger, written before each call is sent."""

    directory: Path
    permission: str
    cap: int
    max_spend: float
    worst_call: float
    price_in: float
    price_out: float
    overall_cap: int
    jobs_dir: Path
    ends_at: datetime
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def __call__(self, request: httpx.Request) -> None:
        if request.url.host != "api.deepseek.com":
            raise ValueError("probe sends only to the configured model endpoint")
        spend = live_smoke.running_spend(
            self.directory,
            price_in=self.price_in,
            price_out=self.price_out,
            worst_call=self.worst_call,
        )
        now = self.clock()
        if now + CALL_TIMEOUT > self.ends_at or live_smoke.peak_conflict(
            now, int(CALL_TIMEOUT.total_seconds())
        ):
            raise ProbeCallCap("no time left for another call before the deadline or peak hours")
        if spend["reserved_calls"] >= self.cap:
            raise ProbeCallCap(f"probe call cap {self.cap} used")
        if spend["projected_with_next_call"] > self.max_spend:
            live_smoke.dump(
                self.directory / "spend-stop.json",
                {**spend, "ceiling": self.max_spend, "at": datetime.now(UTC).isoformat()},
            )
            raise ProbeSpendStop("next call could pass the probe's dollar cap")
        total, _jobs = live_smoke.ledger_total(self.jobs_dir)
        if total >= self.overall_cap:
            raise ProbeCallCap(f"overall ledger cap {self.overall_cap} reached")
        row = {
            "attempt": spend["reserved_calls"] + 1,
            "category": "model",
            "reserved_at": datetime.now(UTC).isoformat(),
            "host": request.url.host,
            "outcome": "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED",
            "probe_permission": self.permission,
        }
        path = self.directory / "model-attempts.jsonl"
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(row) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


def _execution_lock(jobs_dir: Path) -> int:
    """Hold the live kit's admission lock for the whole probe (refuse when held)."""
    descriptor = os.open(jobs_dir / "execution.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        raise ProbeRefused("execution.lock held by another job") from None
    return descriptor


def next_probe_dir(evidence_root: Path, day: str) -> Path:
    base = evidence_root / day
    number = 1
    while (base / f"probe-{number:02d}").exists():
        number += 1
    return base / f"probe-{number:02d}"


def paid_probe(
    args: argparse.Namespace,
    state: SavedState,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    read_key: Callable[[Path], str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Refused (ProbeRefused, nothing sent, no credential read) unless every gate
    passes. ``transport`` None is the real network; tests inject a mock."""
    packet_digest = state.expected["packet_digest"]
    if not args.i_approve_paid_probe:
        raise ProbeRefused("a paid probe requires --i-approve-paid-probe")

    def refuse(checks: list[Gate]) -> ProbeRefused:
        failed = "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok)
        return ProbeRefused("pre-flight failed: " + failed)

    checks, approved = gates(args, packet_digest=packet_digest, now=now)
    if approved is None:
        raise refuse(checks)
    jobs_dir: Path = args.jobs_dir
    lock = _execution_lock(jobs_dir)
    try:
        # Authoritative pass under the lock: nothing can start, fence or spend meanwhile.
        checks, locked = gates(args, packet_digest=packet_digest, now=now, locked=True)
        if locked is None or locked != approved:
            raise refuse(checks) if locked is None else ProbeRefused("approval record changed")
        record, approval_bytes = locked.record, locked.data
        started = now or datetime.now(UTC)
        evidence = next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        evidence.mkdir(parents=True, mode=0o700)
        (evidence / "probe-approval.json").write_bytes(approval_bytes)  # uses the permission
        live_smoke.dump(evidence / "preflight.json", {"checks": [asdict(c) for c in checks]})
        ledger_dir = jobs_dir / f"probe-{args.probe_permission}"
        ledger_dir.mkdir(mode=0o700)  # exists only after a use; a second use is refused
        price_in = float(record["price_input_per_mtok"])
        price_out = float(record["price_output_per_mtok"])
        clock = (lambda: now) if now is not None else (lambda: datetime.now(UTC))
        ledger = ProbeLedger(
            directory=ledger_dir,
            permission=args.probe_permission,
            cap=int(record["probe_call_cap"]),
            max_spend=float(record["probe_max_spend_usd"]),
            worst_call=live_smoke.worst_call_cost(
                args.assumed_input_tokens_per_call, price_in, price_out
            ),
            price_in=price_in,
            price_out=price_out,
            overall_cap=args.overall_cap,
            jobs_dir=jobs_dir,
            ends_at=started + timedelta(seconds=args.deadline_seconds),
            clock=clock,
        )
        key = (read_key or _read_key)(args.config)  # only after every gate passed
        try:
            result = asyncio.run(
                _within(
                    args.deadline_seconds,
                    state,
                    evidence / "work",
                    transport=transport,
                    api_key=key,
                    call_limit=ledger.cap,
                    guard=ledger,
                    usage_journal=ledger_dir / "model-usage-live.jsonl",
                )
            )
        except TimeoutError:
            # The ledger and usage journal stay authoritative for what was sent.
            result = Drive(packet_digest=packet_digest, run_id="", stop="TimeoutError: deadline")
        del key
        sent = evidence / "sent"
        sent.mkdir(mode=0o700)
        for index, item in enumerate(result.sent, start=1):
            (sent / f"{index:02d}-{item.task}.json").write_bytes(item.body)
        total, _jobs = live_smoke.ledger_total(jobs_dir)
        summary = {
            "mode": "paid-probe",
            "probe_permission": args.probe_permission,
            "owner_card_id": record["owner_card_id"],
            "approval_sha256": hashlib.sha256(approval_bytes).hexdigest(),
            "packet_digest": result.packet_digest,
            "method_set": METHOD_SET,
            "calls": [{"task": s.task, "body_sha256": s.body_sha256} for s in result.sent],
            "outcomes": result.outcomes,
            "stop": result.stop,
            "spend": live_smoke.running_spend(
                ledger_dir, price_in=price_in, price_out=price_out, worst_call=ledger.worst_call
            ),
            "cache_split_information_only": _cache_split(ledger_dir / "model-usage-live.jsonl"),
            "ledger_calls_before": record["prior_actual_calls"],
            "ledger_calls_after": total,
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "novelty_verdict_claimed": False,
        }
        live_smoke.dump(evidence / "summary.json", summary)
        return summary
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def _cache_split(path: Path) -> dict[str, int]:
    """DeepSeek's reported cache hits and misses; information only, never priced."""
    rows = (
        [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if (path.exists())
        else []
    )
    return {
        "cache_hit_input_tokens": sum(r.get("cache_hit_input_tokens") or 0 for r in rows),
        "cache_miss_input_tokens": sum(r.get("cache_miss_input_tokens") or 0 for r in rows),
        "calls_reporting_cache_split": sum(
            1 for r in rows if r.get("cache_hit_input_tokens") is not None
        ),
    }


async def _within(seconds: int, *args: Any, **kwargs: Any) -> Drive:
    """The whole probe ends by its deadline; a cut call is recorded CANCELLED."""
    return await asyncio.wait_for(drive(*args, **kwargs), timeout=seconds)


def _read_key(config: Path) -> str:
    """The live kit's key handling: the private settings file, through AlphaSettings."""
    from novelty_harness.web.config import read_private_settings

    presence = live_smoke.config_presence(config)
    if not presence.ok:
        raise ProbeRefused(presence.detail)
    return read_private_settings(config).api_key.get_secret_value()


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--out", type=Path, help="render output directory")
    parser.add_argument(
        "--config", type=Path, default=ROOT / ".novelty-harness/alpha-private/alpha.env"
    )
    parser.add_argument(
        "--jobs-dir", type=Path, default=ROOT / ".novelty-harness/alpha-private/data/jobs"
    )
    parser.add_argument(
        "--evidence-root", type=Path, default=ROOT / ".novelty-harness/alpha-evidence"
    )
    parser.add_argument("--approval-record", type=Path)
    parser.add_argument("--probe-permission")
    parser.add_argument(
        "--assumed-input-tokens-per-call", type=int, default=DEFAULT_ASSUMED_INPUT_TOKENS
    )
    parser.add_argument("--deadline-seconds", type=int, default=live_smoke.MIN_DEADLINE_SECONDS)
    parser.add_argument("--overall-cap", type=int, default=live_smoke.OVERALL_CALL_CAP)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", action="store_true")
    mode.add_argument("--i-approve-paid-probe", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    state = SavedState.load(args.state)
    if args.render:
        if args.out is None:
            print("REFUSED: --render needs --out")
            return 2
        print(json.dumps(render(state, args.out), indent=2))
        return 0
    try:
        summary = paid_probe(args, state)
    except ProbeRefused as error:
        print(f"REFUSED: {error}")
        return 2
    print(json.dumps(summary, indent=2))
    return 0 if summary["stop"] is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
