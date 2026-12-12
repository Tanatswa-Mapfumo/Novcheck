"""ADR-050: compact fallback v2 is explicit, v3-only and keeps every visible record."""

import asyncio
import sqlite3

import pytest

from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.execution import (
    DETERMINISTIC_VERSIONS,
    ReportCompilationConfiguration,
    bundle_policy_version,
)
from novelty_harness.reporting.models import ReportOptions, ReportProposalError


def versions(bundle_policy, fallback_policy="p8-fallback-v1"):
    return tuple(
        bundle_policy
        if v.startswith("p8-bundle-")
        else fallback_policy
        if v.startswith("p8-fallback-")
        else v
        for v in DETERMINISTIC_VERSIONS
    )


def test_fallback_policy_is_explicit_and_v2_requires_the_v3_bundle():
    from novelty_harness.reporting.execution import fallback_policy_version

    assert fallback_policy_version(ReportCompilationConfiguration()) == "p8-fallback-v1"
    for bundle_policy in ("p8-bundle-v1", "p8-bundle-v2", "p8-bundle-v3"):
        legacy = ReportCompilationConfiguration(deterministic_versions=versions(bundle_policy))
        assert fallback_policy_version(legacy) == "p8-fallback-v1"
        assert bundle_policy_version(legacy) == bundle_policy
    compact = ReportCompilationConfiguration(
        deterministic_versions=versions("p8-bundle-v3", "p8-fallback-v2")
    )
    assert fallback_policy_version(compact) == "p8-fallback-v2"
    assert bundle_policy_version(compact) == "p8-bundle-v3"


@pytest.mark.parametrize(
    "selected",
    [
        versions("p8-bundle-v2", "p8-fallback-v2"),
        versions("p8-bundle-v1", "p8-fallback-v2"),
        versions("p8-bundle-v3", "p8-fallback-v2") + ("p8-fallback-v1",),
        versions("p8-bundle-v3", "p8-fallback-v99"),
        tuple(v for v in versions("p8-bundle-v3") if not v.startswith("p8-fallback-")),
    ],
)
def test_fallback_v2_cannot_mix_with_legacy_bundles_or_other_fallbacks(selected):
    from novelty_harness.reporting.execution import fallback_policy_version

    configuration = ReportCompilationConfiguration(deterministic_versions=selected)
    with pytest.raises(ValueError, match="polic"):
        bundle_policy_version(configuration)
    with pytest.raises(ValueError, match="polic"):
        fallback_policy_version(configuration)


def test_compilation_request_rejects_v2_outside_the_v3_bundle():
    from novelty_harness.application.models import ReportCompilationRequest

    assert ReportCompilationRequest(ReportOptions()).fallback_version == "p8-fallback-v1"
    accepted = ReportCompilationRequest(
        ReportOptions(), bundle_version="p8-bundle-v3", fallback_version="p8-fallback-v2"
    )
    assert accepted.fallback_version == "p8-fallback-v2"
    with pytest.raises(ValueError, match="fallback"):
        ReportCompilationRequest(ReportOptions(), fallback_version="p8-fallback-v2")
    with pytest.raises(ValueError, match="fallback"):
        ReportCompilationRequest(
            ReportOptions(),
            bundle_version="p8-bundle-v3",
            fallback_version="p8-fallback-v3",  # pyright: ignore[reportArgumentType]
        )


@pytest.fixture(scope="module")
def batch_source(tmp_path_factory):
    from tests.fixtures.phase7_batch_freeze import build_frozen_batch_case

    return build_frozen_batch_case(tmp_path_factory.mktemp("fallback-v2-source"))


@pytest.fixture
def batch_case(batch_source, tmp_path):
    database = tmp_path / "fallback-v2.sqlite3"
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


def begin(case, fallback_policy):
    repository, data, _ = case
    frozen = data["frozen"]
    bundle = repository.load_report_input_bundle(
        frozen.assessment_id, adjudication_id=frozen.adjudication_id, bundle_version="p8-bundle-v3"
    )
    compilation = repository.begin_report_compilation(
        frozen.assessment_id,
        adjudication_id=frozen.adjudication_id,
        options=ReportOptions(),
        configuration=ReportCompilationConfiguration(
            deterministic_versions=versions("p8-bundle-v3", fallback_policy)
        ),
        attempt_token="fallback-" + fallback_policy,
    )
    return bundle, compilation


def render(bundle, compilation):
    from novelty_harness.reporting.fallback import render_fallback_section

    return tuple(render_fallback_section(bundle, compilation, question_id=q) for q in range(1, 10))


def test_v2_keeps_every_v1_visible_record_once_per_section_with_compact_links(batch_case):
    from novelty_harness.reporting.fallback import compact_proposition, validate_fallback_section
    from novelty_harness.reporting.obligations import check_report_coverage

    bundle, v1_compilation = begin(batch_case, "p8-fallback-v1")
    _, v2_compilation = begin(batch_case, "p8-fallback-v2")
    legacy = render(bundle, v1_compilation)
    compact = render(bundle, v2_compilation)
    coalesced = 0
    for old, new in zip(legacy, compact, strict=True):
        old_texts = [b.text for b in old.draft.blocks]
        new_texts = [b.text for b in new.draft.blocks]
        # Every distinct visible v1 record remains visible verbatim; v2 only drops
        # repeated copies, keeping v1's relative order (an ordered subsequence).
        assert set(new_texts) == set(old_texts)
        remaining = iter(old_texts)
        assert all(any(text == old_text for old_text in remaining) for text in new_texts)
        coalesced += len(old_texts) - len(new_texts)
        # Every obligation stays attached to exactly the same visible record texts.
        old_homes = {
            (home.obligation_id, b.text)
            for home in old.obligation_satisfaction
            for b in old.draft.blocks
            if b.block_id in home.block_ids
        }
        new_homes = {
            (home.obligation_id, b.text)
            for home in new.obligation_satisfaction
            for b in new.draft.blocks
            if b.block_id in home.block_ids
        }
        assert new_homes == old_homes
        # Blocks that home no obligation are never mandatory-unit records, so they
        # merge only with an identical (text, references) twin: each distinct pair
        # survives exactly once, and no references are combined.
        old_plain = {
            (b.text, b.basis_candidate_refs) for b in old.draft.blocks if not b.obligation_ids
        }
        new_plain = [
            (b.text, b.basis_candidate_refs) for b in new.draft.blocks if not b.obligation_ids
        ]
        assert len(new_plain) == len(set(new_plain))
        assert set(new_plain) == old_plain
        assert {o.obligation_id for o in new.obligation_satisfaction} == {
            o.obligation_id for o in old.obligation_satisfaction
        }
        blocks = {b.block_id: b for b in new.draft.blocks}
        for home in new.obligation_satisfaction:
            assert home.block_ids
            assert all(home.obligation_id in blocks[b].obligation_ids for b in home.block_ids)
        # Each v1 basis (claim text, authority) pair survives, keyed by visible text.
        old_pairs = {
            (
                next(c for c in old.claims if c.claim_id == link.claim_id).normalized_assertion,
                link.authority_ref,
                link.use,
            )
            for link in old.basis_links
        }
        new_claims = {c.claim_id: c for c in new.claims}
        new_pairs = {
            (new_claims[link.claim_id].normalized_assertion, link.authority_ref, link.use)
            for link in new.basis_links
        }
        assert new_pairs == old_pairs
        for claim in new.claims:
            assert claim.normalized_assertion == blocks[claim.block_id].text
        for link in new.basis_links:
            claim = new_claims[link.claim_id]
            assert link.proposition == compact_proposition(claim)
            assert claim.block_text_digest in link.proposition
            assert len(link.proposition) < 400
        validate_fallback_section(new, bundle, v2_compilation)
    check_report_coverage(compact, bundle, fallback_version="p8-fallback-v2")
    check_report_coverage(legacy, bundle, fallback_version="p8-fallback-v1")
    # The measured amplification (one identical record per remaining obligation)
    # must actually occur in this fixture and be coalesced.
    assert coalesced > 0


def test_fallback_versions_never_validate_each_other(batch_case):
    from novelty_harness.reporting.fallback import validate_fallback_section
    from novelty_harness.reporting.obligations import check_report_coverage

    bundle, v1_compilation = begin(batch_case, "p8-fallback-v1")
    _, v2_compilation = begin(batch_case, "p8-fallback-v2")
    legacy = render(bundle, v1_compilation)
    compact = render(bundle, v2_compilation)
    question = next(
        i for i, (old, new) in enumerate(zip(legacy, compact, strict=True)) if old != new
    )
    with pytest.raises(ReportProposalError):
        validate_fallback_section(legacy[question], bundle, v2_compilation)
    with pytest.raises(ReportProposalError):
        validate_fallback_section(compact[question], bundle, v1_compilation)
    with pytest.raises(ReportProposalError):
        check_report_coverage(compact, bundle, fallback_version="p8-fallback-v1")
    with pytest.raises(ReportProposalError):
        check_report_coverage(legacy, bundle, fallback_version="p8-fallback-v2")


def test_v2_label_does_not_authorize_a_changed_proposition(batch_case):
    from novelty_harness.reporting.fallback import validate_fallback_section

    bundle, compilation = begin(batch_case, "p8-fallback-v2")
    section = render(bundle, compilation)[3]
    changed = section.model_copy(
        update={
            "basis_links": (
                section.basis_links[0].model_copy(update={"proposition": "Definitely novel"}),
                *section.basis_links[1:],
            )
        }
    )
    with pytest.raises(ReportProposalError):
        validate_fallback_section(changed, bundle, compilation)


def test_v2_compiles_accepts_reloads_and_exports_smaller_than_v1(batch_case):
    from novelty_harness.application.phase8 import compile_assessment_report
    from novelty_harness.reporting.rendering import render_compiled_report

    repository, data, database = batch_case
    frozen = data["frozen"]
    reports = {}
    for policy in ("p8-fallback-v1", "p8-fallback-v2"):
        reports[policy] = asyncio.run(
            compile_assessment_report(
                frozen.assessment_id,
                adjudication_id=frozen.adjudication_id,
                repository=repository,
                options=ReportOptions(),
                bundle_version="p8-bundle-v3",
                fallback_version=policy,
                attempt_token="compile-" + policy,
            )
        )
    legacy, compact = reports["p8-fallback-v1"], reports["p8-fallback-v2"]
    assert legacy.report_id != compact.report_id
    assert "p8-fallback-v1" in legacy.approved_versions
    assert "p8-fallback-v1" not in compact.approved_versions
    assert "p8-fallback-v2" in compact.approved_versions
    assert compact.ir.target_findings == legacy.ir.target_findings == frozen.target_findings
    assert compact.ir.overall_finding == legacy.ir.overall_finding == frozen.overall_finding
    assert [s.question_id for s in compact.ir.sections] == list(range(1, 10))
    assert len(compact.model_dump_json()) < len(legacy.model_dump_json())
    before = database.read_bytes()
    reopened = SqlAlchemyEvidenceGraphRepository(database, read_only=True)
    try:
        for policy, report in reports.items():
            replay = reopened.load_compiled_report(frozen.assessment_id, report_id=report.report_id)
            assert replay == report, policy
            rendered = render_compiled_report(replay)
            assert rendered.json and rendered.yaml and rendered.markdown
    finally:
        reopened.close()
    assert database.read_bytes() == before


def test_registry_helper_rejects_v2_outside_v3():
    from novelty_harness.reporting.execution import deterministic_registry

    assert deterministic_registry("p8-bundle-v2", "p8-fallback-v1") == DETERMINISTIC_VERSIONS
    for bundle_policy in ("p8-bundle-v1", "p8-bundle-v2"):
        with pytest.raises(ValueError):
            deterministic_registry(bundle_policy, "p8-fallback-v2")


@pytest.mark.parametrize("stored", ["p8-fallback-v1", "mixed"])
def test_report_store_rejects_fallback_record_version_differing_from_registry(batch_case, stored):
    from novelty_harness.application.phase8_sections import record_section_artifact
    from novelty_harness.reporting.artifacts import ReportArtifactKind
    from novelty_harness.reporting.fallback import FallbackRecord
    from novelty_harness.reporting.repository import ReportAuthorityError

    repository, _, _ = batch_case
    bundle, compilation = begin(batch_case, "p8-fallback-v2")
    section = render(bundle, compilation)[0]
    document_version = "p8-fallback-v1"
    method = "p8-fallback-v1" if stored == "p8-fallback-v1" else "p8-fallback-v2"
    with pytest.raises((ReportAuthorityError, ReportProposalError, ValueError)):
        record_section_artifact(
            compilation,
            repository,
            ReportArtifactKind.FALLBACK,
            FallbackRecord(
                scope=compilation.scope,
                compilation_id=compilation.compilation_id,
                question_id=1,
                bundle_digest=bundle.bundle_digest,
                section=section,
                method_version=document_version,
            ),
            method,
        )
        repository.load_report_artifacts(compilation.compilation_id)
