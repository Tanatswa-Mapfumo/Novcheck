"""Batch report policy is explicit and leaves legacy policy identities unchanged."""

import asyncio
import sqlite3
from typing import get_args

import pytest

from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.execution import (
    DETERMINISTIC_VERSIONS,
    ReportCompilationConfiguration,
    bundle_policy_version,
)
from novelty_harness.reporting.models import BundlePolicyVersion
from novelty_harness.reporting.repository import ReportAuthorityError
from novelty_harness.runtime.tracing.hashing import canonical_hash


def versions(policy):
    return tuple(policy if v.startswith("p8-bundle-") else v for v in DETERMINISTIC_VERSIONS)


def test_batch_bundle_policy_requires_explicit_v3_without_widening_legacy_alias():
    assert get_args(BundlePolicyVersion) == ("p8-bundle-v1", "p8-bundle-v2")
    assert bundle_policy_version(ReportCompilationConfiguration()) == "p8-bundle-v2"
    assert (
        bundle_policy_version(
            ReportCompilationConfiguration(deterministic_versions=versions("p8-bundle-v3"))
        )
        == "p8-bundle-v3"
    )


@pytest.mark.parametrize("fault", ["v1_v3", "v2_v3", "missing", "unknown", "incomplete", "extra"])
def test_v3_registry_cannot_mix_omit_or_invent_deterministic_policies(fault):
    selected = versions("p8-bundle-v3")
    if fault == "v1_v3":
        selected += ("p8-bundle-v1",)
    elif fault == "v2_v3":
        selected += ("p8-bundle-v2",)
    elif fault == "missing":
        selected = tuple(v for v in selected if v != "p8-bundle-v3")
    elif fault == "unknown":
        selected = versions("p8-bundle-v99")
    elif fault == "incomplete":
        selected = selected[1:]
    elif fault == "extra":
        selected += ("unapproved-policy",)
    with pytest.raises(ValueError, match="polic"):
        bundle_policy_version(ReportCompilationConfiguration(deterministic_versions=selected))


@pytest.fixture(scope="module")
def batch_source(tmp_path_factory):
    from tests.fixtures.phase7_batch_freeze import build_frozen_batch_case

    return build_frozen_batch_case(tmp_path_factory.mktemp("batch-report-source"))


@pytest.fixture
def batch_case(batch_source, tmp_path):
    database = tmp_path / "batch-report.sqlite3"
    with (
        sqlite3.connect(batch_source["database"]) as source,
        sqlite3.connect(database) as destination,
    ):
        source.backup(destination)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        yield repository, batch_source, database
    finally:
        repository.close()


def load_v3(case):
    repository, data, _ = case
    frozen = data["frozen"]
    return repository.load_report_input_bundle(
        frozen.assessment_id, adjudication_id=frozen.adjudication_id, bundle_version="p8-bundle-v3"
    )


def test_v3_bundle_rejoins_actual_parents_once_and_labels_shared_generations(batch_case):
    bundle = load_v3(batch_case)
    _, data, database = batch_case
    frozen = data["frozen"]
    assert bundle.contract_kind == "phase8-report-input-bundle-v3"
    assert bundle.frozen_adjudication == frozen
    closure = bundle.judge_resolutions_and_limitations
    parents = closure.batch_parents
    assert {c.configuration_id for c in parents.configurations} == set(
        frozen.batch_configuration_ids
    )
    assert {a.invocation_id for a in parents.attempts} == set(frozen.batch_attempt_ids)
    generations = closure.shared_generations
    assert len(generations) == len(frozen.batch_attempt_ids) == 3
    assert len([g for g in generations if g.status == "REJECTED"]) == 1
    assert sum(len(g.item_artifact_ids) for g in generations) == len(parents.items)
    assert all(not g.item_artifact_ids for g in generations if g.status == "REJECTED")
    for generation in generations:
        outcome = next(o for o in parents.outcomes if o.outcome_id == generation.outcome_id)
        assert generation.response_hash == outcome.response_hash
        assert {
            a.artifact_id
            for a in parents.items
            if a.execution.invocation_id == generation.invocation_id
        } == set(generation.item_artifact_ids)
    refs = [d.authority_ref for d in bundle.dependency_manifest]
    for kind, identifiers in (
        ("BATCH_CONFIGURATION", frozen.batch_configuration_ids),
        ("BATCH_ATTEMPT", frozen.batch_attempt_ids),
        ("BATCH_OUTCOME", frozen.batch_outcome_ids),
        ("WIRE_RESERVATION", frozen.wire_reservation_ids),
        ("WIRE_CHECKPOINT", (frozen.wire_ledger_checkpoint_id,)),
    ):
        assert {r.native_id for r in refs if r.kind == kind} == set(identifiers)
        assert len([r for r in refs if r.kind == kind]) == len(identifiers)
    assert bundle.bundle_digest == canonical_hash(
        bundle.model_dump(mode="python", exclude={"bundle_digest"})
    )
    before = database.read_bytes()
    assert load_v3(batch_case) == bundle
    assert database.read_bytes() == before
    assert not data["journal"].exists()


@pytest.mark.parametrize(
    "fault",
    [
        "missing_parent",
        "swapped_item",
        "forged_shared_generation",
        "stale_snapshot",
        "missing_checkpoint",
    ],
)
def test_v3_bundle_rejects_missing_batch_parent_or_false_projection(batch_case, fault):
    bundle = load_v3(batch_case)
    value = bundle.model_dump(mode="json")
    closure = value["judge_resolutions_and_limitations"]
    parents = closure["batch_parents"]
    if fault == "missing_parent":
        parents["attempts"] = parents["attempts"][1:]
    elif fault == "swapped_item":
        parents["items"][0]["execution"]["invocation_id"] = (
            parents["items"][1]["execution"]["invocation_id"] + "foreign"
        )
    elif fault == "forged_shared_generation":
        closure["shared_generations"][0]["item_artifact_ids"] = ["pretend-independent-item"]
    elif fault == "stale_snapshot":
        parents["phase6_snapshot_id"] = "foreign-snapshot"
    elif fault == "missing_checkpoint":
        parents["checkpoints"] = []
    with pytest.raises(ValueError):
        type(bundle).model_validate(value)


def test_v3_report_read_rejects_revoked_native_authority(batch_case):
    from sqlalchemy import text

    repository, data, _ = batch_case
    load_v3(batch_case)
    with repository.engine.begin() as connection:
        connection.execute(
            text("DELETE FROM phase6_graph_edge_memberships WHERE edge_id=:id"),
            {"id": data["packet"].authorized_relations[0].edge.edge_id},
        )
    with pytest.raises(ReportAuthorityError):
        load_v3(batch_case)


def test_v3_is_never_implicitly_selected_for_legacy_frozen_data(tmp_path):
    from tests.fixtures.phase8 import make_report_scenario

    case = make_report_scenario(tmp_path, "POTENTIAL")
    try:
        with pytest.raises(ReportAuthorityError):
            case.repository.load_report_input_bundle(
                case.frozen.assessment_id,
                adjudication_id=case.frozen.adjudication_id,
                bundle_version="p8-bundle-v3",
            )
    finally:
        case.repository.close()


def test_inline_chunked_export_parity_all_questions(batch_case, monkeypatch):
    from novelty_harness.application.phase8 import compile_assessment_report
    from novelty_harness.evidence.graph import report_store
    from novelty_harness.reporting.models import ReportOptions
    from novelty_harness.reporting.rendering import render_compiled_report

    repository, data, database = batch_case
    frozen = data["frozen"]
    chunk_database = database.with_name("chunk-report.sqlite3")

    class ObservedAcceptance:
        proposed = None

        def __getattr__(self, name):
            return getattr(repository, name)

        def accept_compiled_report(self, compilation_id, proposed):
            # Capture the actual VERIFIED transaction boundary, then let native
            # acceptance run unchanged. Neither a validator nor the report is mocked.
            assert self.proposed is None
            self.proposed = proposed
            with (
                sqlite3.connect(database) as source,
                sqlite3.connect(chunk_database) as destination,
            ):
                source.backup(destination)
            return repository.accept_compiled_report(compilation_id, proposed)

    observer = ObservedAcceptance()
    accepted = asyncio.run(
        compile_assessment_report(
            frozen.assessment_id,
            adjudication_id=frozen.adjudication_id,
            repository=observer,
            options=ReportOptions(),
            bundle_version="p8-bundle-v3",
            attempt_token="batch-report",
        )
    )
    assert observer.proposed is not None
    assert [s.question_id for s in accepted.ir.sections] == list(range(1, 10))
    assert accepted.ir.target_findings == frozen.target_findings
    assert accepted.ir.overall_finding == frozen.overall_finding
    chunk_repository = SqlAlchemyEvidenceGraphRepository(chunk_database)
    results = []
    try:

        class AcceptanceClock:
            @staticmethod
            def now(_timezone):
                return accepted.accepted_at

        with monkeypatch.context() as patch:
            # Physical representation only; no authority/semantic validator is patched.
            patch.setattr(report_store, "_inline_document_capacity", lambda *_: 1)
            # Native acceptance assigns its own observation time. Hold that one
            # test clock fixed so equal logical bytes test storage, not elapsed time.
            patch.setattr(report_store, "datetime", AcceptanceClock)
            assert (
                chunk_repository.accept_compiled_report(accepted.compilation_id, observer.proposed)
                == accepted.report_id
            )
        for chunked, active, path in (
            (False, repository, database),
            (True, chunk_repository, chunk_database),
        ):
            with active.engine.connect() as connection:
                document = connection.exec_driver_sql(
                    "SELECT document_json FROM compiled_reports WHERE report_id=?",
                    (accepted.report_id,),
                ).scalar_one()
            assert document.startswith('{"byte_length":') == chunked
            before = path.read_bytes()
            reopened = SqlAlchemyEvidenceGraphRepository(path, read_only=True)
            try:
                replay = reopened.load_compiled_report(
                    frozen.assessment_id, report_id=accepted.report_id
                )
                assert replay == accepted
                rendered = render_compiled_report(replay)
                results.append(
                    (replay.report_id, (rendered.json, rendered.yaml, rendered.markdown))
                )
            finally:
                reopened.close()
            assert path.read_bytes() == before
    finally:
        chunk_repository.close()
    assert results[0] == results[1]
