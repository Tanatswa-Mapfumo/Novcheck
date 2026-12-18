"""Final-stage probe on a real job's saved Phase 7 packet (run 15 first), in two arms.

    python scripts/job_final_stage_probe.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --render --out <dir>
    python scripts/job_final_stage_probe.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --i-approve-paid-probe \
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

Arm A runs first, then Arm B, under one probe permission and one ledger: the cap stays
at most 6 calls and 0.60 dollars, and every gate of ``final_stage_probe.py`` applies (the
owner's approval record, one use only, the kit's execution lock, off-peak, the spend
stop before every call). The credential is read only after every gate passes, through the
live kit's settings reader; render mode never reads it and sends nothing.

``--render`` answers every request in process: Arm A's first requests with the saved
first answers; Arm B's attempt-2 requests with the saved answer whose refused passage IDs
are removed (the repair the named note asks for), so both roles' attempt 2 are rendered.
It prints the request digests an approval record and the paid run must reproduce.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import copy
import fcntl
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import final_stage_probe as fsp  # noqa: E402
from scripts import live_smoke  # noqa: E402

ARMS = ("A", "B")
ARM_CALL_LIMIT = {"A": 4, "B": 2}  # paid calls each arm may need (6 in all)
TASKS = ("phase7_batch_prosecution", "phase7_batch_defense")


class JobRefused(RuntimeError):
    """The job folder is not a usable saved Phase 7 packet; nothing was sent."""


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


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
        with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as db:
            # Sealed contexts with no parent (a job seals one; research re-seals children).
            contexts = list(
                db.execute(
                    "select context_id, assessment_id from phase7_assessment_contexts "
                    "where parent_context_id is null"
                )
            )
        if len(contexts) != 1:
            raise JobRefused("job graph must hold exactly one root Phase 7 context")
        ((context_id, assessment_id),) = contexts
        answers: dict[str, str] = {}
        for row in _rows(job / "model-results.jsonl"):
            task = row.get("task")
            if task in TASKS and task not in answers:
                value = row["result"]
                parsed = ast.literal_eval(value) if isinstance(value, str) else value
                answers[task] = json.dumps(
                    parsed["data"], ensure_ascii=False, separators=(",", ":")
                )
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
            sqlite3.connect(f"file:{source}?mode=ro", uri=True) as original,
            sqlite3.connect(database) as copy_,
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


@dataclass
class OfflineFirst(httpx.AsyncBaseTransport):
    """Arm B: each role's first request is answered from the saved answer and never
    leaves the process. Later requests go to ``inner`` (the network in paid mode), or
    in render mode are answered with the repaired saved answer."""

    state: JobState
    inner: httpx.AsyncBaseTransport | None
    allowed: dict[str, frozenset[str]] | None = None  # render mode only
    seen: dict[str, int] = field(default_factory=dict[str, int])

    def is_offline(self, request: httpx.Request) -> bool:
        """True for a role's first request (decided before ``handle`` counts it)."""
        return self.seen.get(fsp.task_of(json.loads(request.content)), 0) == 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != fsp.ENDPOINT or request.method != "POST":
            raise fsp.RenderStop(f"probe refuses {request.url}")
        task = fsp.task_of(json.loads(request.content))
        if task not in TASKS:
            raise fsp.RenderStop("arm B sends only first-pass batch requests")
        count = self.seen.get(task, 0) + 1
        self.seen[task] = count
        if count == 1:
            return _stream(self.state.v4_answer(task))
        if count > 2:
            raise fsp.RenderStop("arm B permits one attempt 2 per role")
        if self.inner is not None:
            return await self.inner.handle_async_request(request)
        if self.allowed is None:
            raise fsp.RenderStop("render arm B needs the packet's allowed passages")
        return _stream(repaired(self.state.v4_answer(task), self.allowed))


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


async def _arm(
    arm: str,
    state: JobState,
    workdir: Path,
    *,
    network: httpx.AsyncBaseTransport | None,
    render: bool,
    api_key: str,
    guard: Any = None,
    usage_journal: Path | None = None,
) -> ArmResult:
    offline: list[str] = []
    if arm == "A":
        transport: httpx.AsyncBaseTransport | None = (
            fsp.RenderTransport(state) if render else network  # pyright: ignore[reportArgumentType]
        )
        arm_guard = guard
    else:
        allowed = _allowed_by_comparison(_packet(state, workdir)) if render else None
        hybrid = OfflineFirst(
            state,
            None if render else (network or httpx.AsyncHTTPTransport()),
            allowed,
        )
        transport = hybrid

        def arm_guard(request: httpx.Request) -> Any:
            if hybrid.is_offline(request):
                offline.append(fsp.task_of(json.loads(request.content)))
                return None  # answered in process: no ledger row, no spend
            return None if guard is None else guard(request)

    result = await fsp.drive(
        state,  # pyright: ignore[reportArgumentType]
        workdir / f"arm-{arm.lower()}",
        transport=transport,
        api_key=api_key,
        call_limit=ARM_CALL_LIMIT[arm] + (2 if arm == "B" else 0),
        guard=arm_guard,
        usage_journal=usage_journal,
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
            _arm(arm, state, out / "work", network=None, render=True, api_key=fsp.PLACEHOLDER_KEY)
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
        "arms": arms,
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

        async def both(api_key: str) -> list[ArmResult]:
            done: list[ArmResult] = []
            for arm in ARMS:
                done.append(
                    await _arm(
                        arm,
                        states[arm],
                        evidence / "work",
                        network=transport,
                        render=False,
                        api_key=api_key,
                        guard=ledger,
                        usage_journal=ledger_dir / "model-usage-live.jsonl",
                    )
                )
            return done

        stop = None
        try:
            results = asyncio.run(asyncio.wait_for(both(key), timeout=args.deadline_seconds))
        except TimeoutError:
            results, stop = [], "TimeoutError: deadline"
        del key
        for result in results:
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
            "arms": {r.arm: _summary(r) for r in results},
            "stop": stop,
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
    parser.add_argument("--probe-permission")
    parser.add_argument(
        "--assumed-input-tokens-per-call", type=int, default=fsp.DEFAULT_ASSUMED_INPUT_TOKENS
    )
    parser.add_argument("--deadline-seconds", type=int, default=live_smoke.MIN_DEADLINE_SECONDS)
    parser.add_argument("--overall-cap", type=int, default=live_smoke.OVERALL_CALL_CAP)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", action="store_true")
    mode.add_argument("--i-approve-paid-probe", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    try:
        if args.render:
            if args.out is None:
                print("REFUSED: --render needs --out")
                return 2
            print(json.dumps(render(args.job, args.expect_packet_digest, args.out), indent=2))
            return 0
        print(json.dumps(paid(args), indent=2))
        return 0
    except (JobRefused, fsp.ProbeRefused) as error:
        print(f"REFUSED: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
