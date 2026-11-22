"""Versioned immutable source identities for reference-based MCU construction."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictInt

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, NonBlankText
from novelty_harness.domain.mcu import MCUFeature, MCURelationship
from novelty_harness.mcu.critic import CandidateResolution
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate, MCUDecomposition

Strategy = Literal["INDEPENDENCE_FOCUSED", "RELATIONSHIP_FOCUSED"]
SourceKind = Literal["CANDIDATE", "COMBINATION", "LABEL", "MATERIAL", "FEATURE", "EDGE"]
SourceValue = MCUCandidate | CombinationCandidate | MCUFeature | MCURelationship | NonBlankText
MATERIAL_FIELDS = (
    "statement",
    "mechanism",
    "purpose",
    "object_or_target",
    "intended_effect",
    "context",
)


class ReferenceContract(ContractModel):
    model_config = ConfigDict(frozen=True)


class SourceRefV1(ReferenceContract):
    contract_kind: Literal["mcu-source-ref-v1"] = "mcu-source-ref-v1"
    ref_id: NonBlankText
    strategy: Strategy
    decomposition_digest: NonBlankText
    owner_kind: Literal["MCU", "COMBINATION"]
    owner_id: NonBlankText
    kind: SourceKind
    path: tuple[NonBlankText | StrictInt, ...]
    value: SourceValue
    source_support: tuple[NonBlankText, ...]


class MCUSourceInventoryV1(ReferenceContract):
    contract_kind: Literal["mcu-source-inventory-v1"] = "mcu-source-inventory-v1"
    inventory_id: NonBlankText
    input_digest: NonBlankText
    cir_digest: NonBlankText
    left_digest: NonBlankText
    right_digest: NonBlankText
    idea: CanonicalIdeaRepresentation
    left: MCUDecomposition
    right: MCUDecomposition
    references: tuple[SourceRefV1, ...]


# New contracts only: no fields or defaults are added to legacy artifacts.

MaterialField = Literal[
    "statement", "mechanism", "purpose", "object_or_target", "intended_effect", "context"
]


class SourceFieldBindingV1(ReferenceContract):
    kind: Literal["SOURCE_FIELD"] = "SOURCE_FIELD"
    ref_id: NonBlankText


class LiteralInputSpanV1(ReferenceContract):
    kind: Literal["INPUT_SPAN"] = "INPUT_SPAN"
    start: Annotated[StrictInt, Field(ge=0)]
    end: Annotated[StrictInt, Field(ge=0)]


class MaterialBindingV1(ReferenceContract):
    field: MaterialField
    source: Annotated[SourceFieldBindingV1 | LiteralInputSpanV1, Field(discriminator="kind")]


class OutputGroupV1(ReferenceContract):
    group_id: NonBlankText
    label_ref: NonBlankText
    materials: tuple[MaterialBindingV1, ...]


class ReferenceRouteV1(ReferenceContract):
    source_ref_id: NonBlankText
    group_ids: tuple[NonBlankText, ...]


class MaterialRouteV1(ReferenceRouteV1):
    shared: bool = False


class ReferenceResolutionV1(ReferenceContract):
    source_ref_id: NonBlankText
    output_group_ids: tuple[NonBlankText, ...]
    disposition: Literal["REPRESENTED", "CONTEXT_ONLY"] = "REPRESENTED"
    reason: NonBlankText
    feature_routes: tuple[ReferenceRouteV1, ...] = ()
    edge_routes: tuple[ReferenceRouteV1, ...] = ()
    material_routes: tuple[MaterialRouteV1, ...] = ()


class CIRDestinationV1(ReferenceContract):
    kind: Literal["CIR"] = "CIR"
    field: Literal["constraints", "unknowns", "claimed_advantages"]
    index: Annotated[StrictInt, Field(ge=0)]


class TargetDestinationV1(ReferenceContract):
    kind: Literal["TARGET"] = "TARGET"
    group_id: NonBlankText
    field: MaterialField


ContextDestination = Annotated[CIRDestinationV1 | TargetDestinationV1, Field(discriminator="kind")]


class ContextRetentionBindingV1(ReferenceContract):
    source_ref_id: NonBlankText
    destination: ContextDestination
    scope: Literal["GLOBAL", "TARGET"]
    target_group_ids: tuple[NonBlankText, ...] = ()


class FeatureAttachmentV1(ReferenceContract):
    source_ref_id: NonBlankText
    group_id: NonBlankText


class ReconciliationPlanV1(ReferenceContract):
    contract_kind: Literal["mcu-reference-plan-v1"] = "mcu-reference-plan-v1"
    inventory_id: NonBlankText
    groups: tuple[OutputGroupV1, ...]
    resolutions: tuple[ReferenceResolutionV1, ...]
    context_bindings: tuple[ContextRetentionBindingV1, ...] = ()
    feature_attachments: tuple[FeatureAttachmentV1, ...] = ()
    unresolved_disagreements: tuple[NonBlankText, ...] = ()


class GroupTargetV1(ReferenceContract):
    group_id: NonBlankText
    target_id: NonBlankText


class FeatureLineageV1(ReferenceContract):
    source_ref_id: NonBlankText
    output_mcu_id: NonBlankText
    feature_id: NonBlankText
    concept: NonBlankText
    source_support: tuple[NonBlankText, ...]


class EdgeLineageV1(ReferenceContract):
    source_ref_id: NonBlankText
    output_mcu_id: NonBlankText
    relationship: MCURelationship


class CombinationLineageV1(ReferenceContract):
    source_ref_id: NonBlankText
    combination_id: NonBlankText


class ResolvedContextBindingV1(ReferenceContract):
    binding_id: NonBlankText
    source_ref_id: NonBlankText
    source_value: NonBlankText
    destination: ContextDestination
    destination_value: NonBlankText
    destination_digest: NonBlankText
    scope: Literal["GLOBAL", "TARGET"]
    target_ids: tuple[NonBlankText, ...]


class ReconciliationConstructionV1(ReferenceContract):
    contract_kind: Literal["mcu-reference-construction-v1"] = "mcu-reference-construction-v1"
    construction_id: NonBlankText
    inventory: MCUSourceInventoryV1
    plan: ReconciliationPlanV1
    inventory_digest: NonBlankText
    plan_digest: NonBlankText
    cir_material_digest: NonBlankText
    candidates: tuple[MCUCandidate, ...]
    combinations: tuple[CombinationCandidate, ...]
    resolutions: tuple[CandidateResolution, ...]
    group_targets: tuple[GroupTargetV1, ...]
    feature_lineage: tuple[FeatureLineageV1, ...]
    edge_lineage: tuple[EdgeLineageV1, ...]
    combination_lineage: tuple[CombinationLineageV1, ...]
    context_bindings: tuple[ResolvedContextBindingV1, ...]
