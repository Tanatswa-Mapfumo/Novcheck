"""Shared per-target citation index (interface note 2026-12-15 §3, ADR-065)."""

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from novelty_harness.adjudication import roles
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.target_index import (
    IndexedComparison,
    NotCitableOutcome,
    TargetCitationEntry,
    target_citation_index,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "run11_packet"
PACKET_GZ = FIXTURE / "run11-prosecution-packet.json.gz"
PACKET_SHA = FIXTURE / "run11-prosecution-packet.json.sha256"

NO_COMPARISON_TARGETS = (
    "mcu_ref_8d2b27c32a9bd578d48831e315c678c9",
    "mcu_comb_bfa46c7a41019798eefd124d",
)
HELD = {
    "mcu_ref_0279bc48f0f83840d4526e2a6b8b5cd3": (
        "cls_1f56282be7e295987c3d8d1cb28e6d2228e35b43ba4926c6b9d286c01dbbbb23"
    ),
    "mcu_ref_105304564eab37d08da1e83fa412bbbb": (
        "cls_35374654c7b0ec925a691e9b71518f51b88176aeaf33e6592d5e36d9c01047c2"
    ),
    "mcu_ref_12ffcdef10f0eebe3e163793a6d6d3f2": (
        "cls_1ec0070fce72a2777592d65e34d7efb569fef2d71e3326e37cc58c407b791ea5"
    ),
    "mcu_ref_e2b0a84f223ad6ba7a2eaa378e5665a2": (
        "cls_96456391871cb284699e63855c65541df6620a7bedfda4af8a037c4a3fbeac97"
    ),
}
SRC_9CF7 = "src_9cf7eec7b455ba470ce6617c41a6ea6e8b1bef059ce91e71e1533c1f1cd9d0f8"


@pytest.fixture(scope="module")
def packet() -> AdjudicationCasePacket:
    raw = gzip.decompress(PACKET_GZ.read_bytes())
    assert hashlib.sha256(raw).hexdigest() == PACKET_SHA.read_text().split()[0]
    display = json.loads(raw)
    # The sent case_packet is the batch projection: the packet plus derived Gate D bases.
    display.pop("gate_d_external_fact_bases")
    return AdjudicationCasePacket.model_validate(display)


def _by_target(packet: AdjudicationCasePacket) -> dict[str, TargetCitationEntry]:
    return {entry.target_id: entry for entry in target_citation_index(packet)}


def test_one_entry_per_target_in_packet_order(packet: AdjudicationCasePacket) -> None:
    index = target_citation_index(packet)
    assert len(index) == 6
    assert [e.target_id for e in index] == [p.target_id for p in packet.target_profiles]
    assert [(e.target_kind, e.label) for e in index] == [
        (p.target_kind, p.label) for p in packet.target_profiles
    ]
    assert all(isinstance(e, TargetCitationEntry) for e in index)
    assert index[0].contract_kind == "phase7-target-citation-entry-v1"


def test_no_comparison_targets_list_failed_source(packet: AdjudicationCasePacket) -> None:
    entries = _by_target(packet)
    for target_id in NO_COMPARISON_TARGETS:
        entry = entries[target_id]
        assert entry.comparisons == ()
        failed = [o for o in entry.not_citable_outcomes if o.source_id == SRC_9CF7]
        assert len(failed) == 1
        outcome = failed[0]
        assert isinstance(outcome, NotCitableOutcome)
        assert outcome.contract_kind == "phase7-not-citable-outcome-v1"
        assert outcome.target_id == target_id
        assert outcome.decision == "FAILED_PASSAGE_SELECTION"
        assert outcome.failure_stage == "PASSAGE_SELECTION"
        assert outcome.source_version_id is not None
        assert outcome.reason is not None and "no exact passage" in outcome.reason


def test_held_comparisons_with_tier_and_relations(packet: AdjudicationCasePacket) -> None:
    entries = _by_target(packet)
    for target_id, classification_id in HELD.items():
        (comparison,) = entries[target_id].comparisons
        assert isinstance(comparison, IndexedComparison)
        assert comparison.contract_kind == "phase7-indexed-comparison-v1"
        assert comparison.classification_id == classification_id
        assert comparison.edge_quality_tier == "B"
    direct = entries["mcu_ref_12ffcdef10f0eebe3e163793a6d6d3f2"].comparisons[0]
    assert direct.relation == "DIRECT_PRECEDENT"
    assert direct.decisive is True
    assert set(direct.graph_relation_ids) == {
        "gedge_21e82991617d5fe7eab0efb44fb4d19343d59c64278e956ab7b4bde44267798e",
        "gedge_5fc75889823f785488cdbc6733ae64db45d9189dbb9b1d043bd6930e1a9dad2b",
    }
    for target_id in HELD.keys() - {"mcu_ref_12ffcdef10f0eebe3e163793a6d6d3f2"}:
        comparison = entries[target_id].comparisons[0]
        assert comparison.relation == "UNRESOLVED"
        assert comparison.decisive is False
        assert comparison.graph_relation_ids == ()


def test_not_citable_is_every_non_assessed_outcome(packet: AdjudicationCasePacket) -> None:
    entries = _by_target(packet)
    for target in packet.target_profiles:
        expected = [
            (o.source_id, o.source_version_id, o.decision, o.reason, o.failure_stage)
            for o in packet.candidate_outcomes
            if o.target_id == target.target_id and o.decision != "ASSESSED"
        ]
        got = [
            (o.source_id, o.source_version_id, o.decision, o.reason, o.failure_stage)
            for o in entries[target.target_id].not_citable_outcomes
        ]
        assert got == expected
        assert all(o.decision != "ASSESSED" for o in entries[target.target_id].not_citable_outcomes)


def test_index_matches_citation_validator(packet: AdjudicationCasePacket) -> None:
    index = target_citation_index(packet)
    all_ids = {c.classification_id for e in index for c in e.comparisons}
    for entry in index:
        own = tuple(c.classification_id for c in entry.comparisons)
        roles._validate_citations(packet, entry.target_id, comparison_ids=own)  # pyright: ignore[reportPrivateUsage]
        for comparison in entry.comparisons:
            roles._validate_citations(  # pyright: ignore[reportPrivateUsage]
                packet,
                entry.target_id,
                comparison_ids=(comparison.classification_id,),
                graph_relation_ids=comparison.graph_relation_ids,
            )
        for foreign in sorted(all_ids - set(own)):
            with pytest.raises(ValueError, match="absent from the packet target"):
                roles._validate_citations(  # pyright: ignore[reportPrivateUsage]
                    packet, entry.target_id, comparison_ids=(foreign,)
                )
        if not own:
            continue
        all_relations = {str(r.edge.edge_id) for r in packet.authorized_relations}
        indexed_relations = {rid for c in entry.comparisons for rid in c.graph_relation_ids}
        for relation_id in sorted(all_relations - indexed_relations):
            with pytest.raises(ValueError, match="authorized packet relations"):
                roles._validate_citations(  # pyright: ignore[reportPrivateUsage]
                    packet,
                    entry.target_id,
                    comparison_ids=own,
                    graph_relation_ids=(relation_id,),
                )


def test_pure_and_deterministic(packet: AdjudicationCasePacket) -> None:
    before = packet.model_dump_json()
    first = target_citation_index(packet)
    second = target_citation_index(packet)
    assert first == second
    assert [e.model_dump_json() for e in first] == [e.model_dump_json() for e in second]
    assert packet.model_dump_json() == before


def test_duplicate_classification_id_per_target_is_refused(
    packet: AdjudicationCasePacket,
) -> None:
    held = next(
        item
        for item in packet.comparisons
        if item.comparison.comparison.chain.edge.mcu_id
        in {str(p.target_id) for p in packet.target_profiles}
    )
    # model_copy skips validation: simulates a view that is unique only on
    # (commit, edge, classification), not on classification ID alone.
    view = packet.phase6_view.model_copy(
        update={"committed_comparisons": (*packet.comparisons, held)}
    )
    duplicated = packet.model_copy(update={"phase6_view": view})
    with pytest.raises(ValueError, match="more than one comparison"):
        target_citation_index(duplicated)
