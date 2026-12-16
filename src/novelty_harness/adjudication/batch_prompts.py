"""Pinned same-role batch method and complete provider-neutral request projection."""

import json
from typing import Literal, cast

from pydantic import JsonValue, ValidationError

from novelty_harness.adjudication.batch_models import (
    BatchDefenseResponseV1,
    BatchDefenseResponseV3,
    BatchDefenseResponseV4,
    BatchProsecutionResponseV1,
    BatchProsecutionResponseV3,
    BatchProsecutionResponseV4,
    RoleBatchAttemptOutcomeV1,
    RoleBatchConfigurationV1,
)
from novelty_harness.adjudication.compact_display import (
    COMPACT_DISPLAY_VERSION,
    DisplayRole,
    render_compact_display,
)
from novelty_harness.adjudication.method_registry import (
    DEFAULT_METHOD_SET,
    Phase7Method,
    Phase7MethodSet,
    current_method,
    is_current_version,
    method_set_for_projection,
    require_registered_method,
)
from novelty_harness.adjudication.models import Phase7RunRecord
from novelty_harness.adjudication.needs import clarify_unproved_gate_d, gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.prompts import (
    RECOVERY_INSTRUCTION,
    UNTRUSTED_CONTEXT_SUFFIX,
)
from novelty_harness.adjudication.rejection_messages import PHASE7_MESSAGES
from novelty_harness.adjudication.roles import validate_defense_case, validate_prosecution_case
from novelty_harness.ports.execution_budget import BatchPartitionPolicyV1, Role
from novelty_harness.ports.models import ContextBlock, LLMCallConfig
from novelty_harness.runtime.semantic.reask import native_value_error
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

BatchResponseModel = (
    type[BatchProsecutionResponseV1]
    | type[BatchDefenseResponseV1]
    | type[BatchProsecutionResponseV3]
    | type[BatchDefenseResponseV3]
    | type[BatchProsecutionResponseV4]
    | type[BatchDefenseResponseV4]
)
BatchResponse = (
    BatchProsecutionResponseV1
    | BatchDefenseResponseV1
    | BatchProsecutionResponseV3
    | BatchDefenseResponseV3
    | BatchProsecutionResponseV4
    | BatchDefenseResponseV4
)
# The batch response models, keyed by their schema hash: a registered batch method
# names its model by ``output_schema_hash``. v3 differs from v1 only in the default
# item prompt_version (ADR-065).
_RESPONSE_MODELS: dict[str, BatchResponseModel] = {
    canonical_hash(model.model_json_schema()): model
    for model in (
        BatchProsecutionResponseV1,
        BatchDefenseResponseV1,
        BatchProsecutionResponseV3,
        BatchDefenseResponseV3,
        BatchProsecutionResponseV4,
        BatchDefenseResponseV4,
    )
}


def _batch_entry(
    role: Role, version: str | None, method_set: Phase7MethodSet = DEFAULT_METHOD_SET
) -> Phase7Method:
    registry_role = "BATCH_PROSECUTION" if role == "PROSECUTION" else "BATCH_DEFENSE"
    if version is None:
        return current_method(registry_role, method_set)
    return require_registered_method(registry_role, version)


def _batch_tuple(role: Role, method: Phase7Method) -> tuple[str, str, str, BatchResponseModel]:
    assert method.task_name is not None
    response = _RESPONSE_MODELS[method.output_schema_hash]  # pinned per registered method
    if (role == "PROSECUTION") != (
        response
        in (BatchProsecutionResponseV1, BatchProsecutionResponseV3, BatchProsecutionResponseV4)
    ):
        raise ValueError("Batch output differs from its selected semantic role")
    return method.task_name, method.version, method.instruction, response


def batch_method(
    role: Role, method_set: Phase7MethodSet = DEFAULT_METHOD_SET
) -> tuple[str, str, str, BatchResponseModel]:
    """The current batch method of ``method_set``: the only one new configurations of
    that set may use."""
    return _batch_tuple(role, _batch_entry(role, None, method_set))


def batch_method_for(role: Role, version: str) -> tuple[str, str, str, BatchResponseModel]:
    """The registered batch method a stored configuration names; unknown is rejected.

    The response model is the role's; its schema hash is checked against the
    registered method by the store (``output_schema_hash``)."""
    return _batch_tuple(role, _batch_entry(role, version))


def batch_item_version(role: Role, version: str | None) -> str:
    item = _batch_entry(role, version).item_prompt_version
    assert item is not None
    return item


BatchPacketProjection = Literal["legacy-json-v1", "canonical-typed-v2", "compact-role-display-v1"]


def packet_projection(configuration: dict[str, JsonValue]) -> BatchPacketProjection:
    config = LLMCallConfig.model_validate(configuration["config"])
    if "batch_packet_projection" not in config.metadata:
        return "legacy-json-v1"
    selected = config.metadata["batch_packet_projection"]
    if selected == "legacy-json-v1":
        return "legacy-json-v1"
    if selected == "canonical-typed-v2":
        return "canonical-typed-v2"
    if selected == COMPACT_DISPLAY_VERSION:
        return "compact-role-display-v1"
    raise ValueError("unsupported explicit batch packet projection")


def batch_method_set(configuration: dict[str, JsonValue]) -> Phase7MethodSet:
    """The method set a batch configuration's projection selects (ADR-065): only
    compact-role-display-v1 selects the ADR-065 versions."""
    return method_set_for_projection(packet_projection(configuration))


BatchRecoveryNote = Literal["generic-v1", "named-rule-v1"]
SCHEMA_RULE = "the response did not match the output schema"
UNNAMED_RULE = "an unnamed validation check"
# Every rule a named-rule-v1 attempt 2 may carry: exact constants or the two phrases.
ALLOWED_RULES = PHASE7_MESSAGES | {SCHEMA_RULE, UNNAMED_RULE}


def recovery_note(configuration: dict[str, JsonValue]) -> BatchRecoveryNote:
    """The attempt-2 note selector; absent means the legacy generic recovery bytes."""
    config = LLMCallConfig.model_validate(configuration["config"])
    selected = config.metadata.get("batch_recovery_note", "generic-v1")
    if selected == "generic-v1":
        return "generic-v1"
    if selected == "named-rule-v1":
        return "named-rule-v1"
    raise ValueError("unsupported batch recovery note")


def shared_value_error(error: ValidationError) -> str | None:
    """The one exact PHASE7_MESSAGES constant every error of ``error`` raised, when
    there are several and all are the same model-validator ValueError (probe-02: six
    research gaps broke one rule). Mixed or unknown errors stay unnamed."""
    texts: set[str] = set()
    for item in error.errors():
        inner = item.get("ctx", {}).get("error") if item["type"] == "value_error" else None
        if type(inner) is not ValueError:
            return None
        texts.add(str(inner))
    if len(texts) != 1:
        return None
    (text,) = texts
    return text if text in PHASE7_MESSAGES else None


# The named re-ask of the stated-rules batch methods also says what a repair must keep
# (the facts reask_guard.batch_guard compares) and what it may change. Older batch
# methods keep their exact attempt-2 bytes: stored attempts are bound by request hash.
NAMED_RULE_KEEP_VERSIONS = frozenset({"p7-batch-prosecution-v4", "p7-batch-defense-v4"})
NAMED_RULE_KEEP = (
    " Keep every case's target, each finding's effect or disposition and the "
    "comparisons it cites, each input need's target and gate, and each research gap's "
    "target, gap_type and requesting_stage. Repair only what the rule names, for "
    "example a research gap's material_gate, external_fact_basis, "
    "missing_prior_art_reference or links, or an ID list."
)


def rejected_rule(
    configuration: RoleBatchConfigurationV1,
    packet: AdjudicationCasePacket,
    rejected: RoleBatchAttemptOutcomeV1,
) -> str:
    """Re-derive attempt 1's rejection from its stored response with the unchanged
    validators. Only an exact constant of PHASE7_MESSAGES is named; model or runtime
    text never enters the instruction."""
    _, _, _, response_model = batch_method_for(configuration.role, configuration.prompt_version)
    try:
        parsed = response_model.model_validate_json(canonical_json(rejected.response), strict=True)
    except ValidationError as error:
        inner = native_value_error(error)
        if type(inner) is ValueError and str(inner) in PHASE7_MESSAGES:
            return str(inner)
        # Only the stated-rules batch methods name a shared rule (ADR-072); older
        # methods keep their previous derivation for new attempts too.
        if configuration.prompt_version in NAMED_RULE_KEEP_VERSIONS:
            shared = shared_value_error(error)
            if shared is not None:
                return shared
        return SCHEMA_RULE
    try:
        validate_role_batch_response(
            configuration.role,
            packet,
            configuration.target_ids,
            parsed,
            frozen_batch_version=configuration.prompt_version,
        )
    except ValueError as error:
        if type(error) is ValueError and str(error) in PHASE7_MESSAGES:
            return str(error)
    return UNNAMED_RULE


def batch_instruction(
    configuration: RoleBatchConfigurationV1,
    packet: AdjudicationCasePacket,
    attempt_number: int,
    rule: str | None = None,
) -> str:
    """The exact attempt instruction; ``rule`` (the persisted rule) is read only under
    named-rule-v1. It is never re-derived here, so validator edits cannot move it."""
    _, _, instruction, _ = batch_method_for(configuration.role, configuration.prompt_version)
    if attempt_number not in {1, 2}:
        raise ValueError("batch method permits at most one observed-rejection recovery")
    if attempt_number == 1:
        return instruction
    instruction += RECOVERY_INSTRUCTION
    if recovery_note(configuration.configuration) == "generic-v1":
        return instruction
    if rule is None:
        raise ValueError("batch named recovery requires the observed rejection")
    if rule not in ALLOWED_RULES:
        raise ValueError("batch named recovery rule is not an allowed constant")
    keep = NAMED_RULE_KEEP if configuration.prompt_version in NAMED_RULE_KEEP_VERSIONS else ""
    return (
        instruction
        + "\nRejected rule: "
        + rule
        + ". A retry may not add, remove or change any finding."
        + keep
    )


def batch_context(
    packet: AdjudicationCasePacket,
    target_ids: tuple[str, ...],
    *,
    projection_version: str = "legacy-json-v1",
    role: Role = "PROSECUTION",
) -> tuple[ContextBlock, ...]:
    if projection_version == COMPACT_DISPLAY_VERSION:
        # ADR-049 amendment: the compact display replaces only the case_packet text.
        display_role: DisplayRole = "PROSECUTION" if role == "PROSECUTION" else "DEFENSE"
        compact = render_compact_display(packet, role=display_role, target_ids=target_ids)
        return (
            ContextBlock(label="case_packet", text=compact.text),
            ContextBlock(label="selected_target_ids", text=canonical_json(list(target_ids))),
        )
    if projection_version == "legacy-json-v1":
        # Persisted metadata without a selector retains its original byte path.
        display = packet.model_dump(mode="json")
        display["gate_d_external_fact_bases"] = [
            item.model_dump(mode="json") for item in gate_d_external_fact_bases(packet)
        ]
    elif projection_version == "canonical-typed-v2":
        # Retain native set semantics until canonicalization; JSON-mode dumping
        # first would turn unordered sets into order-sensitive arrays.
        display = cast(dict[str, JsonValue], json.loads(canonical_json(packet)))
        display["gate_d_external_fact_bases"] = [
            cast(JsonValue, json.loads(canonical_json(item)))
            for item in gate_d_external_fact_bases(packet)
        ]
    else:
        raise ValueError("unsupported batch packet projection")
    return (
        ContextBlock(label="case_packet", text=canonical_json(display)),
        ContextBlock(label="selected_target_ids", text=canonical_json(list(target_ids))),
    )


def role_batch_request(
    configuration: RoleBatchConfigurationV1,
    packet: AdjudicationCasePacket,
    attempt_number: int,
    rule: str | None = None,
) -> dict[str, JsonValue]:
    # The configuration's own registered method reproduces its own request bytes.
    task, version, _, response_model = batch_method_for(
        configuration.role, configuration.prompt_version
    )
    instruction = batch_instruction(configuration, packet, attempt_number, rule)
    config = LLMCallConfig.model_validate(configuration.configuration["config"])
    actual_config = config.model_copy(
        update={"metadata": {**config.metadata, "task_name": task, "prompt_version": version}}
    )
    blocks = (
        ContextBlock(
            label="system_instruction",
            trusted_instruction=True,
            text=instruction + UNTRUSTED_CONTEXT_SUFFIX,
        ),
        *batch_context(
            packet,
            configuration.target_ids,
            projection_version=packet_projection(configuration.configuration),
            role=configuration.role,
        ),
    )
    return {
        "task": task,
        "schema": response_model.model_json_schema(),
        "context": [block.model_dump(mode="json") for block in blocks],
        "config": actual_config.model_dump(mode="json"),
    }


def _configuration_id(configuration: RoleBatchConfigurationV1) -> str:
    return "p7batchconfig_" + canonical_hash(
        configuration.model_dump(mode="json", exclude={"configuration_id"})
    )


def make_role_batch_configuration(
    run: Phase7RunRecord,
    packet: AdjudicationCasePacket,
    *,
    role: Role,
    target_ids: tuple[str, ...],
    partition: BatchPartitionPolicyV1,
    configuration: dict[str, JsonValue],
) -> RoleBatchConfigurationV1:
    packet_projection(configuration)  # checked first, as before
    recovery_note(configuration)
    _, version, instruction, response = batch_method(role, batch_method_set(configuration))
    provider = configuration.get("provider")
    if not isinstance(provider, str):
        raise ValueError("batch configuration requires an explicit provider")
    value = RoleBatchConfigurationV1(
        assessment_id=run.assessment_id,
        assessment_context_id=run.assessment_context_id,
        phase6_snapshot_id=run.phase6_snapshot_id,
        run_id=run.run_id,
        case_id=run.case_id,
        role=role,
        target_ids=target_ids,
        partition=partition,
        prompt_version=version,
        prompt_hash=canonical_hash(instruction),
        output_schema_hash=canonical_hash(response.model_json_schema()),
        model_config_id="p7batchmodel_" + canonical_hash(configuration),
        provider_name=provider,
        configuration=configuration,
        packet_digest=packet.digest,
    )
    return value.model_copy(update={"configuration_id": _configuration_id(value)})


def validate_role_batch_response(
    role: Role,
    packet: AdjudicationCasePacket,
    target_ids: tuple[str, ...],
    response: BatchResponse,
    *,
    frozen_batch_version: str | None = None,
    batch_version: str | None = None,
) -> BatchProsecutionResponseV1 | BatchDefenseResponseV1:
    """Validate a whole batch. Fail closed: new work requires a current batch method
    (``batch_version``, the configuration's own; absent means today's default set),
    and its items must carry that method's item version. Only reverification of a
    committed configuration passes ``frozen_batch_version``; its items must then carry
    that registered batch method's item version. Each item is validated under the
    rule set of its own version."""
    if frozen_batch_version is None:
        batch = _batch_entry(role, batch_version)
        if not is_current_version(batch.role, batch.version):
            raise ValueError("Batch prompt version is stale")
        # A current batch's items carry its own set's current role version (a registry
        # invariant), so the item check below is the same version-equality check.
        item_version = batch.item_prompt_version
    else:
        item_version = batch_item_version(role, frozen_batch_version)
    if (
        not target_ids
        or len(set(target_ids)) != len(target_ids)
        or not set(target_ids) <= packet.target_ids
        or len(response.items) != len(target_ids)
        or {item.target_id for item in response.items} != set(target_ids)
    ):
        raise ValueError("Batch must cover each exact selected target once")
    if role == "PROSECUTION" and isinstance(
        response,
        (BatchProsecutionResponseV1, BatchProsecutionResponseV3, BatchProsecutionResponseV4),
    ):
        return BatchProsecutionResponseV1(
            items=tuple(
                validate_prosecution_case(
                    clarify_unproved_gate_d(item, packet),
                    packet,
                    frozen_method_version=item_version,
                )
                for item in response.items
            )
        )
    if role == "DEFENSE" and isinstance(
        response, (BatchDefenseResponseV1, BatchDefenseResponseV3, BatchDefenseResponseV4)
    ):
        return BatchDefenseResponseV1(
            items=tuple(
                validate_defense_case(
                    clarify_unproved_gate_d(item, packet),
                    packet,
                    frozen_method_version=item_version,
                )
                for item in response.items
            )
        )
    raise ValueError("Batch output differs from its selected semantic role")
