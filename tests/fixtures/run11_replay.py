"""Offline replay of live run 11 Phase 7 first passes (model calls 31-33).

The saved Phase 6 graph (``run11/phase6.sqlite3.gz``) is restored into a temporary
directory, the same Phase 7 run is begun again (same attempt token, so the same run
and configuration IDs), and the real ``run_independent_batched_first_passes`` drives
the production batch composition (``_ReferenceBatchRolesFactory``: guarded batch
adapters, named-rule attempt 2, ADR-056 step re-ask, wire journal) through a real
``DeepSeekProvider``. Only the HTTP transport is recorded: an ``httpx.MockTransport``
answers each request from the saved raw reply for that task and order, as a
server-sent event stream, so the reply passes the real stream/JSON parsing path.

There is no route to a network: the client has only the mock transport, the provider
holds a placeholder (never a credential), unknown requests are refused, and pytest
runs with pytest-socket's ``--disable-socket``.

Swap in a changed answer with ``patched`` (a JSON patch on a saved answer) and pass
the list to ``replay_run11(..., answers=...)``.
"""

import copy
import gzip
import hashlib
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import Any

import httpx

from novelty_harness.adjudication.batch_models import (
    BatchDefenseResponseV1,
    BatchProsecutionResponseV1,
)
from novelty_harness.adjudication.batch_prompts import validate_role_batch_response
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.adjudication.reask_guard import (
    _keep_direct,  # the guard's per-row direct-challenge rule
    batch_guard,
    role_comparison_ids,
)
from novelty_harness.application.phase7_batches import run_independent_batched_first_passes
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1
from novelty_harness.runtime.semantic.reask import StepReask, StepVerdictChanged
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.web.assessment import WireBudget, _ReferenceBatchRolesFactory

DATA = Path(__file__).with_name("run11")
ATTEMPT_ONE, DEFENSE, ATTEMPT_TWO = 0, 1, 2  # indexes into saved_answers()
MODEL_CALL_LIMIT = 60  # run 11's live-smoke model-call limit
# Run 11's max_output_tokens (its private settings, not read here): the only value in
# 256..65536 whose payload hash equals the recorded provider request hash of call 31.
MAX_OUTPUT_TOKENS = 32768
PLACEHOLDER_KEY = "offline-replay-placeholder-not-a-credential"
ENDPOINT = "https://api.deepseek.com/chat/completions"


@dataclass(frozen=True, slots=True)
class RecordedAnswer:
    task: str
    raw_text: str
    provider_version: str
    request_hash: str  # what run 11's provider hashed for this call
    wire_request_digest: str  # what run 11's wire journal reserved for this call
    semantic_request_hash: str
    configuration_id: str


@cache
def run11() -> dict[str, Any]:
    return json.loads((DATA / "answers.json").read_text())


def saved_answers() -> tuple[RecordedAnswer, ...]:
    return tuple(
        RecordedAnswer(
            task=a["task"],
            raw_text=a["raw_text"],
            provider_version=a["provider_version"],
            request_hash=a["request_hash"],
            wire_request_digest=a["wire_request_digest"],
            semantic_request_hash=a["semantic_request_hash"],
            configuration_id=a["configuration_id"],
        )
        for a in run11()["answers"]
    )


def _pointer(path: str) -> list[str]:
    if path == "":
        return []
    if not path.startswith("/"):
        raise ValueError(f"JSON pointer must start with '/': {path!r}")
    return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")]


def _parent(document: Any, path: str) -> tuple[Any, str]:
    parts = _pointer(path)
    if not parts:
        raise ValueError("the whole document cannot be patched in place")
    node = document
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node, parts[-1]


def apply_json_patch(document: Any, operations: Sequence[dict[str, Any]]) -> Any:
    """RFC 6902 ``add``, ``remove``, ``replace`` and ``test`` on a copy of ``document``."""
    result = copy.deepcopy(document)
    for operation in operations:
        op, path = operation["op"], operation["path"]
        parent, key = _parent(result, path)
        if isinstance(parent, list):
            if op == "add":
                index = len(parent) if key == "-" else int(key)
                parent.insert(index, copy.deepcopy(operation["value"]))
                continue
            index = int(key)
            if op == "remove":
                del parent[index]
            elif op == "replace":
                parent[index] = copy.deepcopy(operation["value"])
            elif op == "test":
                if parent[index] != operation["value"]:
                    raise ValueError(f"JSON patch test failed at {path}")
            else:
                raise ValueError(f"unsupported JSON patch op {op!r}")
        else:
            if op in {"add", "replace"}:
                if op == "replace" and key not in parent:
                    raise ValueError(f"JSON patch replace of a missing member {path}")
                parent[key] = copy.deepcopy(operation["value"])
            elif op == "remove":
                del parent[key]
            elif op == "test":
                if parent.get(key) != operation["value"]:
                    raise ValueError(f"JSON patch test failed at {path}")
            else:
                raise ValueError(f"unsupported JSON patch op {op!r}")
    return result


def patched(answer: RecordedAnswer, operations: Sequence[dict[str, Any]]) -> RecordedAnswer:
    """``answer`` with its JSON changed by an RFC 6902 patch (re-serialized compactly).
    The recorded request identities are kept: they describe the request, not the reply."""
    value = apply_json_patch(json.loads(answer.raw_text), operations)
    return replace(answer, raw_text=json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _event_stream(raw_text: str, model: str, chunk: int = 2048) -> bytes:
    def event(delta: dict[str, Any], finish: str | None, **extra: Any) -> str:
        body = {
            "id": "run11-replay",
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


def _task(body: dict[str, Any]) -> str:
    instruction: str = body["messages"][0]["content"]
    marker = "Do not invent unknown information. Task: "
    return instruction.split(marker, 1)[1].split("\n", 1)[0]


@dataclass(slots=True)
class Exchange:
    task: str
    order: int  # 1-based occurrence of this task
    request_hash: str  # provider hash (canonical payload), as run 11 recorded it
    wire_request_digest: str  # wire journal digest (method, URL, body SHA-256)
    body: bytes
    answer: RecordedAnswer
    semantic_request_hash: str = ""
    configuration_id: str = ""
    recovery_rule: str | None = None
    invocation_id: str = ""


@dataclass(slots=True)
class RecordedTransport:
    """Answers each request with the saved reply for (task, order); refuses the rest."""

    answers: Sequence[RecordedAnswer]
    exchanges: list[Exchange] = field(default_factory=list[Exchange])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != ENDPOINT or request.method != "POST":
            raise AssertionError(f"replay refuses unrecorded request {request.url}")
        body = json.loads(request.content)
        task = _task(body)
        order = 1 + sum(e.task == task for e in self.exchanges)
        matching = [a for a in self.answers if a.task == task]
        if order > len(matching):
            raise AssertionError(f"no recorded answer {order} for {task}")
        answer = matching[order - 1]
        self.exchanges.append(
            Exchange(
                task=task,
                order=order,
                request_hash=canonical_hash(body),
                wire_request_digest=canonical_hash(
                    {
                        "method": request.method,
                        "url": str(request.url),
                        "body_sha256": hashlib.sha256(request.content).hexdigest(),
                    }
                ),
                body=request.content,
                answer=answer,
            )
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_event_stream(answer.raw_text, answer.provider_version),
        )


@dataclass(frozen=True, slots=True)
class GuardDifference:
    target_id: str
    fact: str
    before: Any
    after: Any


@dataclass(slots=True)
class Run11Replay:
    run_id: str
    packet: AdjudicationCasePacket
    exchanges: list[Exchange]
    recoveries: list[dict[str, Any]]
    outcomes: dict[str, Any]  # invocation_id -> RoleBatchAttemptOutcomeV1
    stop: BaseException | None

    @property
    def packet_digest(self) -> str:
        return self.packet.digest

    def _data(self, index: int) -> dict[str, Any]:
        return json.loads(self.exchanges[index].answer.raw_text)

    def outcome(self, index: int) -> Any:
        """The stored RoleBatchAttemptOutcomeV1 of this exchange, or None."""
        return self.outcomes.get(self.exchanges[index].invocation_id)

    def outcome_status(self, index: int) -> str | None:
        outcome = self.outcomes.get(self.exchanges[index].invocation_id)
        return None if outcome is None else outcome.status

    def native_rejection(self, index: int, batch_version: str | None = None) -> str | None:
        """The rule the unchanged validators name for this answer (as attempt 2's
        named-rule note re-derives it), or None when the answer validates."""
        prosecution = self.exchanges[index].task == "phase7_batch_prosecution"
        model = BatchProsecutionResponseV1 if prosecution else BatchDefenseResponseV1
        response = model.model_validate_json(self.exchanges[index].answer.raw_text, strict=True)
        targets = tuple(item.target_id for item in response.items)
        try:
            validate_role_batch_response(
                "PROSECUTION" if prosecution else "DEFENSE",
                self.packet,
                targets,
                response,
                batch_version=batch_version,
            )
        except ValueError as error:
            return str(error)
        return None

    def citation_without_comparison(self, index: int) -> list[tuple[str, str]]:
        """(target, cited source ID prefix) of each challenge citing sources but no
        comparison ID (the rejected rule's shape)."""
        found: list[tuple[str, str]] = []
        for item in self._data(index)["items"]:
            for row in item.get("challenges", ()):
                if not row.get("comparison_ids") and row.get("source_ids"):
                    found += [(item["target_id"], s[:8]) for s in row["source_ids"]]
        return found

    def guard_difference(
        self, first: int = ATTEMPT_ONE, retry: int = ATTEMPT_TWO
    ) -> GuardDifference | None:
        """The first fact the ADR-056 batch guard finds changed from ``first`` to
        ``retry`` (its own fact reader; the comparison order mirrors ``_keep_case``)."""
        if retry >= len(self.exchanges):
            return None
        targets = tuple(sorted(self.packet.target_ids))
        guard = batch_guard(targets, prosecution=True, held=role_comparison_ids(self.packet))
        before, after = guard.facts(self._data(first)), guard.facts(self._data(retry))
        assert before is not None and after is not None
        difference = _first_difference(before, after)
        try:
            guard.keep(before, after)
        except StepVerdictChanged:
            assert difference is not None, "guard rejected a retry this mirror accepts"
        else:
            assert difference is None, "guard accepted a retry this mirror rejects"
        return difference


def _first_difference(
    first: dict[str, tuple[Any, ...]], retry: dict[str, tuple[Any, ...]]
) -> GuardDifference | None:
    for target, (_, counts, cited, direct, needs) in first.items():
        if target not in retry:
            return GuardDifference(target, "target case", "present", "missing")
        _, after_counts, after_cited, after_direct, after_needs = retry[target]
        if needs != after_needs:
            return GuardDifference(target, "needs", needs, after_needs)
        for kind in sorted((set(counts) | set(after_counts)) - {"DIRECT_CHALLENGE"}):
            if counts.get(kind, 0) != after_counts.get(kind, 0):
                return GuardDifference(
                    target, f"{kind} count", counts.get(kind, 0), after_counts.get(kind, 0)
                )
            was, now = cited.get(kind, frozenset()), after_cited.get(kind, frozenset())
            if was != now:
                return GuardDifference(target, f"{kind} comparisons", set(was), set(now))
        try:
            _keep_direct(direct, after_direct)
        except StepVerdictChanged:
            return GuardDifference(
                target,
                "DIRECT_CHALLENGE comparisons",
                [set(r) for r in direct],
                [set(r) for r in after_direct],
            )
    return None


RUN11_BATCH_METADATA: dict[str, Any] = {
    "batch_packet_projection": "canonical-typed-v2",
    "batch_recovery_note": "named-rule-v1",
}


async def replay_run11(
    tmp_path: Path,
    *,
    answers: Sequence[RecordedAnswer] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Run11Replay:
    """Replay Phase 7 first passes of run 11; returns what happened, never raises the
    run's own stop (it is in ``stop``)."""
    expected = run11()
    database = tmp_path / "phase6.sqlite3"
    with gzip.open(DATA / "phase6.sqlite3.gz", "rb") as packed, database.open("wb") as raw:
        shutil.copyfileobj(packed, raw)
    journal = tmp_path / "model-attempts.jsonl"
    shutil.copyfile(DATA / "attempts-prefix.jsonl", journal)  # calls 1-30 (metadata only)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        run = repository.begin_phase7_run(
            expected["assessment_context_id"], attempt_token=expected["attempt_token"]
        )
        context = repository.load_phase7_context(
            run.assessment_id, context_id=run.assessment_context_id
        )
        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(run.assessment_id, snapshot_id=context.snapshot_id),
        )
        budget = WireBudget(journal, limit=MODEL_CALL_LIMIT, category="model")
        reask = StepReask(tmp_path / "step-recoveries.jsonl")
        transport = RecordedTransport(saved_answers() if answers is None else answers)
        configured = LLMCallConfig.model_validate(expected["configuration"]["config"])
        stop: BaseException | None = None
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(transport),
            follow_redirects=False,
            event_hooks={"request": [budget.before_request]},
        ) as client:
            provider = DeepSeekProvider(
                client,
                api_key=PLACEHOLDER_KEY,
                model=configured.model or "",
                max_calls=MODEL_CALL_LIMIT,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )

            def runner() -> SemanticRunner:  # as web.assessment's runner(batch=True)
                return SemanticRunner(
                    provider,
                    config=LLMCallConfig(
                        model=configured.model,
                        temperature=0,
                        # Run 11's batch metadata unless a test selects another
                        # (the ADR-065 replay selects compact-role-display-v1).
                        metadata=dict(RUN11_BATCH_METADATA if metadata is None else metadata),
                    ),
                )

            roles = _ReferenceBatchRolesFactory(runner, budget, reask).bind(
                repository=repository, packet=packet
            )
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
            except Exception as error:  # the run's own stop
                stop = error
        closure = repository.load_role_batch_closure(run.run_id)
        dispatch = repository.role_batch_dispatch_journal(run.run_id)

        def ordinal(attempt: Any) -> int:
            reservation = dispatch.reservation_for(ModelDispatchIntentV1.from_attempt(attempt))
            assert reservation is not None
            return reservation.attempt

        reserved = sorted(closure.attempts, key=ordinal)
        for exchange, attempt in zip(transport.exchanges, reserved, strict=True):
            exchange.semantic_request_hash = attempt.semantic_request_hash
            exchange.configuration_id = attempt.configuration_id
            exchange.recovery_rule = attempt.recovery_rule
            exchange.invocation_id = attempt.invocation_id
        recovery_log = tmp_path / "step-recoveries.jsonl"  # absent when nothing was retried
        recoveries = [
            json.loads(line)
            for line in (recovery_log.read_text() if recovery_log.exists() else "").splitlines()
            if line.strip()
        ]
        return Run11Replay(
            run_id=run.run_id,
            packet=packet,
            exchanges=transport.exchanges,
            recoveries=recoveries,
            outcomes={o.invocation_id: o for o in closure.outcomes},
            stop=stop,
        )
    finally:
        repository.close()
