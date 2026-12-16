"""Per-target citation index shared by the ADR-065 validators and the role display.

The comparison join mirrors ``roles._validate_citations`` so the index that is shown
and the index that is enforced cannot diverge.
"""

from typing import Literal

from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.domain.base import ContractModel


class NotCitableOutcome(ContractModel):
    contract_kind: Literal["phase7-not-citable-outcome-v1"] = "phase7-not-citable-outcome-v1"
    target_id: str
    source_id: str
    source_version_id: str | None
    decision: str
    reason: str | None
    failure_stage: str | None


class IndexedComparison(ContractModel):
    contract_kind: Literal["phase7-indexed-comparison-v1"] = "phase7-indexed-comparison-v1"
    classification_id: str
    relation: str
    decisive: bool
    edge_quality_tier: str | None
    graph_relation_ids: tuple[str, ...]


class TargetCitationEntry(ContractModel):
    contract_kind: Literal["phase7-target-citation-entry-v1"] = "phase7-target-citation-entry-v1"
    target_id: str
    target_kind: str
    label: str
    comparisons: tuple[IndexedComparison, ...]
    not_citable_outcomes: tuple[NotCitableOutcome, ...]


def target_citation_index(
    packet: AdjudicationCasePacket,
) -> tuple[TargetCitationEntry, ...]:
    entries: list[TargetCitationEntry] = []
    for profile in packet.target_profiles:
        target_id = str(profile.target_id)
        comparisons: list[IndexedComparison] = []
        for item in packet.comparisons:
            edge = item.comparison.comparison.chain.edge
            if edge.mcu_id != target_id:
                continue
            classification = item.comparison.classification
            classification_id = str(classification.classification_id)
            if any(c.classification_id == classification_id for c in comparisons):
                # roles._validate_citations keys comparisons by classification ID, so a
                # duplicate would make the shown index and the enforced index diverge.
                raise ValueError(
                    f"Target {target_id} has more than one comparison with "
                    f"classification ID {classification_id}"
                )
            comparisons.append(
                IndexedComparison(
                    classification_id=classification_id,
                    relation=classification.relation.value,
                    decisive=classification.decisive,
                    edge_quality_tier=(
                        edge.quality_tier.value if edge.quality_tier is not None else None
                    ),
                    graph_relation_ids=tuple(
                        str(relation.edge.edge_id)
                        for relation in packet.authorized_relations
                        if str(relation.classification_id) == classification_id
                        and relation.verified_edge_id == edge.edge_id
                    ),
                )
            )
        entries.append(
            TargetCitationEntry(
                target_id=target_id,
                target_kind=profile.target_kind,
                label=profile.label,
                comparisons=tuple(comparisons),
                not_citable_outcomes=tuple(
                    NotCitableOutcome(
                        target_id=target_id,
                        source_id=str(outcome.source_id),
                        source_version_id=(
                            str(outcome.source_version_id)
                            if outcome.source_version_id is not None
                            else None
                        ),
                        decision=outcome.decision,
                        reason=outcome.reason,
                        failure_stage=outcome.failure_stage,
                    )
                    for outcome in packet.candidate_outcomes
                    if outcome.target_id == target_id and outcome.decision != "ASSESSED"
                ),
            )
        )
    return tuple(entries)
