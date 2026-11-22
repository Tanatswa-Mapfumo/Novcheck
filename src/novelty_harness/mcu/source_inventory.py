"""Build actual, validated source scope; no model/provider or external authority."""

from typing import Literal

from pydantic import JsonValue

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.decomposition import validate_decomposition
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.reference_models import (
    MATERIAL_FIELDS,
    MCUSourceInventoryV1,
    SourceKind,
    SourceRefV1,
    SourceValue,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash


def build_source_inventory(
    idea: CanonicalIdeaRepresentation, left: MCUDecomposition, right: MCUDecomposition
) -> MCUSourceInventoryV1:
    idea = CanonicalIdeaRepresentation.model_validate_json(idea.model_dump_json(), strict=True)
    left = MCUDecomposition.model_validate_json(left.model_dump_json(), strict=True)
    right = MCUDecomposition.model_validate_json(right.model_dump_json(), strict=True)
    if left.strategy != "INDEPENDENCE_FOCUSED" or right.strategy != "RELATIONSHIP_FOCUSED":
        raise ValueError("inventory requires the actual independent A and B strategies")
    for decomposition in (left, right):
        validate_decomposition(decomposition, idea.original_input)
    digests = (canonical_hash(idea), canonical_hash(left), canonical_hash(right))
    scope = canonical_hash([*digests])
    references: list[SourceRefV1] = []
    for decomposition, digest in ((left, digests[1]), (right, digests[2])):

        def add(
            owner_kind: Literal["MCU", "COMBINATION"],
            owner_id: str,
            kind: SourceKind,
            path: tuple[str | int, ...],
            value: SourceValue,
            support: tuple[str, ...],
        ) -> None:
            path_json: list[JsonValue] = [part for part in path]
            identity: dict[str, JsonValue] = {
                "scope": scope,
                "strategy": decomposition.strategy,
                "decomposition_digest": digest,
                "owner_kind": owner_kind,
                "owner_id": owner_id,
                "kind": kind,
                "path": path_json,
            }
            references.append(
                SourceRefV1(
                    ref_id="mcuref_" + canonical_hash(identity),
                    strategy=decomposition.strategy,
                    decomposition_digest=digest,
                    owner_kind=owner_kind,
                    owner_id=owner_id,
                    kind=kind,
                    path=path,
                    value=value,
                    source_support=support,
                )
            )

        for candidate in decomposition.candidates:
            mcu, support = candidate.mcu, candidate.source_support
            add("MCU", mcu.mcu_id, "CANDIDATE", (), candidate, support)
            add("MCU", mcu.mcu_id, "LABEL", ("label",), mcu.label, support)
            for field in MATERIAL_FIELDS:
                value: str | None = getattr(mcu, field)
                if value:
                    add("MCU", mcu.mcu_id, "MATERIAL", (field,), value, support)
            for index, feature in enumerate(mcu.features):
                add("MCU", mcu.mcu_id, "FEATURE", ("features", index), feature, support)
            for index, edge in enumerate(mcu.relationships):
                add("MCU", mcu.mcu_id, "EDGE", ("relationships", index), edge, support)
        for candidate in decomposition.combinations:
            combination = candidate.combination
            add(
                "COMBINATION",
                combination.combination_id,
                "COMBINATION",
                (),
                candidate,
                candidate.source_support,
            )
    inventory = MCUSourceInventoryV1(
        inventory_id="pending",
        input_digest=canonical_hash(idea.original_input),
        cir_digest=digests[0],
        left_digest=digests[1],
        right_digest=digests[2],
        idea=idea,
        left=left,
        right=right,
        references=tuple(references),
    )
    return inventory.model_copy(
        update={
            "inventory_id": "mcuinv_"
            + canonical_hash(inventory.model_dump(mode="json", exclude={"inventory_id"}))
        }
    )
