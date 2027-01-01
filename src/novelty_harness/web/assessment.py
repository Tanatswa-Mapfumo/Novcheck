"""Request-scoped composition of the native assessment pipeline for the alpha."""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import stat
import traceback
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Final, Never, cast
from uuid import uuid4

import httpx
from pydantic import JsonValue

from novelty_harness.adjudication.batch_models import WireLedgerCheckpointV1, WireReservationV2
from novelty_harness.adjudication.compact_display import (
    COMPACT_DISPLAY_VERSION,
    ROLE_PACKET_PROJECTION_KEY,
)
from novelty_harness.adjudication.disagreement_scope import (
    CALL_CONFIRMED_V2,
    COMBINATION_STATEMENT,
    LINKS_TO_COMBINATION,
    SET_ASIDE_FEATURES,
    SETTLED_SEPARATE,
    STRUCTURAL_SCOPE_V2,
    TYPED_DECOMPOSITION,
    TYPED_PARTS,
)
from novelty_harness.adjudication.judge_no_decision import JUDGE_NO_DECISION_KEY, RECORD_NOTE
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION as PHASE7_RECOVERY_INSTRUCTION
from novelty_harness.adjudication.repository import Phase7AdjudicationRepository
from novelty_harness.adjudication.step_recovery import (
    PREVIOUS_ANSWER_KEY,
    PREVIOUS_ANSWER_SELECTOR,
    REJECTED_RULE_MARKER,
    STEP_RECOVERY_KEY,
)
from novelty_harness.application.evidence_phase5 import GRAPH_REF, Phase5EvidenceComponents
from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
from novelty_harness.application.execution_budget import (
    AssessmentCannotFinish,
    AssessmentStoppedAfterDecomposition,
    finish_check,
    graph_target_ids,
    initial_pending_work,
    partition_targets,
    plan_execution_budget,
    require_budget_feasible,
    require_finishable,
)
from novelty_harness.application.models import ReportCompilationRequest, VerticalSliceComponents
from novelty_harness.application.phase7_batch_model_adapter import (
    BatchDefenseModelAdapter,
    BatchProsecutionModelAdapter,
)
from novelty_harness.application.phase7_model_adapter import (
    DefenseModelAdapter,
    EvidenceJudgeModelAdapter,
    ProsecutionModelAdapter,
    RebuttalModelAdapter,
)
from novelty_harness.application.phase8_exports import (
    export_compiled_report,
    export_reader_report,
)
from novelty_harness.application.phase8_model_adapter import ReportModelAdapter
from novelty_harness.application.research import Phase3ResearchComponents
from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.application.understanding import UnderstandingUpdate
from novelty_harness.application.vertical_slice import (
    Phase7VerticalSliceResult,
    Phase8VerticalSliceResult,
    run_vertical_slice,
)
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import TraceStatus
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, SufficiencyAssessment
from novelty_harness.domain.mcu import MCU, MCUGraph
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.evidence.mapping.prompts import (
    MAPPER_PROMPT_VERSION,
    MAPPER_REFERENCE_PROMPT_VERSION,
)
from novelty_harness.evidence.phase6_pipeline import DISCOVERY_HASH_V1, UNIT_RRF_V1
from novelty_harness.evidence.verification.prompts import (
    VERIFIER_PROMPT_VERSION,
    VERIFIER_REFERENCE_PROMPT_VERSION,
)
from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.mcu.overrides import MCUVersion
from novelty_harness.mcu.part_scope import PART_SCOPES
from novelty_harness.mcu.reconciliation import COMBINATION_DISAGREEMENT
from novelty_harness.ports.adjudication import Phase7BatchRoles, Phase7Ports, Phase7TargetRoles
from novelty_harness.ports.execution_budget import (
    BatchDispatchJournalPort,
    ExecutionBudgetPlanV1,
    WireCallSnapshotV1,
    WorkStage,
)
from novelty_harness.ports.llm import UnreadableAnswer
from novelty_harness.ports.models import (
    ContextBlock,
    LLMCallConfig,
    Passage,
    ProviderCallMetadata,
    SourceContent,
    SourceRef,
    StructuredResult,
)
from novelty_harness.ports.reporting import ReportPorts
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.deepseek import (
    TRANSPORT_RETRY_WAIT_SECONDS,
    DeepSeekObservation,
    DeepSeekProvider,
    observation_record,
)
from novelty_harness.providers.epo_ops import EpoOpsProvider
from novelty_harness.providers.http import HTTPRuntime, RetryPolicy
from novelty_harness.providers.openalex_semantic import OpenAlexRetrievalProvider
from novelty_harness.providers.registry import ProviderRegistry
from novelty_harness.reporting.background_notice import (
    BackgroundNotice,
    load_background_notice,
)
from novelty_harness.reporting.direct_match_notice import direct_match_notice
from novelty_harness.reporting.models import ReportGenerationLimits, ReportOptions
from novelty_harness.reporting.patent_notice import PatentNotice, load_patent_notice
from novelty_harness.reporting.prompts import RECOVERY_INSTRUCTION as REPORT_RECOVERY_INSTRUCTION
from novelty_harness.reporting.reader import ReviewFailureIssue, ReviewFailureNotice
from novelty_harness.research.adaptive.scheduling import UNIT_ROUND_ROBIN_V1, UNIT_ROUND_ROBIN_V2
from novelty_harness.research.adaptive.stopping import StoppingPolicy
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.patent_step import RULE as PATENT_RULE
from novelty_harness.research.patent_step import PatentStep
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.provider_queries import (
    PROVIDER_QUERY_CONTRACT,
    ProviderQueryContract,
)
from novelty_harness.research.review_failure import (
    REVIEW_FAILURE_PATH,
    REVIEW_FAILURE_PERMISSION_SOURCE,
    SearchPlanReviewFailure,
)
from novelty_harness.research.revision import SearchPlanReviser
from novelty_harness.research.screening import ScreeningExecutor
from novelty_harness.research.source_guard import RECORD as SOURCE_GUARD_RECORD
from novelty_harness.research.source_guard import SourceGuard, parse_exclusions
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.dispatch_identity import (
    current_dispatch_intent,
    current_dispatch_journal,
)
from novelty_harness.runtime.semantic.reask import StepReask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from novelty_harness.runtime.tracing.models import TraceEvent
from novelty_harness.runtime.wire_records import parse_wire_rows
from novelty_harness.web.config import PHASE6_DEFAULT_MAX_SOURCES_PER_MCU, AlphaSettings
from novelty_harness.web.jobs import atomic_json
from novelty_harness.web.patents import (
    CALLS_PER_PLACE,
    CREDENTIALS_FILE,
    MAX_PLACES,
    PatentAccess,
    PatentCheck,
    patent_check,
    read_credentials,
)
from novelty_harness.web.patents import HOST as PATENT_HOST
from novelty_harness.web.semantic import AlphaSemanticRunner


class PreparedUnderstanding:
    """Replay one actual native understanding operation, without repeating model calls.

    The native consumer drains after each stage. Both the original stage values
    and their distinct updates must survive; the final CIR is a separate update.
    """

    def __init__(
        self,
        request: AssessmentRequest,
        idea: CanonicalIdeaRepresentation,
        sufficiency: SufficiencyAssessment,
        candidates: tuple[MCU, ...],
        graph: MCUGraph,
        updates: tuple[UnderstandingUpdate, ...],
    ) -> None:
        self._request = request.model_copy(deep=True)
        self._idea = idea
        self._sufficiency = sufficiency
        self._candidates = candidates
        self.graph = graph
        versions = [
            artifact
            for update in updates
            for _, artifact in update.artifacts
            if isinstance(artifact, MCUVersion)
        ]
        self.mcu_version_digest: str | None = (
            canonical_hash(versions[0]) if len(versions) == 1 else None
        )
        self._updates = updates
        self._next = 0
        self._pending: UnderstandingUpdate | None = None

    @classmethod
    async def prepare(
        cls,
        request: AssessmentRequest,
        *,
        components: UnderstandingComponents,
        failure_dir: Path,
    ) -> "PreparedUnderstanding":
        failure_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        (failure_dir / "request.json").write_text(request.model_dump_json(indent=2))
        updates: list[UnderstandingUpdate] = []
        stage = "normalize"

        def collect() -> None:
            update = components.drain_understanding_update()
            updates.append(update)
            for name, artifact in update.artifacts:
                (failure_dir / name).write_text(artifact.model_dump_json(indent=2))

        try:
            idea = await components.normalize(request)
            collect()
            stage = "sufficiency"
            sufficiency = await components.analyze(idea)
            collect()
            stage = "decompose"
            candidates = await components.decompose(idea)
            collect()
            stage = "reconcile"
            graph = await components.reconcile(idea, candidates)
            collect()
            return cls(request, idea, sufficiency, candidates, graph, tuple(updates))
        except Exception as error:
            diagnostic = {
                "stage": stage,
                "error_type": type(error).__name__,
                "model_audits": len(components.runner.audits),
                "frames": [
                    {
                        "module": Path(frame.filename).name,
                        "line": frame.lineno,
                        "function": frame.name,
                    }
                    for frame in traceback.extract_tb(error.__traceback__)
                ],
            }
            (failure_dir / "preparation-failure.json").write_text(json.dumps(diagnostic))
            raise
        finally:
            # Also preserve artifacts/audits produced before a failed stage.
            partial = components.drain_understanding_update()
            for name, artifact in partial.artifacts:
                (failure_dir / name).write_text(artifact.model_dump_json(indent=2))
            with (failure_dir / "semantic_calls.jsonl").open("w") as stream:
                for audit in components.runner.audits:
                    stream.write(audit.model_dump_json() + "\n")

    def _advance(self, stage: int, matches: bool) -> None:
        if self._next != stage or self._pending is not None or not matches:
            raise ValueError("prepared understanding request/stage snapshot mismatch")
        self._pending = self._updates[stage]
        self._next += 1

    async def normalize(self, request: AssessmentRequest) -> CanonicalIdeaRepresentation:
        self._advance(0, request == self._request)
        return self._idea

    async def analyze(self, idea: CanonicalIdeaRepresentation) -> SufficiencyAssessment:
        self._advance(1, idea == self._idea)
        return self._sufficiency

    async def decompose(self, idea: CanonicalIdeaRepresentation) -> tuple[MCU, ...]:
        self._advance(2, idea == self._idea)
        return self._candidates

    async def reconcile(
        self, idea: CanonicalIdeaRepresentation, candidates: Sequence[MCU]
    ) -> MCUGraph:
        self._advance(3, idea == self._idea and tuple(candidates) == self._candidates)
        return self.graph

    def drain_understanding_update(self) -> UnderstandingUpdate:
        update = self._pending
        self._pending = None
        return update if update is not None else UnderstandingUpdate()


_HOSTS: Final = {
    "model": frozenset({"api.deepseek.com"}),
    "research": frozenset({"api.openalex.org", "api.crossref.org"}),
    "patent": frozenset({PATENT_HOST}),  # ADR-152
}


class WireBudget:
    """Reserve each actual HTTP attempt durably before httpx dispatches it.

    A reserved attempt remains counted even when the worker dies in flight.
    No response bodies, query text, headers or credentials enter this journal.
    """

    def __init__(self, path: Path, *, limit: int, category: str) -> None:
        self.path, self.limit, self.category = path, limit, category
        self.exhausted = False
        self._native_journal: BatchDispatchJournalPort | None = None

    @property
    def journal_id(self) -> str:
        return "legacywire_" + canonical_hash(
            {"path": str(self.path.absolute()), "category": self.category}
        )

    @property
    def journal_scope(self) -> str:
        return self.category

    def _metadata(self, text: str) -> tuple[dict[str, JsonValue], ...]:
        allowed = _HOSTS.get(self.category, _HOSTS["research"])
        return parse_wire_rows(
            text,
            category=self.category,
            journal_id=self.journal_id,
            journal_scope=self.journal_scope,
            allowed_hosts=allowed,
        )

    def snapshot(self) -> WireCallSnapshotV1:
        """Read a complete locked journal without creating, rewriting or refunding it."""
        try:
            descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            rows: tuple[dict[str, JsonValue], ...] = ()
        else:
            with os.fdopen(descriptor, "r") as stream:
                fcntl.flock(stream.fileno(), fcntl.LOCK_SH)
                rows = self._metadata(stream.read())
        count = len(rows)
        prefix: list[JsonValue] = list(rows)
        return WireCallSnapshotV1(
            journal_id=self.journal_id,
            prefix_digest=canonical_hash(prefix),
            last_ordinal=count,
            limit=self.limit,
            reserved_count=count,
            remaining=max(0, self.limit - count),
        )

    def checkpoint(self, journal: BatchDispatchJournalPort) -> WireLedgerCheckpointV1:
        # Caller quiesces native work first. Never manufacture a journal from a restored DB.
        descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "r") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_SH)
            rows = self._metadata(stream.read())
            return journal.checkpoint(self.journal_id, self.journal_scope, rows)

    async def before_request(self, request: httpx.Request) -> None:
        allowed = _HOSTS.get(self.category, _HOSTS["research"])
        if request.url.scheme != "https" or request.url.host not in allowed:
            raise ValueError("outbound endpoint is not configured for the alpha")
        intent = current_dispatch_intent() if self.category == "model" else None
        bound_journal = current_dispatch_journal() if self.category == "model" else None
        if (intent is None) != (bound_journal is None):
            raise ValueError("model dispatch identity/journal binding is incomplete")
        if intent is not None and bound_journal is not None:
            if (
                request.method != "POST"
                or request.url.path != "/chat/completions"
                or request.url.username
                or request.url.password
                or request.url.query
            ):
                raise ValueError("batch request is not the configured model endpoint operation")
            bound_journal.verify_intent(intent)
            self._native_journal = bound_journal
        journal = self._native_journal if self.category == "model" else None
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a+") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            stream.seek(0)
            rows = self._metadata(stream.read())
            if journal is not None:
                journal.verify_prefix(self.journal_id, self.journal_scope, rows)
            if intent is not None and bound_journal is not None:
                # Recheck after acquiring the journal; no SQL transaction waited for this lock.
                bound_journal.verify_intent(intent)
            if len(rows) >= self.limit:
                self.exhausted = True
                raise BudgetExhausted("Private alpha actual-attempt budget exhausted")
            reservation: WireReservationV2 | None = None
            row: dict[str, JsonValue]
            if intent is not None:
                attempt = intent.attempt
                reservation = WireReservationV2(
                    journal_id=self.journal_id,
                    journal_scope=self.journal_scope,
                    attempt=len(rows) + 1,
                    reservation_id="wirereservation_" + uuid4().hex,
                    invocation_id=attempt.invocation_id,
                    configuration_id=attempt.configuration_id,
                    run_id=attempt.run_id,
                    assessment_id=attempt.assessment_id,
                    assessment_context_id=attempt.assessment_context_id,
                    phase6_snapshot_id=attempt.phase6_snapshot_id,
                    reserved_at=utc_now(),
                    host=request.url.host,
                    wire_request_digest=canonical_hash(
                        {
                            "method": request.method,
                            "url": str(request.url),
                            "body_sha256": hashlib.sha256(request.content).hexdigest(),
                        }
                    ),
                )
                row = reservation.model_dump(mode="json")
            else:
                row = {
                    "attempt": len(rows) + 1,
                    "category": self.category,
                    "reserved_at": utc_now().isoformat(),
                    "host": request.url.host,
                    "outcome": "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED",
                }
            stream.write(json.dumps(row) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            if reservation is not None and bound_journal is not None:
                bound_journal.mirror_reservation(reservation)


class LiveUsageJournal:
    """Append each finished model call's usage (hash, model, tokens, outcome) at once.

    Observer only: lets an operator watch real spend during a run. The end-of-run
    model-observations.jsonl remains the authoritative full record.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def __call__(self, observation: DeepSeekObservation) -> None:
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(observation_record(observation)) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


class RepeatedKeysJournal:
    """ADR-139: one line per answer read once despite repeated identical top-level keys.

    Request hash and key names only, never answer text (0o600, append).
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def __call__(self, request_hash: str, keys: tuple[str, ...]) -> None:
        record = {"schema_version": 1, "request_hash": request_hash, "keys": list(keys)}
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(record) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


class UnreadableAnswerJournal:
    """ADR-060 (reference profile): append each unreadable model answer at once.

    One JSON line per answer (request hash, finish reason, kind, length and the exact
    text) in a 0o600 file, so a cut-off or unparsable answer can be inspected without
    repeating the paid call. The adapter never passes text containing the credential.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def __call__(self, answer: UnreadableAnswer) -> None:
        record = {
            "schema_version": 1,
            "request_hash": answer.request_hash,
            "finish_reason": answer.finish_reason,
            "kind": answer.kind,
            "characters": len(answer.text),
            "text": answer.text,
        }
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(record) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


class ExecutionBudgetPlanRecorder:
    """Preserve each canonical plan once without replacing earlier evidence."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir

    def record(self, plan: ExecutionBudgetPlanV1) -> None:
        identity = "execbudget_" + canonical_hash(plan.model_dump(mode="json", exclude={"plan_id"}))
        if plan.plan_id != identity:
            raise ValueError("execution budget plan identity differs from its contents")
        encoded = (canonical_json(plan) + "\n").encode("utf-8")
        directory = self.data_dir / "execution-budget-plans"
        created = False
        try:
            directory.mkdir(mode=0o700)
            created = True
        except FileExistsError:
            pass
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            directory_fd = os.open(directory, flags)
        except OSError as error:
            raise ValueError("execution budget plan directory must be a real directory") from error
        try:
            if created:
                parent_fd = os.open(self.data_dir, flags)
                try:
                    os.fsync(parent_fd)
                finally:
                    os.close(parent_fd)
            filename = identity + ".json"
            try:
                descriptor = os.open(
                    filename,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory_fd,
                )
            except FileExistsError:
                try:
                    descriptor = os.open(
                        filename,
                        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                        dir_fd=directory_fd,
                    )
                except OSError as error:
                    raise ValueError("existing budget plan must be a regular file") from error
                with os.fdopen(descriptor, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if (
                        not stat.S_ISREG(info.st_mode)
                        or info.st_size != len(encoded)
                        or stream.read(len(encoded) + 1) != encoded
                    ):
                        raise ValueError("existing execution budget plan differs; preserved")
            else:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.fsync(directory_fd)
        finally:
            os.close(directory_fd)


@dataclass(frozen=True, slots=True)
class _ReferenceBatchRolesFactory:
    runner: Callable[[], SemanticRunner]
    budget: WireBudget
    reask: StepReask | None = None

    def bind(
        self, *, repository: Phase7AdjudicationRepository, packet: AdjudicationCasePacket
    ) -> Phase7BatchRoles:
        return Phase7BatchRoles(
            BatchProsecutionModelAdapter(self.runner(), repository=repository, reask=self.reask),
            BatchDefenseModelAdapter(self.runner(), repository=repository, reask=self.reask),
            partition_targets(tuple(packet.target_ids)),
            self.budget,
        )


REASK_MARKER = "\nRecovery policy "
# Phase 7 role and batch retries and the Phase 8 schema recovery use fixed texts of
# their own (a batch retry adds an allowed rule constant after it).
# ADR-089: a patch retry carries no recovery instruction; its note starts at the rule.
REASK_MARKERS = (
    REASK_MARKER,
    PHASE7_RECOVERY_INSTRUCTION,
    REPORT_RECOVERY_INSTRUCTION,
    REJECTED_RULE_MARKER,
)
REASK_NOTE_POLICY = "alpha-reask-note-journal-v1"
REASK_NOTE_CAP = 8000


class _AuditedModelProvider:
    """Persist the already credential-checked provider result before native validation.

    This makes a rejected draft inspectable without repeating the paid call.
    Native schema and grounding validators still decide whether it is usable.
    """

    def __init__(
        self, provider: DeepSeekProvider, path: Path, *, journal_notes: bool = False
    ) -> None:
        self.provider, self.path = provider, path
        # Reference profile only: journal the full re-ask note of every retry request.
        self.journal_notes = journal_notes
        self.journal_failures = 0

    def _journal_note(
        self, task: str, context: Sequence[ContextBlock], request_hash: str | None
    ) -> None:
        """Append the re-ask note a request carries (its trusted instruction from the
        first REASK_MARKER on). The note is application-authored by design (fixed
        notes, schema paths, positions, enum values); the rejected proposal travels in
        an untrusted context block and is never read here. Request bytes are unchanged."""
        notes = [
            b.text[min(b.text.index(m) for m in REASK_MARKERS if m in b.text) :]
            for b in context
            if b.trusted_instruction and any(m in b.text for m in REASK_MARKERS)
        ]
        if not notes:
            return
        note = "\n".join(notes)
        row = {
            "policy": REASK_NOTE_POLICY,
            "task": task,
            "request_hash": request_hash,
            "note_sha256": hashlib.sha256(note.encode()).hexdigest(),
            "note_characters": len(note),
            "note": note[:REASK_NOTE_CAP],
            "truncated": len(note) > REASK_NOTE_CAP,
        }
        target = self.path.parent / "reask-notes.jsonl"
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(row) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    @property
    def name(self) -> str:
        return self.provider.name

    def unreadable_answer(self, request_hash: str) -> UnreadableAnswer | None:
        """ADR-060: the adapter's kept unreadable answer (reference profile only)."""
        return self.provider.unreadable_answer(request_hash)

    async def generate_structured(
        self,
        *,
        task: str,
        schema: dict[str, JsonValue],
        context: Sequence[ContextBlock],
        config: LLMCallConfig,
    ) -> StructuredResult:
        try:
            result = await self.provider.generate_structured(
                task=task, schema=schema, context=context, config=config
            )
        except BaseException:
            self._journal_best_effort(task, context, None)
            raise
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(
                json.dumps({"task": task, "result": result.model_dump(mode="json")}) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        self._journal_best_effort(task, context, result.call.request_hash)
        return result

    def _journal_best_effort(
        self, task: str, context: Sequence[ContextBlock], request_hash: str | None
    ) -> None:
        """The note journal is diagnostic: it never fails a call or replaces an error.
        A write failure is counted instead (``journal_failures``)."""
        if not self.journal_notes:
            return
        try:
            self._journal_note(task, context, request_hash)
        except Exception:
            self.journal_failures += 1


class MetadataOnlyResolver:
    name = "alpha-provider-metadata-only"

    async def resolve(self, source_ref: SourceRef) -> SourceContent:
        now = utc_now()
        return SourceContent(
            source=source_ref,
            text=None,
            content_type=None,
            call=ProviderCallMetadata(
                provider_name=self.name,
                provider_version="v1",
                started_at=now,
                finished_at=now,
                request_hash=canonical_hash(source_ref),
                status=TraceStatus.SUCCESS,
            ),
        )

    async def resolve_passage(self, source_ref: SourceRef, locator: str) -> Passage:
        raise ValueError("No full-text resolver is configured for this private alpha")


class _BatchOnlyRolePort:
    """ADR-056 review M3: on the reference profile first-pass roles run only through
    the guarded batch adapters (``batch_roles_factory`` is always bound), so the
    single-role ports are never called; this fails closed if one ever is."""

    async def propose(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("reference profile roles run only through the batch path")


class _UnusedLegacyPorts:
    async def plan(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("unused legacy planner invoked")

    async def review(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("unused legacy reviewer invoked")

    async def map(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("unused legacy mapper invoked")

    async def verify(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("unused legacy verifier invoked")

    async def adjudicate(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("unused legacy adjudicator invoked")


class _ProgressSink:
    def __init__(self, progress: Callable[[str], None]) -> None:
        self.progress = progress

    def emit(self, event: TraceEvent) -> None:
        self.progress(event.stage.value.replace("_", " ").capitalize())


@dataclass(frozen=True, slots=True)
class AlphaAssessmentResult:
    assessment_id: str
    report_id: str
    outputs: dict[str, Path]


# ADR-105: the job output of a run that stopped at the Phase 7 freeze.
FROZEN_FORMAT = "frozen"
SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")


def _frozen_result(
    result: Phase7VerticalSliceResult, data_dir: Path, progress: Callable[[str], None]
) -> AlphaAssessmentResult:
    """The frozen record the separate zero-call report step starts from: the frozen
    adjudication's identity and the sha256 of the store it lives in. Nothing else is
    written, and the store is not opened again by this job."""
    store = result.run_dir / GRAPH_REF
    # The store must be whole and closed: a side file would hold writes its hash misses.
    if any(store.with_name(store.name + side).exists() for side in SQLITE_SIDE_FILES):
        raise RuntimeError("frozen store has a journal side file")
    with store.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256")
    record: dict[str, JsonValue] = {
        "contract_kind": "private-alpha-frozen-stop-v1",
        "assessment_id": str(result.record.assessment_id),
        "adjudication_id": result.adjudication.adjudication_id,
        "phase7_run_id": result.adjudication.run_id,
        "store": str(store.relative_to(data_dir)),
        "frozen_store_sha256": digest.hexdigest(),
        "report_step_owed": True,
    }
    # The submission the report step takes its idea text from, bound by its sha256.
    request = data_dir / "request.json"
    if request.is_file() and not request.is_symlink():
        with request.open("rb") as stream:
            record["request_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    path = data_dir / "frozen.json"
    atomic_json(path, record)
    progress("Frozen; the report is written afterwards at no cost")
    return AlphaAssessmentResult(
        str(result.record.assessment_id),
        result.adjudication.adjudication_id,
        {FROZEN_FORMAT: path},
    )


# ADR-062: the export name of a recorded search-plan review failure.
REVIEW_FAILURE_FORMAT = "search-plan-review-failure.json"


def bound_review_failure(
    run_dir: Path,
    repository: SqlAlchemyEvidenceGraphRepository,
    *,
    assessment_id: str,
    assessment_context_id: str,
    permission_id: str | None,
) -> SearchPlanReviewFailure | None:
    """ADR-062: the run's recorded review failure, or None when there is none.

    A present record must name this job's permission and bind the plan sealed into the
    Phase 7 context the report was compiled from (still unreviewed, same hash)."""
    path = run_dir / REVIEW_FAILURE_PATH
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError("search-plan review failure record is not a regular file")
    failure = SearchPlanReviewFailure.model_validate_json(path.read_text(encoding="utf-8"))
    plan = repository.load_phase7_context(
        assessment_id, context_id=assessment_context_id
    ).manifest.research_plan
    if (
        permission_id is None
        or failure.permission_id != permission_id
        or failure.assessment_id != assessment_id
        or plan is None
        or not failure.binds(plan)
    ):
        raise ValueError("search-plan review failure does not bind the sealed plan and permission")
    return failure


def review_failure_notice(failure: SearchPlanReviewFailure) -> ReviewFailureNotice:
    """The reader report's view of a bound review failure (ADR-062)."""
    return ReviewFailureNotice(
        plan_hash=failure.plan_hash,
        final_review_id=failure.final_review_id,
        permission_id=failure.permission_id,
        open_material_issues=tuple(
            ReviewFailureIssue(
                issue_id=i.issue_id, category=i.category.value, explanation=i.explanation
            )
            for i in failure.open_material_issues
        ),
        unlisted_material_count=failure.unlisted_material_count,
    )


def per_mcu_research_planning(execution_profile: str) -> bool:
    """ADR-054: only the explicit reference profile plans and revises per MCU."""
    return execution_profile == "private-alpha-reference-batch-v1"


def provider_query_contract(execution_profile: str) -> ProviderQueryContract | None:
    """ADR-061: only the explicit reference profile plans and revises under the
    provider query contract (strategist batch v3, reviser slice v3)."""
    if execution_profile == "private-alpha-reference-batch-v1":
        return PROVIDER_QUERY_CONTRACT
    return None


def search_context_rule(execution_profile: str) -> bool:
    """ADR-066: only the explicit reference profile states the idea-context rule
    (strategist batch v4, reviser slice v4 and plan-wide v2, critic v6)."""
    return execution_profile == "private-alpha-reference-batch-v1"


def phase3_known_tail(
    mcu_count: int, *, per_mcu_planning: bool
) -> tuple[tuple[WorkStage, str], ...]:
    """Known Phase 3 work before research. Per-MCU planning counts one planner call per
    MCU; applicability is not known yet, so every MCU is counted (an upper bound)."""
    planners: tuple[tuple[WorkStage, str], ...] = (
        tuple(("PLANNER", f"phase3:plan:{i}") for i in range(mcu_count))
        if per_mcu_planning
        else (("PLANNER", "phase3:plan"),)
    )
    return (("FAMILY", "phase3:family"), *planners, ("SEARCH_CRITIC", "phase3:critic"))


async def run_live_assessment(
    request: AssessmentRequest,
    *,
    settings: AlphaSettings,
    data_dir: Path,
    progress: Callable[[str], None],
) -> AlphaAssessmentResult:
    """The independent native worker supervisor additionally enforces the deadline."""
    model_budget = WireBudget(
        data_dir / "model-attempts.jsonl", limit=settings.max_model_calls, category="model"
    )
    research_budget = WireBudget(
        data_dir / "research-attempts.jsonl", limit=settings.max_provider_calls, category="research"
    )
    patent_access = None  # ADR-152: its own key file, client and journal; refused first
    if settings.patent_search_requests is not None:
        patent_access = PatentAccess(
            *read_credentials(settings.data_dir.parent / CREDENTIALS_FILE),
            budget=WireBudget(
                data_dir / "patent-attempts.jsonl",
                limit=settings.patent_search_requests,
                category="patent",
            ),
        )
    async with (
        httpx.AsyncClient(
            timeout=httpx.Timeout(180, connect=15),
            follow_redirects=False,
            event_hooks={"request": [model_budget.before_request]},
        ) as model_client,
        httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=15),
            follow_redirects=False,
            event_hooks={"request": [research_budget.before_request]},
        ) as research_client,
        asyncio.timeout(settings.deadline_seconds) as run_clock,
        contextlib.nullcontext()
        if patent_access is None
        else httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=15),
            follow_redirects=False,
            event_hooks={"request": [patent_access.budget.before_request]},
        ) as patent_client,
    ):
        result = await _run_with_clients(
            request,
            settings=settings,
            data_dir=data_dir,
            progress=progress,
            model_client=model_client,
            research_client=research_client,
            model_budget=model_budget,
            run_ends=run_clock.when(),
            patents=None
            if patent_access is None or patent_client is None
            else (patent_access, patent_client),
        )
        if model_budget.exhausted:
            raise BudgetExhausted("Model budget exhausted; no completed assessment claimed")
        return result


async def _run_with_clients(
    request: AssessmentRequest,
    *,
    settings: AlphaSettings,
    data_dir: Path,
    progress: Callable[[str], None],
    model_client: httpx.AsyncClient,
    research_client: httpx.AsyncClient,
    model_budget: WireBudget | None = None,
    run_ends: float | None = None,
    patents: tuple[PatentAccess, httpx.AsyncClient] | None = None,
) -> AlphaAssessmentResult:
    reference_profile = settings.execution_profile == "private-alpha-reference-batch-v1"
    per_mcu_planning = per_mcu_research_planning(settings.execution_profile)
    if reference_profile and (
        model_budget is None
        or model_budget.category != "model"
        or model_budget.limit != settings.max_model_calls
        or model_budget.path.absolute() != (data_dir / "model-attempts.jsonl").absolute()
        or model_client.event_hooks["request"] != [model_budget.before_request]
    ):
        raise ValueError("reference composition requires its identified actual wire hook")
    wire_budget = model_budget or WireBudget(
        data_dir / "model-attempts.jsonl", limit=settings.max_model_calls, category="model"
    )
    plan_recorder = ExecutionBudgetPlanRecorder(data_dir) if reference_profile else None
    # ADR-056: one guarded fixed-note re-ask per model step, reference profile only;
    # every noted rejection is appended to step-recoveries.jsonl at once.
    step_reask = StepReask(data_dir / "step-recoveries.jsonl") if reference_profile else None
    # ADR-059: a per-run Phase 6 source limit (reference profile, live smoke only,
    # tightening only) is recorded in the job before any model work. Absent: default.
    per_run_sources = settings.phase6_max_sources_per_mcu if reference_profile else None
    # ADR-062: the owner's per-run permission to record a failed search-plan review and
    # continue (reference profile, marked live smoke run only). Absent: BLOCKED stops.
    review_permission = settings.search_review_failure_permission if reference_profile else None
    # ADR-064: the owner's one-run peak-hours permission and the peak prices it ran at.
    peak_permission = settings.peak_hours_permission if reference_profile else None
    # ADR-068: per-run search documents and page floor (reference profile, marked live
    # smoke run only; the settings validator enforces both). Absent: 12 and v1 paging.
    search_documents = settings.search_max_documents if reference_profile else None
    search_page_floor = settings.search_page_floor if search_documents is not None else None
    run_settings: dict[str, object] = {}
    if reference_profile and settings.max_targets is not None:  # ADR-113
        run_settings |= {
            "max_targets": settings.max_targets,
            "assumed_input_tokens_per_call": settings.assumed_input_tokens_per_call,
            "stop_after_decomposition": settings.stop_after_decomposition,
            "finish_check_source": "live-smoke per-run owner approval (ADR-113)",
        }
        if settings.probe_full_run_calls is not None:
            run_settings["probe_full_run_calls"] = settings.probe_full_run_calls
    if reference_profile and settings.decomposition_scope != "original":  # ADR-114
        run_settings |= {"decomposition_scope": settings.decomposition_scope}
    if reference_profile and settings.disagreement_scope != "every-target":  # ADR-121
        run_settings |= {
            "disagreement_scope": settings.disagreement_scope,
            "disagreement_global_mode": "g0",
            "disagreement_scope_source": "live-smoke per-run owner approval (ADR-121)",
        }
        if settings.verdict_rule_names:  # ADR-125 onward
            run_settings["verdict_rules"] = list(settings.verdict_rule_names)
    if per_run_sources is not None:
        run_settings |= {
            "phase6_max_sources_per_mcu": per_run_sources,
            "phase6_default_max_sources_per_mcu": PHASE6_DEFAULT_MAX_SOURCES_PER_MCU,
            "source": "live-smoke per-run setting (ADR-059, tightening only)",
        }
    if review_permission is not None:
        run_settings |= {
            "search_review_failure_permission": review_permission,
            "search_review_failure_permission_source": REVIEW_FAILURE_PERMISSION_SOURCE,
        }
    if peak_permission is not None:
        run_settings |= {
            "peak_hours_permission": peak_permission,
            "peak_price_input_per_mtok": settings.peak_price_input_per_mtok,
            "peak_price_output_per_mtok": settings.peak_price_output_per_mtok,
            "peak_hours_permission_source": "live-smoke one-run owner permission (ADR-064)",
        }
    if search_documents is not None:
        run_settings |= {
            "search_max_documents": search_documents,
            "search_default_max_documents": settings.max_documents,
            "search_page_floor": search_page_floor,
            "search_scheduling": UNIT_ROUND_ROBIN_V2,
            "search_documents_source": "live-smoke per-run owner approval (ADR-068)",
        }
    stop_after_freeze = reference_profile and settings.stop_after_freeze
    if stop_after_freeze:
        run_settings |= {
            "stop_after_freeze": True,
            "stop_after_freeze_source": "live-smoke per-run owner approval (ADR-105)",
        }
    if settings.answer_recovery_names:  # ADR-139: never omitted when selected
        run_settings["answer_recovery"] = list(settings.answer_recovery_names)
    patent_requests = settings.patent_search_requests if reference_profile else None
    if (patent_requests is None) != (patents is None):
        raise ValueError("a patent search needs its key file and its own client")
    if patent_requests is not None:  # ADR-152
        run_settings |= {
            "patent_search": PATENT_RULE,
            "patent_search_requests": patent_requests,
            "patent_extra_calls_at_most": CALLS_PER_PLACE * MAX_PLACES,
            "patent_search_source": "live-smoke per-run owner approval (ADR-152)",
        }
    if run_settings:
        (data_dir / "run-settings.json").write_text(json.dumps(run_settings) + "\n")
    repeats_read_once = "duplicate-keys-identical-v1" in settings.answer_recovery_names
    provider = DeepSeekProvider(
        model_client,
        api_key=settings.api_key.get_secret_value(),
        model=settings.model,
        max_calls=settings.max_model_calls,
        max_output_tokens=settings.max_output_tokens,
        on_observation=LiveUsageJournal(data_dir / "model-usage-live.jsonl"),
        # ADR-060: keep the text of an unreadable answer, reference profile only.
        on_unreadable=UnreadableAnswerJournal(data_dir / "model-unreadable.jsonl")
        if reference_profile
        else None,
        # ADR-085: one resend after a transport failure, reference profile only.
        transport_retry_wait_seconds=TRANSPORT_RETRY_WAIT_SECONDS if reference_profile else None,
        # ADR-139 (opt-in): identical repeated top-level keys read once, journalled.
        identical_top_level_repeats=repeats_read_once,
        on_repeated_keys=RepeatedKeysJournal(data_dir / "model-repeated-keys.jsonl")
        if repeats_read_once
        else None,
    )
    runners: list[SemanticRunner] = []
    audited_provider = _AuditedModelProvider(
        provider, data_dir / "model-results.jsonl", journal_notes=reference_profile
    )

    def runner(
        *, thinking: bool = False, batch: bool = False, compact_role: bool = False
    ) -> SemanticRunner:
        metadata: dict[str, JsonValue] = (
            {"deepseek_thinking": "enabled", "deepseek_reasoning_effort": "low"} if thinking else {}
        )
        if compact_role:
            # ADR-065 / ADR-049 amendment, reference profile only: the compact display
            # and the ADR-065 rebuttal and judge versions it selects.
            metadata[ROLE_PACKET_PROJECTION_KEY] = COMPACT_DISPLAY_VERSION
            # ADR-083/084/089/098: a rebuttal or judge attempt 2 names attempt 1's rule
            # and entries; for a list rule it asks only for the corrected lists, and for
            # a wrong enum value only for the corrected fields.
            metadata[STEP_RECOVERY_KEY] = "patch-fields-v1"
            # ADR-099: a judge answer still refused after its retry is recorded as no
            # judge decision for that part and order, and the run goes on.
            metadata[JUDGE_NO_DECISION_KEY] = RECORD_NOTE
            # A named whole-answer retry shows attempt 1's answer (Proposed).
            metadata[PREVIOUS_ANSWER_KEY] = PREVIOUS_ANSWER_SELECTOR
        if batch:
            # Reference profile only: the compact display selects the ADR-065 batch
            # versions (p7-batch-*-v3); without it batches keep canonical-typed-v2.
            metadata["batch_packet_projection"] = COMPACT_DISPLAY_VERSION
            # Batch attempt 2 names attempt 1's rejected rule (bound in the batch store);
            # under the passage rule it asks only for the corrected lists (ADR-087).
            metadata["batch_recovery_note"] = "patch-v1"
        result = SemanticRunner(
            audited_provider,
            config=LLMCallConfig(
                model=settings.model,
                temperature=0,
                metadata=metadata,
            ),
        )
        runners.append(result)
        return result

    data_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    runtime = HTTPRuntime(research_client)
    try:
        progress("Understanding the submitted idea")
        understanding_runner = AlphaSemanticRunner(
            audited_provider,
            config=LLMCallConfig(
                model=settings.model,
                metadata={"deepseek_thinking": "enabled", "deepseek_reasoning_effort": "low"},
            ),
            recovery_dir=data_dir,
            # ADR-056: the sufficiency re-proposal guard, reference profile only.
            step_guards=reference_profile,
            # ADR-139 (opt-in): one retry of an unreadable decomposition answer.
            decomposition_unreadable_retry=(
                "decomposition-unreadable-retry-v1" in settings.answer_recovery_names
            ),
        )
        runners.append(understanding_runner)
        prepared = await PreparedUnderstanding.prepare(
            request,
            components=UnderstandingComponents(
                understanding_runner,
                reconciliation_profile="mcu-reference-plan-v1"
                if reference_profile
                else "legacy-v1",
                # ADR-071 (Accepted): unstated part kinds, reference profile only.
                intake_prompts="intake-v2" if reference_profile else "intake-v1",
                # ADR-114: parts are only what the idea is and does (selected runs only).
                part_scope=reference_profile and settings.decomposition_scope in PART_SCOPES,
                # ADR-118: part-scope-v2 pairs the two readings by mutual best match.
                # ADR-120: part-scope-v3 pairs them as the alignment call confirms.
                alignment_rule="mutual-best-v1"
                if reference_profile and settings.decomposition_scope == "part-scope-v2"
                # ADR-120 amendment: research rule call-confirmed-v2 (tie corroboration).
                else "call-confirmed-v2"
                if reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and CALL_CONFIRMED_V2 in settings.verdict_rule_names
                else "call-confirmed-v1"
                if reference_profile and settings.decomposition_scope == "part-scope-v3"
                else "exact-scope-v1",
                # ADR-119: part-scope-v3 also sets aside steps and the whole
                # configuration, each written to part-scope-v1.json.
                structural_scope=reference_profile
                and settings.decomposition_scope == "part-scope-v3",
                on_structural_set_aside=understanding_runner.record_structural_set_asides
                if reference_profile and settings.decomposition_scope == "part-scope-v3"
                else None,
                # ADR-128 (research rule set-aside-features-v1 only).
                carry_set_aside_features=reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and SET_ASIDE_FEATURES in settings.verdict_rule_names,
                # ADR-119 amendment (research rule structural-scope-v2 only).
                keep_shared_steps=reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and STRUCTURAL_SCOPE_V2 in settings.verdict_rule_names,
                # ADR-129 (research rules combination-statement-v1 and
                # link-differences-to-combination-v1 only).
                combination_links_rule5=reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and COMBINATION_STATEMENT in settings.verdict_rule_names,
                links_to_combination=reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and LINKS_TO_COMBINATION in settings.verdict_rule_names,
                # ADR-132 (research rule settled-partner-separate-v1 only).
                separate_settled=reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and SETTLED_SEPARATE in settings.verdict_rule_names,
                # ADR-130 (research rule typed-parts-v1 only).
                on_typed_attributes=understanding_runner.record_typed_attributes
                if reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and TYPED_PARTS in settings.verdict_rule_names
                else None,
                # ADR-140 (research rule typed-decomposition-v1 only).
                on_typed_decomposition=understanding_runner.record_typed_decomposition
                if reference_profile
                and settings.decomposition_scope == "part-scope-v3"
                and TYPED_DECOMPOSITION in settings.verdict_rule_names
                else None,
            ),
            failure_dir=data_dir / "preparation",
        )
        target_ids = graph_target_ids(prepared.graph)
        partition = partition_targets(
            target_ids,
            profile="phase7-role-batch-v1" if reference_profile else "legacy-v1",
            max_targets=8 if reference_profile else 1,
        )
        pending = initial_pending_work(
            prepared.graph,
            partition,
            known_tail=phase3_known_tail(
                len(prepared.graph.mcus), per_mcu_planning=per_mcu_planning
            ),
            mcu_version_digest=getattr(prepared, "mcu_version_digest", None),
        )
        budget_plan = plan_execution_budget(
            graph=prepared.graph,
            snapshot=wire_budget.snapshot(),
            partition=partition,
            pending=pending,
        )
        (data_dir / "execution-budget-plan-v1.json").write_text(
            budget_plan.model_dump_json(indent=2)
        )
        if plan_recorder is not None:
            plan_recorder.record(budget_plan)
        probe = reference_profile and settings.stop_after_decomposition
        if not probe:  # a probe is judged by the finish check against the full run's cap
            require_budget_feasible(budget_plan)
        patent: PatentCheck | None = None
        if reference_profile and settings.max_targets is not None:
            # ADR-113: refuse a run that cannot be expected to reach the freeze before
            # any research, counting what every finished run also needs.
            check = finish_check(
                budget_plan,
                parts=len(prepared.graph.mcus),
                sources_per_part=per_run_sources or PHASE6_DEFAULT_MAX_SOURCES_PER_MCU,
                documents=search_documents or settings.max_documents,
                max_targets=settings.max_targets,
                assumed_input_tokens_per_call=settings.assumed_input_tokens_per_call,
                full_run_calls=settings.probe_full_run_calls if probe else None,
                every_target_judged=settings.disagreement_scope == "scoped-v1",
            )
            record = check.as_json()
            if patent_requests is not None:  # ADR-152
                patent = patent_check(
                    check,
                    requests=patent_requests,
                    sources_per_part=per_run_sources or PHASE6_DEFAULT_MAX_SOURCES_PER_MCU,
                    documents=search_documents or settings.max_documents,
                )
                record["patents"] = patent.as_json()
            if reference_profile and settings.decomposition_scope in PART_SCOPES:
                # ADR-114: what became of every candidate a part-scope re-ask named
                # (counts only; per candidate in part-scope-v1.json).
                record["part_scope"] = cast(JsonValue, understanding_runner.part_scope_summary())
                # ADR-116: a reconciliation disagreement caps every output at exploratory;
                # shown here (counts only) so it never passes silently. Refuses nothing.
                disagreements = prepared.graph.unresolved_disagreements
                record["decomposition_disagreements"] = {
                    "unresolved": len(disagreements),
                    "combination_links": sum(
                        d.startswith(COMBINATION_DISAGREEMENT) for d in disagreements
                    ),
                }
            atomic_json(data_dir / "finish-check-v1.json", record)
            require_finishable(budget_plan, check)
            if patent is not None and patent.refusals:
                raise AssessmentCannotFinish(budget_plan, replace(check, refusals=patent.refusals))
            if settings.stop_after_decomposition:
                raise AssessmentStoppedAfterDecomposition(check)
        registry = ProviderRegistry()
        openalex = OpenAlexRetrievalProvider(runtime)
        crossref = CrossrefRetrievalProvider(runtime)
        source_guard: SourceGuard | None = None
        if reference_profile and settings.source_guard == "source-guard-v1":
            # ADR-137: every page from either provider passes the guard first.
            source_guard = SourceGuard(
                cutoff=request.as_of,
                excluded=parse_exclusions(settings.excluded_sources),
                record=data_dir / SOURCE_GUARD_RECORD,
            )
            for search in (openalex, crossref):
                search.set_source_guard(source_guard)
        for search in (openalex, crossref):
            registry.register(search, search.descriptor, compiler=search.compiler)
        policy = CoveragePolicy.standard()
        limits = BudgetLimits(
            max_provider_calls=settings.max_provider_calls,
            max_retrieved_documents=search_documents or settings.max_documents,
            max_deep_search_rounds=settings.max_deep_rounds,
            max_full_text_fetches=0,
            max_elapsed_seconds=settings.deadline_seconds,
        )

        def time_to_spare() -> bool:
            """At least half of the run's time must be left for the steps still to come."""
            return (
                run_ends is not None
                and run_ends - asyncio.get_running_loop().time() >= settings.deadline_seconds / 2
            )

        patent_step: PatentStep | None = None
        if patents is not None and patent is not None and patent_requests is not None:  # ADR-152
            access, patent_client = patents
            epo = EpoOpsProvider(
                HTTPRuntime(patent_client, policy=RetryPolicy(max_attempts=1)),
                key=access.key,
                secret=access.secret,
            )
            epo.set_source_guard(source_guard)
            patent_step = PatentStep(
                epo, max_requests=patent_requests, guard=source_guard, time_to_spare=time_to_spare
            )
        targets = (
            {}
            if reference_profile
            else {
                target: Phase7TargetRoles(
                    ProsecutionModelAdapter(runner(), target_id=target),
                    DefenseModelAdapter(runner(), target_id=target),
                )
                for target in target_ids
            }
        )
        sink = _ProgressSink(progress)
        phase7 = Phase7Ports(
            prosecutor=_BatchOnlyRolePort()
            if reference_profile
            else ProsecutionModelAdapter(runner()),
            defender=_BatchOnlyRolePort() if reference_profile else DefenseModelAdapter(runner()),
            prosecutor_rebuttal=RebuttalModelAdapter(
                runner(compact_role=reference_profile), reask=step_reask
            ),
            defender_rebuttal=RebuttalModelAdapter(
                runner(compact_role=reference_profile), reask=step_reask
            ),
            judge=EvidenceJudgeModelAdapter(
                runner(compact_role=reference_profile), reask=step_reask
            ),
            target_roles=targets,
            trace_sink=sink,
            disagreement_scope="scoped-v1"
            if reference_profile and settings.disagreement_scope == "scoped-v1"
            else "every-target",
            verdict_rules=settings.verdict_rule_names
            if reference_profile and settings.disagreement_scope == "scoped-v1"
            else (),
            batch_roles_factory=_ReferenceBatchRolesFactory(
                lambda: runner(batch=True), wire_budget, step_reask
            )
            if reference_profile
            else None,
            execution_budget=plan_recorder,
        )
        legacy = _UnusedLegacyPorts()
        writer = RunArtifactWriter(data_dir / "runs")
        result = await run_vertical_slice(
            request=request,
            components=VerticalSliceComponents(
                prepared, prepared, prepared, prepared, legacy, legacy, legacy, legacy, legacy
            ),
            search_provider=openalex,
            content_resolver=MetadataOnlyResolver(),
            trace_sink=sink,
            artifact_writer=writer,
            research=Phase3ResearchComponents(
                EvidenceFamilyApplicabilityAssessor(runner(), reask=step_reask),
                # ADR-054: only the explicit reference profile plans and revises per MCU.
                # ADR-061: and only it states and checks the provider query contract.
                # ADR-066: and only it states the idea-context rule (batch v4).
                SearchStrategist(
                    runner(thinking=True),
                    per_mcu_batches=per_mcu_planning,
                    query_contract=provider_query_contract(settings.execution_profile),
                    context_rule=search_context_rule(settings.execution_profile),
                ),
                # ADR-058/ADR-060/ADR-063: only the reference profile uses the critic's
                # design rules and set-aside (v3), the bounded answer (v4), the
                # provider query contract with its demand set-aside (v5) and, ADR-066,
                # the idea-context rule (v6).
                SearchPlanCritic(
                    runner(),
                    reask=step_reask,
                    critic_version="search-critic-v6" if reference_profile else "search-critic-v2",
                ),
                # ADR-063 fix 3: plan-wide issues are revised in one call (reference).
                # ADR-066: slice v4 and plan-wide v2 restate the idea-context rule.
                SearchPlanReviser(
                    runner(),
                    per_mcu_batches=per_mcu_planning,
                    query_contract=provider_query_contract(settings.execution_profile),
                    plan_wide=reference_profile,
                    context_rule=search_context_rule(settings.execution_profile),
                ),
                ScreeningExecutor(registry, policy),
                # ADR-058 part 2: only the reference profile plans searchable branches.
                search_scope="searchable-branches-v1" if reference_profile else "all-families-v1",
                review_failure_permission=review_permission,
            ),
            adaptive_research=Phase4ResearchComponents(
                registry,
                policy,
                limits,
                StoppingPolicy(
                    min_providers=2, min_mechanisms=2, convergence_rounds=2, max_new_candidates=0
                ),
                # ADR-058: only the explicit reference profile interleaves units and
                # caps each initial request at a fair share of the document budget.
                initial_scheduling=(
                    None
                    if not reference_profile
                    else UNIT_ROUND_ROBIN_V1
                    if search_documents is None
                    else UNIT_ROUND_ROBIN_V2
                ),
                # ADR-068: v2's page floor, only with per-run search documents.
                initial_page_floor=search_page_floor,
                patents=patent_step,
            ),
            evidence=Phase5EvidenceComponents(),
            phase6=Phase6EvidenceComponents(
                runner(),
                reask=step_reask,
                max_sources_per_mcu=per_run_sources or PHASE6_DEFAULT_MAX_SOURCES_PER_MCU,
                # ADR-056: the v2 verifier prompt states PARTIALLY_SUPPORTED's fields.
                verifier_prompt_version=VERIFIER_REFERENCE_PROMPT_VERSION
                if reference_profile
                else VERIFIER_PROMPT_VERSION,
                # The evidence-mapper-v2 prompt states the mapper's enforced rules.
                mapper_prompt_version=MAPPER_REFERENCE_PROMPT_VERSION
                if reference_profile
                else MAPPER_PROMPT_VERSION,
                # ADR-067: only the reference profile picks each unit's best-ranked sources.
                source_selection_rule=UNIT_RRF_V1 if reference_profile else DISCOVERY_HASH_V1,
                patent_places=None if patent is None else patent.places,  # ADR-152
            ),
            phase7=phase7,
            # ADR-105: with stop_after_freeze the run ends at the Phase 7 freeze.
            phase8=None
            if stop_after_freeze
            else ReportCompilationRequest(
                ReportOptions(
                    detail="SHORT",
                    limits=ReportGenerationLimits(
                        max_calls=settings.max_report_calls, max_repairs_total=2
                    ),
                ),
                ReportPorts(trace_sink=sink)
                if reference_profile and settings.max_report_calls == 0
                else ReportPorts(
                    planner=ReportModelAdapter(runner()),
                    writer=ReportModelAdapter(runner()),
                    extractor=ReportModelAdapter(runner()),
                    verifier=ReportModelAdapter(runner()),
                    trace_sink=sink,
                ),
                bundle_version="p8-bundle-v3" if reference_profile else "p8-bundle-v2",
                # ADR-050: only the explicit reference profile selects compact fallback.
                fallback_version="p8-fallback-v2" if reference_profile else "p8-fallback-v1",
            ),
        )
        if any(item.outcome == "DEEPSEEK_CALL_BUDGET" for item in provider.observations):
            raise BudgetExhausted("Model budget denied a call; no completed assessment claimed")
        if stop_after_freeze:
            if not isinstance(result, Phase7VerticalSliceResult):
                raise RuntimeError("Phase 7 did not freeze")
            return _frozen_result(result, data_dir, progress)
        if not isinstance(result, Phase8VerticalSliceResult):
            raise RuntimeError("Native accepted report was not produced")
        progress("Validating and exporting the accepted report")
        repository = SqlAlchemyEvidenceGraphRepository(result.run_dir / GRAPH_REF)
        try:
            # ADR-062: a run that continued past a failed search-plan review carries the
            # failure record in its exports, checked against the sealed Phase 7 plan,
            # and every report it produces states the failure in plain words.
            failure_path = result.run_dir / REVIEW_FAILURE_PATH
            review_failure = (
                bound_review_failure(
                    result.run_dir,
                    repository,
                    assessment_id=result.record.assessment_id,
                    assessment_context_id=result.report.scope.assessment_context_id,
                    permission_id=review_permission,
                )
                if failure_path.exists() or failure_path.is_symlink()
                else None
            )
            notice = None if review_failure is None else review_failure_notice(review_failure)
            json_path, yaml_path, md_path = export_compiled_report(
                result.record.assessment_id,
                report_id=result.report.report_id,
                repository=repository,
                artifact_writer=writer,
                trace_sink=sink,
                review_failure=notice,
            )
            outputs = {"md": md_path, "json": json_path, "yaml": yaml_path}
            if review_failure is not None:
                outputs[REVIEW_FAILURE_FORMAT] = writer.write_json(
                    result.record.assessment_id,
                    f"reports/{result.report.report_id}/{REVIEW_FAILURE_FORMAT}",
                    review_failure,
                )
            if reference_profile:
                # ADR-051: the reader report and appendix are added beside, never
                # instead of, the complete exports. They are derived views, so a
                # failure here is reported and leaves the accepted job intact.
                # The direct-match note is optional reader text: if it cannot be built
                # the reader report is written without it, as before (type logged only).
                try:
                    direct_matches = direct_match_notice(
                        repository,
                        result.record.assessment_id,
                        result.report.scope.adjudication_id,
                    )
                except Exception as error:
                    direct_matches = None
                    logging.getLogger(__name__).warning(
                        "Direct-match note unavailable (%s); reader report written without it",
                        type(error).__name__,
                        extra={"report_id": result.report.report_id},
                    )
                # ADR-115: the candidates the part-scope check kept as context. An
                # unreadable record is shown as such in the report, never omitted.
                try:
                    background = load_background_notice(
                        data_dir, writer.assessment_dir(result.record.assessment_id)
                    )
                except Exception:  # shown to the reader; the accepted job stays intact
                    background = BackgroundNotice(items=(), unreadable=True)
                # ADR-152: what the patent step did. A run without the step looks nothing up
                # and says nothing; with it, a note that is lost is never left unsaid.
                patent_notice = None
                if patent_requests is not None:
                    try:
                        patent_notice = load_patent_notice(
                            data_dir, writer.assessment_dir(result.record.assessment_id)
                        )
                    except Exception:  # costs no run its reader report
                        patent_notice = None
                    patent_notice = patent_notice or PatentNotice(status="UNREADABLE")
                # ADR-121: a run under the scoped rule always names it, even when its
                # list cannot be read (review M1); the rule comes from this run's own
                # settings, which also sealed the scope.
                scoped = settings.disagreement_scope == "scoped-v1"
                if scoped and (background is None or background.disagreements is None):
                    background = replace(
                        background or BackgroundNotice(items=(), unreadable=True),
                        disagreements=(),
                        disagreements_unreadable=True,
                    )
                try:
                    summary_path, evidence_path = export_reader_report(
                        result.record.assessment_id,
                        report_id=result.report.report_id,
                        repository=repository,
                        artifact_writer=writer,
                        idea_text=request.input_text,
                        sources_per_unit=per_run_sources,
                        review_failure=notice,
                        direct_matches=direct_matches,
                        background=background,
                        patents=patent_notice,
                    )
                except Exception as error:
                    if scoped:
                        # ADR-121: no scoped run may finish without the reader statement
                        # of its rule (review M1). Only the type is named, as below.
                        raise RuntimeError(
                            "reader report naming the scoped disagreement rule could not "
                            f"be exported ({type(error).__name__})"
                        ) from None
                    if notice is not None:
                        # ADR-062: no job may finish on this path without the reader
                        # statement. Only the type is named, as below.
                        raise RuntimeError(
                            "reader report with the review failure statement could not "
                            f"be exported ({type(error).__name__})"
                        ) from None
                    # Only the exception type is logged: its message or traceback
                    # could quote the submitted idea text.
                    logging.getLogger(__name__).error(
                        "Reader report export failed (%s); complete exports are unaffected",
                        type(error).__name__,
                        extra={"report_id": result.report.report_id},
                    )
                    progress("Short report unavailable; the full report is ready")
                else:
                    outputs |= {"summary.md": summary_path, "evidence.md": evidence_path}
        finally:
            repository.close()
        return AlphaAssessmentResult(
            result.record.assessment_id,
            result.report.report_id,
            outputs,
        )
    finally:
        with (data_dir / "semantic-calls.jsonl").open("w") as stream:
            for scoped in runners:
                for audit in scoped.audits:
                    stream.write(audit.model_dump_json() + "\n")
        with (data_dir / "model-observations.jsonl").open("w") as stream:
            for observation in provider.observations:
                stream.write(json.dumps(observation_record(observation)) + "\n")
        descriptor = os.open(
            data_dir / "model-diagnostics.jsonl",
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o600,
        )
        with os.fdopen(descriptor, "w") as stream:
            for diagnostic in provider.diagnostics:
                stream.write(json.dumps(asdict(diagnostic)) + "\n")
        with (data_dir / "research-http-attempts.jsonl").open("w") as stream:
            for attempt in runtime.attempts:
                stream.write(attempt.model_dump_json() + "\n")
