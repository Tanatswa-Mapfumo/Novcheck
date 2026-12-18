"""Native scoped batch history and atomic pair publication. No provider access."""

from collections.abc import Callable
from functools import partial
from uuid import uuid4

from pydantic import JsonValue
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from novelty_harness.adjudication.batch_models import (
    BatchCitationPatchV1,
    Phase7ArtifactV3,
    RecoveryCitationItemV1,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
    RoleBatchClosureV1,
    RoleBatchConfigurationV1,
    RoleBatchGuardDifferenceV1,
    RoleBatchItemExecutionV1,
    WireLedgerCheckpointV1,
    WireReservationV2,
    outcome_answer,
)
from novelty_harness.adjudication.batch_prompts import (
    ALLOWED_RULES,
    NAMED_RULE_KEEP_VERSIONS,
    PASSAGE_RULE,
    CitationPatchMismatch,
    apply_citation_patch,
    batch_method,
    batch_method_for,
    batch_method_set,
    check_citation_items,
    is_patch_attempt,
    names_rule,
    packet_projection,
    rejected_citation_items,
    rejected_rule,
    role_batch_request,
    validate_role_batch_response,
)
from novelty_harness.adjudication.batch_prompts import (
    make_role_batch_configuration as make_role_batch_configuration,
)
from novelty_harness.adjudication.execution import configured_method_set
from novelty_harness.adjudication.method_registry import registered_method
from novelty_harness.adjudication.models import (
    Phase7RunRecord,
    Phase7RunState,
    Phase7RunTransition,
    SemanticConfiguration,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.adjudication.reask_guard import (
    VerdictDifference,
    batch_guard,
    role_comparison_ids,
)
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.adjudication.roles import (
    DefenseCase,
    ProsecutionCase,
)
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import TraceStatus
from novelty_harness.evidence.graph.assessment_view import Phase6AssessmentView
from novelty_harness.evidence.graph.phase7_batch_models import (
    Phase7WireReservationRow,
    RoleBatchAttemptRow,
    RoleBatchConfigurationRow,
    RoleBatchItemRow,
    RoleBatchOutcomeRow,
    WireCheckpointRow,
)
from novelty_harness.evidence.graph.phase7_models import Phase7ArtifactRow, Phase7RunTransitionRow
from novelty_harness.evidence.graph.phase7_store import (
    current_phase7_transition_in_session,
    load_phase7_artifacts_in_session,
    load_phase7_context_in_session,
    load_phase7_run_in_session,
)
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic.reask import FactsUnreadable, StepVerdictChanged
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

type ScopedRun = (
    Phase7RunRecord
    | RoleBatchConfigurationV1
    | RoleBatchAttemptV1
    | WireReservationV2
    | WireLedgerCheckpointV1
)
type LoadView = Callable[..., Phase6AssessmentView]


def scope_columns(value: ScopedRun) -> dict[str, str]:
    return {
        "run_id": value.run_id,
        "context_id": value.assessment_context_id,
        "assessment_id": str(value.assessment_id),
        "snapshot_id": value.phase6_snapshot_id,
    }


def _scope_matches(left: ScopedRun, right: ScopedRun) -> bool:
    return scope_columns(left) == scope_columns(right)


def _configuration_id(configuration: RoleBatchConfigurationV1) -> str:
    return "p7batchconfig_" + canonical_hash(
        configuration.model_dump(mode="json", exclude={"configuration_id"})
    )


def _packet(
    session: Session, load_view: LoadView, run_id: str
) -> tuple[Phase7RunRecord, AdjudicationCasePacket]:
    run = load_phase7_run_in_session(session, run_id)
    read_view = partial(load_view, session)
    context = load_phase7_context_in_session(
        session, read_view, run.assessment_id, context_id=run.assessment_context_id
    )
    packet = build_adjudication_case(
        context, read_view(run.assessment_id, snapshot_id=run.phase6_snapshot_id)
    )
    if run.case_id != packet.case_id:
        raise Phase7AuthorityError("Batch run case packet has changed")
    return run, packet


def batch_packet_in_session(
    session: Session, load_view: LoadView, run_id: str
) -> tuple[Phase7RunRecord, AdjudicationCasePacket]:
    return _packet(session, load_view, run_id)


def _registered_schema_hash(value: RoleBatchConfigurationV1) -> str | None:
    role = "BATCH_PROSECUTION" if value.role == "PROSECUTION" else "BATCH_DEFENSE"
    method = registered_method(role, value.prompt_version)
    return None if method is None else method.output_schema_hash


def _validate_configuration(
    value: RoleBatchConfigurationV1,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    *,
    require_current: bool,
) -> None:
    """A stored configuration is checked against the registered method its own
    version names; registering a new configuration requires the current method."""
    packet_projection(value.configuration)
    try:
        task, version, instruction, response_model = batch_method_for(
            value.role, value.prompt_version
        )
    except ValueError as error:
        raise Phase7AuthorityError("Batch prompt/schema is not the pinned method") from error
    del task
    if (
        not _scope_matches(value, run)
        or value.case_id != run.case_id
        or value.packet_digest != packet.digest
    ):
        raise Phase7AuthorityError("Batch configuration scope or complete packet differs")
    partition = value.partition
    if (
        partition.profile != "phase7-role-batch-v1"
        or partition.target_ids != tuple(sorted(packet.target_ids))
        or value.target_ids not in partition.groups
    ):
        raise Phase7AuthorityError(
            "Batch configuration targets/partition differ from native packet"
        )
    if (
        value.prompt_version != version
        or (
            require_current
            and version != batch_method(value.role, batch_method_set(value.configuration))[1]
        )
        or value.prompt_hash != canonical_hash(instruction)
        or value.output_schema_hash != canonical_hash(response_model.model_json_schema())
        or value.output_schema_hash != _registered_schema_hash(value)
    ):
        raise Phase7AuthorityError("Batch prompt/schema is not the pinned method")
    try:
        LLMCallConfig.model_validate(value.configuration.get("config"))
    except ValueError as error:
        raise Phase7AuthorityError("Batch model configuration is invalid") from error
    if (
        set(value.configuration) != {"provider", "config"}
        or value.configuration["provider"] != value.provider_name
        or value.model_config_id != "p7batchmodel_" + canonical_hash(value.configuration)
        or value.configuration_id not in {"pending", _configuration_id(value)}
    ):
        raise Phase7AuthorityError("Batch configuration identity/provider differs")


def _config(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    configuration_id: str,
    *,
    frozen: bool = False,
) -> RoleBatchConfigurationV1:
    """Fail closed: only the current method unless ``frozen`` (reverifying a
    committed closure), when the configuration's own registered method applies."""
    row = session.get(RoleBatchConfigurationRow, configuration_id)
    if row is None:
        raise Phase7AuthorityError("Batch configuration is missing")
    value = RoleBatchConfigurationV1.model_validate_json(row.document_json, strict=True)
    if value.configuration_id != configuration_id or any(
        getattr(row, k) != v for k, v in scope_columns(value).items()
    ):
        raise Phase7AuthorityError("Batch configuration indexed scope differs")
    _validate_configuration(value, run, packet, require_current=not frozen)
    if value.configuration_id != _configuration_id(value):
        raise Phase7AuthorityError("Batch configuration content identity differs")
    return value


def _attempt(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    invocation_id: str,
    *,
    frozen: bool = False,
) -> tuple[RoleBatchAttemptV1, RoleBatchConfigurationV1]:
    row = session.get(RoleBatchAttemptRow, invocation_id)
    if row is None:
        raise Phase7AuthorityError("Batch attempt is missing")
    value = RoleBatchAttemptV1.model_validate_json(row.document_json, strict=True)
    configuration = _config(session, run, packet, row.configuration_id, frozen=frozen)
    named = value.attempt_number == 2 and names_rule(configuration.configuration)
    # The persisted rule is checked against the allowed set, never re-derived.
    if (value.recovery_rule not in ALLOWED_RULES) if named else (value.recovery_rule is not None):
        raise Phase7AuthorityError("Batch attempt recovery rule is not an allowed constant")
    if value.recovery_items is not None:
        # ADR-080: checked against the packet, never re-derived from the response.
        try:
            if not named:
                raise ValueError("unnamed attempt")
            check_citation_items(configuration, packet, value.recovery_rule, value.recovery_items)
        except ValueError as error:
            raise Phase7AuthorityError("Batch attempt recovery items are not permitted") from error
    if (
        value.invocation_id != invocation_id
        or value.configuration_id != configuration.configuration_id
        or not _scope_matches(value, run)
        or value.case_id != run.case_id
        or row.attempt_number != value.attempt_number
        or any(getattr(row, k) != v for k, v in scope_columns(value).items())
        or value.semantic_request_hash
        != canonical_hash(
            role_batch_request(
                configuration,
                packet,
                value.attempt_number,
                value.recovery_rule,
                value.recovery_items,
                _first_answer(session, run, packet, configuration, value, frozen=frozen),
            )
        )
    ):
        raise Phase7AuthorityError("Batch attempt scope/request identity differs")
    return value, configuration


def _first_answer(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    configuration: RoleBatchConfigurationV1,
    attempt: RoleBatchAttemptV1,
    *,
    frozen: bool = False,
) -> JsonValue:
    """ADR-087: the stored REJECTED attempt-1 answer a patch attempt is applied to (its
    request shows the named findings); ``None`` for every other attempt."""
    if not is_patch_attempt(
        configuration, attempt.attempt_number, attempt.recovery_rule, attempt.recovery_items
    ):
        return None
    # Attempt 1's outcome is immutable, so one check per session is enough (review F1).
    cache: dict[tuple[str, bool], JsonValue] = session.info.setdefault("adr087_first", {})
    key = (configuration.configuration_id, frozen)
    if key in cache:
        return cache[key]
    first_row = session.scalar(
        select(RoleBatchAttemptRow).where(
            RoleBatchAttemptRow.configuration_id == configuration.configuration_id,
            RoleBatchAttemptRow.attempt_number == 1,
        )
    )
    if first_row is None:
        raise Phase7AuthorityError("Batch patch attempt requires a rejected first attempt")
    first = _load_outcome(session, run, packet, first_row.invocation_id, frozen=frozen)
    if first.status != "REJECTED":
        raise Phase7AuthorityError("Batch patch attempt requires a rejected first attempt")
    cache[key] = first.response
    return first.response


def _patch_answer(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    attempt: RoleBatchAttemptV1,
    configuration: RoleBatchConfigurationV1,
    value: RoleBatchAttemptOutcomeV1,
    *,
    frozen: bool = False,
) -> tuple[bool, dict[str, JsonValue] | None]:
    """ADR-087: whether a patch attempt's observed response is a schema-valid patch, and
    the stored attempt-1 answer with it applied (``None`` when it cannot be applied)."""
    first = _first_answer(session, run, packet, configuration, attempt, frozen=frozen)
    assert attempt.recovery_items is not None  # is_patch_attempt requires them
    try:
        patch = BatchCitationPatchV1.model_validate_json(
            canonical_json(value.response), strict=True
        )
    except ValueError:
        return False, None
    try:
        return True, apply_citation_patch(attempt.recovery_items, first, patch)
    except CitationPatchMismatch:
        return True, None


def _reservation(
    session: Session, run: Phase7RunRecord, attempt: RoleBatchAttemptV1, reservation_id: str
) -> WireReservationV2:
    row = session.get(Phase7WireReservationRow, reservation_id)
    if row is None:
        raise Phase7AuthorityError("Batch outcome has no pre-dispatch reservation mirror")
    value = WireReservationV2.model_validate_json(row.document_json, strict=True)
    if (
        value.reservation_id != reservation_id
        or value.invocation_id != attempt.invocation_id
        or value.configuration_id != attempt.configuration_id
        or not _scope_matches(value, run)
        or value.reserved_at < attempt.created_at
        or row.invocation_id != value.invocation_id
        or row.configuration_id != value.configuration_id
        or row.journal_id != value.journal_id
        or row.journal_scope != value.journal_scope
        or row.ordinal != value.attempt
        or any(getattr(row, k) != v for k, v in scope_columns(value).items())
    ):
        raise Phase7AuthorityError("Batch reservation mirror scope/identity differs")
    return value


def batch_attempt_in_session(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    invocation_id: str,
    *,
    frozen: bool = False,
) -> tuple[RoleBatchAttemptV1, RoleBatchConfigurationV1]:
    return _attempt(session, run, packet, invocation_id, frozen=frozen)


def batch_reservation_in_session(
    session: Session, run: Phase7RunRecord, attempt: RoleBatchAttemptV1, reservation_id: str
) -> WireReservationV2:
    return _reservation(session, run, attempt, reservation_id)


def _items(
    configuration: RoleBatchConfigurationV1,
    packet: AdjudicationCasePacket,
    response: JsonValue,
    *,
    frozen: bool = False,
) -> tuple[ProsecutionCase | DefenseCase, ...]:
    try:
        model = batch_method_for(configuration.role, configuration.prompt_version)[
            3
        ].model_validate_json(canonical_json(response), strict=True)
        # Apply the same conservative Gate D clarification before native semantics.
        # The parent and selectors retain the exact raw output; consumers derive
        # the clarification rather than rewriting the model's observed response.
        validate_role_batch_response(
            configuration.role,
            packet,
            configuration.target_ids,
            model,
            frozen_batch_version=configuration.prompt_version if frozen else None,
            batch_version=configuration.prompt_version,
        )
        return model.items
    except ValueError as error:
        raise Phase7AuthorityError(
            "Batch response item/target/packet validation failed: " + str(error)
        ) from error


def _outcome_id(value: RoleBatchAttemptOutcomeV1) -> str:
    return "p7batchoutcome_" + canonical_hash(value.model_dump(mode="json", exclude={"outcome_id"}))


def _validate_outcome(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    value: RoleBatchAttemptOutcomeV1,
    *,
    frozen: bool = False,
) -> tuple[RoleBatchAttemptV1, RoleBatchConfigurationV1]:
    attempt, configuration = _attempt(session, run, packet, value.invocation_id, frozen=frozen)
    if value.semantic_request_hash != attempt.semantic_request_hash:
        raise Phase7AuthorityError("Batch outcome semantic request differs from native intent")
    reservation = None
    if value.reservation_id is not None:
        reservation = _reservation(session, run, attempt, value.reservation_id)
        if reservation.wire_request_digest != value.wire_request_digest:
            raise Phase7AuthorityError("Batch physical wire request differs from reservation")
    if value.response_hash is not None and value.response_hash != canonical_hash(value.response):
        raise Phase7AuthorityError("Batch whole response hash differs")
    if value.audit is not None:
        audit = value.audit
        if (
            audit.request_hash != attempt.semantic_request_hash
            or audit.response_hash != value.response_hash
            or audit.prompt_version != configuration.prompt_version
            or audit.task_name
            != batch_method_for(configuration.role, configuration.prompt_version)[0]
            or audit.call.provider_name != configuration.provider_name
            or audit.call.started_at < attempt.created_at
            or audit.call.finished_at < audit.call.started_at
        ):
            raise Phase7AuthorityError("Batch actual response audit/request scope differs")
    if is_patch_attempt(
        configuration, attempt.attempt_number, attempt.recovery_rule, attempt.recovery_items
    ):
        _validate_patch_outcome(
            session, run, packet, attempt, configuration, value, reservation, frozen=frozen
        )
        return attempt, configuration
    if value.applied_response is not None:
        raise Phase7AuthorityError("Only a batch patch attempt carries an applied answer")
    if value.status == "ACCEPTED":
        if reservation is None or value.audit is None or value.response_hash is None:
            raise Phase7AuthorityError("Accepted batch lacks reservation/response audit")
        if (
            value.failure_code is not None
            or value.audit.validation_state != "VALIDATED"
            or value.audit.call.status != TraceStatus.SUCCESS
        ):
            raise Phase7AuthorityError("Accepted batch has failed response/audit")
        _items(configuration, packet, value.response, frozen=frozen)
    elif value.status == "REJECTED":
        if (
            reservation is None
            or value.audit is None
            or value.response_hash is None
            or value.failure_code not in {"SCHEMA_REJECTED", "NATIVE_REJECTED", "GUARD_REJECTED"}
        ):
            raise Phase7AuthorityError("Rejected batch lacks a complete observed response/mirror")
        required_state = "INVALID" if value.failure_code == "SCHEMA_REJECTED" else "VALIDATED"
        if (
            value.audit.call.status != TraceStatus.SUCCESS
            or value.audit.validation_state != required_state
        ):
            raise Phase7AuthorityError(
                "Rejected batch requires a successful provider response "
                "and matching rejection audit"
            )
        # An application label/audit shape cannot manufacture a native rejection.
        # Recompute the claimed failure against this exact immutable packet.
        try:
            batch_method_for(configuration.role, configuration.prompt_version)[
                3
            ].model_validate_json(canonical_json(value.response), strict=True)
        except ValueError as error:
            if value.failure_code != "SCHEMA_REJECTED":
                raise Phase7AuthorityError("Native rejection has schema-invalid output") from error
        else:
            if value.failure_code == "SCHEMA_REJECTED":
                raise Phase7AuthorityError("Schema rejection contains schema-valid output")
            if value.failure_code == "GUARD_REJECTED":
                # Not an application label: the store re-runs the guard itself.
                _require_guard_rejection(session, run, packet, attempt, configuration, value)
                return attempt, configuration
            try:
                _items(configuration, packet, value.response, frozen=frozen)
            except Phase7AuthorityError:
                pass
            else:
                raise Phase7AuthorityError("Native rejection contains a valid exact batch response")
    elif value.failure_code is None:
        raise Phase7AuthorityError("Unknown batch outcome requires an explicit safe failure code")
    return attempt, configuration


def _validate_patch_outcome(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    attempt: RoleBatchAttemptV1,
    configuration: RoleBatchConfigurationV1,
    value: RoleBatchAttemptOutcomeV1,
    reservation: WireReservationV2 | None,
    *,
    frozen: bool = False,
) -> None:
    """ADR-087: a patch attempt's outcome. The observed response is the patch (audited
    as the wire response); the applied answer is re-derived here from the stored
    attempt-1 answer and the patch, and judged as an attempt-2 answer always is."""
    is_patch, applied = _patch_answer(
        session, run, packet, attempt, configuration, value, frozen=frozen
    )
    if value.status == "UNKNOWN":
        if value.failure_code is None or value.applied_response is not None:
            raise Phase7AuthorityError(
                "Unknown batch outcome requires an explicit safe failure code"
            )
        return
    if (
        reservation is None
        or value.audit is None
        or value.response_hash is None
        or value.audit.call.status != TraceStatus.SUCCESS
    ):
        raise Phase7AuthorityError("Batch patch outcome lacks a complete observed response")
    if value.applied_response != applied:
        raise Phase7AuthorityError("Batch patch applied answer differs from its re-derivation")
    if value.status == "ACCEPTED":
        if value.failure_code is not None or value.audit.validation_state != "VALIDATED":
            raise Phase7AuthorityError("Accepted batch has failed response/audit")
        if applied is None:
            raise Phase7AuthorityError("Accepted batch patch cannot be applied")
        _items(configuration, packet, applied, frozen=frozen)
        return
    required_state = "INVALID" if value.failure_code == "SCHEMA_REJECTED" else "VALIDATED"
    if value.audit.validation_state != required_state:
        raise Phase7AuthorityError(
            "Rejected batch requires a successful provider response and matching rejection audit"
        )
    if value.failure_code == "SCHEMA_REJECTED":
        if is_patch:
            raise Phase7AuthorityError("Schema rejection contains schema-valid output")
        return
    if not is_patch:
        raise Phase7AuthorityError("Native rejection has schema-invalid output")
    if value.failure_code == "GUARD_REJECTED":
        if applied is None:
            raise Phase7AuthorityError("Batch guard rejection of an unapplied patch")
        _require_guard_rejection(session, run, packet, attempt, configuration, value, frozen=frozen)
        return
    if value.failure_code != "NATIVE_REJECTED":
        raise Phase7AuthorityError("Rejected batch lacks a complete observed response/mirror")
    if applied is None:
        return
    try:
        _items(configuration, packet, applied, frozen=frozen)
    except Phase7AuthorityError:
        return
    raise Phase7AuthorityError("Native rejection contains a valid exact batch response")


def _require_guard_rejection(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    attempt: RoleBatchAttemptV1,
    configuration: RoleBatchConfigurationV1,
    value: RoleBatchAttemptOutcomeV1,
    *,
    frozen: bool = False,
) -> None:
    """ADR-056 run 11 amendment: a GUARD_REJECTED outcome stands only if this store,
    re-running the batch guard on the stored attempt-1 rejection of the same step and
    this attempt-2 response, finds a difference, and it is exactly the stored one."""
    if attempt.attempt_number != 2:
        raise Phase7AuthorityError("Batch guard rejection requires a second attempt")
    first_row = session.scalar(
        select(RoleBatchAttemptRow).where(
            RoleBatchAttemptRow.configuration_id == configuration.configuration_id,
            RoleBatchAttemptRow.attempt_number == 1,
        )
    )
    first_outcome = (
        None
        if first_row is None
        else session.scalar(
            select(RoleBatchOutcomeRow).where(
                RoleBatchOutcomeRow.invocation_id == first_row.invocation_id
            )
        )
    )
    if first_row is None or first_outcome is None:
        raise Phase7AuthorityError("Batch guard rejection requires a rejected first attempt")
    first = _load_outcome(session, run, packet, first_row.invocation_id, frozen=frozen)
    if first.status != "REJECTED":
        raise Phase7AuthorityError("Batch guard rejection requires a rejected first attempt")
    guard = batch_guard(
        configuration.target_ids,
        prosecution=configuration.role == "PROSECUTION",
        held=role_comparison_ids(packet),
    )
    try:
        before, after = guard.facts(first.response), guard.facts(outcome_answer(value))
    except FactsUnreadable as error:
        raise Phase7AuthorityError("Batch guard rejection facts are unreadable") from error
    if before is None or after is None:
        raise Phase7AuthorityError("Batch guard rejection facts are unreadable")
    try:
        guard.keep(before, after)
    except VerdictDifference as changed:
        derived = RoleBatchGuardDifferenceV1(
            target_id=changed.target_id,
            fact=changed.fact,
            before=changed.before,
            after=changed.after,
        )
    except StepVerdictChanged as error:
        raise Phase7AuthorityError("Batch guard rejection names no difference") from error
    else:
        raise Phase7AuthorityError("Batch guard finds no difference for a guard rejection")
    if derived != value.guard_difference:
        raise Phase7AuthorityError("Batch guard rejection differs from the guard's own difference")


def register_role_batch_configuration(
    engine: Engine, load_view: LoadView, run_id: str, configuration: RoleBatchConfigurationV1
) -> str:
    configuration = RoleBatchConfigurationV1.model_validate_json(
        configuration.model_dump_json(), strict=True
    )
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        run, packet = _packet(session, load_view, run_id)
        if run.state != Phase7RunState.CASE_BUILT:
            raise Phase7AuthorityError("Batch configuration requires active first-pass state")
        _validate_configuration(configuration, run, packet, require_current=True)
        # ADR-065: a run uses one method set across every role, batch and semantic.
        existing = {
            batch_method_set(
                RoleBatchConfigurationV1.model_validate_json(document, strict=True).configuration
            )
            for document in session.scalars(
                select(RoleBatchConfigurationRow.document_json).where(
                    RoleBatchConfigurationRow.run_id == run_id
                )
            )
        } | {
            configured_method_set(SemanticConfiguration.model_validate_json(a.document_json))
            for a in load_phase7_artifacts_in_session(session, run_id)
            if a.kind == "SEMANTIC_CONFIGURATION"
        }
        if existing - {batch_method_set(configuration.configuration)}:
            raise Phase7AuthorityError("Phase 7 run mixes method sets across roles")
        configuration_id = _configuration_id(configuration)
        value = configuration.model_copy(update={"configuration_id": configuration_id})
        rows = tuple(
            session.scalars(
                select(RoleBatchConfigurationRow).where(RoleBatchConfigurationRow.run_id == run_id)
            )
        )
        for row in rows:
            prior = _config(session, run, packet, row.configuration_id)
            if prior.partition != value.partition:
                raise Phase7AuthorityError("Run batch partition is immutable")
            if (
                prior.role == value.role
                and set(prior.target_ids) & set(value.target_ids)
                and prior != value
            ):
                raise Phase7AuthorityError("Run role/target configuration is already sealed")
        if session.get(RoleBatchConfigurationRow, configuration_id) is None:
            session.add(
                RoleBatchConfigurationRow(
                    configuration_id=configuration_id,
                    **scope_columns(run),
                    document_json=canonical_json(value),
                )
            )
    return configuration_id


def begin_role_batch_attempt(
    engine: Engine, load_view: LoadView, run_id: str, configuration_id: str
) -> RoleBatchAttemptV1:
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        run, packet = _packet(session, load_view, run_id)
        if run.state != Phase7RunState.CASE_BUILT:
            raise Phase7AuthorityError("Batch attempt requires active first-pass state")
        configuration = _config(session, run, packet, configuration_id)
        if (
            configuration.prompt_version
            != batch_method(configuration.role, batch_method_set(configuration.configuration))[1]
        ):
            # A new attempt sends new request bytes: only under the current method.
            raise Phase7AuthorityError("Batch prompt/schema is not the pinned method")
        prior = tuple(
            session.scalars(
                select(RoleBatchAttemptRow)
                .where(RoleBatchAttemptRow.configuration_id == configuration_id)
                .order_by(RoleBatchAttemptRow.attempt_number)
            )
        )
        if len(prior) >= 2:
            raise Phase7AuthorityError("Batch attempt recovery is exhausted")
        rule: str | None = None
        items: tuple[RecoveryCitationItemV1, ...] | None = None
        first_answer: JsonValue = None
        if prior:
            previous, _ = _attempt(session, run, packet, prior[0].invocation_id)
            row = session.scalar(
                select(RoleBatchOutcomeRow).where(
                    RoleBatchOutcomeRow.invocation_id == previous.invocation_id
                )
            )
            if row is None:
                raise Phase7AuthorityError("Batch retry cannot infer an unobserved outcome")
            outcome = RoleBatchAttemptOutcomeV1.model_validate_json(row.document_json, strict=True)
            _validate_outcome(session, run, packet, outcome)
            if outcome.status != "REJECTED" or outcome.outcome_id != _outcome_id(outcome):
                raise Phase7AuthorityError("Batch retry requires complete observed rejection")
            if names_rule(configuration.configuration):
                # Re-derived once, here; the attempt record persists it.
                rule = rejected_rule(configuration, packet, outcome)
                if (
                    rule == PASSAGE_RULE
                    and configuration.prompt_version in NAMED_RULE_KEEP_VERSIONS
                ):
                    # ADR-080: the rejected findings, derived once, here.
                    items = rejected_citation_items(configuration, packet, outcome.response) or None
            if is_patch_attempt(configuration, len(prior) + 1, rule, items):
                # ADR-087: a patch attempt's request shows the named findings.
                first_answer = outcome.response
        value = RoleBatchAttemptV1(
            assessment_id=run.assessment_id,
            assessment_context_id=run.assessment_context_id,
            phase6_snapshot_id=run.phase6_snapshot_id,
            run_id=run_id,
            case_id=run.case_id,
            invocation_id="p7batchinvoke_" + uuid4().hex,
            configuration_id=configuration_id,
            attempt_number=len(prior) + 1,
            created_at=utc_now(),
            semantic_request_hash=canonical_hash(
                role_batch_request(
                    configuration,
                    packet,
                    len(prior) + 1,
                    rule,
                    items,
                    first_answer,
                )
            ),
            recovery_rule=rule,
            recovery_items=items,
        )
        session.add(
            RoleBatchAttemptRow(
                **scope_columns(run),
                invocation_id=value.invocation_id,
                configuration_id=configuration_id,
                attempt_number=value.attempt_number,
                document_json=canonical_json(value),
            )
        )
        return value


def record_role_batch_outcome(
    engine: Engine, load_view: LoadView, run_id: str, outcome: RoleBatchAttemptOutcomeV1
) -> str:
    value = RoleBatchAttemptOutcomeV1.model_validate_json(outcome.model_dump_json(), strict=True)
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        run, packet = _packet(session, load_view, run_id)
        if run.state != Phase7RunState.CASE_BUILT:
            raise Phase7AuthorityError("Batch outcome requires active first-pass state")
        attempt, configuration = _validate_outcome(session, run, packet, value)
        outcome_id = _outcome_id(value)
        if value.outcome_id not in {"pending", outcome_id}:
            raise Phase7AuthorityError("Batch outcome identity differs")
        value = value.model_copy(update={"outcome_id": outcome_id})
        prior = session.scalar(
            select(RoleBatchOutcomeRow).where(
                RoleBatchOutcomeRow.invocation_id == attempt.invocation_id
            )
        )
        if prior is not None:
            if prior.document_json != canonical_json(value):
                raise Phase7AuthorityError("Batch outcome is immutable")
            return outcome_id
        session.add(
            RoleBatchOutcomeRow(
                **scope_columns(run),
                outcome_id=outcome_id,
                invocation_id=attempt.invocation_id,
                configuration_id=configuration.configuration_id,
                reservation_id=value.reservation_id,
                document_json=canonical_json(value),
            )
        )
    return outcome_id


def _load_outcome(
    session: Session,
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    invocation_id: str,
    *,
    frozen: bool = False,
) -> RoleBatchAttemptOutcomeV1:
    row = session.scalar(
        select(RoleBatchOutcomeRow).where(RoleBatchOutcomeRow.invocation_id == invocation_id)
    )
    if row is None:
        raise Phase7AuthorityError("Batch attempt outcome is missing")
    value = RoleBatchAttemptOutcomeV1.model_validate_json(row.document_json, strict=True)
    attempt, _ = _validate_outcome(session, run, packet, value, frozen=frozen)
    if (
        row.outcome_id != value.outcome_id
        or value.outcome_id != _outcome_id(value)
        or row.invocation_id != value.invocation_id
        or row.configuration_id != attempt.configuration_id
        or row.reservation_id != value.reservation_id
        or any(getattr(row, k) != v for k, v in scope_columns(run).items())
    ):
        raise Phase7AuthorityError("Batch outcome indexed scope/content differs")
    return value


def _derive_items(
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    configuration: RoleBatchConfigurationV1,
    outcome: RoleBatchAttemptOutcomeV1,
    *,
    frozen: bool = False,
) -> tuple[Phase7ArtifactV3, ...]:
    if (
        outcome.status != "ACCEPTED"
        or outcome.reservation_id is None
        or outcome.response_hash is None
    ):
        raise Phase7AuthorityError("Batch pair requires complete accepted role outcomes")
    result: list[Phase7ArtifactV3] = []
    answer = outcome_answer(outcome)  # ADR-087: a patch attempt's applied answer
    if not isinstance(answer, dict) or not isinstance(answer.get("items"), list):
        raise Phase7AuthorityError("Batch response items are missing")
    raw_items = answer["items"]
    assert isinstance(raw_items, list)
    for index, item in enumerate(_items(configuration, packet, answer, frozen=frozen)):
        selected = raw_items[index]
        execution = RoleBatchItemExecutionV1(
            configuration_id=configuration.configuration_id,
            invocation_id=outcome.invocation_id,
            outcome_id=outcome.outcome_id,
            reservation_id=outcome.reservation_id,
            target_id=item.target_id,
            item_index=index,
            item_hash=canonical_hash(selected),
            response_hash=outcome.response_hash,
            packet_digest=packet.digest,
        )
        value = Phase7ArtifactV3(
            assessment_id=run.assessment_id,
            assessment_context_id=run.assessment_context_id,
            phase6_snapshot_id=run.phase6_snapshot_id,
            run_id=run.run_id,
            target_id=item.target_id,
            kind=configuration.role + "_CASE",
            artifact_id="pending",
            document_json=canonical_json(selected),
            execution=execution,
        )
        result.append(
            value.model_copy(
                update={
                    "artifact_id": "p7batchitem_"
                    + canonical_hash(value.model_dump(mode="json", exclude={"artifact_id"}))
                }
            )
        )
    return tuple(result)


def batch_outcome_in_session(
    session: Session, run: Phase7RunRecord, packet: AdjudicationCasePacket, invocation_id: str
) -> RoleBatchAttemptOutcomeV1:
    return _load_outcome(session, run, packet, invocation_id)


def record_batch_role_pair(
    engine: Engine,
    load_view: LoadView,
    run_id: str,
    prosecution_attempt_id: str,
    defense_attempt_id: str,
) -> tuple[str, ...]:
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        run, packet = _packet(session, load_view, run_id)
        if run.state != Phase7RunState.CASE_BUILT:
            raise Phase7AuthorityError("Batch pair requires active first-pass state")
        prosecution, pconfig = _attempt(session, run, packet, prosecution_attempt_id)
        defense, dconfig = _attempt(session, run, packet, defense_attempt_id)
        if (
            pconfig.role != "PROSECUTION"
            or dconfig.role != "DEFENSE"
            or pconfig.target_ids != dconfig.target_ids
            or pconfig.partition != dconfig.partition
        ):
            raise Phase7AuthorityError("Batch pair role/group scopes differ")
        pout = _load_outcome(session, run, packet, prosecution.invocation_id)
        dout = _load_outcome(session, run, packet, defense.invocation_id)
        items = (
            *_derive_items(run, packet, pconfig, pout),
            *_derive_items(run, packet, dconfig, dout),
        )
        existing = tuple(
            session.scalars(
                select(Phase7ArtifactRow).where(
                    Phase7ArtifactRow.run_id == run_id,
                    Phase7ArtifactRow.kind.in_(("PROSECUTION_CASE", "DEFENSE_CASE")),
                )
            )
        )
        if any(
            (row.kind, row.target_id) in {(item.kind, item.target_id) for item in items}
            for row in existing
        ):
            raise Phase7AuthorityError("Run already has this first-pass role/target")
        for item in items:
            execution = item.execution
            assert isinstance(execution, RoleBatchItemExecutionV1)
            session.add(
                Phase7ArtifactRow(
                    artifact_id=item.artifact_id,
                    **scope_columns(run),
                    kind=item.kind,
                    target_id=item.target_id,
                    document_json=canonical_json(item),
                )
            )
            session.flush()
            session.add(
                RoleBatchItemRow(
                    **scope_columns(run),
                    artifact_id=item.artifact_id,
                    invocation_id=execution.invocation_id,
                    configuration_id=execution.configuration_id,
                    reservation_id=execution.reservation_id,
                    outcome_id=execution.outcome_id,
                    role="PROSECUTION" if item.kind == "PROSECUTION_CASE" else "DEFENSE",
                    target_id=item.target_id,
                    item_index=execution.item_index,
                    document_json=canonical_json(execution),
                )
            )
        session.flush()
        actual = {(row.kind, row.target_id) for row in existing} | {
            (item.kind, item.target_id) for item in items
        }
        expected = {
            (role, target)
            for role in ("PROSECUTION_CASE", "DEFENSE_CASE")
            for target in packet.target_ids
        }
        if actual == expected:
            predecessor = current_phase7_transition_in_session(session, run_id)
            transition = Phase7RunTransition(
                assessment_id=run.assessment_id,
                assessment_context_id=run.assessment_context_id,
                phase6_snapshot_id=run.phase6_snapshot_id,
                run_id=run_id,
                predecessor_id=predecessor.transition_id,
                state=Phase7RunState.FIRST_PASSES_COMPLETE,
                transition_id="p7transition_"
                + canonical_hash(
                    {
                        "run_id": run_id,
                        "predecessor_id": predecessor.transition_id,
                        "state": Phase7RunState.FIRST_PASSES_COMPLETE,
                    }
                ),
            )
            session.add(
                Phase7RunTransitionRow(
                    transition_id=transition.transition_id,
                    run_id=run_id,
                    predecessor_id=predecessor.transition_id,
                    state=transition.state,
                    document_json=canonical_json(transition),
                )
            )
        return tuple(item.artifact_id for item in items)


def load_role_batch_closure(
    engine: Engine, load_view: LoadView, run_id: str, *, frozen: bool = False
) -> RoleBatchClosureV1:
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN")
        return load_role_batch_closure_in_session(session, load_view, run_id, frozen=frozen)


def load_role_batch_closure_in_session(
    session: Session, load_view: LoadView, run_id: str, *, frozen: bool = False
) -> RoleBatchClosureV1:
    """The committed batch closure. Fail closed: by default every record must use the
    current method of its configuration's set (the closure feeds new work). Only
    reverification of committed (frozen) records passes ``frozen``: each configuration
    is then checked under its own registered method version."""
    run, packet = _packet(session, load_view, run_id)
    configurations = tuple(
        _config(session, run, packet, row.configuration_id, frozen=frozen)
        for row in session.scalars(
            select(RoleBatchConfigurationRow)
            .where(RoleBatchConfigurationRow.run_id == run_id)
            .order_by(RoleBatchConfigurationRow.configuration_id)
        )
    )
    attempts = tuple(
        _attempt(session, run, packet, row.invocation_id, frozen=frozen)[0]
        for row in session.scalars(
            select(RoleBatchAttemptRow)
            .where(RoleBatchAttemptRow.run_id == run_id)
            .order_by(RoleBatchAttemptRow.invocation_id)
        )
    )
    outcomes = tuple(
        _load_outcome(session, run, packet, row.invocation_id, frozen=frozen)
        for row in session.scalars(
            select(RoleBatchOutcomeRow)
            .where(RoleBatchOutcomeRow.run_id == run_id)
            .order_by(RoleBatchOutcomeRow.invocation_id)
        )
    )
    reservations = tuple(
        _reservation(
            session,
            run,
            _attempt(session, run, packet, row.invocation_id, frozen=frozen)[0],
            row.reservation_id,
        )
        for row in session.scalars(
            select(Phase7WireReservationRow)
            .where(Phase7WireReservationRow.run_id == run_id)
            .order_by(Phase7WireReservationRow.journal_id, Phase7WireReservationRow.ordinal)
        )
    )
    expected = {
        item.artifact_id: item
        for configuration in configurations
        for outcome in outcomes
        if outcome.status == "ACCEPTED"
        and any(
            a.invocation_id == outcome.invocation_id
            and a.configuration_id == configuration.configuration_id
            for a in attempts
        )
        for item in _derive_items(run, packet, configuration, outcome, frozen=frozen)
    }
    items: list[Phase7ArtifactV3] = []
    for row in session.scalars(
        select(RoleBatchItemRow)
        .where(RoleBatchItemRow.run_id == run_id)
        .order_by(RoleBatchItemRow.artifact_id)
    ):
        item = expected.get(row.artifact_id)
        artifact_row = session.get(Phase7ArtifactRow, row.artifact_id)
        if (
            item is None
            or artifact_row is None
            or artifact_row.document_json != canonical_json(item)
            or row.document_json != canonical_json(item.execution)
        ):
            raise Phase7AuthorityError("Batch item differs from exact parent response selection")
        execution = item.execution
        assert isinstance(execution, RoleBatchItemExecutionV1)
        if (
            row.target_id != item.target_id
            or row.role != ("PROSECUTION" if item.kind == "PROSECUTION_CASE" else "DEFENSE")
            or artifact_row.target_id != item.target_id
            or artifact_row.kind != item.kind
            or any(getattr(artifact_row, k) != v for k, v in scope_columns(run).items())
            or row.item_index != execution.item_index
            or row.invocation_id != execution.invocation_id
            or row.configuration_id != execution.configuration_id
            or row.outcome_id != execution.outcome_id
            or row.reservation_id != execution.reservation_id
            or any(getattr(row, k) != v for k, v in scope_columns(run).items())
        ):
            raise Phase7AuthorityError("Batch item indexed scope differs")
        items.append(item)
    checkpoints = tuple(
        WireLedgerCheckpointV1.model_validate_json(row.document_json, strict=True)
        for row in session.scalars(
            select(WireCheckpointRow)
            .where(WireCheckpointRow.run_id == run_id)
            .order_by(WireCheckpointRow.checkpoint_id)
        )
    )
    return RoleBatchClosureV1(
        assessment_id=run.assessment_id,
        assessment_context_id=run.assessment_context_id,
        phase6_snapshot_id=run.phase6_snapshot_id,
        run_id=run_id,
        case_id=run.case_id,
        packet_digest=packet.digest,
        configurations=configurations,
        attempts=attempts,
        outcomes=outcomes,
        reservations=reservations,
        items=tuple(items),
        checkpoints=checkpoints,
    )
