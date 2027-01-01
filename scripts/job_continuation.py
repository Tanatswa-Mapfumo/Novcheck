"""Continue a real job's saved store from Phase 7 to an accepted report (run 15 first).

    python scripts/job_continuation.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --render --out <dir>
    python scripts/job_continuation.py --job <jobs>/<job id> \
        --expect-packet-digest <digest> --i-approve-paid-continuation \
        --rendered <dir>/render.json --approval-record <record.json> --probe-permission <id>

Tooling only: no product code changes. The job folder is only read. Its evidence graph
is copied with SQLite's online backup into a fresh work directory (every Phase 1 to 7
row kept), with the wire journal's rows before the failed run's Phase 7 reservations.
A NEW Phase 7 run is opened beside the job's failed one, with a fixed attempt token, so
nothing is deleted and Phases 1 to 6 are not repeated.

The continuation is the production composition of the reference profile from the
sealed Phase 7 context on (``web.assessment._run_with_clients`` and
``application.vertical_slice``): batched first passes, rebuttals, judges, gates and
freezing (``application.phase7``), the zero-call report (p8-bundle-v3, p8-fallback-v2,
SHORT, 0 report calls) and its exports, including the reader report. It uses the same
runner metadata, step re-ask journal, execution budget check and audited model results
as a live job; ``tests/unit/web/test_job_continuation.py`` checks its requests against
a recorded full workflow byte for byte.

``--render`` sends nothing: each role's first request is answered in process with the
job's saved first answer, minus any passage ID the role rule refuses under its
comparison (the repair ADR-080's note asks for). The first request that depends on a
model answer (a rebuttal or judge) is recorded and the render stops there, or the render
runs to a report if no further call is needed. It writes ``render.json``.

Paid mode needs ``--rendered`` of the same job and packet, and refuses before sending
any first-pass request whose body differs from the render. Every gate of
``final_stage_probe.py`` applies with this tool's own record kind (job-continuation-v1)
and hard caps (at most 24 calls and 2.00 dollars): the owner's approval record, one use
only, the kit's execution lock, off-peak only, the ledger rows and the spend stop before
every call. The credential is read only after every gate passes. A failure is recorded
as the summary's stop; the summary and every sent body are written in every case, and
the exit status is 1 if the continuation stopped.

``--batch-recovery patch-v1`` (ADR-087) runs the continuation under the patch selector:
a first pass refused by the role passage rule gets a patch attempt 2 (only the corrected
passage_ids lists). The first-pass request bytes and pins are the same under either
selector; render and paid run must use the same one.

``--reuse-session <evidence dir>`` (ADR-096) carries on from a stopped paid
continuation: every request it sent and has a saved answer for (accepted or refused) is
answered in process when this run builds the identical request, so the run walks forward
to the earlier stop and pays only from there; render and paid run walk the same requests.

``--reuse-first-passes <evidence dir>`` (ADR-093) answers both first passes from an
earlier paid continuation of the same job and packet, whose first passes were both
accepted at attempt 1: its saved answers, used only when this run's first-pass request is
byte for byte the earlier session's sent request. Those two requests are never sent: no
ledger row, no live usage row, 0 calls; the render, the paid summary and the reader
report say so (the reader report's section G). Render and paid run must reuse the same
session.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import final_stage_probe as fsp  # noqa: E402
from scripts import job_final_stage_probe as jfsp  # noqa: E402
from scripts import live_smoke  # noqa: E402

KIND = "job-continuation-v1"
HARD_CALL_CAP = 24  # sized at 16 to 22 calls for run 15 (18 Dec 2026)
HARD_MAX_SPEND_USD = 2.00  # sized at 1.2 to 1.7 dollars for run 15 (18 Dec 2026)
LIMITS = fsp.ApprovalLimits(KIND, HARD_CALL_CAP, HARD_MAX_SPEND_USD)
ATTEMPT_TOKEN = "job-continuation-v1"
FIRST_PASS_TASKS = jfsp.TASKS
# The reference profile's report request (web.assessment, live smoke MAX_REPORT_CALLS 0).
REPORT_DETAIL = "SHORT"
REPORT_CALLS = 0
REPORT_REPAIRS = 2
BUNDLE_VERSION = "p8-bundle-v3"
FALLBACK_VERSION = "p8-fallback-v2"
PROFILE = "private-alpha-reference-batch-v1"


class ContinuationRefused(RuntimeError):
    """Nothing was sent: the job, the render or a gate refused the continuation."""


class RequestNotRendered(RuntimeError):
    """A first-pass request differs from the rendered one; it was not sent."""


BATCH_RECOVERIES = ("named-rule-v1", "patch-v1")
# ADR-087: the batch recovery selector of this process's runs (set once by main()). Under
# patch-v1 a first pass rejected by the role passage rule gets a patch attempt 2.
BATCH_RECOVERY = ["patch-v1"]
# A render without a "batch_recovery" key was made before ADR-087 added it, when every
# render used named-rule-v1. Reading it so is fail-safe: under patch-v1 such a render is
# refused ("another batch recovery selector") and must be made again (Mac review, 19 Dec).
LEGACY_RENDER_BATCH_RECOVERY = "named-rule-v1"


def set_batch_recovery(value: str) -> None:
    if value not in BATCH_RECOVERIES:
        raise ContinuationRefused("unknown batch recovery selector")
    BATCH_RECOVERY[0] = value


def first_answers(path: Path) -> dict[str, str]:
    """Each role's first saved answer, as the exact raw text the model returned. Render
    only: it needs no version check of its own, since a render is complete only when the
    production path accepts both answers (``render_complete``)."""
    answers: dict[str, str] = {}
    try:
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            row: Any = json.loads(line)
            task = cast(dict[str, Any], row).get("task") if isinstance(row, dict) else None
            if task not in FIRST_PASS_TASKS or task in answers:
                continue
            value: Any = cast(dict[str, Any], row)["result"]
            result: Any = ast.literal_eval(value) if isinstance(value, str) else value
            raw: Any = cast(dict[str, Any], result)["raw_text"]
            if not isinstance(raw, str):
                raise TypeError("raw_text")
            answers[str(task)] = raw
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, RecursionError) as error:
        raise ContinuationRefused(
            f"saved model results unreadable: {type(error).__name__}"
        ) from error
    return answers


@dataclass
class Reuse:
    """ADR-093: an earlier paid continuation's accepted first passes, for reuse."""

    source: Path
    started_at: str
    bodies: dict[str, bytes]
    answers: dict[str, str]
    # canonical request hashes answered in process (the live usage journal skips them)
    offline_hashes: set[str] = field(default_factory=set[str])

    @classmethod
    def load(cls, source: Path, job: Job) -> Reuse:
        try:
            summary: Any = json.loads((source / "summary.json").read_text())
            sent = sorted(p for p in (source / "sent").glob("*.json") if not p.name.startswith("."))
            bodies: dict[str, bytes] = {}
            for path in sent:
                body = path.read_bytes()
                task = fsp.task_of(json.loads(body))
                if task in FIRST_PASS_TASKS and task not in bodies:
                    bodies[task] = body
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ContinuationRefused(
                f"reused session unreadable: {type(error).__name__}"
            ) from error
        if not isinstance(summary, dict):
            raise ContinuationRefused("reused session summary unreadable")
        record = cast(dict[str, Any], summary)
        outcomes: Any = record.get("first_pass_outcomes")
        if (
            record.get("mode") != "paid-continuation"
            or record.get("kind") != KIND
            or record.get("job") != job.path.name
            or record.get("packet_digest") != job.packet_digest
        ):
            raise ContinuationRefused("reused session is of another job, packet or kind")
        # Both first passes accepted at attempt 1: exactly one outcome per role, both
        # ACCEPTED, so each role's first saved answer is the accepted one.
        if (
            not isinstance(outcomes, list)
            or len(cast(list[Any], outcomes)) != len(FIRST_PASS_TASKS)
            or any(
                not isinstance(o, dict) or cast(dict[str, Any], o).get("status") != "ACCEPTED"
                for o in cast(list[Any], outcomes)
            )
        ):
            raise ContinuationRefused("reused session's first passes were not both accepted")
        if record.get("first_passes") is not None or record.get("reused_session") is not None:
            raise ContinuationRefused(
                "reused session itself reused first passes; name the original"
            )
        if not isinstance(record.get("started_at"), str):
            raise ContinuationRefused("reused session summary has no start time")
        if set(bodies) != set(FIRST_PASS_TASKS):
            raise ContinuationRefused("reused session has no sent first-pass request per role")
        answers = first_answers(source / "work" / "model-results.jsonl")
        if set(answers) != set(FIRST_PASS_TASKS):
            raise ContinuationRefused("reused session has no saved first answer per role")
        started = record.get("started_at")
        return cls(source, str(started), bodies, answers)

    def in_process_limit(self) -> int:
        return len(FIRST_PASS_TASKS)

    def request_pins(self) -> dict[str, str]:
        return {t: hashlib.sha256(b).hexdigest() for t, b in sorted(self.bodies.items())}

    def answer_pins(self) -> dict[str, str]:
        return {t: hashlib.sha256(a.encode()).hexdigest() for t, a in sorted(self.answers.items())}

    def describe(self) -> dict[str, Any]:
        """What the render, the paid summary and the reader report state."""
        return {
            "reused": True,
            "source": self.source.name,
            "source_started_at": self.started_at,
            "request_sha256": self.request_pins(),
            "answer_sha256": self.answer_pins(),
            "calls": 0,
        }

    def answer(self, request: httpx.Request) -> httpx.Response:
        """The saved answer for a first-pass request identical to the earlier one."""
        task = fsp.task_of(json.loads(request.content))
        if request.content != self.bodies[task]:
            raise RequestNotRendered(f"{task} request differs from the reused session's")
        from novelty_harness.runtime.tracing.hashing import canonical_hash

        self.offline_hashes.add(canonical_hash(json.loads(request.content)))
        return jfsp._stream(self.answers[task])  # pyright: ignore[reportPrivateUsage]

    def notice(self) -> Any:
        from novelty_harness.reporting.reused_first_pass_notice import ReusedFirstPassNotice

        return ReusedFirstPassNotice(
            source=self.source.name,
            source_started_at=self.started_at,
            requests=tuple(self.request_pins().items()),
            answers=tuple(self.answer_pins().items()),
        )


@dataclass
class ReuseFirstPasses(httpx.AsyncBaseTransport):
    """Paid mode: each role's first request is answered from the reused session (never
    sent); every other request goes to ``inner``."""

    reuse: Reuse
    inner: httpx.AsyncBaseTransport
    answered: set[str] = field(default_factory=set[str])

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        task = fsp.task_of(json.loads(request.content))
        if task in FIRST_PASS_TASKS and task not in self.answered:
            self.answered.add(task)
            return self.reuse.answer(request)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


def saved_answers_by_request(path: Path) -> dict[str, str]:
    """ADR-096: every saved model answer, keyed by the canonical hash of its request
    (``call.request_hash``), as the exact raw text the model returned. A request hash
    with two different answers is refused (the saved session is ambiguous)."""
    answers: dict[str, str] = {}
    try:
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            row: Any = json.loads(line)
            value: Any = cast(dict[str, Any], row)["result"]
            result: Any = ast.literal_eval(value) if isinstance(value, str) else value
            raw: Any = cast(dict[str, Any], result)["raw_text"]
            call: Any = cast(dict[str, Any], result)["call"]
            request_hash: Any = cast(dict[str, Any], call)["request_hash"]
            if not isinstance(request_hash, str):
                raise TypeError("request_hash")
            # A failed call (transport failure, timeout, unreadable answer) has no answer:
            # its request stays unanswered and becomes a call of the carried-on run.
            if raw is None or cast(dict[str, Any], call).get("status") == "FAILURE":
                continue
            if not isinstance(raw, str):
                raise TypeError("raw_text")
            if answers.setdefault(request_hash, raw) != raw:
                raise ContinuationRefused("saved session has two answers for one request")
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, RecursionError) as error:
        raise ContinuationRefused(
            f"saved model results unreadable: {type(error).__name__}"
        ) from error
    return answers


@dataclass
class SessionReuse:
    """ADR-096: every answer an earlier paid continuation of this job received, accepted
    or refused, for reuse. A request is answered in process only when its canonical hash
    and its bytes equal a request the earlier session sent and has a saved answer for;
    the run then walks forward exactly as before up to the earlier stop, and every later
    request goes to the model. The render records the walk; the paid run must walk the
    same requests (``check``) before any call."""

    source: Path
    started_at: str
    bodies: dict[str, bytes]  # canonical request hash -> sent body
    answers: dict[str, str]  # canonical request hash -> raw answer text
    offline_hashes: set[str] = field(default_factory=set[str])
    consumed: list[str] = field(default_factory=list[str])  # body sha256, in order
    walked: Counter[str] | None = None  # paid mode: the render's walk (body sha256, uses)
    stops: frozenset[str] = frozenset()  # paid mode: the render's unanswered requests
    reserved: Counter[str] = field(default_factory=Counter[str])  # paid: walk uses taken

    @classmethod
    def load(cls, source: Path, job: Job) -> SessionReuse:
        from novelty_harness.runtime.tracing.hashing import canonical_hash

        try:
            summary: Any = json.loads((source / "summary.json").read_text())
            bodies: dict[str, bytes] = {}
            for path in sorted(
                p for p in (source / "sent").glob("*.json") if not p.name.startswith(".")
            ):
                body = path.read_bytes()
                digest = canonical_hash(json.loads(body))
                if bodies.setdefault(digest, body) != body:
                    raise ContinuationRefused("saved session sent one request twice, changed")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ContinuationRefused(
                f"reused session unreadable: {type(error).__name__}"
            ) from error
        if not isinstance(summary, dict):
            raise ContinuationRefused("reused session summary unreadable")
        record = cast(dict[str, Any], summary)
        if (
            record.get("mode") != "paid-continuation"
            or record.get("kind") != KIND
            or record.get("job") != job.path.name
            or record.get("packet_digest") != job.packet_digest
        ):
            raise ContinuationRefused("reused session is of another job, packet or kind")
        if not isinstance(record.get("started_at"), str):
            raise ContinuationRefused("reused session summary has no start time")
        saved = saved_answers_by_request(source / "work" / "model-results.jsonl")
        pairs = {h: b for h, b in bodies.items() if h in saved}
        tasks = {fsp.task_of(json.loads(b)) for b in pairs.values()}
        if not set(FIRST_PASS_TASKS) <= tasks:
            raise ContinuationRefused("reused session has no saved first answer per role")
        return cls(source, str(record["started_at"]), pairs, {h: saved[h] for h in pairs})

    def in_process_limit(self) -> int:
        """In-process answers allowed on top of the call cap: the rendered walk in paid
        mode, every saved request in a render."""
        return len(self.bodies) if self.walked is None else sum(self.walked.values())

    def _match(self, request: httpx.Request) -> str | None:
        from novelty_harness.runtime.tracing.hashing import canonical_hash

        digest = canonical_hash(json.loads(request.content))
        if digest not in self.bodies:
            return None
        if request.content != self.bodies[digest]:
            raise RequestNotRendered("request matches a saved request's hash, not its bytes")
        return digest

    def matches(self, request: httpx.Request) -> bool:
        return self._match(request) is not None

    def answer(self, request: httpx.Request) -> httpx.Response:
        digest = self._match(request)
        if digest is None:
            raise RequestNotRendered("request has no saved answer in the reused session")
        self.offline_hashes.add(digest)
        self.consumed.append(hashlib.sha256(request.content).hexdigest())
        return jfsp._stream(self.answers[digest])  # pyright: ignore[reportPrivateUsage]

    def check(self, request: httpx.Request) -> bool:
        """Paid mode, before the wire hook: True if answered in process (not a call).
        A saved request outside the render's walk, or a call before the walk is done
        that the render did not also stop at, is refused before anything is sent."""
        sha = hashlib.sha256(request.content).hexdigest()
        walked = self.walked if self.walked is not None else Counter[str]()
        if self.matches(request):
            # Reserved here, before the request goes on: two requests in flight together
            # (the rebuttals) cannot both take one walk use.
            if self.reserved[sha] >= walked[sha]:
                raise RequestNotRendered("a saved request outside the rendered walk")
            self.reserved[sha] += 1
            return True
        if self.reserved != walked and sha not in self.stops:
            raise RequestNotRendered("a call before the rendered walk is done")
        return False

    def request_pins(self) -> dict[str, str]:
        pins: dict[str, str] = {}
        for body in self.bodies.values():
            task = fsp.task_of(json.loads(body))
            if task in FIRST_PASS_TASKS:
                pins.setdefault(task, hashlib.sha256(body).hexdigest())
        return dict(sorted(pins.items()))

    def describe(self) -> dict[str, Any]:
        """What the render, the paid summary and the reader report state."""
        return {
            "reused": True,
            "scope": "session",
            "source": self.source.name,
            "source_started_at": self.started_at,
            "saved_requests": len(self.bodies),
            "saved_sha256": sorted(hashlib.sha256(b).hexdigest() for b in self.bodies.values()),
            "answer_sha256": sorted(
                hashlib.sha256(a.encode()).hexdigest() for a in self.answers.values()
            ),
            "calls": 0,
        }

    def walk(self, result: Continued) -> list[dict[str, str]]:
        """The requests of ``result`` answered in process, in order."""
        consumed = set(self.consumed)
        rows: list[dict[str, str]] = []
        for sent in result.sent:
            if sent.body_sha256 in consumed:
                digest = next(
                    h
                    for h, b in self.bodies.items()
                    if hashlib.sha256(b).hexdigest() == sent.body_sha256
                )
                rows.append(
                    {
                        "task": sent.task,
                        "request_sha256": sent.body_sha256,
                        "answer_sha256": hashlib.sha256(self.answers[digest].encode()).hexdigest(),
                    }
                )
        return rows

    def notice(self, walk: Sequence[dict[str, str]] = ()) -> Any:
        from novelty_harness.reporting.reused_first_pass_notice import ReusedFirstPassNotice

        labels = [f"{i:02d}-{row['task']}" for i, row in enumerate(walk, start=1)]
        return ReusedFirstPassNotice(
            source=self.source.name,
            source_started_at=self.started_at,
            requests=tuple(zip(labels, (r["request_sha256"] for r in walk), strict=True)),
            answers=tuple(zip(labels, (r["answer_sha256"] for r in walk), strict=True)),
            scope="session",
        )


@dataclass
class ReuseSession(httpx.AsyncBaseTransport):
    """Paid mode (ADR-096): a request with a saved answer is answered in process (never
    sent); every other request goes to ``inner``."""

    reuse: SessionReuse
    inner: httpx.AsyncBaseTransport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.reuse.matches(request):
            return self.reuse.answer(request)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


AnyReuse = Reuse | SessionReuse


class _SkipReused:
    """The live usage journal without the rows of requests answered in process."""

    def __init__(self, journal: Callable[[Any], None], reuse: AnyReuse) -> None:
        self.journal, self.reuse = journal, reuse

    def __call__(self, observation: Any) -> None:
        if observation.request_hash not in self.reuse.offline_hashes:
            self.journal(observation)


PROXY_VARIABLES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")


def network_transport() -> httpx.AsyncBaseTransport:
    """The real network under the reuse wrapper. Paid reuse is refused when any proxy
    variable is set (``refuse_proxied_reuse``), so a direct transport is what httpx's
    default client would use too."""
    return httpx.AsyncHTTPTransport()


def refuse_proxied_reuse() -> None:
    if any(os.environ.get(v) or os.environ.get(v.lower()) for v in PROXY_VARIABLES):
        raise ContinuationRefused("first-pass reuse is not supported behind a proxy variable")


def reused_indexes(result: Continued, reuse: AnyReuse | None) -> set[int]:
    """Positions in ``result.sent`` answered in process (each role's first request, or
    under ADR-096 every request the saved session answered)."""
    if reuse is None:
        return set()
    if isinstance(reuse, SessionReuse):
        consumed = set(reuse.consumed)
        return {i for i, s in enumerate(result.sent) if s.body_sha256 in consumed}
    seen: set[str] = set()
    indexes: set[int] = set()
    for index, item in enumerate(result.sent):
        if item.task in FIRST_PASS_TASKS and item.task not in seen:
            seen.add(item.task)
            indexes.add(index)
    return indexes


@dataclass(frozen=True)
class Job:
    """A real job folder: its single saved graph and root Phase 7 context, the idea text
    and per-run settings the reader report needs, and its saved first answers."""

    path: Path
    asm_dir: Path
    context_id: str
    assessment_id: str
    packet_digest: str
    idea_text: str
    settings: dict[str, Any]
    answers: dict[str, str]

    @classmethod
    def load(cls, job: Path, *, expect_packet_digest: str, need_answers: bool) -> Job:
        runs = sorted((job / "runs").glob("asm_*")) if (job / "runs").is_dir() else []
        if len(runs) != 1 or not (runs[0] / "phase5" / "evidence_graph.sqlite3").is_file():
            raise ContinuationRefused("job folder has no single saved evidence graph")
        source = runs[0] / "phase5" / "evidence_graph.sqlite3"
        try:
            with contextlib.closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as db:
                contexts = list(
                    db.execute(
                        "select context_id, assessment_id from phase7_assessment_contexts "
                        "where parent_context_id is null"
                    )
                )
            request: Any = json.loads((job / "request.json").read_text())
            settings_path = job / "run-settings.json"
            settings: Any = json.loads(settings_path.read_text()) if settings_path.exists() else {}
        except (OSError, ValueError, sqlite3.Error) as error:
            raise ContinuationRefused(f"job folder unreadable: {type(error).__name__}") from error
        if len(contexts) != 1:
            raise ContinuationRefused("job graph must hold exactly one root Phase 7 context")
        other_model = live_smoke.other_model_refusal(job)  # ADR-136
        if other_model is not None:
            raise ContinuationRefused(other_model)
        if not isinstance(request, dict) or not isinstance(
            cast(dict[str, Any], request).get("idea"), str
        ):
            raise ContinuationRefused("job request has no idea text")
        if not isinstance(settings, dict):
            raise ContinuationRefused("job run settings unreadable")
        ((context_id, assessment_id),) = contexts
        answers: dict[str, str] = {}
        if need_answers:
            answers = first_answers(job / "model-results.jsonl")
            if set(answers) != set(FIRST_PASS_TASKS):
                raise ContinuationRefused("job has no saved first answer for both roles")
        return cls(
            job,
            runs[0],
            str(context_id),
            str(assessment_id),
            expect_packet_digest,
            str(cast(dict[str, Any], request)["idea"]),
            cast(dict[str, Any], settings),
            answers,
        )

    def restore(self, workdir: Path) -> tuple[Path, Path]:
        """The loader's restore: a backup copy of the graph and the journal prefix."""
        state = jfsp.JobState(self.path, {}, {})
        return state.restore(workdir)


@dataclass
class Continued:
    packet_digest: str = ""
    run_id: str = ""
    sent: list[fsp.Sent] = field(default_factory=list[fsp.Sent])
    stop: str | None = None
    adjudication_id: str | None = None
    report_id: str | None = None
    outputs: dict[str, str] = field(default_factory=dict[str, str])
    first_pass_outcomes: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    report_owed: bool = False


# Refusals whose messages are this tool's own fixed text (IDs, task names, caps).
_OWN_TEXT: tuple[type[BaseException], ...] = (
    ContinuationRefused,
    RequestNotRendered,
    fsp.RenderStop,
    fsp.ProbeCallCap,
    fsp.ProbeSpendStop,
    fsp.ProbeRefused,
)


def stop_text(error: BaseException, detail: Path | None = None) -> str:
    """The summary's stop: the exception types of the chain, and the message only for
    this tool's own refusals. Other messages can quote the idea or model text (as the
    web job, which logs only the type), so the full text goes to ``detail`` in the work
    directory only."""
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain and len(chain) < 8:
        chain.append(current)
        # ``raise ... from None`` hides its context on purpose (the settings reader does
        # so to never surface input values): a suppressed context is not followed.
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    own = next((e for e in chain if isinstance(e, _OWN_TEXT)), None)
    if detail is not None:
        with contextlib.suppress(OSError):
            detail.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(
                detail, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600
            )
            with os.fdopen(descriptor, "a") as stream:
                stream.write("".join(f"{type(e).__name__}: {e}\n" for e in chain))
    names = " <- ".join(type(e).__name__ for e in chain)
    return names if own is None else f"{names} | {type(own).__name__}: {own}"


class _Trace:
    """Stage names only (no event data, which can quote the idea), as the web sink."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def emit(self, event: Any) -> None:
        with self.path.open("a") as stream:
            stream.write(json.dumps({"stage": str(event.stage.value)}) + "\n")


async def continue_job(
    job: Job,
    workdir: Path,
    *,
    transport: httpx.AsyncBaseTransport | None,
    api_key: str,
    call_limit: int,
    guard: Callable[[httpx.Request], Any] | None = None,
    usage_journal: Path | None = None,
    result: Continued | None = None,
    reuse: AnyReuse | None = None,
    stop_after_freeze: bool = False,
) -> Continued:
    """Phase 7 to an exported report on a copy of the job's store. ``transport`` None is
    the real network (paid mode only). ``result`` is filled as the work proceeds, so a
    caller that cuts the work at its deadline still has every sent body."""
    from novelty_harness.adjudication.judge_no_decision import JUDGE_NO_DECISION_KEY, RECORD_NOTE
    from novelty_harness.adjudication.packet import build_adjudication_case
    from novelty_harness.adjudication.step_recovery import (
        PREVIOUS_ANSWER_KEY,
        PREVIOUS_ANSWER_SELECTOR,
        STEP_RECOVERY_KEY,
    )
    from novelty_harness.application import phase7
    from novelty_harness.application.phase7_model_adapter import (
        EvidenceJudgeModelAdapter,
        RebuttalModelAdapter,
    )
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from novelty_harness.ports.adjudication import Phase7Ports
    from novelty_harness.ports.models import LLMCallConfig
    from novelty_harness.providers.deepseek import TRANSPORT_RETRY_WAIT_SECONDS, DeepSeekProvider
    from novelty_harness.reporting.minimal import summarize_frozen_phase7
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from novelty_harness.runtime.semantic.reask import StepReask
    from novelty_harness.runtime.semantic.structured import SemanticRunner
    from novelty_harness.web import assessment
    from novelty_harness.web.assessment import (
        COMPACT_DISPLAY_VERSION,
        ROLE_PACKET_PROJECTION_KEY,
        ExecutionBudgetPlanRecorder,
        LiveUsageJournal,
        UnreadableAnswerJournal,
        WireBudget,
    )

    result = result if result is not None else Continued()
    database, journal = job.restore(workdir)
    prefix = sum(1 for line in journal.read_text().splitlines() if line.strip())
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        run = repository.begin_phase7_run(job.context_id, attempt_token=ATTEMPT_TOKEN)
        context = repository.load_phase7_context(
            run.assessment_id, context_id=run.assessment_context_id
        )
        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(run.assessment_id, snapshot_id=context.snapshot_id),
        )
        if packet.digest != job.packet_digest:
            raise ContinuationRefused("rebuilt packet differs from --expect-packet-digest")
        result.packet_digest, result.run_id = packet.digest, run.run_id
        # The production wire hook reserves each attempt; prefix + cap is its limit. Reused
        # first passes (ADR-093) pass the hook too but are not calls of this run's cap.
        in_process = 0 if reuse is None else reuse.in_process_limit()
        budget = WireBudget(journal, limit=prefix + call_limit + in_process, category="model")

        async def gate(request: httpx.Request) -> None:
            if guard is not None:
                guard(request)  # spend stop, call cap and ledger row, before the wire hook

        async def record(request: httpx.Request) -> None:  # after the wire hook reserved it
            body = request.content
            result.sent.append(
                fsp.Sent(fsp.task_of(json.loads(body)), hashlib.sha256(body).hexdigest(), body)
            )

        async with httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(fsp.CALL_TIMEOUT.total_seconds(), connect=30.0),
            event_hooks={"request": [gate, budget.before_request, record]},
        ) as client:
            provider = DeepSeekProvider(
                client,
                api_key=api_key,
                model=fsp.MODEL,
                max_calls=call_limit + in_process,
                max_output_tokens=fsp.MAX_OUTPUT_TOKENS,
                on_observation=None
                if usage_journal is None
                else LiveUsageJournal(usage_journal)
                if reuse is None
                else _SkipReused(LiveUsageJournal(usage_journal), reuse),
                on_unreadable=UnreadableAnswerJournal(workdir / "model-unreadable.jsonl"),
                # As web.assessment on the reference profile (ADR-085).
                transport_retry_wait_seconds=TRANSPORT_RETRY_WAIT_SECONDS,
            )
            audited = assessment._AuditedModelProvider(  # pyright: ignore[reportPrivateUsage]
                provider, workdir / "model-results.jsonl", journal_notes=True
            )

            runners: list[SemanticRunner] = []

            def runner(*, batch: bool = False, compact_role: bool = False) -> SemanticRunner:
                # As web.assessment's runner() on the reference profile.
                metadata: dict[str, Any] = {}
                if compact_role:
                    metadata[ROLE_PACKET_PROJECTION_KEY] = COMPACT_DISPLAY_VERSION
                    metadata[STEP_RECOVERY_KEY] = "patch-fields-v1"
                    # ADR-099: a judge answer refused after its retry is recorded.
                    metadata[JUDGE_NO_DECISION_KEY] = RECORD_NOTE
                    # A named whole retry shows attempt 1's answer (Proposed).
                    metadata[PREVIOUS_ANSWER_KEY] = PREVIOUS_ANSWER_SELECTOR
                if batch:
                    metadata["batch_packet_projection"] = COMPACT_DISPLAY_VERSION
                    metadata["batch_recovery_note"] = BATCH_RECOVERY[0]
                made = SemanticRunner(
                    audited,
                    config=LLMCallConfig(model=fsp.MODEL, temperature=0, metadata=metadata),
                )
                runners.append(made)
                return made

            step_reask = StepReask(workdir / "step-recoveries.jsonl")
            sink = _Trace(workdir / "trace-stages.jsonl")
            only_batch = assessment._BatchOnlyRolePort()  # pyright: ignore[reportPrivateUsage]
            ports = Phase7Ports(
                prosecutor=only_batch,  # pyright: ignore[reportArgumentType]
                defender=only_batch,  # pyright: ignore[reportArgumentType]
                prosecutor_rebuttal=RebuttalModelAdapter(
                    runner(compact_role=True), reask=step_reask
                ),
                defender_rebuttal=RebuttalModelAdapter(runner(compact_role=True), reask=step_reask),
                judge=EvidenceJudgeModelAdapter(runner(compact_role=True), reask=step_reask),
                target_roles={},
                trace_sink=sink,  # pyright: ignore[reportArgumentType]
                batch_roles_factory=assessment._ReferenceBatchRolesFactory(  # pyright: ignore[reportPrivateUsage]
                    lambda: runner(batch=True), budget, step_reask
                ),
                execution_budget=ExecutionBudgetPlanRecorder(workdir),
            )
            try:
                frozen = await phase7._run_phase7_attempt(  # pyright: ignore[reportPrivateUsage]
                    run.assessment_id,
                    context_id=run.assessment_context_id,
                    repository=repository,
                    ports=ports,
                    existing_run_id=run.run_id,
                )
                result.adjudication_id = frozen.adjudication_id
                summary = summarize_frozen_phase7(
                    assessment_id=run.assessment_id,
                    adjudication_id=frozen.adjudication_id,
                    repository=repository,
                )
                writer = RunArtifactWriter(workdir / "runs")
                writer.write_json(
                    run.assessment_id,
                    "phase7/frozen-export.json",
                    {
                        "authority": "repository_revalidation_required",
                        "frozen": frozen.model_dump(mode="json"),
                    },
                )
                writer.write_json(run.assessment_id, "assessment.json", summary)
                # As the web job: no report is claimed or exported after a denied call.
                if budget.exhausted or any(
                    o.outcome == "DEEPSEEK_CALL_BUDGET" for o in provider.observations
                ):
                    raise ContinuationRefused("a model call was denied by the call budget")
                if stop_after_freeze:
                    # ADR-094: the paid step ends here; the report is the separate,
                    # zero-call --report-only step on this frozen store.
                    result.report_owed = True
                else:
                    await compile_and_export(
                        job,
                        repository,
                        run.assessment_id,
                        frozen.adjudication_id,
                        workdir,
                        sink,
                        None
                        if reuse is None
                        else reuse.notice(reuse.walk(result))
                        if isinstance(reuse, SessionReuse)
                        else reuse.notice(),
                        result,
                    )
            except Exception as error:  # the continuation's own stop, recorded, never hidden
                result.stop = stop_text(error, workdir / "stop-detail.txt")
            finally:
                _closure(repository, result)
                _journals(workdir, runners, provider)
        return result
    finally:
        repository.close()


# ADR-135 (Proposed): --report-check-memo reuses pure report checks on identical input
# inside this one report step. Off by default; the output bytes are the same either way.
report_check_memo_on = False


async def compile_and_export(
    job: Job,
    repository: Any,
    assessment_id: Any,
    adjudication_id: str,
    workdir: Path,
    sink: Any,
    reused_notice: Any,
    result: Continued,
) -> None:
    """The report step, with the ADR-135 check memo open when --report-check-memo is given."""
    if not report_check_memo_on:
        await _compile_and_export(
            job, repository, assessment_id, adjudication_id, workdir, sink, reused_notice, result
        )
        return
    from novelty_harness.reporting.check_memo import report_check_memo

    with report_check_memo() as memo:
        await _compile_and_export(
            job, repository, assessment_id, adjudication_id, workdir, sink, reused_notice, result
        )
        print(f"report-check-memo-v1: {memo.hits} reused, {memo.misses} computed", flush=True)


async def _compile_and_export(
    job: Job,
    repository: Any,
    assessment_id: Any,
    adjudication_id: str,
    workdir: Path,
    sink: Any,
    reused_notice: Any,
    result: Continued,
) -> None:
    """The zero-call report (p8-bundle-v3, p8-fallback-v2, SHORT, 0 report calls) and its
    exports, including the reader report, from a frozen adjudication in ``repository``."""
    from novelty_harness.application.phase8 import compile_assessment_report
    from novelty_harness.application.phase8_exports import (
        export_compiled_report,
        export_reader_report,
    )
    from novelty_harness.application.search_share import search_share_notice
    from novelty_harness.ports.reporting import ReportPorts
    from novelty_harness.reporting.background_notice import load_background_notice
    from novelty_harness.reporting.models import ReportGenerationLimits, ReportOptions
    from novelty_harness.research.review_failure import REVIEW_FAILURE_PATH
    from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
    from novelty_harness.web import assessment

    if REPORT_CALLS != 0:
        raise ContinuationRefused("the report step must make no model call")
    writer = RunArtifactWriter(workdir / "runs")
    report = await compile_assessment_report(
        assessment_id,
        adjudication_id=adjudication_id,
        repository=repository,
        ports=ReportPorts(trace_sink=sink),
        options=ReportOptions(
            detail=REPORT_DETAIL,
            limits=ReportGenerationLimits(max_calls=REPORT_CALLS, max_repairs_total=REPORT_REPAIRS),
        ),
        bundle_version=BUNDLE_VERSION,
        fallback_version=FALLBACK_VERSION,
    )
    result.report_id = report.report_id
    permission = job.settings.get("search_review_failure_permission")
    failure = (
        assessment.bound_review_failure(
            job.asm_dir,
            repository,
            assessment_id=assessment_id,
            assessment_context_id=report.scope.assessment_context_id,
            permission_id=permission if isinstance(permission, str) else None,
        )
        if (job.asm_dir / REVIEW_FAILURE_PATH).exists()
        or (job.asm_dir / REVIEW_FAILURE_PATH).is_symlink()
        else None
    )
    notice = None if failure is None else assessment.review_failure_notice(failure)
    json_path, yaml_path, md_path = export_compiled_report(
        assessment_id,
        report_id=report.report_id,
        repository=repository,
        artifact_writer=writer,
        trace_sink=sink,
        review_failure=notice,
    )
    outputs = {"md": md_path, "json": json_path, "yaml": yaml_path}
    if failure is not None:
        outputs[assessment.REVIEW_FAILURE_FORMAT] = writer.write_json(
            assessment_id,
            f"reports/{report.report_id}/{assessment.REVIEW_FAILURE_FORMAT}",
            failure,
        )
    sources = job.settings.get("phase6_max_sources_per_mcu")
    result.outputs = {k: str(v) for k, v in outputs.items()}
    summary_path, evidence_path = export_reader_report(
        assessment_id,
        report_id=report.report_id,
        repository=repository,
        artifact_writer=writer,
        idea_text=job.idea_text,
        sources_per_unit=sources if isinstance(sources, int) else None,
        review_failure=notice,
        reused_first_passes=reused_notice,
        direct_matches=direct_matches_or_none(
            repository, assessment_id, report.scope.adjudication_id
        ),  # ADR-115: the frozen run's own part-scope record, when it was made with one.
        background=load_background_notice(job.path, job.asm_dir),
        search_share=search_share_notice(  # ADR-159
            repository,
            assessment_id,
            report.scope.assessment_context_id,
            setting=job.settings.get("guaranteed_searches"),
            asm_dir=job.asm_dir,
        ),
    )
    outputs |= {"summary.md": summary_path, "evidence.md": evidence_path}
    result.outputs = {k: str(v) for k, v in outputs.items()}


def direct_matches_or_none(repository: Any, assessment_id: Any, adjudication_id: str) -> Any:
    """The direct-match note is optional reader text, as on the web path
    (web/assessment.py): if it cannot be built (it reads the run's Phase 7 artifacts,
    which the report itself does not), the reader report is written without it, as
    before, and only the error's type is printed (Mac review, 27 Dec)."""
    from novelty_harness.reporting.direct_match_notice import direct_match_notice

    try:
        return direct_match_notice(repository, assessment_id, adjudication_id)
    except ContinuationRefused:
        raise  # the no-network guard's refusal still stops the step
    except Exception as error:
        print(
            f"Direct-match note unavailable ({type(error).__name__}); "
            "reader report written without it",
            file=sys.stderr,
        )
        return None


@contextlib.contextmanager
def no_network() -> Any:
    """ADR-094: the report step can reach no host: socket connects, sends to an address
    and the socket module's name lookups raise in this process while it runs (a C
    extension using its own sockets is not covered; the step uses none)."""
    import socket

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ContinuationRefused("the report step attempted a network connection")

    module_names = (
        "getaddrinfo",
        "gethostbyname",
        "gethostbyname_ex",
        "gethostbyaddr",
        "getnameinfo",
    )
    method_names = ("connect", "connect_ex", "sendto", "sendmsg")
    saved_module = {n: getattr(socket, n) for n in module_names}
    saved_methods = {n: getattr(socket.socket, n) for n in method_names}
    for name in module_names:
        setattr(socket, name, refuse)
    for name in method_names:
        setattr(socket.socket, name, refuse)
    try:
        yield
    finally:
        for name, value in saved_module.items():
            setattr(socket, name, value)
        for name, value in saved_methods.items():
            setattr(socket.socket, name, value)


PAID_STORE = "phase6.sqlite3"


def file_sha256(path: Path) -> str | None:
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def report_only(
    job: Job,
    source: Path,
    out: Path,
    *,
    expect_adjudication_id: str | None = None,
    expect_frozen_store_sha256: str | None = None,
) -> dict[str, Any]:
    """ADR-094: the zero-call report step on a paid continuation's frozen store. The
    paid store is only read: it is copied (SQLite online backup) into ``out`` each time,
    so the step can be repeated after a crash or a code fix without paying again. No
    credential is read, no network is reachable, no ledger row is written."""
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from novelty_harness.reporting.reused_first_pass_notice import ReusedFirstPassNotice

    try:
        summary_bytes = (source / "summary.json").read_bytes()
        paid_summary: Any = json.loads(summary_bytes)
    except (OSError, ValueError) as error:
        raise ContinuationRefused(f"paid summary unreadable: {type(error).__name__}") from error
    record = cast(dict[str, Any], paid_summary) if isinstance(paid_summary, dict) else {}
    adjudication_id = record.get("adjudication_id")
    if (
        record.get("mode") != "paid-continuation"
        or record.get("kind") != KIND
        or record.get("job") != job.path.name
        or record.get("packet_digest") != job.packet_digest
    ):
        raise ContinuationRefused("paid summary is of another job, packet or kind")
    step: Any = record.get("report_step")
    if (
        not isinstance(adjudication_id, str)
        or record.get("stop") is not None
        or record.get("report_id") is not None
        or not isinstance(step, dict)
        or cast(dict[str, Any], step).get("owed") is not True
    ):
        raise ContinuationRefused("the paid step did not end at a frozen adjudication")
    # The values the paid step printed, passed by hand, so a packed summary and store
    # from another paid step cannot stand in for this one.
    if expect_adjudication_id is not None and adjudication_id != expect_adjudication_id:
        raise ContinuationRefused("frozen adjudication ID differs from the expected one")
    if (
        expect_frozen_store_sha256 is not None
        and record.get("frozen_store_sha256") != expect_frozen_store_sha256
    ):
        raise ContinuationRefused("frozen store hash differs from the expected one")
    store = source / "work" / PAID_STORE
    if not store.is_file():
        raise ContinuationRefused("the paid step's frozen store is missing")
    # The store is the one the paid step froze (its hash is in the paid summary).
    if file_sha256(store) != record.get("frozen_store_sha256"):
        raise ContinuationRefused("the frozen store differs from the paid step's")
    if out.exists() and any(out.iterdir()):
        raise ContinuationRefused(f"report directory is not empty: {out}")
    workdir = out / "work"
    workdir.mkdir(parents=True, mode=0o700)
    copy = workdir / PAID_STORE
    reused: Any = record.get("first_passes")
    session: Any = record.get("reused_session")
    try:
        with (
            contextlib.closing(sqlite3.connect(f"file:{store}?mode=ro", uri=True)) as original,
            contextlib.closing(sqlite3.connect(copy)) as target,
        ):
            original.backup(target)
        walk: Any = record.get("walk")
        labels = (
            [f"{i:02d}-{cast(dict[str, str], r)['task']}" for i, r in enumerate(walk, start=1)]
            if session is not None
            else []
        )
        # Requests the paid step really sent (not answered from saved answers); the
        # reader then says "no other model step was needed" instead of "asked afresh".
        sent_rows: Any = record.get("requests")
        later_sent = (
            sum(
                1
                for row in cast(list[Any], sent_rows)
                if not (isinstance(row, dict) and cast(dict[str, Any], row).get("reused_not_sent"))
            )
            if isinstance(sent_rows, list)
            else None
        )
        notice = (
            ReusedFirstPassNotice(
                source=str(cast(dict[str, Any], session)["source"]),
                source_started_at=str(cast(dict[str, Any], session)["source_started_at"]),
                requests=tuple(zip(labels, (str(r["request_sha256"]) for r in walk), strict=True)),
                answers=tuple(zip(labels, (str(r["answer_sha256"]) for r in walk), strict=True)),
                scope="session",
                later_sent=later_sent,
            )
            if session is not None
            else None
            if reused is None
            else ReusedFirstPassNotice(
                source=str(cast(dict[str, Any], reused)["source"]),
                source_started_at=str(cast(dict[str, Any], reused)["source_started_at"]),
                requests=tuple(sorted(cast(dict[str, str], reused["request_sha256"]).items())),
                answers=tuple(sorted(cast(dict[str, str], reused["answer_sha256"]).items())),
                later_sent=later_sent,
            )
        )
    except (sqlite3.Error, KeyError, TypeError, AttributeError, ValueError) as error:
        raise ContinuationRefused(
            f"frozen store or reuse record unreadable: {type(error).__name__}"
        ) from error
    result = Continued(adjudication_id=adjudication_id, run_id=str(record.get("run_id")))
    started = datetime.now(UTC)
    repository = SqlAlchemyEvidenceGraphRepository(copy)
    try:
        with no_network():
            frozen = repository.load_frozen_adjudication(
                job.assessment_id, adjudication_id=adjudication_id
            )
            asyncio.run(
                compile_and_export(
                    job,
                    repository,
                    frozen.assessment_id,
                    adjudication_id,
                    workdir,
                    _Trace(workdir / "trace-stages.jsonl"),
                    notice,
                    result,
                )
            )
    except Exception as error:  # recorded; the summary below is still written
        result.stop = stop_text(error, workdir / "stop-detail.txt")
    finally:
        repository.close()
    summary = {
        "mode": "report-only",
        "kind": KIND,
        "job": job.path.name,
        "packet_digest": job.packet_digest,
        "paid_step": source.name,
        "paid_summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "frozen_store_sha256": record.get("frozen_store_sha256"),
        "adjudication_id": adjudication_id,
        "report_id": result.report_id,
        "outputs": sorted(result.outputs),
        "output_paths": result.outputs,
        "model_calls": 0,
        "stop": result.stop,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    live_smoke.dump(out / "report-summary.json", summary)
    return summary


SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")


def _inside(root: Path, path: Path, what: str) -> Path:
    """``path`` as it lies under ``root``, with no link in any part of it below root."""
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ContinuationRefused(f"{what} lies outside the evidence folder") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ContinuationRefused(f"{what} goes through a link")
    if not current.resolve().is_relative_to(root.resolve()):
        raise ContinuationRefused(f"{what} lies outside the evidence folder")
    return current


def report_from_live_smoke(
    evidence: Path,
    out: Path,
    *,
    expect_adjudication_id: str,
    expect_frozen_store_sha256: str,
    expect_request_sha256: str,
) -> dict[str, Any]:
    """ADR-105: the same zero-call report step on a live smoke run that stopped at the
    Phase 7 freeze (``live_smoke.py --stop-after-freeze``). The evidence folder is only
    read. Its store is copied byte for byte into ``out`` and the copy is hashed and opened,
    so the step can be repeated. No credential is read, no network is reachable, no ledger
    row is written."""
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )

    if evidence.is_symlink():
        raise ContinuationRefused("the evidence folder is a link")
    root = evidence.absolute()

    def read(path: Path, what: str) -> tuple[bytes, dict[str, Any]]:
        checked = _inside(root, path, what)
        try:
            data = checked.read_bytes()
            value: Any = json.loads(data)
        except (OSError, ValueError) as error:
            raise ContinuationRefused(f"{what} unreadable: {type(error).__name__}") from error
        if not isinstance(value, dict):
            raise ContinuationRefused(f"{what} unreadable")
        return data, cast(dict[str, Any], value)

    summary_bytes, paid = read(root / "summary.json", "live smoke summary")
    approval_bytes, approval = read(
        root / "live-submission-approval.json", "live smoke approval record"
    )
    _reservation_bytes, reservation = read(
        root / "submission-reservation.json", "submission reservation"
    )
    job_dir = _inside(root, root / "job", "job folder")
    _status_bytes, status = read(job_dir / "status.json", "job status")
    frozen_bytes, frozen_record = read(job_dir / "frozen.json", "frozen record")
    step: Any = paid.get("report_step")
    artifacts: Any = status.get("artifacts")
    frozen_artifact: Any = (
        cast(dict[str, Any], artifacts).get("frozen") if isinstance(artifacts, dict) else None
    )
    if (
        paid.get("state") != "succeeded"
        or paid.get("stop_after_freeze") is not True
        or paid.get("spend_stop") is not None
        or paid.get("kit_observation_timed_out") is not False
        or approval.get("stop_after_freeze") is not True
        or not isinstance(step, dict)
        or cast(dict[str, Any], step).get("owed") is not True
        or status.get("state") != "succeeded"
        or not isinstance(artifacts, dict)
        or set(cast(dict[str, Any], artifacts)) != {"frozen"}
        or frozen_record.get("contract_kind") != "private-alpha-frozen-stop-v1"
        or frozen_record.get("report_step_owed") is not True
    ):
        raise ContinuationRefused("the live smoke run did not end at a frozen adjudication")
    # The folder's parts belong together: the record the job store accepted at completion,
    # the job the kit submitted, and the approval record the kit consumed for it.
    if (
        not isinstance(frozen_artifact, dict)
        or cast(dict[str, Any], frozen_artifact).get("sha256")
        != hashlib.sha256(frozen_bytes).hexdigest()
        or status.get("job_id") != paid.get("job_id")
        or reservation.get("job_id") != paid.get("job_id")
        or reservation.get("approval_sha256") != hashlib.sha256(approval_bytes).hexdigest()
    ):
        raise ContinuationRefused("the evidence folder's records do not belong together")
    adjudication_id = expect_adjudication_id
    if (
        paid.get("adjudication_id") != adjudication_id
        or frozen_record.get("adjudication_id") != adjudication_id
        or status.get("report_id") != adjudication_id
    ):
        raise ContinuationRefused("frozen adjudication ID differs from the expected one")
    if paid.get("frozen_store_sha256") != expect_frozen_store_sha256 or (
        frozen_record.get("frozen_store_sha256") != expect_frozen_store_sha256
    ):
        raise ContinuationRefused("frozen store hash differs from the expected one")
    # Before anything opens or reads the job: every file Job.load reads lies inside the
    # folder through no link, and the submission is the one the job froze with.
    runs = _inside(root, job_dir / "runs", "runs folder")
    for item in [*runs.glob("asm_*"), *runs.glob("asm_*/phase5"), *runs.glob("asm_*/phase5/*")]:
        _inside(root, item, "run folder")
    request_bytes, _request = read(job_dir / "request.json", "job request")
    # Mac review, 27 Dec: the printed request hash is expected too, so editing the
    # request, the frozen record and the status together is refused as well.
    if paid.get("request_sha256") != expect_request_sha256 or (
        frozen_record.get("request_sha256") != expect_request_sha256
    ):
        raise ContinuationRefused("job request hash differs from the expected one")
    if hashlib.sha256(request_bytes).hexdigest() != expect_request_sha256:
        raise ContinuationRefused("the job request differs from the one the run froze with")
    settings_path = job_dir / "run-settings.json"
    if os.path.lexists(settings_path):
        _inside(root, settings_path, "run settings")
    # Before anything opens the store: a side file holds writes the hash does not cover.
    if any(
        True
        for side in SQLITE_SIDE_FILES
        for _ in (job_dir / "runs").glob(f"*/phase5/evidence_graph.sqlite3{side}")
    ):
        raise ContinuationRefused("the frozen store has a journal side file")
    job = Job.load(job_dir, expect_packet_digest="", need_answers=False)
    store = _inside(root, job.asm_dir / "phase5" / "evidence_graph.sqlite3", "frozen store")
    if (
        frozen_record.get("assessment_id") != job.assessment_id
        or status.get("assessment_id") != job.assessment_id
        or frozen_record.get("store") != str(store.relative_to(job_dir))
    ):
        raise ContinuationRefused("the frozen record names another assessment or store")
    if any(store.with_name(store.name + side).exists() for side in SQLITE_SIDE_FILES):
        raise ContinuationRefused("the frozen store has a journal side file")
    if out.exists() and any(out.iterdir()):
        raise ContinuationRefused(f"report directory is not empty: {out}")
    workdir = out / "work"
    workdir.mkdir(parents=True, mode=0o700)
    copy = workdir / "evidence_graph.sqlite3"
    try:
        source_fd = os.open(store, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(source_fd, "rb") as source, copy.open("xb") as target:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ContinuationRefused("the frozen store is not a regular file")
            shutil.copyfileobj(source, target, 1024 * 1024)
    except OSError as error:
        raise ContinuationRefused(f"frozen store unreadable: {type(error).__name__}") from error
    # The bytes compiled from are the bytes hashed.
    if file_sha256(copy) != expect_frozen_store_sha256:
        raise ContinuationRefused("the frozen store differs from the live smoke run's")
    result = Continued(
        adjudication_id=adjudication_id, run_id=str(frozen_record.get("phase7_run_id"))
    )
    started = datetime.now(UTC)
    repository = SqlAlchemyEvidenceGraphRepository(copy)
    try:
        with no_network():
            frozen = repository.load_frozen_adjudication(
                job.assessment_id, adjudication_id=adjudication_id
            )
            asyncio.run(
                compile_and_export(
                    job,
                    repository,
                    frozen.assessment_id,
                    adjudication_id,
                    workdir,
                    _Trace(workdir / "trace-stages.jsonl"),
                    None,
                    result,
                )
            )
    except Exception as error:  # recorded; the summary below is still written
        result.stop = stop_text(error, workdir / "stop-detail.txt")
    finally:
        repository.close()
    summary = {
        "mode": "report-only-live-smoke",
        "job": paid.get("job_id"),
        "paid_step": evidence.name,
        "paid_summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "frozen_store_sha256": expect_frozen_store_sha256,
        "request_sha256": expect_request_sha256,
        "adjudication_id": adjudication_id,
        "report_id": result.report_id,
        "outputs": sorted(result.outputs),
        "output_paths": result.outputs,
        "model_calls": 0,
        "stop": result.stop,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    live_smoke.dump(out / "report-summary.json", summary)
    return summary


def _journals(workdir: Path, runners: Sequence[Any], provider: Any) -> None:
    """As the web job's ``finally``: semantic call audits, observations, diagnostics."""
    from novelty_harness.providers.deepseek import observation_record

    with contextlib.suppress(OSError):
        with (workdir / "semantic-calls.jsonl").open("w") as stream:
            for scoped in runners:
                for audit in scoped.audits:
                    stream.write(audit.model_dump_json() + "\n")
        with (workdir / "model-observations.jsonl").open("w") as stream:
            for observation in provider.observations:
                stream.write(json.dumps(observation_record(observation)) + "\n")
        descriptor = os.open(
            workdir / "model-diagnostics.jsonl",
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o600,
        )
        with os.fdopen(descriptor, "w") as stream:
            for diagnostic in provider.diagnostics:
                stream.write(json.dumps(asdict(diagnostic)) + "\n")


def _closure(repository: Any, result: Continued) -> None:
    """The first-pass outcomes (IDs, enums and counts only); best effort, as a run that
    stopped before its first passes has none."""
    with contextlib.suppress(Exception):
        closure = repository.load_role_batch_closure(result.run_id)
        result.first_pass_outcomes = [
            o.model_dump(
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
            for o in closure.outcomes
        ]


# --- render mode -------------------------------------------------------------------------


@dataclass
class RenderFirstPasses(httpx.AsyncBaseTransport):
    """Answers each role's first request with the job's repaired saved answer; the first
    other request is recorded by the client hook and then stops the render."""

    job: Job
    allowed: dict[str, frozenset[str]]
    answered: set[str] = field(default_factory=set[str])
    reuse: AnyReuse | None = None  # ADR-093/096: answer from the reused session instead

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != fsp.ENDPOINT or request.method != "POST":
            raise fsp.RenderStop(f"render refuses {request.url}")
        task = fsp.task_of(json.loads(request.content))
        if isinstance(self.reuse, SessionReuse):
            # ADR-096: walk forward on the saved answers; stop at the first request the
            # saved session has no answer for.
            if self.reuse.matches(request):
                return self.reuse.answer(request)
            raise fsp.RenderStop(f"render stops at {task}: it depends on a model answer")
        if task in FIRST_PASS_TASKS and task not in self.answered:
            self.answered.add(task)
            if self.reuse is not None:
                return self.reuse.answer(request)
            return jfsp._stream(  # pyright: ignore[reportPrivateUsage]
                jfsp.repaired(self.job.answers[task], self.allowed)
            )
        raise fsp.RenderStop(f"render stops at {task}: it depends on a model answer")


def _allowed(job: Job, workdir: Path) -> dict[str, frozenset[str]]:
    state = jfsp.JobState(
        job.path,
        {
            "assessment_context_id": job.context_id,
            "assessment_id": job.assessment_id,
            "packet_digest": job.packet_digest,
        },
        {},
    )
    return jfsp._allowed_by_comparison(  # pyright: ignore[reportPrivateUsage]
        jfsp._packet(state, workdir)  # pyright: ignore[reportPrivateUsage]
    )


def _outcome(result: Continued, reuse: AnyReuse | None = None) -> dict[str, Any]:
    reused = reused_indexes(result, reuse)
    return {
        "packet_digest": result.packet_digest,
        "run_id": result.run_id,
        "requests": [
            {"task": s.task, "body_sha256": s.body_sha256, "bytes": len(s.body)}
            | ({"reused_not_sent": True} if index in reused else {})
            for index, s in enumerate(result.sent)
        ],
        "first_pass_outcomes": result.first_pass_outcomes,
        "adjudication_id": result.adjudication_id,
        "report_id": result.report_id,
        "outputs": sorted(result.outputs),
        "stop": result.stop,
    }


def report_step(*, owed: bool) -> dict[str, Any]:
    """ADR-094: what the render and the paid summary say about the separate report step."""
    return {
        "separate": True,
        "owed": owed,
        "model_calls": 0,
        "how": "scripts/job_continuation.py --report-only --report-from <the paid evidence "
        "directory> --out <a new directory>: zero calls, no credential, no network; it can "
        "be repeated from the same frozen store",
    }


def reuse_record(result: Continued, reuse: AnyReuse | None) -> dict[str, Any]:
    """The render's and paid summary's statement of what was reused (ADR-093/096)."""
    if reuse is None:
        return {}
    if isinstance(reuse, SessionReuse):
        walk = reuse.walk(result)
        stops = [
            s.body_sha256
            for i, s in enumerate(result.sent)
            if i not in reused_indexes(result, reuse)
        ]
        return {
            "reused_session": reuse.describe(),
            "walk": walk,
            "walk_calls": 0,
            "requests_after_walk": stops,
        } | (
            {}
            if reuse.walked is None
            else {"walk_as_rendered": Counter(r["request_sha256"] for r in walk) == reuse.walked}
        )
    return {"first_passes": reuse.describe()}


def render(job: Job, out: Path, reuse: AnyReuse | None = None) -> dict[str, Any]:
    """Nothing is sent and no credential is read."""
    if out.exists() and any(out.iterdir()):
        raise ContinuationRefused(f"render directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    transport = RenderFirstPasses(job, _allowed(job, out / "scratch"), reuse=reuse)
    result = asyncio.run(
        continue_job(
            job,
            out / "work",
            transport=transport,
            api_key=fsp.PLACEHOLDER_KEY,
            call_limit=HARD_CALL_CAP,
            reuse=reuse,
            stop_after_freeze=True,
        )
    )
    complete = render_complete(result) and (
        reuse is None or first_pass_pins(result) == reuse.request_pins()
    )
    rendered = out / "rendered"
    rendered.mkdir(mode=0o700)
    for index, item in enumerate(result.sent, start=1):
        (rendered / f"{index:02d}-{item.task}.json").write_bytes(item.body)
    summary = {
        "mode": "render",
        "kind": KIND,
        "job": job.path.name,
        "packet_digest": job.packet_digest,
        "batch_recovery": BATCH_RECOVERY[0],
        **_outcome(result, reuse),
        "first_pass_pins": first_pass_pins(result),
        **reuse_record(result, reuse),
        # ADR-094: the paid step ends at freeze; the report is a separate zero-call step.
        # Review fixes 19 Dec: owed only when the render reached freeze without a stop,
        # or is complete (the paid step it approves runs on to freeze); an incomplete
        # render approves nothing, so it owes nothing.
        "report_step": report_step(owed=(result.report_owed and result.stop is None) or complete),
        "complete": complete,
    }
    live_smoke.dump(out / "render.json", summary)
    return summary


def first_pass_pins(result: Continued) -> dict[str, str]:
    """Each role's first request body: the bytes a paid run must send unchanged."""
    pins: dict[str, str] = {}
    for sent in result.sent:
        if sent.task in FIRST_PASS_TASKS and sent.task not in pins:
            pins[sent.task] = sent.body_sha256
    return pins


def render_complete(result: Continued) -> bool:
    """Both first passes rendered and accepted, and the render then either stopped at a
    request that depends on a model answer or ran on to a report."""
    pins = first_pass_pins(result)
    accepted = sum(1 for o in result.first_pass_outcomes if o.get("status") == "ACCEPTED")
    # A stop at a first-pass task (a second batch group) is not a complete render: its
    # first request would go unpinned.
    # The RenderStop must be what ended the render (the chain's outermost link).
    stopped_later = (
        result.stop is not None
        and result.stop.startswith("RenderStop")
        and "| RenderStop: render stops at " in result.stop
        and not any(f"stops at {t}:" in result.stop for t in FIRST_PASS_TASKS)
    )
    return (
        set(pins) == set(FIRST_PASS_TASKS)
        and accepted == len(FIRST_PASS_TASKS)
        and (stopped_later or (result.adjudication_id is not None and result.stop is None))
    )


# --- paid mode -------------------------------------------------------------------------


def _rendered_pins(
    args: argparse.Namespace, job: Job, reuse: AnyReuse | None = None
) -> dict[str, str]:
    if args.rendered is None:
        raise ContinuationRefused("paid mode needs --rendered <render.json>")
    try:
        rendered: Any = json.loads(Path(args.rendered).read_text())
    except (OSError, ValueError) as error:
        raise ContinuationRefused(f"render unreadable: {type(error).__name__}") from error
    if (
        not isinstance(rendered, dict)
        or cast(dict[str, Any], rendered).get("kind") != KIND
        or cast(dict[str, Any], rendered).get("job") != job.path.name
        or cast(dict[str, Any], rendered).get("packet_digest") != job.packet_digest
        or cast(dict[str, Any], rendered).get("complete") is not True
    ):
        raise ContinuationRefused("render is of another job or packet, or incomplete")
    if (
        cast(dict[str, Any], rendered).get("batch_recovery", LEGACY_RENDER_BATCH_RECOVERY)
        != BATCH_RECOVERY[0]
    ):
        raise ContinuationRefused("render is of another batch recovery selector")
    pins: Any = cast(dict[str, Any], rendered).get("first_pass_pins")
    if not isinstance(pins, dict) or set(cast(dict[str, Any], pins)) != set(FIRST_PASS_TASKS):
        raise ContinuationRefused("render has no first-pass pins")
    # ADR-093: render and paid run reuse the same session's first passes, or neither does.
    if cast(dict[str, Any], rendered).get("first_passes") != (
        None if reuse is None or isinstance(reuse, SessionReuse) else reuse.describe()
    ):
        raise ContinuationRefused("render reuses other first passes than this run")
    # ADR-096: the same saved session, and the paid run walks the render's requests.
    session: Any = cast(dict[str, Any], rendered).get("reused_session")
    if session != (reuse.describe() if isinstance(reuse, SessionReuse) else None):
        raise ContinuationRefused("render reuses another saved session than this run")
    if isinstance(reuse, SessionReuse):
        try:
            walk: Any = cast(dict[str, Any], rendered)["walk"]
            after: Any = cast(dict[str, Any], rendered)["requests_after_walk"]
            rows = [cast(dict[str, str], r) for r in walk]
            reuse.walked = Counter(str(r["request_sha256"]) for r in rows)
            reuse.stops = frozenset(str(h) for h in after)
        except (KeyError, TypeError) as error:
            raise ContinuationRefused("render has no walk record") from error
        # Each walked request's answer is the one the render showed.
        answers = {
            hashlib.sha256(b).hexdigest(): hashlib.sha256(reuse.answers[h].encode()).hexdigest()
            for h, b in reuse.bodies.items()
        }
        if any(answers.get(r["request_sha256"]) != r.get("answer_sha256") for r in rows):
            raise ContinuationRefused("render walked other saved answers than this session's")
    return {str(k): str(v) for k, v in cast(dict[str, Any], pins).items()}


def paid(
    args: argparse.Namespace,
    job: Job,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    read_key: Callable[[Path], str] | None = None,
    now: datetime | None = None,
    reuse: AnyReuse | None = None,
) -> dict[str, Any]:
    """Refused (nothing sent, no credential read) unless the render and every gate pass.
    ``transport`` None is the real network; tests inject a mock. With ``reuse``
    (ADR-093) each role's first request is answered from the reused session, never sent
    and never a ledger row."""
    if not args.i_approve_paid_continuation:
        raise ContinuationRefused("a paid continuation requires --i-approve-paid-continuation")
    # The packet digest check, before any gate or credential, on a scratch copy of the
    # graph that is deleted at once.
    scratch: Path | None = args.scratch_dir
    if scratch is not None:
        scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="job-continuation-", dir=scratch) as copy_dir:
        _ = _allowed(job, Path(copy_dir))
    pins = _rendered_pins(args, job, reuse)
    if reuse is not None:
        refuse_proxied_reuse()

    def refuse(checks: list[fsp.Gate]) -> ContinuationRefused:
        failed = "; ".join(f"{c.name}: {c.detail}" for c in checks if not c.ok)
        return ContinuationRefused("pre-flight failed: " + failed)

    checks, approved = fsp.gates(args, packet_digest=job.packet_digest, now=now, limits=LIMITS)
    if approved is None:
        raise refuse(checks)
    jobs_dir: Path = args.jobs_dir
    try:
        lock = fsp._execution_lock(jobs_dir)  # pyright: ignore[reportPrivateUsage]
    except fsp.ProbeRefused as error:
        raise ContinuationRefused(str(error)) from error
    try:
        checks, locked = fsp.gates(
            args, packet_digest=job.packet_digest, now=now, locked=True, limits=LIMITS
        )
        if locked is None or locked != approved:
            raise (
                refuse(checks) if locked is None else ContinuationRefused("approval record changed")
            )
        record, approval_bytes = locked.record, locked.data
        started = now or datetime.now(UTC)
        evidence = fsp.next_probe_dir(args.evidence_root, started.strftime("%Y%m%d"))
        evidence.mkdir(parents=True, mode=0o700)
        (evidence / "probe-approval.json").write_bytes(approval_bytes)  # uses the permission
        live_smoke.dump(evidence / "preflight.json", {"checks": [asdict(c) for c in checks]})
        ledger_dir = jobs_dir / f"probe-{args.probe_permission}"
        ledger_dir.mkdir(mode=0o700)  # exists only after a use; a second use is refused
        price_in = float(record["price_input_per_mtok"])
        price_out = float(record["price_output_per_mtok"])
        clock = (lambda: now) if now is not None else (lambda: datetime.now(UTC))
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
            jobs_dir=jobs_dir,
            ends_at=started + timedelta(seconds=args.deadline_seconds),
            clock=clock,
        )
        seen: set[str] = set()

        def guard(request: httpx.Request) -> None:
            task = fsp.task_of(json.loads(request.content))
            if isinstance(reuse, SessionReuse):
                # ADR-096: the first passes are pinned as always; a saved request inside
                # the rendered walk is answered in process (not a call); anything else is
                # a call, allowed only where the render stopped or after the walk.
                if task in FIRST_PASS_TASKS and task not in seen:
                    seen.add(task)
                    digest = hashlib.sha256(request.content).hexdigest()
                    if pins.get(task) != digest:
                        raise RequestNotRendered(
                            f"{task} request {digest[:16]} differs from the render"
                        )
                if reuse.check(request):
                    return
                ledger(request)
                return
            if task in FIRST_PASS_TASKS and task not in seen:
                seen.add(task)
                digest = hashlib.sha256(request.content).hexdigest()
                if pins.get(task) != digest:
                    raise RequestNotRendered(
                        f"{task} request {digest[:16]} differs from the render"
                    )
                if reuse is not None:
                    return  # answered in process from the reused session: not a call
            elif task in FIRST_PASS_TASKS and reuse is not None:
                # A reused answer refused under this code: no paid retry under reuse
                # (the reader report states that no first-pass call was made).
                raise RequestNotRendered(f"{task}: a reused first pass was not accepted")
            ledger(request)

        result = Continued()
        key = ""
        try:
            # Only after every gate passed; a failure here is recorded like any other.
            key = (read_key or fsp._read_key)(args.config)  # pyright: ignore[reportPrivateUsage]
            asyncio.run(
                asyncio.wait_for(
                    continue_job(
                        job,
                        evidence / "work",
                        transport=transport
                        if reuse is None
                        else ReuseSession(reuse, transport or network_transport())
                        if isinstance(reuse, SessionReuse)
                        else ReuseFirstPasses(reuse, transport or network_transport()),
                        api_key=key,
                        call_limit=ledger.cap,
                        guard=guard,
                        usage_journal=ledger_dir / "model-usage-live.jsonl",
                        result=result,
                        reuse=reuse,
                        stop_after_freeze=True,
                    ),
                    timeout=args.deadline_seconds,
                )
            )
        except TimeoutError:
            result.stop = "TimeoutError: deadline"
        except Exception as error:  # recorded; the summary below is still written
            result.stop = result.stop or stop_text(error, evidence / "work" / "stop-detail.txt")
        finally:
            del key
        sent = evidence / "sent"
        sent.mkdir(mode=0o700)
        reused = reused_indexes(result, reuse)
        for index, item in enumerate(result.sent, start=1):
            # ADR-093: a reused first pass was never sent; its file says so.
            suffix = ".reused-not-sent" if index - 1 in reused else ""
            (sent / f"{index:02d}-{item.task}{suffix}.json").write_bytes(item.body)
        total, _jobs = live_smoke.ledger_total(jobs_dir)
        summary = {
            "mode": "paid-continuation",
            "kind": KIND,
            "job": job.path.name,
            "probe_permission": args.probe_permission,
            "owner_card_id": record["owner_card_id"],
            "approval_sha256": hashlib.sha256(approval_bytes).hexdigest(),
            "method_set": fsp.METHOD_SET,
            "batch_recovery": BATCH_RECOVERY[0],
            **_outcome(result, reuse),
            **reuse_record(result, reuse),
            "report_step": report_step(owed=result.report_owed and result.stop is None),
            # ADR-094: the report step compiles only from this exact frozen store.
            "frozen_store_sha256": file_sha256(evidence / "work" / PAID_STORE)
            if result.report_owed and result.stop is None
            else None,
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
    # Required in every mode but ADR-105's --report-from-live-smoke (checked in main).
    parser.add_argument("--job", type=Path)
    parser.add_argument("--expect-packet-digest")
    parser.add_argument("--out", type=Path, help="render output directory")
    parser.add_argument("--rendered", type=Path, help="render.json of the same job (paid mode)")
    parser.add_argument("--scratch-dir", type=Path, help="scratch for the packet check")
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
    parser.add_argument("--deadline-seconds", type=int, default=3600)
    parser.add_argument(
        "--batch-recovery",
        choices=BATCH_RECOVERIES,
        default="patch-v1",  # as the reference profile, once ADR-087 is switched on
        help="patch-v1 (ADR-087): a first pass refused by the passage rule gets a patch retry",
    )
    parser.add_argument("--overall-cap", type=int, default=live_smoke.OVERALL_CALL_CAP)
    parser.add_argument(
        "--reuse-first-passes",
        type=Path,
        help="ADR-093: an earlier paid continuation's evidence directory (probe-NN) of this "
        "job and packet; its accepted first answers are reused, its requests must match",
    )
    parser.add_argument(
        "--reuse-session",
        type=Path,
        help="ADR-096: an earlier paid continuation's evidence directory (probe-NN) of this "
        "job and packet; every request it sent and has an answer for is answered in "
        "process from that answer (accepted or refused), so the run walks forward to "
        "where it stopped and pays only from there",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", action="store_true")
    mode.add_argument("--i-approve-paid-continuation", action="store_true")
    mode.add_argument(
        "--report-only",
        action="store_true",
        help="ADR-094: the zero-call report step on --report-from's frozen store",
    )
    parser.add_argument("--report-from", type=Path, help="paid evidence directory (probe-NN)")
    parser.add_argument(
        "--report-check-memo",
        action="store_true",
        help="ADR-135: the report step reuses pure checks on identical input (same bytes)",
    )
    parser.add_argument(
        "--report-from-live-smoke",
        type=Path,
        help="ADR-105: --report-only on a live smoke evidence folder (live-smoke-NN) whose "
        "run stopped at the Phase 7 freeze; takes no --job or --expect-packet-digest",
    )
    parser.add_argument(
        "--expect-adjudication-id",
        help="--report-only: the adjudication_id the paid step printed (required)",
    )
    parser.add_argument(
        "--expect-frozen-store-sha256",
        help="--report-only: the frozen_store_sha256 the paid step printed (required)",
    )
    parser.add_argument(
        "--expect-request-sha256",
        help="--report-from-live-smoke: the request_sha256 live_smoke.py printed (required)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    if args.report_from_live_smoke is not None:
        if (
            not args.report_only
            or args.report_from is not None
            or args.job is not None
            or args.expect_packet_digest is not None
            or args.reuse_first_passes is not None
            or args.reuse_session is not None
        ):
            print(
                "REFUSED: --report-from-live-smoke goes with --report-only alone "
                "(no --job, --expect-packet-digest, --report-from or reuse)"
            )
            return 2
        if args.out is None or None in (
            args.expect_adjudication_id,
            args.expect_frozen_store_sha256,
            args.expect_request_sha256,
        ):
            print(
                "REFUSED: --report-from-live-smoke needs --out, --expect-adjudication-id, "
                "--expect-frozen-store-sha256 and --expect-request-sha256 "
                "(all printed by live_smoke.py)"
            )
            return 2
        try:
            summary = report_from_live_smoke(
                args.report_from_live_smoke,
                args.out,
                expect_adjudication_id=args.expect_adjudication_id,
                expect_frozen_store_sha256=args.expect_frozen_store_sha256,
                expect_request_sha256=args.expect_request_sha256,
            )
        except (ContinuationRefused, jfsp.JobRefused) as error:
            print(f"REFUSED: {error}")
            return 2
        print(json.dumps(summary, indent=2))
        return 0 if summary["stop"] is None else 1
    if args.job is None or args.expect_packet_digest is None:
        print("REFUSED: --job and --expect-packet-digest are required")
        return 2
    try:
        set_batch_recovery(args.batch_recovery)
        job = Job.load(args.job, expect_packet_digest=args.expect_packet_digest, need_answers=True)
        if args.reuse_first_passes is not None and args.reuse_session is not None:
            print("REFUSED: --reuse-session already covers the first passes; name one")
            return 2
        reuse: AnyReuse | None = (
            SessionReuse.load(args.reuse_session, job)
            if args.reuse_session is not None
            else None
            if args.reuse_first_passes is None
            else Reuse.load(args.reuse_first_passes, job)
        )
        global report_check_memo_on
        report_check_memo_on = False
        if args.report_check_memo:
            if not args.report_only:
                print("REFUSED: --report-check-memo goes with --report-only")
                return 2
            report_check_memo_on = True
        if args.report_only:
            if args.reuse_first_passes is not None or args.reuse_session is not None:
                print("REFUSED: --report-only reads the reuse from the paid summary")
                return 2
            if args.out is None or args.report_from is None:
                print("REFUSED: --report-only needs --report-from and --out")
                return 2
            if args.expect_adjudication_id is None or args.expect_frozen_store_sha256 is None:
                print(
                    "REFUSED: --report-only needs --expect-adjudication-id and "
                    "--expect-frozen-store-sha256 (both printed by the paid step)"
                )
                return 2
            summary = report_only(
                job,
                args.report_from,
                args.out,
                expect_adjudication_id=args.expect_adjudication_id,
                expect_frozen_store_sha256=args.expect_frozen_store_sha256,
            )
            print(json.dumps(summary, indent=2))
            return 0 if summary["stop"] is None else 1
        if args.render:
            if args.out is None:
                print("REFUSED: --render needs --out")
                return 2
            summary = render(job, args.out, reuse)
            print(json.dumps(summary, indent=2))
            return 0 if summary["complete"] else 1
        summary = paid(args, job, reuse=reuse)
    except (ContinuationRefused, jfsp.JobRefused, fsp.ProbeRefused) as error:
        print(f"REFUSED: {error}")
        return 2
    print(json.dumps(summary, indent=2))
    return 0 if summary["stop"] is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
