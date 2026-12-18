"""One semantic attempt per native batch intent; recovery belongs to orchestration."""

import asyncio
from collections.abc import Sequence
from typing import cast

from pydantic import JsonValue, ValidationError

from novelty_harness.adjudication.batch_models import (
    BatchCitationPatchV1,
    BatchDefenseResponseV1,
    BatchProsecutionResponseV1,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
    RoleBatchClosureV1,
    RoleBatchGuardDifferenceV1,
)
from novelty_harness.adjudication.batch_prompts import (
    apply_citation_patch,
    batch_context,
    batch_instruction,
    batch_method_for,
    is_patch_attempt,
    packet_projection,
    rejected_findings_block,
    role_batch_request,
    validate_role_batch_response,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.reask_guard import (
    PHASE7_NATIVE_CATEGORY,
    PHASE7_SCHEMA_CATEGORY,
    VerdictDifference,
    batch_guard,
    logged_message,
    role_comparison_ids,
)
from novelty_harness.adjudication.repository import (
    Phase7AdjudicationRepository,
    Phase7AuthorityError,
)
from novelty_harness.ports.adjudication_batch import (
    CompletedDefenseBatchV1,
    CompletedProsecutionBatchV1,
)
from novelty_harness.ports.execution_budget import Role
from novelty_harness.ports.llm import LLMProvider
from novelty_harness.ports.models import ContextBlock, LLMCallConfig, StructuredResult
from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1, bind_dispatch_intent
from novelty_harness.runtime.semantic.reask import (
    STEP_VERDICT_CATEGORY,
    STEP_VERDICT_CHANGED,
    FactsUnreadable,
    StepReask,
    StepRecovery,
    StepVerdictChanged,
    native_value_error,
)
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json


class RoleBatchModelOutputError(ValueError):
    def __init__(self, outcome: RoleBatchAttemptOutcomeV1) -> None:
        super().__init__(outcome.failure_code)
        self.outcome = outcome


class _ObservedProvider:
    """Retain the exact raw structured reply, including rejected/default-omitted JSON."""

    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider
        self.result: StructuredResult | None = None

    @property
    def name(self) -> str:
        return self.provider.name

    async def generate_structured(
        self,
        *,
        task: str,
        schema: dict[str, JsonValue],
        context: Sequence[ContextBlock],
        config: LLMCallConfig,
    ) -> StructuredResult:
        self.result = await self.provider.generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        return self.result


def _first_outcome(
    closure: RoleBatchClosureV1, attempt: RoleBatchAttemptV1
) -> RoleBatchAttemptOutcomeV1 | None:
    """The stored REJECTED outcome of attempt 1 of ``attempt``'s configuration."""
    first = next(
        (
            a
            for a in closure.attempts
            if a.configuration_id == attempt.configuration_id and a.attempt_number == 1
        ),
        None,
    )
    return next(
        (
            o
            for o in closure.outcomes
            if first is not None
            and o.invocation_id == first.invocation_id
            and o.status == "REJECTED"
        ),
        None,
    )


class _BatchModelAdapter:
    role: Role

    def __init__(
        self,
        runner: SemanticRunner,
        *,
        repository: Phase7AdjudicationRepository,
        reask: StepReask | None = None,
    ) -> None:
        self._runner = runner
        self._repository = repository
        # ADR-056 (reference profile): guard attempt 2 against attempt 1 and journal.
        # The attempt-2 request is unchanged (its digest is bound in the batch store).
        self.reask = reask

    def _first_response(self, attempt: RoleBatchAttemptV1) -> JsonValue | None:
        """Attempt 1's rejected reply as plain JSON (ADR-056: guarded even when it
        failed schema validation, because nested validators surface as schema errors)."""
        if self.reask is None or attempt.attempt_number != 2:
            return None
        outcome = _first_outcome(self._repository.load_role_batch_closure(attempt.run_id), attempt)
        return None if outcome is None else outcome.response

    def _record(
        self, task: str, attempt: int, category: str, message: str, *, retry: bool = True
    ) -> None:
        if self.reask is not None:
            self.reask.record(
                StepRecovery(
                    task=task,
                    scope=self.role,
                    attempt=attempt,
                    category=category,
                    message=message,
                    will_retry=retry and attempt == 1 and category != STEP_VERDICT_CATEGORY,
                )
            )

    @property
    def execution_configuration(self) -> dict[str, JsonValue]:
        return {
            "provider": self._runner.provider.name,
            "config": self._runner.config.model_dump(mode="json"),
        }

    async def _propose(
        self,
        packet: AdjudicationCasePacket,
        target_ids: tuple[str, ...],
        attempt: RoleBatchAttemptV1,
    ) -> tuple[BatchProsecutionResponseV1 | BatchDefenseResponseV1, RoleBatchAttemptOutcomeV1]:
        closure = self._repository.load_role_batch_closure(attempt.run_id)
        configuration = next(
            (c for c in closure.configurations if c.configuration_id == attempt.configuration_id),
            None,
        )
        patch = configuration is not None and is_patch_attempt(
            configuration, attempt.attempt_number, attempt.recovery_rule, attempt.recovery_items
        )
        # ADR-087: a patch attempt is applied to attempt 1's stored rejected answer.
        stored_first = _first_outcome(closure, attempt) if patch else None
        if (
            configuration is None
            or (patch and stored_first is None)
            or configuration.role != self.role
            or configuration.target_ids != target_ids
            or configuration.configuration != self.execution_configuration
            or configuration.packet_digest != packet.digest
            or attempt not in closure.attempts
            or canonical_hash(
                role_batch_request(
                    configuration,
                    packet,
                    attempt.attempt_number,
                    attempt.recovery_rule,
                    attempt.recovery_items,
                    None if stored_first is None else stored_first.response,
                )
            )
            != attempt.semantic_request_hash
        ):
            raise Phase7AuthorityError("Batch adapter differs from native intent/configuration")
        intent = ModelDispatchIntentV1.from_attempt(attempt)
        journal = self._repository.role_batch_dispatch_journal(attempt.run_id)
        journal.verify_intent(intent)
        observed = _ObservedProvider(self._runner.provider)
        local = SemanticRunner(observed, self._runner.config)
        # The configuration's own method (bound to its projection's method set above).
        task, version, _, response_model = batch_method_for(self.role, configuration.prompt_version)
        # Legacy: the generic recovery; named-rule-v1 names the persisted rule (bound above).
        instruction = batch_instruction(
            configuration,
            packet,
            attempt.attempt_number,
            attempt.recovery_rule,
            attempt.recovery_items,
        )
        guard = batch_guard(
            target_ids,
            prosecution=self.role == "PROSECUTION",
            held=role_comparison_ids(packet),
        )
        first_data = (
            stored_first.response if stored_first is not None else self._first_response(attempt)
        )
        first = None if first_data is None else guard.facts(first_data)
        failure: RoleBatchAttemptOutcomeV1 | None = None
        applied: dict[str, JsonValue] | None = None
        context = batch_context(
            packet,
            target_ids,
            projection_version=packet_projection(configuration.configuration),
            role=self.role,
        )
        try:
            if stored_first is not None:
                # ADR-087: the model returns only the corrected lists; the application
                # applies them to the stored answer, which is then judged unchanged.
                assert attempt.recovery_items is not None
                with bind_dispatch_intent(intent, journal=journal):
                    patched = await local.run(
                        SemanticTaskSpec(task, version, BatchCitationPatchV1),
                        instruction,
                        (
                            *context,
                            rejected_findings_block(attempt.recovery_items, stored_first.response),
                        ),
                    )
                applied = apply_citation_patch(
                    attempt.recovery_items, stored_first.response, patched
                )
                try:
                    response = response_model.model_validate_json(
                        canonical_json(applied), strict=True
                    )
                except ValidationError as invalid:
                    inner = native_value_error(invalid)
                    raise (inner if type(inner) is ValueError else invalid) from invalid
            else:
                with bind_dispatch_intent(intent, journal=journal):
                    response = await local.run(
                        SemanticTaskSpec(task, version, response_model), instruction, context
                    )
            if first is not None:
                # ADR-056: before this guard attempt 2 could change a verdict.
                after = guard.facts(response.model_dump(mode="json"))
                if after is None:
                    raise StepVerdictChanged()
                guard.keep(first, after)
            validated = validate_role_batch_response(
                self.role,
                packet,
                target_ids,
                response,
                batch_version=configuration.prompt_version,
            )
        except (SemanticOutputValidationError, ValueError) as error:
            if observed.result is None or not local.audits:
                raise
            cause: Exception = error
            if (
                self.reask is not None
                and attempt.attempt_number == 1
                and not isinstance(error, StepVerdictChanged)
            ):
                try:  # ADR-056: no retry when the first answer's verdicts are unreadable
                    guard.facts(observed.result.data)
                except FactsUnreadable as unreadable:
                    cause = unreadable
            if isinstance(error, StepVerdictChanged):
                self._record(
                    task, attempt.attempt_number, STEP_VERDICT_CATEGORY, STEP_VERDICT_CHANGED
                )
            elif isinstance(error, SemanticOutputValidationError):
                self._record(
                    task,
                    attempt.attempt_number,
                    PHASE7_SCHEMA_CATEGORY,
                    str(error),
                    retry=cause is error,
                )
            else:
                self._record(
                    task,
                    attempt.attempt_number,
                    PHASE7_NATIVE_CATEGORY,
                    logged_message(error),
                    retry=cause is error,
                )
            audit = local.audits[-1]
            rejected = audit.call.status.value == "SUCCESS" and audit.validation_state in {
                "INVALID",
                "VALIDATED",
            }
            reservation = journal.reservation_for(intent)
            # ADR-056 run 11 amendment: a guard rejection is its own named outcome,
            # carrying the guard's first difference (the store re-derives both).
            changed = error if rejected and isinstance(error, VerdictDifference) else None
            failure = RoleBatchAttemptOutcomeV1(
                invocation_id=attempt.invocation_id,
                status="REJECTED" if rejected else "UNKNOWN",
                reservation_id=reservation.reservation_id if reservation else None,
                semantic_request_hash=attempt.semantic_request_hash,
                wire_request_digest=reservation.wire_request_digest if reservation else None,
                response=observed.result.data,
                response_hash=canonical_hash(observed.result.data),
                audit=audit,
                failure_code=(
                    "GUARD_REJECTED"
                    if changed is not None
                    else "SCHEMA_REJECTED"
                    if rejected and isinstance(error, SemanticOutputValidationError)
                    else "NATIVE_REJECTED"
                    if rejected
                    else "PROVIDER_FAILURE"
                ),
                guard_difference=None
                if changed is None
                else RoleBatchGuardDifferenceV1(
                    target_id=changed.target_id,
                    fact=changed.fact,
                    before=changed.before,
                    after=changed.after,
                ),
                applied_response=applied if rejected else None,
            )
            raise RoleBatchModelOutputError(failure) from cause
        except asyncio.CancelledError:
            raise
        if observed.result is None or not local.audits:
            raise Phase7AuthorityError("Batch attempt lacks actual observed response")
        if self.execution_configuration != configuration.configuration:
            raise Phase7AuthorityError("Batch model configuration changed during execution")
        reservation = journal.reservation_for(intent)
        if reservation is None:
            raise Phase7AuthorityError("Batch attempt lacks actual pre-dispatch reservation")
        return validated, RoleBatchAttemptOutcomeV1(
            invocation_id=attempt.invocation_id,
            status="ACCEPTED",
            reservation_id=reservation.reservation_id,
            semantic_request_hash=attempt.semantic_request_hash,
            wire_request_digest=reservation.wire_request_digest,
            response=observed.result.data,
            response_hash=canonical_hash(observed.result.data),
            audit=local.audits[-1],
            applied_response=applied,
        )


class BatchProsecutionModelAdapter(_BatchModelAdapter):
    role: Role = "PROSECUTION"

    async def propose(
        self,
        packet: AdjudicationCasePacket,
        *,
        target_ids: tuple[str, ...],
        attempt: RoleBatchAttemptV1,
    ) -> CompletedProsecutionBatchV1:
        response, outcome = await self._propose(packet, target_ids, attempt)
        return CompletedProsecutionBatchV1(
            response=cast(BatchProsecutionResponseV1, response), outcome=outcome
        )


class BatchDefenseModelAdapter(_BatchModelAdapter):
    role: Role = "DEFENSE"

    async def propose(
        self,
        packet: AdjudicationCasePacket,
        *,
        target_ids: tuple[str, ...],
        attempt: RoleBatchAttemptV1,
    ) -> CompletedDefenseBatchV1:
        response, outcome = await self._propose(packet, target_ids, attempt)
        return CompletedDefenseBatchV1(
            response=cast(BatchDefenseResponseV1, response), outcome=outcome
        )
