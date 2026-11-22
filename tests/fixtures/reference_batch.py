"""Credential-checked saved native data; no accepted result or production behavior."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.critic import ReconciliationProposal
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.runtime.tracing.hashing import canonical_hash


@dataclass(frozen=True)
class SavedHarnessCase:
    input_text: str
    cir: CanonicalIdeaRepresentation
    left: MCUDecomposition
    right: MCUDecomposition
    legacy_proposals: tuple[ReconciliationProposal, ...]
    provenance_sha256: dict[str, str]


def load_saved_harness_case() -> SavedHarnessCase:
    payload = json.loads(
        Path(__file__).with_name("alpha_harness_reference_recording.json").read_text()
    )
    if payload["fixture_kind"] != "RECORDED_NEGATIVE_CONTROL_V1":
        raise ValueError("not the original saved negative control")
    for name, expected in payload["payload_sha256"].items():
        if canonical_hash(payload[name]) != expected:
            raise ValueError("saved fixture payload changed: " + name)
    if (
        hashlib.sha256(payload["input_text"].encode()).hexdigest()
        != payload["provenance_sha256"]["input"]
    ):
        raise ValueError("saved approved input bytes changed")
    return SavedHarnessCase(
        input_text=payload["input_text"],
        cir=CanonicalIdeaRepresentation.model_validate(payload["cir"]),
        left=MCUDecomposition.model_validate(payload["left"]),
        right=MCUDecomposition.model_validate(payload["right"]),
        legacy_proposals=tuple(
            ReconciliationProposal.model_validate(p) for p in payload["legacy_proposals"]
        ),
        provenance_sha256=payload["provenance_sha256"],
    )


def reference_inputs():
    """Small supported graph with repeated local IDs and a shared qualifier."""
    from novelty_harness.domain.idea import CanonicalIdeaRepresentation
    from tests.fixtures.phase1 import make_fixture
    from tests.fixtures.phase2 import candidate, decomposition

    text = "Sensor controls relay. Timer controls lamp. Sensor enables Timer. Only indoors."
    idea = CanonicalIdeaRepresentation.model_validate(
        {
            **make_fixture().idea.model_dump(),
            "original_input": text,
            "constraints": ["Only indoors."],
        }
    )
    first = candidate()
    second = candidate("mcu_timer", "Timer controls lamp.")
    second["mcu"]["features"] = [
        {"feature_id": "F1", "concept": "Timer"},
        {"feature_id": "F2", "concept": "lamp"},
    ]
    for item in (first, second):
        item["mcu"]["context"] = "Only indoors."
        item["source_support"] = [text]
    combo = {
        "combination": {
            "combination_id": "combo_shared",
            "label": "Control configuration",
            "statement": "Sensor enables Timer.",
            "member_ids": ["mcu_control", "mcu_timer"],
            "relationships": [
                {"subject": "mcu_control", "relation": "ENABLES", "object": "mcu_timer"}
            ],
            "provenance": first["mcu"]["provenance"],
        },
        "source_support": [text],
    }
    return (
        idea,
        MCUDecomposition.model_validate(
            decomposition("INDEPENDENCE_FOCUSED", [first, second], combinations=[combo])
        ),
        MCUDecomposition.model_validate(
            decomposition("RELATIONSHIP_FOCUSED", [first, second], combinations=[combo])
        ),
    )


def identity_reference_plan(inventory):
    """New hand-authored preservation plan; never a modified live response."""
    groups, resolutions = [], []
    for ref in inventory.references:
        if ref.kind != "CANDIDATE":
            continue
        owned = [
            r
            for r in inventory.references
            if r.strategy == ref.strategy and r.owner_id == ref.owner_id and r.owner_kind == "MCU"
        ]
        group = "group_" + str(len(groups))
        groups.append(
            {
                "group_id": group,
                "label_ref": next(r.ref_id for r in owned if r.kind == "LABEL"),
                "materials": [
                    {"field": r.path[0], "source": {"kind": "SOURCE_FIELD", "ref_id": r.ref_id}}
                    for r in owned
                    if r.kind == "MATERIAL"
                ],
            }
        )
        resolutions.append(
            {
                "source_ref_id": ref.ref_id,
                "output_group_ids": [group],
                "reason": "Retain original supported contribution without semantic merge.",
            }
        )
    return {"inventory_id": inventory.inventory_id, "groups": groups, "resolutions": resolutions}
