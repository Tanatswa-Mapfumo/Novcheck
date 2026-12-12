"""Versioned batch packet projection keeps native sets stable without rewriting v1."""

import json

import pytest

from novelty_harness.adjudication.batch_prompts import batch_context
from novelty_harness.adjudication.needs import gate_d_external_fact_bases
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.research.coverage import CoverageCell, CoverageState
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.runtime.tracing.hashing import canonical_json
from tests.integration.test_phase6_evidence_pipeline import graph_database
from tests.unit.adjudication.test_roles import build_packet


@pytest.fixture(scope="module")
def packet_with_sets(tmp_path_factory):
    root = tmp_path_factory.mktemp("batch-projection")
    original = build_packet(root)
    repository = SqlAlchemyEvidenceGraphRepository(graph_database(root))
    try:
        manifest = original.manifest.model_copy(
            update={
                "coverage_cells": (
                    CoverageCell(
                        mcu_id=original.manifest.mcu_graph.mcus[0].mcu_id,
                        evidence_family=EvidenceFamily.SCHOLARLY,
                        state=CoverageState.PLANNED,
                        planned_query_families=frozenset(QueryFamily),
                        configured_providers=("openalex", "crossref"),
                    ),
                )
            }
        )
        context = repository.seal_phase7_context(
            original.assessment_id, snapshot_id=original.phase6_snapshot_id, manifest=manifest
        )
        yield build_adjudication_case(
            context,
            repository.load_phase6_assessment(
                original.assessment_id, snapshot_id=original.phase6_snapshot_id
            ),
        )
    finally:
        repository.close()


def test_legacy_packet_projection_preserves_its_original_json_mode_bytes(packet_with_sets):
    packet = packet_with_sets
    expected = packet.model_dump(mode="json")
    expected["gate_d_external_fact_bases"] = [
        b.model_dump(mode="json") for b in gate_d_external_fact_bases(packet)
    ]
    actual = batch_context(packet, tuple(sorted(packet.target_ids)))
    assert actual[0].text == canonical_json(expected)


def test_canonical_projection_survives_native_set_copy_and_json_reconstruction(packet_with_sets):
    packet = packet_with_sets
    targets = tuple(sorted(packet.target_ids))
    actual = batch_context(packet, targets, projection_version="canonical-typed-v2")
    copied = batch_context(
        packet.model_copy(deep=True), targets, projection_version="canonical-typed-v2"
    )
    restored = batch_context(
        AdjudicationCasePacket.model_validate_json(packet.model_dump_json()),
        targets,
        projection_version="canonical-typed-v2",
    )
    assert actual == copied == restored
    displayed = json.loads(actual[0].text)
    assert displayed["manifest"]["coverage_cells"][0]["planned_query_families"] == sorted(
        f.value for f in QueryFamily
    )
    expected = json.loads(canonical_json(packet))
    assert {k: v for k, v in displayed.items() if k != "gate_d_external_fact_bases"} == expected
    assert json.loads(actual[1].text) == list(targets)


def test_unknown_packet_projection_is_rejected(packet_with_sets):
    with pytest.raises(ValueError, match="projection"):
        batch_context(
            packet_with_sets,
            tuple(sorted(packet_with_sets.target_ids)),
            projection_version="unreviewed",
        )


@pytest.mark.parametrize("selection", [None, True, 7, {}, [], "unreviewed"])
def test_unknown_explicit_metadata_projection_is_closed(selection):
    from novelty_harness.adjudication.batch_prompts import packet_projection
    from novelty_harness.ports.models import LLMCallConfig

    config = LLMCallConfig(metadata={"batch_packet_projection": selection}).model_dump(mode="json")
    with pytest.raises(ValueError, match="projection"):
        packet_projection({"provider": "recorded", "config": config})


@pytest.mark.parametrize("selection", [None, "legacy-json-v1", "canonical-typed-v2"])
def test_selector_absence_is_legacy_and_never_backfills_metadata(selection):
    from copy import deepcopy

    from novelty_harness.adjudication.batch_prompts import packet_projection
    from novelty_harness.ports.models import LLMCallConfig

    metadata = {} if selection is None else {"batch_packet_projection": selection}
    config = {
        "provider": "recorded",
        "config": LLMCallConfig(metadata=metadata).model_dump(mode="json"),
    }
    original = deepcopy(config)
    assert packet_projection(config) == ("legacy-json-v1" if selection is None else selection)
    assert config == original
