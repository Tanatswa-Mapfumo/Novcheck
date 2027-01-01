"""Mechanical reference construction; semantic review remains an independent task.

The temporary legacy criticism view invokes existing conservation guards only.
Its null structural tests confer no semantic acceptance and are never a model response.
"""

from collections import defaultdict

from novelty_harness.domain.idea import ArtifactProvenance, CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU, MCUCombination, MCUFeature, MCUGraph, MCURelationship
from novelty_harness.mcu.alignment import normalized
from novelty_harness.mcu.context_retention import (
    cir_material_digest,
    resolve_context_destination,
    validate_context_retention,
)
from novelty_harness.mcu.critic import (
    STRUCTURAL_TESTS,
    CandidateResolution,
    ReconciliationProposal,
    StructuralTestResult,
    validate_criticism,
)
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate
from novelty_harness.mcu.prompts import CRITIC_VERSION
from novelty_harness.mcu.reference_models import (
    MATERIAL_FIELDS,
    CIRDestinationV1,
    CombinationLineageV1,
    EdgeLineageV1,
    FeatureLineageV1,
    GroupTargetV1,
    LiteralInputSpanV1,
    MCUSourceInventoryV1,
    ReconciliationConstructionV1,
    ReconciliationPlanV1,
    ReferenceResolutionV1,
    ReferenceRouteV1,
    ResolvedContextBindingV1,
    SourceRefV1,
    TargetDestinationV1,
)
from novelty_harness.mcu.source_inventory import build_source_inventory
from novelty_harness.mcu.whole_idea_fold import (
    WHOLE_IDEA_FOLD,
    WholeIdeaFold,
    WholeIdeaIds,
    whole_idea_fold,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash


def _owner(ref: SourceRefV1) -> tuple[str, str, str, str]:
    return ref.strategy, ref.decomposition_digest, ref.owner_kind, ref.owner_id


def _candidate(ref: SourceRefV1) -> MCUCandidate:
    if ref.kind != "CANDIDATE" or not isinstance(ref.value, MCUCandidate):
        raise ValueError("reference is not an input candidate")
    return ref.value


def _text(ref: SourceRefV1) -> str:
    if not isinstance(ref.value, str):
        raise ValueError("reference is not a material scalar")
    return ref.value


def _routes(
    source: tuple[SourceRefV1, ...],
    supplied: tuple[ReferenceRouteV1, ...],
    resolution: ReferenceResolutionV1,
) -> dict[str, tuple[str, ...]]:
    if len(resolution.output_group_ids) == 1 and not supplied:
        # ADR-160: in the inventory's order. A set's order changes from process to process.
        return {r.ref_id: resolution.output_group_ids for r in source}
    expected = {r.ref_id for r in source}
    mapped = {route.source_ref_id: route.group_ids for route in supplied}
    if len(mapped) != len(supplied) or set(mapped) != expected:
        raise ValueError("split routes must cover each source fact exactly once")
    for groups in mapped.values():
        if (
            not groups
            or len(set(groups)) != len(groups)
            or not set(groups) <= set(resolution.output_group_ids)
        ):
            raise ValueError("split route has missing, duplicate or foreign output groups")
    return mapped


def construct_reconciliation(
    idea: CanonicalIdeaRepresentation,
    inventory: MCUSourceInventoryV1,
    plan: ReconciliationPlanV1,
    *,
    whole_idea: WholeIdeaIds | None = None,
) -> ReconciliationConstructionV1:
    """``whole_idea`` (ADR-147, research rule whole-idea-fold-v1 only): each reading's
    whole-idea combination ids; the two become one combination (whole_idea_fold.py)."""
    inventory = MCUSourceInventoryV1.model_validate_json(inventory.model_dump_json(), strict=True)
    fresh = build_source_inventory(idea, inventory.left, inventory.right)
    if fresh != inventory:
        raise ValueError("inventory differs from actual CIR/decomposition scope")
    plan = ReconciliationPlanV1.model_validate_json(plan.model_dump_json(), strict=True)
    if plan.inventory_id != inventory.inventory_id:
        raise ValueError("plan belongs to a foreign inventory")
    refs = {r.ref_id: r for r in inventory.references}
    sources = {r.ref_id: r for r in inventory.references if r.kind == "CANDIDATE"}
    resolutions = {r.source_ref_id: r for r in plan.resolutions}
    if len(resolutions) != len(plan.resolutions) or set(resolutions) != set(sources):
        raise ValueError("every source candidate requires exactly one resolution")
    groups = {g.group_id: g for g in plan.groups}
    if len(groups) != len(plan.groups):
        raise ValueError("duplicate output group")
    plan_digest = canonical_hash(plan)
    targets = {
        group: "mcu_ref_" + canonical_hash([inventory.inventory_id, plan_digest, group])[:32]
        for group in groups
    }
    incoming: dict[str, list[SourceRefV1]] = defaultdict(list)
    feature_routes: dict[str, tuple[str, ...]] = {}
    edge_routes: dict[str, tuple[str, ...]] = {}
    material_routes: list[tuple[SourceRefV1, tuple[str, ...], bool]] = []
    contexts: set[str] = set()
    for source_id, resolution in resolutions.items():
        ref = sources[source_id]
        candidate = _candidate(ref)
        selected = resolution.output_group_ids
        if len(set(selected)) != len(selected) or not set(selected) <= set(groups):
            raise ValueError("resolution contains duplicate or foreign output groups")
        owned = tuple(r for r in inventory.references if _owner(r) == _owner(ref))
        if resolution.disposition == "CONTEXT_ONLY":
            if selected or candidate.mcu.mechanism or candidate.mcu.relationships:
                raise ValueError("cannot discard mechanism or relationships as context")
            if resolution.feature_routes or resolution.edge_routes or resolution.material_routes:
                raise ValueError("context-only source cannot supply represented split routes")
            if any(
                isinstance(r.value, CombinationCandidate)
                and r.strategy == ref.strategy
                and ref.owner_id in r.value.combination.member_ids
                for r in inventory.references
                if r.kind == "COMBINATION"
            ):
                raise ValueError("context-only source is a meaningful combination member")
            contexts.add(source_id)
            continue
        if not selected:
            raise ValueError("represented contribution has no output group")
        for group in selected:
            incoming[group].append(ref)
        feature_routes.update(
            _routes(
                tuple(r for r in owned if r.kind == "FEATURE"),
                resolution.feature_routes,
                resolution,
            )
        )
        edge_routes.update(
            _routes(tuple(r for r in owned if r.kind == "EDGE"), resolution.edge_routes, resolution)
        )
        material = tuple(r for r in owned if r.kind == "MATERIAL")
        mapped = _routes(material, resolution.material_routes, resolution)
        flags = {r.source_ref_id: r.shared for r in resolution.material_routes}
        for fact in material:
            shared = flags.get(fact.ref_id, False) or fact.path == ("context",)
            if shared and set(mapped[fact.ref_id]) != set(selected):
                raise ValueError("shared qualifier route omits an affected split")
            material_routes.append((fact, mapped[fact.ref_id], shared))
    if set(incoming) != set(groups):
        raise ValueError("unbound output group")
    context_owners = {_owner(sources[source]) for source in contexts}
    context_material = {
        r.ref_id
        for r in inventory.references
        if _owner(r) in context_owners and r.kind == "MATERIAL"
    }
    if {b.source_ref_id for b in plan.context_bindings} != context_material:
        raise ValueError("context-only material facts require exhaustive actual typed carriers")
    context_features = {
        r.ref_id
        for r in inventory.references
        if _owner(r) in context_owners and r.kind == "FEATURE"
    }
    attachments = {(a.source_ref_id, a.group_id) for a in plan.feature_attachments}
    if (
        len(attachments) != len(plan.feature_attachments)
        or {a[0] for a in attachments} != context_features
    ):
        raise ValueError("context feature requires an exact actual output feature attachment")
    if any(group not in groups for _, group in attachments):
        raise ValueError("context feature attachment has foreign target")
    for attachment in plan.feature_attachments:  # ADR-160: in the plan's order, not the set's
        source_id, group = attachment.source_ref_id, attachment.group_id
        applicable = [
            binding
            for binding in plan.context_bindings
            if _owner(refs[binding.source_ref_id]) == _owner(refs[source_id])
        ]
        if not any(
            binding.scope == "GLOBAL" or group in binding.target_group_ids for binding in applicable
        ):
            raise ValueError("context feature attachment is outside its material scope")
        feature_routes[source_id] = (*feature_routes.get(source_id, ()), group)
    provenance = ArtifactProvenance(
        kind="implemented",
        component="ReferenceReconciliationConstructor",
        detail="Exact source-bound construction; independent structural review required.",
    )
    candidates: list[MCUCandidate] = []
    feature_lineage: list[FeatureLineageV1] = []
    edge_lineage: list[EdgeLineageV1] = []
    for group in plan.groups:
        group_id, target_id = group.group_id, targets[group.group_id]
        owners = {_owner(r) for r in incoming[group_id]}
        label = refs.get(group.label_ref)
        if label is None or label.kind != "LABEL" or _owner(label) not in owners:
            raise ValueError("label source is foreign to its represented group")
        fields: dict[str, str] = {}
        support = [s for ref in incoming[group_id] for s in _candidate(ref).source_support]
        for binding in group.materials:
            if binding.field in fields:
                raise ValueError("duplicate output material binding")
            if isinstance(binding.source, LiteralInputSpanV1):
                start, end = binding.source.start, binding.source.end
                if not 0 <= start < end <= len(idea.original_input):
                    raise ValueError("literal source span is not a nonempty input interval")
                value = idea.original_input[start:end]
                support.append(value)
            else:
                source = refs.get(binding.source.ref_id)
                if source is None or source.kind != "MATERIAL" or _owner(source) not in owners:
                    raise ValueError("material reference is missing or foreign to its group")
                value = _text(source)
            fields[binding.field] = value
        if not fields.get("statement"):
            raise ValueError("output group requires one supported statement")
        feature_ids: dict[tuple[tuple[str, str, str, str], str], str] = {}
        output_features: dict[str, MCUFeature] = {}
        for source_id, routed_groups in feature_routes.items():
            if group_id not in routed_groups:
                continue
            source = refs[source_id]
            if not isinstance(source.value, MCUFeature):
                raise ValueError("feature route does not select a feature")
            feature = source.value
            feature_id = "ref_feature_" + canonical_hash([target_id, feature.concept])[:24]
            output_features.setdefault(
                feature_id, MCUFeature(feature_id=feature_id, concept=feature.concept)
            )
            feature_ids[(_owner(source), feature.feature_id)] = feature_id
            support.extend(source.source_support)
            feature_lineage.append(
                FeatureLineageV1(
                    source_ref_id=source_id,
                    output_mcu_id=target_id,
                    feature_id=feature_id,
                    concept=feature.concept,
                    source_support=source.source_support,
                )
            )
        edges: list[MCURelationship] = []
        for source_id, routed_groups in edge_routes.items():
            if group_id not in routed_groups:
                continue
            source = refs[source_id]
            if not isinstance(source.value, MCURelationship):
                raise ValueError("edge route does not select an edge")
            edge = source.value
            subject = feature_ids.get((_owner(source), edge.subject))
            obj = feature_ids.get((_owner(source), edge.object))
            if subject is None or obj is None:
                raise ValueError("edge route lacks its actual feature endpoints")
            copied = MCURelationship(subject=subject, relation=edge.relation, object=obj)
            edges.append(copied)
            edge_lineage.append(
                EdgeLineageV1(source_ref_id=source_id, output_mcu_id=target_id, relationship=copied)
            )
        primary = next(_candidate(r) for r in incoming[group_id] if _owner(r) == _owner(label))
        mcu = MCU(
            mcu_id=target_id,
            label=_text(label),
            statement=fields["statement"],
            mechanism=fields.get("mechanism"),
            purpose=fields.get("purpose"),
            object_or_target=fields.get("object_or_target"),
            intended_effect=fields.get("intended_effect"),
            context=fields.get("context"),
            types=primary.mcu.types,
            importance=primary.mcu.importance,
            features=tuple(output_features.values()),
            relationships=tuple(dict.fromkeys(edges)),
            provenance=provenance,
        )
        candidates.append(
            MCUCandidate(
                mcu=mcu,
                source_support=tuple(dict.fromkeys(support)),
                rationale="Source-bound represented material and explicit feature/edge routing.",
                unresolved_questions=tuple(
                    dict.fromkeys(
                        q for r in incoming[group_id] for q in _candidate(r).unresolved_questions
                    )
                ),
            )
        )
    outputs = {
        group.group_id: candidate for group, candidate in zip(plan.groups, candidates, strict=True)
    }
    for fact, routed, shared in material_routes:
        texts = [
            " ".join(normalized(getattr(outputs[group].mcu, field)) for field in MATERIAL_FIELDS)
            for group in routed
        ]
        value = normalized(_text(fact))
        if (shared and any(value not in text for text in texts)) or (
            not shared and value not in " ".join(texts)
        ):
            raise ValueError(
                "split material or shared qualifier is not retained by its routed outputs"
            )
    fold = whole_idea_fold(inventory.left, inventory.right, whole_idea)  # ADR-147
    # ADR-147 option (b): None when the two differ (review finding 2: validation
    # below sees the fold actually made).
    fold = _equal_or_none(inventory, resolutions, targets, fold)
    combinations, combination_lineage = _combinations(
        inventory, resolutions, targets, provenance, fold
    )
    native_resolutions = tuple(
        CandidateResolution(
            strategy=sources[r.source_ref_id].strategy,
            input_mcu_id=sources[r.source_ref_id].owner_id,
            output_mcu_ids=tuple(targets[g] for g in r.output_group_ids),
            disposition=r.disposition,
            reason=r.reason,
        )
        for r in plan.resolutions
    )
    view = ReconciliationProposal(
        prompt_version=CRITIC_VERSION,
        candidates=tuple(candidates),
        combinations=combinations,
        resolutions=native_resolutions,
        structural_tests=tuple(
            StructuralTestResult.model_validate(
                {
                    "test_name": name,
                    "mcu_ids": [],
                    "passed": None,
                    "severity": "MATERIAL",
                    "explanation": "Independent structural review is pending.",
                }
            )
            for name in STRUCTURAL_TESTS
        ),
        unresolved_disagreements=plan.unresolved_disagreements,
    )
    if fold is None:
        validate_criticism(view, idea, inventory.left, inventory.right)
    else:  # ADR-147
        validate_criticism(view, idea, inventory.left, inventory.right, whole_idea=fold)
    graph = MCUGraph(
        idea_id=idea.idea_id,
        mcus=tuple(c.mcu for c in candidates),
        combinations=tuple(c.combination for c in combinations),
        provenance=provenance,
    )
    bound: list[ResolvedContextBindingV1] = []
    for binding in plan.context_bindings:
        if len(set(binding.target_group_ids)) != len(binding.target_group_ids) or not set(
            binding.target_group_ids
        ) <= set(groups):
            raise ValueError("context scope contains duplicate or foreign targets")
        if binding.scope == "GLOBAL":
            if binding.target_group_ids or not isinstance(binding.destination, CIRDestinationV1):
                raise ValueError("global context requires a CIR carrier and global scope")
        elif not binding.target_group_ids:
            raise ValueError("target context scope is unclear")
        if (
            isinstance(binding.destination, TargetDestinationV1)
            and binding.destination.group_id not in binding.target_group_ids
        ):
            raise ValueError("context carrier target differs from its declared scope")
        source = refs[binding.source_ref_id]
        value = resolve_context_destination(idea, graph, binding.destination, targets)
        fact = _text(source)
        if fact not in value:
            raise ValueError("typed context destination lacks the literal source fact")
        bound.append(
            ResolvedContextBindingV1(
                binding_id="ctxbind_" + canonical_hash(binding),
                source_ref_id=source.ref_id,
                source_value=fact,
                destination=binding.destination,
                destination_value=value,
                destination_digest=canonical_hash(value),
                scope=binding.scope,
                target_ids=tuple(targets[g] for g in binding.target_group_ids),
            )
        )
    if len({b.binding_id for b in bound}) != len(bound):
        raise ValueError("duplicate context binding")
    result = ReconciliationConstructionV1(
        construction_id="pending",
        inventory=inventory,
        plan=plan,
        inventory_digest=canonical_hash(inventory),
        plan_digest=plan_digest,
        cir_material_digest=cir_material_digest(idea),
        candidates=tuple(candidates),
        combinations=combinations,
        resolutions=native_resolutions,
        group_targets=tuple(GroupTargetV1(group_id=g, target_id=t) for g, t in targets.items()),
        feature_lineage=tuple(feature_lineage),
        edge_lineage=tuple(edge_lineage),
        combination_lineage=combination_lineage,
        context_bindings=tuple(bound),
    )
    validate_context_retention(idea, graph, result)
    return result.model_copy(
        update={
            "construction_id": "mcuconstruction_"
            + canonical_hash(result.model_dump(mode="json", exclude={"construction_id"}))
        }
    )


def _equal_or_none(
    inventory: MCUSourceInventoryV1,
    resolutions: dict[str, ReferenceResolutionV1],
    targets: dict[str, str],
    fold: WholeIdeaFold | None,
) -> WholeIdeaFold | None:
    """ADR-147 option (b): ``fold`` when the two whole-idea combinations have equal
    mapped members and links, else None."""
    source_ids = {
        (r.strategy, r.owner_id): r.ref_id for r in inventory.references if r.kind == "CANDIDATE"
    }
    if fold is not None:
        # ADR-147 option (b), the build thread's ruling of 1 January (23:18), narrowed
        # by its separate review: the two whole-idea combinations are folded only when
        # their MAPPED member sets AND mapped links (direction and normalised relation)
        # are equal. Then the folded target asks a source for exactly what each reading
        # gave, never a union; otherwise nothing is folded and both stay as today
        # (under Rule 5 a differing link is not always recorded, so a fold with
        # differing links could ask for links one reading never gave, unrecorded).
        def _to(strategy: str, member: str) -> tuple[str, ...]:
            return tuple(
                targets[g] for g in resolutions[source_ids[(strategy, member)]].output_group_ids
            )

        shapes = [
            (
                frozenset(
                    t for m in ref.value.combination.member_ids for t in _to(ref.strategy, m)
                ),
                frozenset(
                    (s, normalized(r.relation), o)
                    for r in ref.value.combination.relationships
                    for s in _to(ref.strategy, r.subject)
                    for o in _to(ref.strategy, r.object)
                ),
            )
            for ref in inventory.references
            if ref.kind == "COMBINATION"
            and isinstance(ref.value, CombinationCandidate)
            and fold.folds(ref.strategy, ref.owner_id)
        ]
        if len(shapes) != 2 or shapes[0] != shapes[1]:
            fold = None
    return fold


def _combinations(
    inventory: MCUSourceInventoryV1,
    resolutions: dict[str, ReferenceResolutionV1],
    targets: dict[str, str],
    provenance: ArtifactProvenance,
    fold: WholeIdeaFold | None = None,
) -> tuple[tuple[CombinationCandidate, ...], tuple[CombinationLineageV1, ...]]:
    source_ids = {
        (r.strategy, r.owner_id): r.ref_id for r in inventory.references if r.kind == "CANDIDATE"
    }
    result: dict[str, CombinationCandidate] = {}
    lineage: list[CombinationLineageV1] = []
    # ADR-147: the whole-idea combinations to join, where the first stood, and their refs.
    folded: list[tuple[CombinationCandidate, tuple[str, ...], list[tuple[str, str, str]]]] = []
    order: list[str] = []
    lineage_fold: list[str] = []
    for ref in inventory.references:
        if ref.kind != "COMBINATION" or not isinstance(ref.value, CombinationCandidate):
            continue
        original = ref.value
        combo = original.combination

        def mapped(member: str) -> tuple[str, ...]:
            return tuple(
                targets[g] for g in resolutions[source_ids[(ref.strategy, member)]].output_group_ids
            )

        members = tuple(
            sorted({target for member in combo.member_ids for target in mapped(member)})
        )
        if len(members) < 2:
            raise ValueError("meaningful combination collapse has fewer than two members")
        links = sorted(
            {
                (s, r.relation, o)
                for r in combo.relationships
                for s in mapped(r.subject)
                for o in mapped(r.object)
            }
        )
        if any(s == o for s, _, o in links):
            raise ValueError("combination relationship member collapse is unrepresentable")
        if fold is not None and fold.folds(ref.strategy, ref.owner_id):
            # ADR-147: both readings' whole-idea combinations, joined in one place.
            folded.append((original, members, links))
            if len(folded) == 1:
                order.append(FOLDED)
            lineage_fold.append(ref.ref_id)
            continue
        key = canonical_hash([combo.statement, [*members], [[s, r, o] for s, r, o in links]])
        identity = "comb_ref_" + key[:32]
        if key not in result:
            order.append(key)
        if key in result:
            old = result[key]
            update: dict[str, object] = {
                "source_support": tuple(
                    dict.fromkeys((*old.source_support, *original.source_support))
                )
            }
            if combo.features:  # ADR-128: carried features of both copies are kept
                # Equal features once; re-validated, so two different features under
                # one id are refused, never one silently dropped (review m3).
                update["combination"] = MCUCombination.model_validate(
                    {
                        **old.combination.model_dump(),
                        "features": tuple(
                            dict.fromkeys((*old.combination.features, *combo.features))
                        ),
                    }
                )
            result[key] = old.model_copy(update=update)
        else:
            result[key] = CombinationCandidate(
                combination=MCUCombination(
                    combination_id=identity,
                    label=combo.label,
                    statement=combo.statement,
                    member_ids=members,
                    relationships=tuple(
                        MCURelationship(subject=s, relation=r, object=o) for s, r, o in links
                    ),
                    provenance=provenance,
                    features=combo.features,  # ADR-128; empty unless carried
                ),
                source_support=original.source_support,
            )
        lineage.append(CombinationLineageV1(source_ref_id=ref.ref_id, combination_id=identity))
    if not folded:
        return tuple(result.values()), tuple(lineage)
    joined = _joined(folded, provenance)
    if joined.combination.combination_id in {c.combination.combination_id for c in result.values()}:
        raise ValueError("folded whole-idea combination collides with another combination")
    result[FOLDED] = joined
    lineage.extend(
        CombinationLineageV1(source_ref_id=r, combination_id=joined.combination.combination_id)
        for r in lineage_fold
    )
    return tuple(result[k] for k in order), tuple(lineage)


FOLDED = "whole-idea-fold"  # ADR-147: never a canonical hash, so never another key


def _joined(
    folded: list[tuple[CombinationCandidate, tuple[str, ...], list[tuple[str, str, str]]]],
    provenance: ArtifactProvenance,
) -> CombinationCandidate:
    """ADR-147: one combination holding everything of each folded whole-idea combination:
    the first one's statement and label, every member and link, all quotes (the first
    one's first) and every carried feature (re-validated: two features under one id are
    refused, never one dropped)."""
    first = folded[0][0].combination
    members = tuple(sorted({m for _, ms, _ in folded for m in ms}))
    links = sorted({link for _, _, ls in folded for link in ls})
    key = canonical_hash(
        [WHOLE_IDEA_FOLD, first.statement, [*members], [[s, r, o] for s, r, o in links]]
    )
    combination = MCUCombination.model_validate(
        {
            "combination_id": "comb_ref_" + key[:32],
            "label": first.label,
            "statement": first.statement,
            "member_ids": members,
            "relationships": tuple(
                MCURelationship(subject=s, relation=r, object=o) for s, r, o in links
            ),
            "provenance": provenance,
            "features": tuple(
                dict.fromkeys(f for original, _, _ in folded for f in original.combination.features)
            ),
        }
    )
    return CombinationCandidate(
        combination=combination,
        source_support=tuple(
            dict.fromkeys(q for original, _, _ in folded for q in original.source_support)
        ),
    )
