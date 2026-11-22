"""Prove retention against the actual final CIR and graph, not a sidecar claim."""

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCUFeature, MCUGraph
from novelty_harness.mcu.reference_models import (
    CIRDestinationV1,
    ContextDestination,
    ReconciliationConstructionV1,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash


def cir_material_digest(idea: CanonicalIdeaRepresentation) -> str:
    return canonical_hash(idea.model_dump(mode="json", exclude={"mcu_ids", "combination_ids"}))


def resolve_context_destination(
    idea: CanonicalIdeaRepresentation,
    graph: MCUGraph,
    destination: ContextDestination,
    groups: dict[str, str],
) -> str:
    if isinstance(destination, CIRDestinationV1):
        if destination.field == "claimed_advantages":
            values = tuple(a.statement for a in idea.claimed_advantages)
        elif destination.field == "constraints":
            values = idea.constraints
        else:
            values = idea.unknowns
        if destination.index >= len(values):
            raise ValueError("context destination CIR index is absent")
        return values[destination.index]
    target = groups.get(destination.group_id)
    mcu = next((m for m in graph.mcus if m.mcu_id == target), None)
    if mcu is None:
        raise ValueError("context destination target is absent")
    value: str | None = getattr(mcu, destination.field)
    if not value:
        raise ValueError("context destination material field is absent")
    return value


def validate_context_retention(
    idea: CanonicalIdeaRepresentation, graph: MCUGraph, construction: ReconciliationConstructionV1
) -> None:
    if (
        graph.idea_id != idea.idea_id
        or cir_material_digest(idea) != construction.cir_material_digest
    ):
        raise ValueError("final CIR differs from the actual context source")
    expected = {c.mcu.mcu_id: c.mcu for c in construction.candidates}
    if len(graph.mcus) != len(expected) or {m.mcu_id: m for m in graph.mcus} != expected:
        raise ValueError("realized graph differs from constructed retention destinations")
    if tuple(graph.combinations) != tuple(c.combination for c in construction.combinations):
        raise ValueError("realized combination graph differs from construction")
    groups = {g.group_id: g.target_id for g in construction.group_targets}
    refs = {r.ref_id: r for r in construction.inventory.references}
    if canonical_hash(construction.plan) != construction.plan_digest:
        raise ValueError("context plan digest differs")
    if canonical_hash(construction.inventory) != construction.inventory_digest:
        raise ValueError("context inventory digest differs")
    for binding in construction.context_bindings:
        source = refs.get(binding.source_ref_id)
        if source is None or source.kind != "MATERIAL" or source.value != binding.source_value:
            raise ValueError("context source fact binding differs")
        value = resolve_context_destination(idea, graph, binding.destination, groups)
        if (
            binding.source_value not in value
            or value != binding.destination_value
            or canonical_hash(value) != binding.destination_digest
        ):
            raise ValueError("actual typed context destination does not retain source fact")
    for lineage in construction.feature_lineage:
        source = refs.get(lineage.source_ref_id)
        if source is None or not isinstance(source.value, MCUFeature):
            raise ValueError("feature lineage is not an actual source feature")
        mcu = expected.get(lineage.output_mcu_id)
        if mcu is None or not any(
            f.feature_id == lineage.feature_id and f.concept == lineage.concept
            for f in mcu.features
        ):
            raise ValueError("actual output feature is absent")
        if (
            source.value.concept != lineage.concept
            or source.source_support != lineage.source_support
        ):
            raise ValueError("feature source concept or support changed")
