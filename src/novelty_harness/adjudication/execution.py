"""Current method policy and exact repository execution joins."""

import json
from typing import TYPE_CHECKING

from pydantic import JsonValue

from novelty_harness.adjudication.compact_display import role_packet_projection
from novelty_harness.adjudication.method_registry import (
    DEFAULT_METHOD_SET,
    PHASE7_METHODS,
    Phase7MethodRole,
    Phase7MethodSet,
    current_method,
    method_set_for_projection,
    registered_method,
)
from novelty_harness.adjudication.models import (
    Phase7Artifact,
    SemanticConfiguration,
    SemanticExecutionRecord,
)
from novelty_harness.adjudication.step_recovery import (
    PATCH_NOTES,
    approved_invocation_texts,
    check_field_patch,
    check_step_patch,
    step_recovery_note,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash

if TYPE_CHECKING:
    from novelty_harness.adjudication.batch_models import Phase7ArtifactV3


_SEMANTIC_ROLES: tuple[Phase7MethodRole, ...] = (
    "PROSECUTION_CASE",
    "DEFENSE_CASE",
    "REBUTTAL",
    "JUDGE_RUN",
)
# Snapshot, taken at import, of the shipped registry's current single-role methods as
# (version, instruction); byte-identical to the former literal table. It describes
# only the current versions: reverification looks up each record's own version with
# ``registered_method`` and never reads this table.
SEMANTIC_METHODS = {
    role: (PHASE7_METHODS.current(role).version, PHASE7_METHODS.current(role).instruction)
    for role in _SEMANTIC_ROLES
}


def phase7_artifact_id(
    run_id: str, kind: str, document_json: str, execution: SemanticExecutionRecord | None = None
) -> str:
    payload: dict[str, JsonValue] = {"run_id": run_id, "kind": kind, "document_json": document_json}
    if execution is not None:
        payload["execution"] = execution.model_dump(mode="json", exclude={"latency_ms"})
    return "p7arg_" + canonical_hash(payload)


def configured_method_set(config: SemanticConfiguration) -> Phase7MethodSet:
    """The method set a semantic configuration's own model metadata selects (ADR-065):
    role_packet_projection=compact-role-display-v1 selects the ADR-065 versions.
    A protocol port, or a runner without the setting, keeps today's default set."""
    if config.execution_mode != "SEMANTIC_RUNNER":
        return DEFAULT_METHOD_SET
    actual = config.configuration.get("config")
    metadata = actual.get("metadata") if isinstance(actual, dict) else None
    if not isinstance(metadata, dict):
        return DEFAULT_METHOD_SET
    return method_set_for_projection(role_packet_projection(metadata))


def validate_semantic_configuration(config: SemanticConfiguration, *, frozen: bool = False) -> None:
    """Registration requires the current method; reverification of a stored
    configuration (``frozen``) accepts any registered method, keyed by the
    configuration's own version. An unregistered version is always rejected."""
    method = registered_method(config.semantic_kind, config.prompt_version)
    if (
        method is None
        or (
            not frozen
            and method != current_method(config.semantic_kind, configured_method_set(config))
        )
        or config.prompt_hash != method.instruction_hash
    ):
        raise ValueError("Semantic configuration prompt version/hash is not the approved method")
    if not config.provider_name or not config.model_config_id:
        raise ValueError("Semantic configuration provider/config identity is missing")
    if config.execution_mode == "SEMANTIC_RUNNER":
        if config.model_config_id != "p7model_" + canonical_hash(config.configuration):
            raise ValueError("Semantic model configuration hash differs")
        if config.configuration.get("provider") != config.provider_name:
            raise ValueError("Semantic provider configuration differs")


def validate_semantic_execution(
    artifact: Phase7Artifact,
    artifacts: tuple["Phase7Artifact | Phase7ArtifactV3", ...],
    *,
    frozen: bool = False,
) -> None:
    if artifact.kind not in SEMANTIC_METHODS:
        if artifact.execution is not None:
            raise ValueError("Non-semantic artifact cannot claim a semantic execution")
        return
    execution = artifact.execution
    if execution is None:
        raise ValueError("Semantic artifact lacks authoritative execution provenance")
    registrations = [
        a
        for a in artifacts
        if a.kind == "SEMANTIC_CONFIGURATION" and a.artifact_id == execution.configuration_id
    ]
    if len(registrations) != 1:
        raise ValueError("Semantic execution has no committed configuration")
    registration = registrations[0]
    config = SemanticConfiguration.model_validate_json(registration.document_json)
    validate_semantic_configuration(config, frozen=frozen)
    if (
        registration.run_id,
        config.assessment_id,
        config.assessment_context_id,
        config.phase6_snapshot_id,
        config.target_id,
        config.semantic_kind,
    ) != (
        artifact.run_id,
        artifact.assessment_id,
        artifact.assessment_context_id,
        artifact.phase6_snapshot_id,
        artifact.target_id,
        artifact.kind,
    ):
        raise ValueError("Semantic execution configuration scope differs")
    for field in (
        "prompt_version",
        "prompt_hash",
        "model_config_id",
        "provider_name",
        "execution_mode",
    ):
        if getattr(execution, field) != getattr(config, field):
            raise ValueError("Semantic execution prompt/config differs from committed invocation")
    if config.execution_mode == "SEMANTIC_RUNNER":
        # The configuration's own registered method; validated above.
        method = registered_method(config.semantic_kind, config.prompt_version)
        assert method is not None
        instruction = method.instruction
        # ADR-083: a named rebuttal/judge configuration admits one named recovery
        # per allowed rule instead of the generic recovery.
        actual = config.configuration.get("config")
        metadata = actual.get("metadata") if isinstance(actual, dict) else None
        allowed_hashes = {
            canonical_hash(text)
            for text in approved_invocation_texts(
                instruction,
                config.semantic_kind,
                metadata if isinstance(metadata, dict) else {},
                execution.recovery_items,
                prompt_version=config.prompt_version,
                fields=execution.recovery_fields,  # ADR-098: only under patch-fields-v1
            )
        }
        if execution.invocation_prompt_hash not in allowed_hashes:
            raise ValueError(
                "Semantic invocation prompt hash is not the approved instruction/recovery"
            )
        # ADR-089: a patch is stored exactly when a patch-items-v1 (or ADR-098
        # patch-fields-v1) retry named items, and it holds exactly the lists that retry
        # asked for.
        patched = (
            execution.recovery_items is not None
            and step_recovery_note(metadata if isinstance(metadata, dict) else {}) in PATCH_NOTES
        )
        if patched != (execution.recovery_patch is not None):
            raise ValueError("Semantic execution list patch differs from its configuration")
        if execution.recovery_patch is not None and execution.recovery_items is not None:
            check_step_patch(execution.recovery_items, execution.recovery_patch)
        if execution.recovery_field_patch is not None and execution.recovery_fields is not None:
            # ADR-098: the approved text above already required patch-fields-v1.
            check_field_patch(execution.recovery_fields, execution.recovery_field_patch)
        actual_config = config.configuration.get("config")
        if not isinstance(actual_config, dict) or execution.model_name != actual_config.get(
            "model"
        ):
            raise ValueError("Semantic execution model differs from invocation configuration")
    elif execution.invocation_prompt_hash != config.prompt_hash:
        raise ValueError("Port protocol prompt hash differs")
    document = json.loads(artifact.document_json)
    proposal = document["finding"] if artifact.kind == "JUDGE_RUN" else document
    if execution.proposal_hash != canonical_hash(proposal):
        raise ValueError("Semantic execution proposal hash differs")
    if execution.recovery_patch is not None and any(
        proposal.get(entry.field) != list(entry.ids) for entry in execution.recovery_patch.lists
    ):  # ADR-089: the stored proposal holds exactly the patched lists
        raise ValueError("Semantic execution proposal differs from its list patch")
    if execution.recovery_field_patch is not None and any(
        entry.field not in proposal or proposal[entry.field] != entry.value
        for entry in execution.recovery_field_patch.fields
    ):  # ADR-098: the stored proposal holds exactly the patched values
        raise ValueError("Semantic execution proposal differs from its field patch")
    if "prompt_version" in proposal and proposal["prompt_version"] != execution.prompt_version:
        raise ValueError("Proposal prompt version differs from actual execution")
    if artifact.kind == "JUDGE_RUN" and (
        document["rubric_version"] != execution.prompt_version
        or document["model_config_id"] != execution.model_config_id
    ):
        raise ValueError("Judge rubric/model differs from actual execution")
    if not execution.request_hash or not execution.response_hash:
        raise ValueError("Semantic execution lacks request/response identity")
