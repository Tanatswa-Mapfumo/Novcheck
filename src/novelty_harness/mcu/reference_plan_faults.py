"""ADR-074: name the items a reconciliation plan check rejected.

``construct_reconciliation`` stays the only judge. For a re-ask of the structural
messages below, ``plan_faults`` re-runs the one rule item by item and names each item
at fault by its position in the plan (``resolutions[2]``, ``groups[1].materials[0]``)
or by an inventory reference ID (application-generated ``mcuref_`` hashes, never model
text), with a fixed reason. Other messages get no detail (the fixed note alone).
"""

from collections import defaultdict

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.models import MCUCandidate
from novelty_harness.mcu.reference_models import (
    LiteralInputSpanV1,
    MCUSourceInventoryV1,
    ReconciliationPlanV1,
    SourceRefV1,
)

RULE = (
    " Fix only these items; keep every other part of the plan unchanged unless a fix requires it."
)


def _owner(ref: SourceRefV1) -> tuple[str, str, str, str]:
    return ref.strategy, ref.decomposition_digest, ref.owner_kind, ref.owner_id


def plan_faults(
    message: str,
    idea: CanonicalIdeaRepresentation,
    inventory: MCUSourceInventoryV1,
    plan: ReconciliationPlanV1,
) -> tuple[str, ...]:
    refs = {r.ref_id: r for r in inventory.references}
    sources = {r.ref_id: r for r in inventory.references if r.kind == "CANDIDATE"}
    group_ids = [g.group_id for g in plan.groups]
    found: list[str] = []
    if message == "every source candidate requires exactly one resolution":
        supplied = [r.source_ref_id for r in plan.resolutions]
        for i, source in enumerate(supplied):
            if source not in sources:
                found.append(f"resolutions[{i}]: its source_ref_id is not a CANDIDATE reference")
            elif supplied.count(source) > 1:
                found.append(f"resolutions[{i}]: resolves a candidate another resolution resolves")
        found += [
            f"CANDIDATE reference {ref_id}: has no resolution"
            for ref_id in sources
            if ref_id not in supplied
        ]
        return tuple(found)
    if message == "duplicate output group":
        return tuple(
            f"groups[{k}]: its group_id repeats another group's"
            for k, g in enumerate(group_ids)
            if group_ids.count(g) > 1
        )
    incoming: dict[str, list[SourceRefV1]] = defaultdict(list)
    context_owners: set[tuple[str, str, str, str]] = set()
    for i, resolution in enumerate(plan.resolutions):
        ref = sources.get(resolution.source_ref_id)
        selected = resolution.output_group_ids
        if ref is None or not isinstance(ref.value, MCUCandidate):
            continue
        candidate = ref.value
        foreign = len(set(selected)) != len(selected) or not set(selected) <= set(group_ids)
        if message == "resolution contains duplicate or foreign output groups" and foreign:
            found.append(
                f"resolutions[{i}]: output_group_ids repeats a group or names an undeclared one"
            )
        if resolution.disposition == "CONTEXT_ONLY":
            context_owners.add(_owner(ref))
            if message == "cannot discard mechanism or relationships as context" and (
                selected or candidate.mcu.mechanism or candidate.mcu.relationships
            ):
                found.append(
                    f"resolutions[{i}]: CONTEXT_ONLY, but it selects groups or its candidate "
                    "has a mechanism or relationships"
                )
            continue
        if message == "represented contribution has no output group" and not selected:
            found.append(f"resolutions[{i}]: REPRESENTED with no output_group_ids")
        for group in selected:
            incoming[group].append(ref)
    if message == "unbound output group":
        return tuple(
            f"groups[{k}]: no REPRESENTED resolution selects it"
            for k, g in enumerate(group_ids)
            if g not in incoming
        )
    if message == "context-only material facts require exhaustive actual typed carriers":
        material = {
            r.ref_id
            for r in inventory.references
            if _owner(r) in context_owners and r.kind == "MATERIAL"
        }
        bound = [b.source_ref_id for b in plan.context_bindings]
        found += [
            f"context_bindings[{k}]: its source is not a MATERIAL fact of a CONTEXT_ONLY source"
            for k, s in enumerate(bound)
            if s not in material
        ]
        found += [
            f"MATERIAL reference {m}: has no context binding"
            for m in sorted(material)
            if m not in bound
        ]
        return tuple(found)
    if message == "context feature requires an exact actual output feature attachment":
        features = {
            r.ref_id
            for r in inventory.references
            if _owner(r) in context_owners and r.kind == "FEATURE"
        }
        pairs = [(a.source_ref_id, a.group_id) for a in plan.feature_attachments]
        for k, (source, _group) in enumerate(pairs):
            if source not in features:
                found.append(
                    f"feature_attachments[{k}]: its source is not a FEATURE of a CONTEXT_ONLY "
                    "source; features of REPRESENTED sources go in feature_routes"
                )
            elif pairs.count(pairs[k]) > 1:
                found.append(f"feature_attachments[{k}]: repeats another attachment")
        attached = {s for s, _ in pairs}
        found += [
            f"FEATURE reference {f}: has no feature attachment"
            for f in sorted(features)
            if f not in attached
        ]
        return tuple(found)
    if message == "context feature attachment has foreign target":
        return tuple(
            f"feature_attachments[{k}]: its group_id is not a declared group"
            for k, a in enumerate(plan.feature_attachments)
            if a.group_id not in group_ids
        )
    for k, group in enumerate(plan.groups):
        owners = {_owner(r) for r in incoming.get(group.group_id, [])}
        label = refs.get(group.label_ref)
        if message == "label source is foreign to its represented group" and (
            label is None or label.kind != "LABEL" or _owner(label) not in owners
        ):
            found.append(
                f"groups[{k}].label_ref: not a LABEL reference of a source that selects this group"
            )
        fields: list[str] = []
        for j, binding in enumerate(group.materials):
            path = f"groups[{k}].materials[{j}]"
            if message == "duplicate output material binding" and binding.field in fields:
                found.append(f"{path}: binds the field {binding.field} a second time")
            fields.append(binding.field)
            if isinstance(binding.source, LiteralInputSpanV1):
                start, end = binding.source.start, binding.source.end
                if message == "literal source span is not a nonempty input interval" and not (
                    0 <= start < end <= len(idea.original_input)
                ):
                    found.append(f"{path}: start and end are not 0 <= start < end <= input length")
            else:
                source = refs.get(binding.source.ref_id)
                if message == "material reference is missing or foreign to its group" and (
                    source is None or source.kind != "MATERIAL" or _owner(source) not in owners
                ):
                    found.append(
                        f"{path}: not a MATERIAL reference of a source that selects this group"
                    )
        if message == "output group requires one supported statement" and "statement" not in fields:
            found.append(f"groups[{k}]: binds no statement field")
    return tuple(found)
