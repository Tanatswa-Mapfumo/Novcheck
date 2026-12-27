"""Reader note for a part that a checked source matched directly but that stays undecided.

Gate C can find a verified direct match (DIRECT_ESTABLISHED) on a part while another
gate, most often Gate A ("the description is not detailed enough"), keeps the verdict
from relying on it. The target finding keeps only gate IDs, so without this note the
reader cannot tell such a part from one where nothing matched. Report text only: built
from the frozen adjudication's own gate findings, it changes no verdict, gate or
request. Absent (None) for every caller that does not pass it, and then no report byte
changes.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol, cast

from novelty_harness.adjudication.batch_frozen import AnyFrozenAdjudication
from novelty_harness.adjudication.batch_models import AnyPhase7Artifact
from novelty_harness.domain.enums import VerdictState
from novelty_harness.domain.ids import AssessmentId


@dataclass(frozen=True)
class DirectMatch:
    target_id: str
    gate_c_id: str
    comparison_ids: tuple[str, ...]
    # Gate A was INSUFFICIENT: the description was not detailed enough to rely on it.
    description_too_vague: bool


@dataclass(frozen=True)
class DirectMatchNotice:
    parts: tuple[DirectMatch, ...]

    def get(self, target_id: str) -> DirectMatch | None:
        return next((p for p in self.parts if p.target_id == target_id), None)


class _Store(Protocol):
    def load_frozen_adjudication(
        self, assessment_id: AssessmentId, *, adjudication_id: str
    ) -> AnyFrozenAdjudication: ...

    def load_phase7_artifacts(self, run_id: str) -> tuple[AnyPhase7Artifact, ...]: ...


def _finding(artifact: AnyPhase7Artifact) -> dict[str, object] | None:
    try:
        value: Any = json.loads(artifact.document_json)
    except ValueError:
        return None
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def build_direct_match_notice(
    frozen: AnyFrozenAdjudication, artifacts: Iterable[AnyPhase7Artifact]
) -> DirectMatchNotice | None:
    """Parts whose own Gate C finding is DIRECT_ESTABLISHED but whose verdict is not
    NOT_NOVEL_AT_CLAIMED_LEVEL; None when there is no such part."""
    gates: dict[str, dict[str, object]] = {}
    for artifact in artifacts:
        found = _finding(artifact)
        gate_id = found.get("gate_id") if found is not None else None
        if found is not None and isinstance(gate_id, str):
            gates[gate_id] = found
    parts: list[DirectMatch] = []
    for finding in frozen.target_findings:
        if finding.verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL:
            continue
        gate_c = gates.get(finding.gate_c_id)
        if gate_c is None or gate_c.get("state") != "DIRECT_ESTABLISHED":
            continue
        if gate_c.get("target_id") != finding.target_id:
            continue
        gate_a = gates.get(finding.gate_a_id)
        ids = gate_c.get("comparison_ids")
        parts.append(
            DirectMatch(
                target_id=finding.target_id,
                gate_c_id=finding.gate_c_id,
                comparison_ids=tuple(str(i) for i in cast(list[object], ids))
                if isinstance(ids, list)
                else (),
                description_too_vague=gate_a is not None and gate_a.get("state") == "INSUFFICIENT",
            )
        )
    return DirectMatchNotice(tuple(parts)) if parts else None


def direct_match_notice(
    store: _Store, assessment_id: AssessmentId, adjudication_id: str
) -> DirectMatchNotice | None:
    frozen = store.load_frozen_adjudication(assessment_id, adjudication_id=adjudication_id)
    return build_direct_match_notice(frozen, store.load_phase7_artifacts(frozen.run_id))
