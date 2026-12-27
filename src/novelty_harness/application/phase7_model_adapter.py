"""Bounded structured model adapters; proposals remain untrusted until validation."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from novelty_harness.adjudication.compact_display import (
    COMPACT_DISPLAY_VERSION,
    DisplayRole,
    render_compact_display,
    role_packet_projection,
)
from novelty_harness.adjudication.counterfactual import (
    counterfactual_choices,
    resolve_counterfactual_choice,
)
from novelty_harness.adjudication.judge import JudgeFinding, validate_judge_finding
from novelty_harness.adjudication.judge_no_decision import (
    JUDGE_TASK,
    JudgeRefusal,
    RefusalKind,
    RefusedAttempt,
    judge_no_decision_selected,
)
from novelty_harness.adjudication.judge_no_decision import (
    STEP_PATCH_REJECTED as PATCH_RULE,
)
from novelty_harness.adjudication.judge_set_aside import (
    judge_set_aside_selected,
    set_aside,
)
from novelty_harness.adjudication.method_registry import (
    Phase7Method,
    Phase7MethodSet,
    current_method,
    method_set_for_projection,
)
from novelty_harness.adjudication.models import (
    SemanticExecutionRecord,
    StepFieldPatchV1,
    StepListPatchV1,
    StepRecoveryItemV1,
)
from novelty_harness.adjudication.needs import clarify_unproved_gate_d, gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.prompts import (
    JUDGE_RUBRIC_VERSION_V6,
    NUMBERED_COUNTERFACTUAL_RUBRICS,
    REBUTTAL_PROMPT_VERSION_V7,
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.reask_guard import (
    PHASE7_NATIVE_CATEGORY,
    PHASE7_SCHEMA_CATEGORY,
    UNREADABLE_MESSAGE,
    judge_basis_ids,
    judge_guard,
    keep_field_correction,
    logged_message,
    rebuttal_guard,
    role_case_guard,
    role_comparison_ids,
)
from novelty_harness.adjudication.roles import (
    DEFENSE_RESPONSE_MODELS,
    PROSECUTION_RESPONSE_MODELS,
    DefenseCase,
    Dispute,
    ProsecutionCase,
    RebuttalCase,
    RoleArgument,
    validate_defense_case,
    validate_prosecution_case,
    validate_rebuttal_case,
)
from novelty_harness.adjudication.step_recovery import (
    FIELDS_NOTE,
    ITEMS_NOTE,
    NAMED_TASKS,
    PATCH_NOTES,
    PREVIOUS_ANSWER_LABEL,
    PREVIOUS_ANSWER_NOTE,
    StepPatchMismatch,
    apply_field_patch,
    apply_step_patch,
    field_choices,
    field_faults,
    field_patch_instruction,
    items_note,
    judge_items,
    named_step_note,
    patch_instruction,
    previous_answer_selected,
    rebuttal_items,
    rejected_fields_block,
    rejected_lists_block,
    step_recovery_note,
    step_rejected_rule,
)
from novelty_harness.domain.base import ContractModel
from novelty_harness.ports.models import ContextBlock, LLMCallConfig
from novelty_harness.runtime.semantic.reask import (
    STEP_VERDICT_CATEGORY,
    STEP_VERDICT_CHANGED,
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepRecovery,
    StepVerdictChanged,
)
from novelty_harness.runtime.semantic.structured import (
    SemanticCallAudit,
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

# ADR-089: the fixed log line of a patch that could not be applied or read (defined
# with the ADR-099 refusal rules; same text).
STEP_PATCH_REJECTED = PATCH_RULE
# Raised inside the attempt but about the system, never the answer (ADR-099: a step
# ending on one of these is never recorded as a refused judge answer).
_INTEGRITY_MESSAGES = frozenset(
    {
        "Semantic model configuration changed during execution",
        "Semantic invocation audit is missing",
    }
)
# ADR-098: the fixed log line of a field patch that could not be applied or read.
STEP_FIELD_PATCH_REJECTED = "Phase 7 field patch could not be applied"
# ADR-098: the semantic kind of each named task (its output model's field choices).
_TASK_KINDS = {"phase7_rebuttal": "REBUTTAL", "phase7_judge": "JUDGE_RUN"}


class Phase7ModelOutputError(ValueError):
    """Operational model failure; it is never a semantic UNASSESSABLE finding.

    ``refusal`` (ADR-099) is set only for a judge step of a configuration that selects
    ``phase7_judge_no_decision=record-v1`` and only when a model-output check refused
    the answer after its one retry (or its facts were unreadable). Every other failure
    leaves it None and still ends the run."""

    def __init__(
        self,
        message: str,
        audits: tuple[SemanticCallAudit, ...],
        *,
        refusal: JudgeRefusal | None = None,
    ) -> None:
        super().__init__(message)
        self.audits = audits
        self.refusal = refusal


class Phase7ModelCallRecord(ContractModel):
    """Operational provenance; unavailable provider usage stays unknown."""

    model_config = ConfigDict(frozen=True)
    prompt_version: str
    model_name: str | None
    provider_name: str
    provider_version: str | None
    request_hash: str
    response_hash: str
    latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    validation_state: str


class Phase7ModelAdapter:
    def __init__(
        self,
        runner: SemanticRunner,
        *,
        target_id: str | None = None,
        reask: StepReask | None = None,
    ) -> None:
        self._runner = runner
        self._target_id = target_id
        self._executions: dict[str, SemanticExecutionRecord] = {}
        # ADR-056 (reference profile only): guard the existing retry and journal it.
        # None keeps the legacy behaviour; the request bytes are identical either way.
        self.reask = reask

    @staticmethod
    def _read_first(guard: StepGuard[Any] | None, data: Any) -> Any:
        """The first answer's guarded facts; ``None`` (nothing to guard: no guard or
        a non-object answer) or ``False`` (unreadable: no retry)."""
        if guard is None or data is None:
            return None
        try:
            return guard.facts(data)
        except FactsUnreadable:
            return False

    def _refused(
        self,
        message: str,
        recording: bool,
        start: int,
        task: str,
        kind: RefusalKind,
        first_rule: str | None,
        final_rule: str,
    ) -> Phase7ModelOutputError:
        """ADR-099: the step's terminal error, carrying the refusal only when the
        configuration records it. A refusal that cannot be built (an unexpected audit
        count, a rule that is not a fixed constant) is left off: the run then ends as
        before, never records something unchecked."""
        refusal: JudgeRefusal | None = None
        if recording:
            try:
                refusal = JudgeRefusal(
                    kind=kind,
                    first_rule=first_rule if first_rule is not None else final_rule,
                    final_rule=final_rule,
                    attempts=tuple(
                        RefusedAttempt(
                            request_hash=a.request_hash,
                            response_hash=a.response_hash,
                            validation_state=a.validation_state,
                        )
                        for a in self.audits[start:]
                        if a.task_name == task and a.validation_state != "PROVIDER_FAILURE"
                    ),
                ).checked()
            except ValueError:  # JudgeNoDecisionRejected or a pydantic ValidationError
                refusal = None
        return Phase7ModelOutputError(message, self.audits, refusal=refusal)

    def _record(self, task: str, attempt: int, category: str, message: str, retry: bool) -> None:
        if self.reask is not None:
            self.reask.record(
                StepRecovery(
                    task=task,
                    scope=self._target_id or "packet",
                    attempt=attempt + 1,
                    category=category,
                    message=message,
                    will_retry=retry,
                )
            )

    @property
    def execution_configuration(self) -> dict[str, JsonValue]:
        return {
            "provider": self._runner.provider.name,
            "config": self._runner.config.model_dump(mode="json"),
        }

    @property
    def model_config_id(self) -> str:
        return "p7model_" + canonical_hash(self.execution_configuration)

    def execution_for(self, proposal: BaseModel) -> SemanticExecutionRecord:
        return self._executions[canonical_hash(proposal)]

    @property
    def method_set(self) -> Phase7MethodSet:
        """ADR-065: the role_packet_projection selector also selects the method set;
        absent keeps today's methods and request bytes."""
        return method_set_for_projection(role_packet_projection(self._runner.config.metadata))

    def _packet_block(
        self, packet: AdjudicationCasePacket, role: DisplayRole, target_ids: tuple[str, ...]
    ) -> ContextBlock:
        return _packet_block(packet, self._runner.config.metadata, role=role, target_ids=target_ids)

    def _role_blocks(
        self, packet: AdjudicationCasePacket, role: DisplayRole
    ) -> tuple[ContextBlock, ...]:
        if self._target_id is None:
            return (self._packet_block(packet, role, tuple(sorted(packet.target_ids))),)
        profile = next((p for p in packet.target_profiles if p.target_id == self._target_id), None)
        if profile is None:
            raise ValueError("Selected role target is absent from the complete packet")
        return (
            self._packet_block(packet, role, (self._target_id,)),
            ContextBlock(label="selected_target", text=canonical_json(profile)),
        )

    def _validate_role_target[T: ProsecutionCase | DefenseCase](self, case: T) -> T:
        if self._target_id is not None and case.target_id != self._target_id:
            raise ValueError("Role response differs from the explicitly selected target")
        return case

    @property
    def audits(self) -> tuple[SemanticCallAudit, ...]:
        return self._runner.audits

    @property
    def call_records(self) -> tuple[Phase7ModelCallRecord, ...]:
        return tuple(
            Phase7ModelCallRecord(
                prompt_version=audit.prompt_version,
                model_name=self._runner.config.model,
                provider_name=audit.call.provider_name,
                provider_version=audit.call.provider_version,
                request_hash=audit.request_hash,
                response_hash=audit.response_hash,
                latency_ms=max(
                    0.0,
                    (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000,
                ),
                validation_state=audit.validation_state,
            )
            for audit in self.audits
        )

    async def _run[T: BaseModel](
        self,
        spec: SemanticTaskSpec[T],
        instruction: str,
        blocks: Sequence[ContextBlock],
        validate: Callable[[T], T],
        guard: StepGuard[Any] | None = None,
        derive: "Callable[[str, Any], tuple[StepRecoveryItemV1, ...] | None] | None" = None,
    ) -> T:
        # ADR-056: the first answer's verdict facts, read from plain JSON, so an
        # answer rejected by a nested validator (a schema error) is guarded too.
        # Local aliases: the merged loop is past the type checker's inference depth.
        runner: SemanticRunner = self._runner
        step_version: str | None = spec.prompt_version
        guarded = guard if self.reask is not None else None
        first_data: Any = None
        first_facts: Any = None
        # ADR-083: under named-rule-v1 a rebuttal or judge attempt 2 names attempt
        # 1's rule (an exact constant or a fixed phrase) and what the guard keeps.
        note = step_recovery_note(runner.config.metadata)
        keep: str | None = NAMED_TASKS.get(spec.task_name) if note != "generic-v1" else None
        rule: str | None = None
        # ADR-084: under named-items-v1 a list rule also names the refused entries.
        items: tuple[StepRecoveryItemV1, ...] | None = None
        # ADR-089 review (19 Dec, Mac): attempt 1's raw answer and its audited hash,
        # kept under patch-items-v1 so the patch record can be re-derived by the store.
        first_response: JsonValue = None
        first_response_hash: str | None = None
        # ADR-098: under patch-fields-v1, the top-level enum fields whose values alone
        # made attempt 1 fail the schema.
        fields: tuple[str, ...] | None = None
        # ADR-099: only a judge step of a configuration selecting record-v1 records a
        # refused answer; absent the selector every error is exactly as before.
        recording: bool = spec.task_name == JUDGE_TASK and judge_no_decision_selected(
            runner.config.metadata
        )
        # ADR-110: only a judge step of a configuration selecting drop-v1 sets aside a
        # broken piece; absent the selector every step is exactly as before.
        setting_aside: bool = spec.task_name == JUDGE_TASK and judge_set_aside_selected(
            runner.config.metadata
        )
        start: int = len(self.audits)
        for attempt in range(2):
            current_instruction = instruction
            if attempt and fields is not None:
                # ADR-098: a field-level schema fault's retry asks only for those fields.
                return await self._run_field_patch(
                    spec,
                    instruction,
                    blocks,
                    validate,
                    guarded,
                    first_data,
                    fields,
                    first_response,
                    first_response_hash,
                    rule=str(rule),
                    recording=recording,
                    start=start,
                )
            if attempt and note in PATCH_NOTES and keep is not None and items is not None:
                # ADR-089: a list rule's retry asks only for the corrected lists.
                assert rule is not None
                return await self._run_patch(
                    spec,
                    instruction,
                    blocks,
                    validate,
                    guarded,
                    first_facts,
                    first_data,
                    rule,
                    items,
                    first_response,
                    first_response_hash,
                    recording=recording,
                    start=start,
                )
            current_blocks: Sequence[ContextBlock] = blocks
            if attempt:
                current_instruction += RECOVERY_INSTRUCTION
                if keep is not None:
                    if rule is None:
                        raise Phase7ModelOutputError(
                            "Phase 7 named recovery lacks the observed rejection", self.audits
                        )
                    current_instruction += named_step_note(
                        keep,  # pyright: ignore[reportUnknownArgumentType]
                        rule,
                        prompt_version=step_version,
                    )
                    shown, current_blocks = _with_previous_answer(
                        runner.config.metadata, blocks, first_data
                    )
                    current_instruction += shown
                    if items is not None:
                        current_instruction += items_note(items)
            validating = False  # ADR-099: True only while the validator reads the answer
            request_hash: str | None = None  # ADR-110: set before the call is made
            actual_blocks: list[ContextBlock] = []
            config_id = self.model_config_id
            try:
                config_id = self.model_config_id
                call_config = LLMCallConfig.model_validate(
                    {
                        **runner.config.model_dump(),
                        "metadata": {
                            **runner.config.metadata,
                            "task_name": spec.task_name,
                            "prompt_version": spec.prompt_version,
                        },
                    }
                )
                actual_blocks = [
                    ContextBlock(
                        label="system_instruction",
                        trusted_instruction=True,
                        text=current_instruction + UNTRUSTED_CONTEXT_SUFFIX,
                    ),
                    *(ContextBlock(label=b.label, text=b.text) for b in current_blocks),
                ]
                request_hash = canonical_hash(
                    {
                        "task": spec.task_name,
                        "schema": spec.output_model.model_json_schema(),
                        "context": [b.model_dump(mode="json") for b in actual_blocks],
                        "config": call_config.model_dump(mode="json"),
                    }
                )
                if not attempt and ((note in PATCH_NOTES and keep is not None) or setting_aside):
                    result, first_response = await runner.run_with_answer(
                        spec, current_instruction, blocks
                    )
                    first_response_hash = next(
                        (
                            a.response_hash
                            for a in reversed(self.audits)
                            if a.request_hash == request_hash and a.validation_state == "VALIDATED"
                        ),
                        None,
                    )
                else:
                    result = await runner.run(spec, current_instruction, current_blocks)
                if not attempt:
                    first_data = result.model_dump(mode="json")
                elif guarded is not None and first_facts is not None:
                    # ADR-056: before this guard a retry could change the verdict.
                    try:
                        after = guarded.facts(result.model_dump(mode="json"))
                        if after is None:
                            raise StepVerdictChanged()
                        guarded.keep(first_facts, after)
                    except (StepVerdictChanged, FactsUnreadable) as changed:
                        self._record(
                            spec.task_name,
                            attempt,
                            STEP_VERDICT_CATEGORY,
                            STEP_VERDICT_CHANGED,
                            False,
                        )
                        raise self._refused(
                            "Phase 7 re-ask changed a verdict or finding",
                            recording,
                            start,
                            spec.task_name,
                            "GUARD",
                            rule,
                            STEP_VERDICT_CHANGED,
                        ) from changed
                validating = True
                proposal = validate(result)
                validating = False
                if self.model_config_id != config_id:
                    raise ValueError("Semantic model configuration changed during execution")
                matching = [
                    a
                    for a in self.audits
                    if a.task_name == spec.task_name
                    and a.request_hash == request_hash
                    and a.validation_state == "VALIDATED"
                ]
                if not matching:
                    raise ValueError("Semantic invocation audit is missing")
                audit = matching[-1]
                self._executions[canonical_hash(proposal)] = SemanticExecutionRecord(
                    invocation_prompt_hash=canonical_hash(actual_blocks[0].text),
                    prompt_version=audit.prompt_version,
                    prompt_hash=canonical_hash(instruction),
                    model_config_id=config_id,
                    provider_name=audit.call.provider_name,
                    execution_mode="SEMANTIC_RUNNER",
                    request_hash=audit.request_hash,
                    response_hash=audit.response_hash,
                    proposal_hash=canonical_hash(proposal),
                    model_name=runner.config.model,
                    provider_version=audit.call.provider_version,
                    latency_ms=max(
                        0.0, (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000
                    ),
                    recovery_items=items if attempt else None,
                )
                return proposal
            except SemanticOutputValidationError as error:
                if error.audit.validation_state == "INVALID":
                    readable = attempt or self._read_first(guarded, error.data)
                    self._record(
                        spec.task_name,
                        attempt,
                        PHASE7_SCHEMA_CATEGORY,
                        str(error),
                        not attempt and readable is not False,
                    )
                    if not attempt and readable is not False:
                        first_facts = readable
                        rule = step_rejected_rule(error, schema=True)
                        if keep is not None and note == FIELDS_NOTE:
                            # ADR-098: optional and fail-safe, as ADR-084's items are.
                            try:
                                fields = field_faults(spec.output_model, error.data)
                            except Exception:
                                fields = None
                            if fields is not None:
                                first_data = error.data
                                first_response = error.data
                                first_response_hash = error.audit.response_hash
                        continue
                    if readable is False:
                        raise self._refused(
                            UNREADABLE_MESSAGE,
                            recording,
                            start,
                            spec.task_name,
                            "UNREADABLE",
                            step_rejected_rule(error, schema=True),
                            UNREADABLE_MESSAGE,
                        ) from error
                    # ADR-099: attempt 2's answer broke the schema.
                    raise self._refused(
                        str(error),
                        recording,
                        start,
                        spec.task_name,
                        "SCHEMA",
                        rule,
                        step_rejected_rule(error, schema=True),
                    ) from error
                raise Phase7ModelOutputError(str(error), self.audits) from error
            except ValueError as error:
                if isinstance(error, Phase7ModelOutputError):
                    raise  # the ADR-056 guard rejection is terminal
                readable = attempt or self._read_first(guarded, first_data)
                # ADR-099: only the validator's refusal of an answer may be recorded,
                # never a provider, configuration or audit error raised as a ValueError.
                integrity = not validating or str(error) in _INTEGRITY_MESSAGES
                if (
                    not attempt
                    and setting_aside
                    and not integrity
                    and readable is not False
                    and type(error) is ValueError
                    and self.model_config_id == config_id
                ):
                    # ADR-110: a rule no retry can fix; remove only the broken piece of
                    # attempt 1's answer and validate the rest, with no model call.
                    kept = self._set_aside_proposal(
                        spec,
                        validate,
                        str(error),
                        first_response,
                        first_response_hash,
                        request_hash,
                        actual_blocks,
                        instruction,
                        runner.config.model,
                        config_id,
                    )
                    if kept is not None:
                        self._record(
                            spec.task_name,
                            attempt,
                            PHASE7_NATIVE_CATEGORY,
                            logged_message(error),
                            False,
                        )
                        return kept
                self._record(
                    spec.task_name,
                    attempt,
                    PHASE7_NATIVE_CATEGORY,
                    logged_message(error),
                    not attempt and readable is not False,
                )
                if readable is False:
                    raise self._refused(
                        UNREADABLE_MESSAGE,
                        recording and not integrity,
                        start,
                        spec.task_name,
                        "UNREADABLE",
                        step_rejected_rule(error, schema=False),
                        UNREADABLE_MESSAGE,
                    ) from error
                if not attempt:
                    first_facts = readable
                    rule = step_rejected_rule(error, schema=False)
                    if (
                        keep is not None
                        and note in (ITEMS_NOTE, *PATCH_NOTES)
                        and derive is not None
                    ):
                        # Naming entries is optional and fail-safe: any fault while reading
                        # attempt 1's plain JSON, of any Exception type, falls back to the
                        # ADR-083 note (Mac review, 19 Dec). BaseException (cancellation,
                        # KeyboardInterrupt, SystemExit) still ends the step.
                        try:
                            derived: tuple[StepRecoveryItemV1, ...] | None = derive(
                                rule, first_data
                            )
                            items = derived
                        except Exception:
                            items = None
                if attempt:
                    raise self._refused(
                        "Phase 7 proposal failed packet membership validation",
                        recording and not integrity,
                        start,
                        spec.task_name,
                        "VALIDATOR",
                        rule,
                        step_rejected_rule(error, schema=False),
                    ) from error
        raise Phase7ModelOutputError("Phase 7 model recovery exhausted", self.audits)

    def _set_aside_proposal[T: BaseModel](
        self,
        spec: SemanticTaskSpec[T],
        validate: Callable[[T], T],
        rule: str,
        first_response: JsonValue,
        first_response_hash: str | None,
        request_hash: str | None,
        actual_blocks: Sequence[ContextBlock],
        instruction: str,
        model_name: str | None,
        config_id: str,
    ) -> T | None:
        """ADR-110: attempt 1's answer, read strictly as the store reads it, with only
        the broken piece removed, if the unchanged validator then accepts it; else None
        and the step goes on exactly as before (its one retry)."""
        if (
            not isinstance(first_response, dict)
            or first_response_hash is None
            or request_hash is None
            or not actual_blocks
        ):
            return None
        try:
            first = JudgeFinding.model_validate_json(canonical_json(first_response), strict=True)
            removed = set_aside(first, rule)
            if removed is None or spec.output_model is not JudgeFinding:
                return None
            proposal = validate(cast(T, removed[0]))
        except ValueError:  # pydantic ValidationError, or the validator refusing the rest
            return None
        matching = [
            a
            for a in self.audits
            if a.task_name == spec.task_name
            and a.request_hash == request_hash
            and a.validation_state == "VALIDATED"
        ]
        if not matching or matching[-1].response_hash != first_response_hash:
            return None
        audit = matching[-1]
        self._executions[canonical_hash(proposal)] = SemanticExecutionRecord(
            invocation_prompt_hash=canonical_hash(actual_blocks[0].text),
            prompt_version=audit.prompt_version,
            prompt_hash=canonical_hash(instruction),
            model_config_id=config_id,
            provider_name=audit.call.provider_name,
            execution_mode="SEMANTIC_RUNNER",
            request_hash=audit.request_hash,
            response_hash=audit.response_hash,
            proposal_hash=canonical_hash(proposal),
            model_name=model_name,
            provider_version=audit.call.provider_version,
            latency_ms=max(
                0.0, (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000
            ),
            recovery_set_aside=removed[1],
            recovery_first_response=cast(dict[str, JsonValue], first_response),
            recovery_first_response_hash=first_response_hash,
        )
        return proposal

    async def _run_patch[T: BaseModel](
        self,
        spec: SemanticTaskSpec[T],
        instruction: str,
        blocks: Sequence[ContextBlock],
        validate: Callable[[T], T],
        guarded: StepGuard[Any] | None,
        first_facts: Any,
        first_data: Any,
        rule: str,
        items: tuple[StepRecoveryItemV1, ...],
        first_response: JsonValue,
        first_response_hash: str | None,
        *,
        recording: bool = False,
        start: int = 0,
    ) -> T:
        """ADR-089 attempt 2: the model returns only the corrected lists; the application
        writes them into attempt 1's answer, which then meets the unchanged schema,
        retry guard and validator. Every failure here is terminal, as on attempt 2."""
        config_id = self.model_config_id
        text = patch_instruction(instruction, rule, items)
        try:
            if (
                not isinstance(first_response, dict)
                or first_response_hash is None
                or canonical_hash(first_response) != first_response_hash
            ):  # the stored attempt 1 must be exactly the audited answer
                raise StepPatchMismatch("the first answer differs from its audit")
            shown = rejected_lists_block(items, first_data)
        except StepPatchMismatch as error:
            # Recorded like every other patch failure (Mac review, 19 Dec).
            self._record(spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_PATCH_REJECTED, False)
            raise Phase7ModelOutputError(UNREADABLE_MESSAGE, self.audits) from error
        patch_blocks = (*blocks, shown)
        patch_spec = SemanticTaskSpec(spec.task_name, spec.prompt_version, StepListPatchV1)
        call_config = LLMCallConfig.model_validate(
            {
                **self._runner.config.model_dump(),
                "metadata": {
                    **self._runner.config.metadata,
                    "task_name": spec.task_name,
                    "prompt_version": spec.prompt_version,
                },
            }
        )
        actual_blocks = [
            ContextBlock(
                label="system_instruction",
                trusted_instruction=True,
                text=text + UNTRUSTED_CONTEXT_SUFFIX,
            ),
            *(ContextBlock(label=b.label, text=b.text) for b in patch_blocks),
        ]
        request_hash = canonical_hash(
            {
                "task": spec.task_name,
                "schema": StepListPatchV1.model_json_schema(),
                "context": [b.model_dump(mode="json") for b in actual_blocks],
                "config": call_config.model_dump(mode="json"),
            }
        )
        try:
            patch = await self._runner.run(patch_spec, text, patch_blocks)
            merged = apply_step_patch(items, first_data, patch)
            # As the runner reads an answer: strict, from JSON (structured.py).
            result = spec.output_model.model_validate_json(canonical_json(merged), strict=True)
        except SemanticOutputValidationError as error:
            if error.audit.validation_state != "INVALID":
                raise Phase7ModelOutputError(str(error), self.audits) from error
            self._record(spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_PATCH_REJECTED, False)
            raise self._refused(
                STEP_PATCH_REJECTED,
                recording,
                start,
                spec.task_name,
                "PATCH",
                rule,
                STEP_PATCH_REJECTED,
            ) from error
        except (StepPatchMismatch, ValidationError) as error:
            self._record(spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_PATCH_REJECTED, False)
            raise self._refused(
                STEP_PATCH_REJECTED,
                recording,
                start,
                spec.task_name,
                "PATCH",
                rule,
                STEP_PATCH_REJECTED,
            ) from error
        if guarded is not None and first_facts is not None:
            try:
                after = guarded.facts(result.model_dump(mode="json"))
                if after is None:
                    raise StepVerdictChanged()
                guarded.keep(first_facts, after)
            except (StepVerdictChanged, FactsUnreadable) as changed:
                self._record(spec.task_name, 1, STEP_VERDICT_CATEGORY, STEP_VERDICT_CHANGED, False)
                raise self._refused(
                    "Phase 7 re-ask changed a verdict or finding",
                    recording,
                    start,
                    spec.task_name,
                    "GUARD",
                    rule,
                    STEP_VERDICT_CHANGED,
                ) from changed
        try:
            proposal = validate(result)
        except ValueError as error:
            self._record(spec.task_name, 1, PHASE7_NATIVE_CATEGORY, logged_message(error), False)
            raise self._refused(
                "Phase 7 proposal failed packet membership validation",
                recording,
                start,
                spec.task_name,
                "VALIDATOR",
                rule,
                step_rejected_rule(error, schema=False),
            ) from error
        if self.model_config_id != config_id:
            raise Phase7ModelOutputError(
                "Semantic model configuration changed during execution", self.audits
            )
        matching = [
            a
            for a in self.audits
            if a.task_name == spec.task_name
            and a.request_hash == request_hash
            and a.validation_state == "VALIDATED"
        ]
        if not matching:
            raise Phase7ModelOutputError("Semantic invocation audit is missing", self.audits)
        audit = matching[-1]
        self._executions[canonical_hash(proposal)] = SemanticExecutionRecord(
            invocation_prompt_hash=canonical_hash(actual_blocks[0].text),
            prompt_version=audit.prompt_version,
            prompt_hash=canonical_hash(instruction),
            model_config_id=config_id,
            provider_name=audit.call.provider_name,
            execution_mode="SEMANTIC_RUNNER",
            request_hash=audit.request_hash,
            response_hash=audit.response_hash,
            proposal_hash=canonical_hash(proposal),
            model_name=self._runner.config.model,
            provider_version=audit.call.provider_version,
            latency_ms=max(
                0.0, (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000
            ),
            recovery_items=items,
            recovery_patch=patch,
            recovery_first_response=first_response,
            recovery_first_response_hash=first_response_hash,
        )
        return proposal

    async def _run_field_patch[T: BaseModel](
        self,
        spec: SemanticTaskSpec[T],
        instruction: str,
        blocks: Sequence[ContextBlock],
        validate: Callable[[T], T],
        guarded: StepGuard[Any] | None,
        first_data: Any,
        fields: tuple[str, ...],
        first_response: JsonValue,
        first_response_hash: str | None,
        *,
        rule: str,
        recording: bool = False,
        start: int = 0,
    ) -> T:
        """ADR-098 attempt 2: attempt 1 failed the schema only in ``fields``; the model
        returns only those fields' values; the application writes them into attempt 1's
        answer, which then meets the unchanged schema, validator and retry guard (with
        the invalid-to-valid correction rule). Every failure here is terminal."""
        config_id = self.model_config_id
        kind = _TASK_KINDS[spec.task_name]
        try:
            if (
                not isinstance(first_response, dict)
                or first_response_hash is None
                or canonical_hash(first_response) != first_response_hash
            ):  # the stored attempt 1 must be exactly the audited answer
                raise StepPatchMismatch("the first answer differs from its audit")
            text = field_patch_instruction(instruction, kind, fields)
            shown = rejected_fields_block(fields, first_data)
        except StepPatchMismatch as error:
            self._record(
                spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_FIELD_PATCH_REJECTED, False
            )
            raise Phase7ModelOutputError(UNREADABLE_MESSAGE, self.audits) from error
        patch_blocks = (*blocks, shown)
        patch_spec = SemanticTaskSpec(spec.task_name, spec.prompt_version, StepFieldPatchV1)
        call_config = LLMCallConfig.model_validate(
            {
                **self._runner.config.model_dump(),
                "metadata": {
                    **self._runner.config.metadata,
                    "task_name": spec.task_name,
                    "prompt_version": spec.prompt_version,
                },
            }
        )
        actual_blocks = [
            ContextBlock(
                label="system_instruction",
                trusted_instruction=True,
                text=text + UNTRUSTED_CONTEXT_SUFFIX,
            ),
            *(ContextBlock(label=b.label, text=b.text) for b in patch_blocks),
        ]
        request_hash = canonical_hash(
            {
                "task": spec.task_name,
                "schema": StepFieldPatchV1.model_json_schema(),
                "context": [b.model_dump(mode="json") for b in actual_blocks],
                "config": call_config.model_dump(mode="json"),
            }
        )
        try:
            patch = await self._runner.run(patch_spec, text, patch_blocks)
            merged = apply_field_patch(fields, first_data, patch)
            # As the runner reads an answer: strict, from JSON (structured.py).
            result = spec.output_model.model_validate_json(canonical_json(merged), strict=True)
        except SemanticOutputValidationError as error:
            if error.audit.validation_state != "INVALID":
                raise Phase7ModelOutputError(str(error), self.audits) from error
            self._record(
                spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_FIELD_PATCH_REJECTED, False
            )
            raise self._refused(
                STEP_FIELD_PATCH_REJECTED,
                recording,
                start,
                spec.task_name,
                "PATCH",
                rule,
                STEP_FIELD_PATCH_REJECTED,
            ) from error
        except (StepPatchMismatch, ValidationError) as error:
            self._record(
                spec.task_name, 1, PHASE7_SCHEMA_CATEGORY, STEP_FIELD_PATCH_REJECTED, False
            )
            raise self._refused(
                STEP_FIELD_PATCH_REJECTED,
                recording,
                start,
                spec.task_name,
                "PATCH",
                rule,
                STEP_FIELD_PATCH_REJECTED,
            ) from error
        choices = field_choices(spec.output_model)
        try:
            # Attempt 1 and the merged answer as plain JSON, before any model defaults.
            keep_field_correction(
                guarded, first_data, merged, {field: choices[field] for field in fields}
            )
        except (StepVerdictChanged, FactsUnreadable) as changed:
            self._record(spec.task_name, 1, STEP_VERDICT_CATEGORY, STEP_VERDICT_CHANGED, False)
            raise self._refused(
                "Phase 7 re-ask changed a verdict or finding",
                recording,
                start,
                spec.task_name,
                "GUARD",
                rule,
                STEP_VERDICT_CHANGED,
            ) from changed
        try:
            proposal = validate(result)
        except ValueError as error:
            self._record(spec.task_name, 1, PHASE7_NATIVE_CATEGORY, logged_message(error), False)
            raise self._refused(
                "Phase 7 proposal failed packet membership validation",
                recording,
                start,
                spec.task_name,
                "VALIDATOR",
                rule,
                step_rejected_rule(error, schema=False),
            ) from error
        if self.model_config_id != config_id:
            raise Phase7ModelOutputError(
                "Semantic model configuration changed during execution", self.audits
            )
        matching = [
            a
            for a in self.audits
            if a.task_name == spec.task_name
            and a.request_hash == request_hash
            and a.validation_state == "VALIDATED"
        ]
        if not matching:
            raise Phase7ModelOutputError("Semantic invocation audit is missing", self.audits)
        audit = matching[-1]
        self._executions[canonical_hash(proposal)] = SemanticExecutionRecord(
            invocation_prompt_hash=canonical_hash(actual_blocks[0].text),
            prompt_version=audit.prompt_version,
            prompt_hash=canonical_hash(instruction),
            model_config_id=config_id,
            provider_name=audit.call.provider_name,
            execution_mode="SEMANTIC_RUNNER",
            request_hash=audit.request_hash,
            response_hash=audit.response_hash,
            proposal_hash=canonical_hash(proposal),
            model_name=self._runner.config.model,
            provider_version=audit.call.provider_version,
            latency_ms=max(
                0.0, (audit.call.finished_at - audit.call.started_at).total_seconds() * 1000
            ),
            recovery_fields=cast(Any, fields),
            recovery_field_patch=patch,
            recovery_first_response=first_response,
            recovery_first_response_hash=first_response_hash,
        )
        return proposal


def rebuttal_scope_block(other_case: ProsecutionCase | DefenseCase) -> ContextBlock:
    """Rebuttal v7: this rebuttal's role (the side answering ``other_case``) and target."""
    role = "DEFENDER" if isinstance(other_case, ProsecutionCase) else "PROSECUTOR"
    return ContextBlock(
        label="rebuttal_scope",
        text=canonical_json({"role": role, "target_id": other_case.target_id}),
    )


def _with_previous_answer(
    metadata: Mapping[str, JsonValue], blocks: Sequence[ContextBlock], first_data: Any
) -> tuple[str, tuple[ContextBlock, ...]]:
    """Previous answer (Proposed): when selected and attempt 1's answer was readable,
    the note and the request blocks followed by a previous_answer block; otherwise
    nothing added."""
    if not previous_answer_selected(metadata) or first_data is None:
        return "", tuple(blocks)
    shown = ContextBlock(
        label=PREVIOUS_ANSWER_LABEL, text=canonical_json(cast(JsonValue, first_data))
    )
    return PREVIOUS_ANSWER_NOTE, (*blocks, shown)


def basis_choices_block(packet: AdjudicationCasePacket, target_id: str) -> ContextBlock:
    """Rubric v6: every ID a judge's phase6_basis_ids for ``target_id`` may hold, the
    same set ``validate_judge_finding`` and the judge retry guard read."""
    allowed: list[JsonValue] = list(sorted(judge_basis_ids(packet, target_id)))
    return ContextBlock(
        label="basis_choices",
        text=canonical_json({"target_id": target_id, "phase6_basis_ids": allowed}),
    )


def resolve_judge_choices(
    version: str, finding: JudgeFinding, packet: AdjudicationCasePacket
) -> JudgeFinding:
    """ADR-101: under rubric v7 a counterfactual named "choice N" gets its text written
    in by the application; every other version reads the answer unchanged."""
    if version not in NUMBERED_COUNTERFACTUAL_RUBRICS:
        return finding
    return resolve_counterfactual_choice(finding, packet)


def counterfactual_choices_block(
    packet: AdjudicationCasePacket, target_id: str, *, numbered: bool = False
) -> ContextBlock:
    """Rubric v6: every difference the counterfactual of ``target_id`` may name, per
    comparison, exactly as ``validate_counterfactual`` compares them."""
    choices = counterfactual_choices(packet, target_id)
    return ContextBlock(
        label="counterfactual_choices",
        text=canonical_json(
            {
                "target_id": target_id,
                "comparisons": [
                    {
                        "nearest_comparison_id": cls_id,
                        "choices": (
                            [
                                {"number": f"choice {n}", "text": text}
                                for n, text in enumerate(items, start=1)
                            ]
                            if numbered
                            else list(items)
                        ),
                    }
                    for cls_id, items in choices.items()
                ],
            }
        ),
    )


def _packet_block(
    packet: AdjudicationCasePacket,
    metadata: Mapping[str, JsonValue] | None = None,
    *,
    role: DisplayRole = "PROSECUTION",
    target_ids: tuple[str, ...] = (),
) -> ContextBlock:
    # ADR-049 amendment: `role_packet_projection` absent keeps today's legacy
    # JSON-mode bytes; `compact-role-display-v1` renders the compact display.
    if metadata is not None and role_packet_projection(metadata) == COMPACT_DISPLAY_VERSION:
        compact = render_compact_display(packet, role=role, target_ids=target_ids)
        return ContextBlock(label="case_packet", text=compact.text)
    display = packet.model_dump(mode="json")
    display["gate_d_external_fact_bases"] = [
        b.model_dump(mode="json") for b in gate_d_external_fact_bases(packet)
    ]
    return ContextBlock(label="case_packet", text=canonical_json(display))


# Each role's response models have distinct output schemas, so a pinned schema hash
# names exactly one model (checked once at import).
for _models in (PROSECUTION_RESPONSE_MODELS, DEFENSE_RESPONSE_MODELS):
    if len({canonical_hash(m.model_json_schema()) for m in _models.values()}) != len(_models):
        raise ImportError("Phase 7 role response models share an output schema")


def _by_schema[C: (ProsecutionCase, DefenseCase)](
    models: Mapping[str, type[C]], method: Phase7Method
) -> type[C]:
    # The response model follows the method's pinned output schema, not its version
    # literal, so any registered method whose schema is known can be the current one.
    found = [
        m
        for m in models.values()
        if canonical_hash(m.model_json_schema()) == method.output_schema_hash
    ]
    if len(found) != 1:
        raise ValueError("Phase 7 role method output schema is not known")
    return found[0]


class ProsecutionModelAdapter(Phase7ModelAdapter):
    async def propose(self, packet: AdjudicationCasePacket) -> ProsecutionCase:
        # New calls use only the registry's current method.
        method = current_method("PROSECUTION_CASE", self.method_set)
        return await self._run(
            SemanticTaskSpec(
                "phase7_prosecutor", method.version, _by_schema(PROSECUTION_RESPONSE_MODELS, method)
            ),
            method.instruction,
            self._role_blocks(packet, "PROSECUTION"),
            lambda case: self._validate_role_target(
                validate_prosecution_case(
                    clarify_unproved_gate_d(case, packet),
                    packet,
                    frozen_method_version=method.version,  # exactly this call's version
                )
            ),
            role_case_guard(prosecution=True, held=role_comparison_ids(packet)),
        )


class DefenseModelAdapter(Phase7ModelAdapter):
    async def propose(self, packet: AdjudicationCasePacket) -> DefenseCase:
        method = current_method("DEFENSE_CASE", self.method_set)
        return await self._run(
            SemanticTaskSpec(
                "phase7_defender", method.version, _by_schema(DEFENSE_RESPONSE_MODELS, method)
            ),
            method.instruction,
            self._role_blocks(packet, "DEFENSE"),
            lambda case: self._validate_role_target(
                validate_defense_case(
                    clarify_unproved_gate_d(case, packet),
                    packet,
                    frozen_method_version=method.version,  # exactly this call's version
                )
            ),
            role_case_guard(prosecution=False, held=role_comparison_ids(packet)),
        )


class RebuttalModelAdapter(Phase7ModelAdapter):
    async def propose(
        self,
        packet: AdjudicationCasePacket,
        disputed_ids: tuple[str, ...],
        other_case: ProsecutionCase | DefenseCase,
        *,
        disputes: tuple[Dispute, ...] = (),
    ) -> RebuttalCase:
        """ADR-091: with ``disputes`` (the selected disputes), the request also shows
        both sides' argument IDs of each dispute, the only IDs ``argument_ids`` may
        name, and the validator checks them, so a wrong link is a named retry instead
        of the authority check ending the run."""
        method = current_method("REBUTTAL", self.method_set)
        if tuple(d.dispute_id for d in disputes) not in ((), tuple(disputed_ids)):
            raise ValueError("Rebuttal disputes differ from the selected dispute IDs")
        arguments = {d.dispute_id: frozenset(d.argument_ids) for d in disputes}

        def validate(case: RebuttalCase) -> RebuttalCase:
            case = validate_rebuttal_case(clarify_unproved_gate_d(case, packet), packet)
            # The same rule as the store's check (phase7_store, "Rebuttal links differ
            # from committed disputes"): named disputes are selected ones, and each
            # argument ID belongs to one of the named disputes.
            if disputes and not (
                set(case.dispute_ids) <= set(arguments)
                and set(case.argument_ids)
                <= {a for dispute_id in case.dispute_ids for a in arguments[dispute_id]}
            ):
                raise ValueError("Rebuttal links differ from validated dispute arguments")
            return case

        return await self._run(
            SemanticTaskSpec("phase7_rebuttal", method.version, RebuttalCase),
            method.instruction,
            (
                self._packet_block(packet, "REBUTTAL", (other_case.target_id,)),
                ContextBlock(
                    label="selected_disputes",
                    text=canonical_json(cast(JsonValue, list(disputed_ids))),
                ),
                *(
                    (
                        ContextBlock(
                            label="selected_dispute_arguments",
                            text=canonical_json(
                                cast(
                                    JsonValue,
                                    [
                                        {
                                            "dispute_id": d.dispute_id,
                                            "argument_ids": list(d.argument_ids),
                                        }
                                        for d in disputes
                                    ],
                                )
                            ),
                        ),
                    )
                    if disputes
                    else ()
                ),
                ContextBlock(label="other_case", text=canonical_json(other_case)),
                *(
                    (rebuttal_scope_block(other_case),)
                    if method.version == REBUTTAL_PROMPT_VERSION_V7
                    else ()
                ),
            ),
            validate,
            rebuttal_guard(),
            lambda rule, data: rebuttal_items(rule, data, packet, other_case.target_id),
        )


class EvidenceJudgeModelAdapter(Phase7ModelAdapter):
    @property
    def model_config_id(self) -> str:
        return "p7model_" + canonical_hash(
            {
                "provider": self._runner.provider.name,
                "config": self._runner.config.model_dump(mode="json"),
            }
        )

    async def judge(
        self,
        packet: AdjudicationCasePacket,
        arguments: tuple[RoleArgument, ...],
        *,
        order: tuple[str, str],
        rubric_version: str,
    ) -> JudgeFinding:
        method = current_method("JUDGE_RUN", self.method_set)
        if set(order) != {"A", "B"} or rubric_version != method.version:
            raise ValueError("Judge order or rubric differs from configured Phase 7 protocol")
        if len(arguments) != 2 or len({item.argument_id for item in arguments}) != 2:
            raise ValueError("Judge needs two distinct argument records")
        by_label = {"A": arguments[0], "B": arguments[1]}
        neutral_arguments = tuple(
            {"label": label, "argument": by_label[label].model_dump(mode="json")} for label in order
        )
        return await self._run(
            SemanticTaskSpec("phase7_judge", method.version, JudgeFinding),
            method.instruction,
            (
                self._packet_block(packet, "JUDGE", (arguments[0].target_id,)),
                ContextBlock(
                    label="blinded_arguments",
                    text=canonical_json(cast(JsonValue, list(neutral_arguments))),
                ),
                *(
                    (
                        basis_choices_block(packet, arguments[0].target_id),
                        counterfactual_choices_block(
                            packet,
                            arguments[0].target_id,
                            numbered=method.version in NUMBERED_COUNTERFACTUAL_RUBRICS,
                        ),
                    )
                    if method.version == JUDGE_RUBRIC_VERSION_V6
                    or method.version in NUMBERED_COUNTERFACTUAL_RUBRICS
                    else ()
                ),
            ),
            lambda finding: validate_judge_finding(
                clarify_unproved_gate_d(
                    resolve_judge_choices(method.version, finding, packet), packet
                ),
                packet,
                arguments,
            ),
            judge_guard(
                frozenset(item.argument_id for item in arguments),
                judge_basis_ids(packet, arguments[0].target_id),
            ),
            lambda rule, data: judge_items(
                rule,
                data,
                packet,
                arguments[0].target_id,
                frozenset(item.argument_id for item in arguments),
            ),
        )
