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
