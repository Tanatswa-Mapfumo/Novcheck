"""Final-stage probe on a real job's saved Phase 7 packet (run 15 first), in two arms.

    python scripts/job_final_stage_probe.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --render --out <dir>
    python scripts/job_final_stage_probe.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --i-approve-paid-probe --rendered <dir>/render.json \
        --approval-record <record.json> --probe-permission <id>

Tooling only: no product code changes. The job folder is only read. Its evidence graph
is copied with SQLite's online backup into a fresh work directory, and every Phase 7 row
is kept. Each arm opens a NEW Phase 7 run beside the job's failed one, with its own fixed
attempt token, so nothing is deleted.

- Arm A (display, natural): the production first passes on the packet. In paid mode,
  each role's first request goes to the model; a role whose answer is rejected gets its
  one production attempt 2 (the ADR-080 named re-ask under the passage rule). Up to 4 calls.
- Arm B (named re-ask, forced): each role's first request is answered OFFLINE with the
  job's own saved first answer (not sent, not counted). Only the attempt-2 requests are
  sent. Up to 2 calls.

In paid mode Arm B runs first, then Arm A, under one probe permission and one ledger: the cap stays
at most 6 calls and 0.60 dollars, and every gate of ``final_stage_probe.py`` applies (the
owner's approval record, one use only, the kit's execution lock, off-peak, the spend
stop before every call). The credential is read only after every gate passes, through the
live kit's settings reader; render mode never reads it and sends nothing.

``--render`` answers every request in process: Arm A's first requests with the saved
first answers; Arm B's attempt-2 requests with the saved answer whose refused passage IDs
are removed (the repair the named note asks for), so both roles' attempt 2 are rendered.
It writes ``render.json``. Paid mode requires ``--rendered <render.json>`` of the same job
and packet, and refuses (before sending) any predictable request whose body differs from
the render: Arm A's first request of each role and Arm B's attempt-2 requests. Arm A's own
attempt 2 depends on the model's answer, so it cannot be pinned.

``--batch-recovery patch-v1`` (ADR-087) runs both arms under the patch selector: a role's
attempt 2 under the passage rule asks only for the corrected passage_ids lists, and the
render answers Arm B's with the patch that removes every refused passage ID. A paid run
must use the selector its render used.

Every arm's failure is recorded as that arm's stop; the summary and every sent body are
written even after a failure or the deadline, and the exit status is 1 if any arm stopped.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import contextlib
import copy
import fcntl
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import final_stage_probe as fsp  # noqa: E402
from scripts import live_smoke  # noqa: E402

ARMS = ("A", "B")
# Paid order: Arm B first. The spend stop prices every unmeasured call at the assumed
# worst case (about 0.18 dollars at 180k tokens), so the 0.60-dollar cap allows about
# five real calls; the named re-ask on the job's exact failure must not be crowded out.
PAID_ORDER = ("B", "A")
ARM_CALL_LIMIT = {"A": 4, "B": 2}  # paid calls each arm may need (6 in all)
TASKS = ("phase7_batch_prosecution", "phase7_batch_defense")


class JobRefused(RuntimeError):
    """The job folder is not a usable saved Phase 7 packet; nothing was sent."""


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _first_answers(path: Path) -> dict[str, str]:
    """Each role's first saved answer, as the exact raw text the model returned. Its
    items must carry the current item version, or the replay would not be the job's."""
    answers: dict[str, str] = {}
    try:
        for row in _rows(path):
            task = row.get("task")
            if task not in TASKS or task in answers:
                continue
            value = row["result"]
            result = ast.literal_eval(value) if isinstance(value, str) else value
            raw = result["raw_text"]
            items: Any = json.loads(raw)["items"]
            versions: list[Any] = (
                [
                    cast(Any, i).get("prompt_version") if isinstance(i, dict) else None
                    for i in cast(list[Any], items)
                ]
                if isinstance(items, list)
                else [None]
            )
            if not isinstance(raw, str) or not versions or set(versions) != {fsp.V4[task]}:
                raise JobRefused(f"saved {task} answer is not a current-version batch answer")
            answers[task] = raw
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, RecursionError) as error:
        raise JobRefused(f"saved model results unreadable: {type(error).__name__}") from error
    return answers


@dataclass(frozen=True)
class JobState:
    """A real job folder read as ``final_stage_probe.SavedState``: ``restore`` copies its
    graph and wire journal into a work directory; ``v4_answer`` is the job's saved first
    answer of a role (its items already carry the current item version)."""

    job: Path
    expected: dict[str, Any]
    answers: dict[str, str]

    @classmethod
    def load(cls, job: Path, *, arm: str, expect_packet_digest: str) -> JobState:
        if arm not in ARMS:
            raise JobRefused("unknown arm")
        runs = sorted((job / "runs").glob("asm_*")) if (job / "runs").is_dir() else []
        if len(runs) != 1 or not (runs[0] / "phase5" / "evidence_graph.sqlite3").is_file():
            raise JobRefused("job folder has no single saved evidence graph")
        source = runs[0] / "phase5" / "evidence_graph.sqlite3"
        with contextlib.closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as db:
            # Sealed contexts with no parent (a job seals one; research re-seals children).
            contexts = list(
                db.execute(
                    "select context_id, assessment_id from phase7_assessment_contexts "
                    "where parent_context_id is null"
                )
            )
        if len(contexts) != 1:
            raise JobRefused("job graph must hold exactly one root Phase 7 context")
        other_model = live_smoke.other_model_refusal(job)  # ADR-136
        if other_model is not None:
            raise JobRefused(other_model)
        ((context_id, assessment_id),) = contexts
        answers = _first_answers(job / "model-results.jsonl")
        if set(answers) != set(TASKS):
            raise JobRefused("job has no saved first answer for both roles")
        return cls(
            job,
            {
                "assessment_context_id": context_id,
                "assessment_id": assessment_id,
                # A new run beside the job's own: fixed per arm, so render and paid match.
                "attempt_token": f"job-final-stage-probe-arm-{arm.lower()}-v1",
                "packet_digest": expect_packet_digest,
            },
            answers,
        )

    def restore(self, workdir: Path) -> tuple[Path, Path]:
        workdir.mkdir(parents=True, mode=0o700, exist_ok=True)
        (asm,) = sorted((self.job / "runs").glob("asm_*"))
        source = asm / "phase5" / "evidence_graph.sqlite3"
        database = workdir / "phase6.sqlite3"
        if database.exists():
            raise JobRefused(f"work graph already exists: {database}")
        with (
            contextlib.closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as original,
            contextlib.closing(sqlite3.connect(database)) as copy_,
        ):
            original.backup(copy_)
        # The metadata-only rows before the job's own Phase 7 reservations (as run 11's
        # fixture keeps calls 1-30): those belong to the failed run's journal scope.
        prefix: list[str] = []
        for line in (self.job / "model-attempts.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            if "contract_kind" in json.loads(line):
                break
            prefix.append(line + "\n")
        journal = workdir / "model-attempts.jsonl"
        journal.write_text("".join(prefix))
        return database, journal

    def v4_answer(self, task: str) -> str:
        return self.answers[task]


def _allowed_by_comparison(packet: Any) -> dict[str, frozenset[str]]:
    """Per comparison ID, the passages the role citation rule allows under it (its
    cited passages, as ``roles._validate_citations`` computes them)."""
    return {
        str(item.comparison.classification.classification_id): frozenset(
            str(cited.passage.passage_id) for cited in item.cited_passages
        )
        for item in packet.comparisons
    }


BATCH_RECOVERIES = ("named-rule-v1", "patch-v1")


def batch_recovery() -> str:
    return str(fsp.BATCH_METADATA["batch_recovery_note"])


def set_batch_recovery(value: str) -> None:
    """ADR-087: run the probe under the patch selector (attempt 2 under the passage rule
    asks only for the corrected lists). Set once, before any arm is built."""
    if value not in BATCH_RECOVERIES:
        raise fsp.ProbeRefused("unknown batch recovery selector")
    fsp.BATCH_METADATA["batch_recovery_note"] = value


def patch_for(answer: str, allowed: dict[str, frozenset[str]]) -> str:
    """Render only, patch-v1: the patch that removes every refused passage ID from the
    saved answer (one entry per changed finding, in item then finding order)."""
    data: dict[str, Any] = json.loads(answer)
    patches: list[dict[str, Any]] = []
    for i, item in enumerate(data.get("items", [])):
        for field_ in ("challenges", "points"):
            for j, finding in enumerate(item.get(field_) or []):
                cids: list[str] = finding.get("comparison_ids") or []
                ok = frozenset[str]().union(*(allowed.get(c, frozenset[str]()) for c in cids))
                passages: list[str] = finding.get("passage_ids") or []
                kept = [p for p in passages if p in ok]
                if kept != passages:
                    patches.append({"item_index": i, "finding_index": j, "passage_ids": kept})
    return json.dumps({"patches": patches}, separators=(",", ":"))


def repaired(answer: str, allowed: dict[str, frozenset[str]]) -> str:
    """The saved answer with every refused passage ID removed (render mode only): what the
    named note asks for, nothing else."""
    fixed: dict[str, Any] = copy.deepcopy(json.loads(answer))
    items: list[dict[str, Any]] = fixed.get("items", [])
    for item in items:
        for field_ in ("challenges", "points"):
            findings: list[dict[str, Any]] = item.get(field_) or []
            for finding in findings:
                cids: list[str] = finding.get("comparison_ids") or []
                ok = frozenset[str]().union(*(allowed.get(c, frozenset[str]()) for c in cids))
                passages: list[str] = finding.get("passage_ids") or []
                finding["passage_ids"] = [p for p in passages if p in ok]
    return json.dumps(fixed, ensure_ascii=False, separators=(",", ":"))


Send = Callable[[httpx.Request], Awaitable[httpx.Response]]


@dataclass
class OfflineFirst(httpx.AsyncBaseTransport):
    """Arm B: each role's first request is answered from the saved answer and never
    leaves the process. A role's attempt 2 (a different body carrying the re-ask note)
    goes to ``send`` (the network in paid mode) or, in render mode, is answered with
    the repaired saved answer. Anything else (a resend, a third request) is refused."""

    state: JobState
    send: Send | None
    allowed: dict[str, frozenset[str]] | None = None  # render mode only
    first_body: dict[str, bytes] = field(default_factory=dict[str, bytes])
    # The provider's request hash (canonical hash of the payload) of each offline answer,
    # so its usage observation stays out of the spend stop's journal.
    offline_hashes: set[str] = field(default_factory=set[str])
    retried: set[str] = field(default_factory=set[str])

    def is_offline(self, request: httpx.Request) -> bool:
        """True for a role's first request (decided before ``handle`` records it)."""
        return fsp.task_of(json.loads(request.content)) not in self.first_body

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != fsp.ENDPOINT or request.method != "POST":
            raise fsp.RenderStop(f"probe refuses {request.url}")
        body = request.content
        task = fsp.task_of(json.loads(body))
        if task not in TASKS:
            raise fsp.RenderStop("arm B sends only first-pass batch requests")
        if task not in self.first_body:
            from novelty_harness.runtime.tracing.hashing import canonical_hash

            self.first_body[task] = body
            self.offline_hashes.add(canonical_hash(json.loads(body)))
            return _stream(self.state.v4_answer(task))
        if task in self.retried or body == self.first_body[task] or b"Rejected rule: " not in body:
            raise fsp.RenderStop("arm B sends only one re-ask attempt 2 per role")
        self.retried.add(task)
        if self.send is not None:
            return await self.send(request)
        if self.allowed is None:
            raise fsp.RenderStop("render arm B needs the packet's allowed passages")
        repair = patch_for if batch_recovery() == "patch-v1" else repaired
        return _stream(repair(self.state.v4_answer(task), self.allowed))


def network_sender(client: httpx.AsyncClient) -> Send:
    """Forward through a real client (proxy settings honoured), returning a plain
    response with the body already read."""

    async def send(request: httpx.Request) -> httpx.Response:
        response = await client.send(request)
        headers = {
            k: v
            for k, v in response.headers.items()
            if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
        }
        return httpx.Response(response.status_code, headers=headers, content=response.content)

    return send


def _stream(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=fsp._sse(text),  # pyright: ignore[reportPrivateUsage]
    )


@dataclass
class ArmResult:
    arm: str
    drive: fsp.Drive
    offline_tasks: list[str]


class RequestNotRendered(RuntimeError):
    """A predictable request differs from the rendered one; it was not sent."""


def rendered_pins(render_summary: dict[str, Any]) -> dict[str, frozenset[str]]:
    """From a render summary: Arm A's first request of each role and Arm B's attempt-2
    requests, the bodies a paid run must send byte for byte."""
    pins: dict[str, frozenset[str]] = {}
    for arm, later in (("A", False), ("B", True)):
        seen: set[str] = set()
        chosen: set[str] = set()
        for request in render_summary["arms"][arm]["requests"]:
            first = request["task"] not in seen
            seen.add(request["task"])
            if first != later:
                chosen.add(request["body_sha256"])
        pins[arm] = frozenset(chosen)
    return pins


async def _arm(
    arm: str,
    state: JobState,
    workdir: Path,
    *,
    network: httpx.AsyncBaseTransport | None,
    sender: Send | None,
    render: bool,
    api_key: str,
    guard: Any = None,
    pins: frozenset[str] | None = None,
    usage_journal: Path | None = None,
) -> ArmResult:
    offline: list[str] = []
    seen: set[str] = set()
    offline_hashes: set[str] | None = None

    def pinned(request: httpx.Request, predictable: bool) -> None:
        if pins is not None and predictable:
            digest = hashlib.sha256(request.content).hexdigest()
            if digest not in pins:
                raise RequestNotRendered(f"request {digest[:16]} differs from the render")

    if arm == "A":
        transport: httpx.AsyncBaseTransport | None = (
            fsp.RenderTransport(state) if render else network  # pyright: ignore[reportArgumentType]
        )

        def arm_guard(request: httpx.Request) -> Any:
            task = fsp.task_of(json.loads(request.content))
            pinned(request, task not in seen)  # only first passes are predictable
            seen.add(task)
            return None if guard is None else guard(request)

    else:
        allowed = _allowed_by_comparison(_packet(state, workdir)) if render else None
        hybrid = OfflineFirst(state, None if render else sender, allowed)
        transport = hybrid
        offline_hashes = hybrid.offline_hashes

        def arm_guard(request: httpx.Request) -> Any:
            if hybrid.is_offline(request):
                offline.append(fsp.task_of(json.loads(request.content)))
                return None  # answered in process: no ledger row, no spend
            pinned(request, True)
            return None if guard is None else guard(request)

    observe: Callable[[Any], None] | None = None
    if offline_hashes is not None and usage_journal is not None:
        from novelty_harness.web.assessment import LiveUsageJournal

        journal = LiveUsageJournal(usage_journal)
        skip = offline_hashes

        def observe_paid(observation: Any) -> None:
            # An offline answer is neither reserved nor paid: it must not be priced.
            if observation.request_hash not in skip:
                journal(observation)

        observe = observe_paid

    result = await fsp.drive(
        state,  # pyright: ignore[reportArgumentType]
        workdir / f"arm-{arm.lower()}",
        transport=transport,
        api_key=api_key,
        call_limit=ARM_CALL_LIMIT[arm] + (2 if arm == "B" else 0),
        guard=arm_guard,
        usage_journal=usage_journal,
        observe=observe,
    )
    return ArmResult(arm, result, offline)


def _packet(state: JobState, workdir: Path) -> Any:
    """The packet from a scratch copy (render arm B needs its allowed passages)."""
    from novelty_harness.adjudication.packet import build_adjudication_case
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )

    scratch = workdir / "packet-scratch"
    database, _ = state.restore(scratch)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        assessment = state.expected["assessment_id"]
        context = repository.load_phase7_context(
            assessment, context_id=state.expected["assessment_context_id"]
        )
        packet = build_adjudication_case(
            context, repository.load_phase6_assessment(assessment, snapshot_id=context.snapshot_id)
        )
    finally:
        repository.close()
    if packet.digest != state.expected["packet_digest"]:
        raise JobRefused("rebuilt packet differs from --expect-packet-digest")
    return packet


def _summary(arm: ArmResult) -> dict[str, Any]:
    paid = [s for s in arm.drive.sent if not _offline_body(arm, s)]
    return {
        "packet_digest": arm.drive.packet_digest,
        "run_id": arm.drive.run_id,
        "requests": [
            {"task": s.task, "body_sha256": s.body_sha256, "bytes": len(s.body)}
            for s in arm.drive.sent
        ],
        "offline_first_answers": arm.offline_tasks,
        "sent_to_model": len(paid),
        "outcomes": arm.drive.outcomes,
        "stop": arm.drive.stop,
    }


def _offline_body(arm: ArmResult, sent: fsp.Sent) -> bool:
    if arm.arm != "B":
        return False
    firsts: dict[str, fsp.Sent] = {}
    for s in arm.drive.sent:
        firsts.setdefault(s.task, s)
    return firsts.get(sent.task) is sent


def render(job: Path, digest: str, out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, mode=0o700, exist_ok=True)
    arms: dict[str, Any] = {}
    for arm in ARMS:
        state = JobState.load(job, arm=arm, expect_packet_digest=digest)
        if arm == "A":
            _packet(state, out / "work" / "digest-check")  # refuse a wrong digest first
        result = asyncio.run(
            _arm(
                arm,
                state,
                out / "work",
                network=None,
                sender=None,
                render=True,
                api_key=fsp.PLACEHOLDER_KEY,
            )
        )
        rendered = out / "rendered" / f"arm-{arm.lower()}"
        rendered.mkdir(parents=True, mode=0o700, exist_ok=True)
        for index, sent in enumerate(result.drive.sent, start=1):
            (rendered / f"{index:02d}-{sent.task}.json").write_bytes(sent.body)
        arms[arm] = _summary(result)
    summary = {
        "mode": "render",
        "job": job.name,
        "method_set": fsp.METHOD_SET,
        "batch_recovery": batch_recovery(),
        "arms": arms,
        "packet_digest": digest,
        "credential_read": False,
        "network": False,
    }
    live_smoke.dump(out / "render.json", summary)
    return summary


def paid(
    args: argparse.Namespace,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    read_key: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Both arms under every ``final_stage_probe`` gate, one permission, one ledger."""
    if not args.i_approve_paid_probe:
        raise fsp.ProbeRefused("a paid probe requires --i-approve-paid-probe")
    digest = args.expect_packet_digest
    states = {a: JobState.load(args.job, arm=a, expect_packet_digest=digest) for a in ARMS}
    with tempfile.TemporaryDirectory() as scratch:  # before any gate, record use or key read
        _packet(states["A"], Path(scratch))
    rendered_path: Path | None = getattr(args, "rendered", None)
    if rendered_path is None:
        raise fsp.ProbeRefused("a paid probe requires --rendered <render.json> from --render")
    try:
        rendered: dict[str, Any] = json.loads(rendered_path.read_text())
        if rendered.get("packet_digest") != digest or rendered.get("job") != args.job.name:
            raise ValueError("render is of another job or packet")
        if rendered.get("batch_recovery", "named-rule-v1") != batch_recovery():
            raise ValueError("render is of another batch recovery selector")
        pins = rendered_pins(rendered)
        # A complete render: both first passes of Arm A and at least one Arm B attempt 2
        # (otherwise Arm A could spend while Arm B is refused). An Arm B render stop (a
        # repaired answer refused by another rule) is for the operator to read first.
        if len(pins["A"]) != len(TASKS) or not pins["B"]:
            raise ValueError("render is incomplete (Arm A first passes or Arm B attempt 2)")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise fsp.ProbeRefused(f"--rendered unusable: {error}") from error

    def refuse(checks: list[fsp.Gate]) -> fsp.ProbeRefused:
        return fsp.ProbeRefused(
            "pre-flight failed: " + "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok)
        )

    checks, approved = fsp.gates(args, packet_digest=digest, now=now)
    if approved is None:
        raise refuse(checks)
    lock = fsp._execution_lock(args.jobs_dir)  # pyright: ignore[reportPrivateUsage]
    try:
        checks, locked = fsp.gates(args, packet_digest=digest, now=now, locked=True)
        if locked is None or locked != approved:
            raise refuse(checks) if locked is None else fsp.ProbeRefused("approval record changed")
        record, approval_bytes = locked.record, locked.data
        started = now or datetime.now(UTC)
        evidence = fsp.next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        evidence.mkdir(parents=True, mode=0o700)
        (evidence / "probe-approval.json").write_bytes(approval_bytes)  # uses the permission
        live_smoke.dump(evidence / "preflight.json", {"checks": [asdict(c) for c in checks]})
        ledger_dir = args.jobs_dir / f"probe-{args.probe_permission}"
        ledger_dir.mkdir(mode=0o700)
        price_in = float(record["price_input_per_mtok"])
        price_out = float(record["price_output_per_mtok"])
        ledger = fsp.ProbeLedger(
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
            jobs_dir=args.jobs_dir,
            ends_at=started + timedelta(seconds=args.deadline_seconds),
            clock=(lambda: now) if now is not None else (lambda: datetime.now(UTC)),
        )
        key = (read_key or fsp._read_key)(args.config)  # pyright: ignore[reportPrivateUsage]

        done: list[ArmResult] = []
        stops: dict[str, str] = {}

        async def both(api_key: str) -> None:
            async with httpx.AsyncClient(
                follow_redirects=False,
                timeout=httpx.Timeout(fsp.CALL_TIMEOUT.total_seconds(), connect=30.0),
            ) as client:
                sender: Send = (
                    network_sender(client) if transport is None else transport.handle_async_request
                )
                for arm in PAID_ORDER:
                    current[0] = arm
                    unrendered = [
                        r.arm
                        for r in done
                        if (r.drive.stop or "").startswith(RequestNotRendered.__name__)
                    ]
                    if unrendered:  # render and paid differ: spend nothing more
                        stops[arm] = (
                            f"not run: arm {unrendered[0]} sent a request unlike the render"
                        )
                        continue
                    try:
                        done.append(
                            await _arm(
                                arm,
                                states[arm],
                                evidence / "work",
                                network=transport,
                                sender=sender,
                                render=False,
                                api_key=api_key,
                                guard=ledger,
                                pins=pins[arm],
                                usage_journal=ledger_dir / "model-usage-live.jsonl",
                            )
                        )
                    except Exception as error:  # recorded per arm, never hidden
                        stops[arm] = f"{type(error).__name__}: {error}"

        current = [""]
        try:
            asyncio.run(asyncio.wait_for(both(key), timeout=args.deadline_seconds))
        except TimeoutError:
            stops[current[0] or "probe"] = "TimeoutError: deadline (the ledger is authoritative)"
            later = PAID_ORDER[PAID_ORDER.index(current[0]) + 1 :] if current[0] else PAID_ORDER
            for arm in later:
                stops.setdefault(arm, "not run: deadline")
        except Exception as error:  # outside any arm: still recorded, summary still written
            stops["probe"] = f"{type(error).__name__}: {error}"
        finally:
            key = ""
            for result in done:
                sent_dir = evidence / "sent" / f"arm-{result.arm.lower()}"
                sent_dir.mkdir(parents=True, mode=0o700)
                for index, item in enumerate(result.drive.sent, start=1):
                    (sent_dir / f"{index:02d}-{item.task}.json").write_bytes(item.body)
        total, _ = live_smoke.ledger_total(args.jobs_dir)
        summary = {
            "mode": "paid-probe",
            "job": args.job.name,
            "probe_permission": args.probe_permission,
            "owner_card_id": record["owner_card_id"],
            "approval_sha256": hashlib.sha256(approval_bytes).hexdigest(),
            "method_set": fsp.METHOD_SET,
            "batch_recovery": batch_recovery(),
            "arms": {r.arm: _summary(r) for r in done},
            "stops": stops,
            "pinned_requests": {arm: sorted(p) for arm, p in pins.items()},
            "spend": live_smoke.running_spend(
                ledger_dir, price_in=price_in, price_out=price_out, worst_call=ledger.worst_call
            ),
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


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True, help="the job folder (read only)")
    parser.add_argument("--expect-packet-digest", required=True)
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
    parser.add_argument("--rendered", type=Path, help="render.json of this job (paid mode)")
    parser.add_argument("--probe-permission")
    parser.add_argument(
        "--assumed-input-tokens-per-call", type=int, default=fsp.DEFAULT_ASSUMED_INPUT_TOKENS
    )
    parser.add_argument("--deadline-seconds", type=int, default=live_smoke.MIN_DEADLINE_SECONDS)
    parser.add_argument("--overall-cap", type=int, default=live_smoke.OVERALL_CALL_CAP)
    parser.add_argument(
        "--batch-recovery",
        choices=BATCH_RECOVERIES,
        default="named-rule-v1",
        help="patch-v1 runs Arm B's attempt 2 as an ADR-087 patch attempt",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", action="store_true")
    mode.add_argument("--i-approve-paid-probe", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    try:
        set_batch_recovery(args.batch_recovery)
        if args.render:
            if args.out is None:
                print("REFUSED: --render needs --out")
                return 2
            print(json.dumps(render(args.job, args.expect_packet_digest, args.out), indent=2))
            return 0
        summary = paid(args)
        print(json.dumps(summary, indent=2))
        failed = summary["stops"] or any(a["stop"] for a in summary["arms"].values())
        return 1 if failed else 0
    except (JobRefused, fsp.ProbeRefused) as error:
        print(f"REFUSED: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
