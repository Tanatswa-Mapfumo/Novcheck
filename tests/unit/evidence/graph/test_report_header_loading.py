"""Actual row/header decoding; controlled closure calls confer no native authority."""

from dataclasses import asdict
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from novelty_harness.evidence.graph import report_store, report_validation
from novelty_harness.evidence.graph.report_document import document_manifest, encode_document
from novelty_harness.evidence.graph.report_models import (
    CompiledReportChunkRow,
    CompiledReportRow,
    ReportDependencyRow,
)
from novelty_harness.reporting.artifacts import ReportAttemptState
from novelty_harness.reporting.ir import report_id
from novelty_harness.reporting.repository import ReportAuthorityError
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from tests.unit.reporting.test_contracts import _compilation
from tests.unit.reporting.test_rendering_digest import shape_report


@pytest.fixture(params=[False, True], ids=["inline", "segmented"])
def stored_header(tmp_path, request, monkeypatch):
    compilation = _compilation()
    report = shape_report()
    report = report.model_copy(update={"report_id": report_id(report)})
    document = canonical_json(report)
    segmented = request.param
    engine = create_engine(f"sqlite:///{tmp_path / 'headers.sqlite'}")
    for model in (CompiledReportRow, CompiledReportChunkRow, ReportDependencyRow):
        model.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(
            CompiledReportRow.__table__.insert().values(
                report_id=report.report_id,
                compilation_id=report.compilation_id,
                assessment_id=report.scope.assessment_id,
                adjudication_id=report.scope.adjudication_id,
                context_id=report.scope.assessment_context_id,
                snapshot_id=report.scope.phase6_snapshot_id,
                bundle_digest=report.ir.bundle_digest,
                ir_digest=canonical_hash(report.ir),
                accepted_at=report.accepted_at.isoformat(),
                document_json=(
                    canonical_json(document_manifest(report.report_id, document))
                    if segmented
                    else document
                ),
            )
        )
        if segmented:
            for chunk in encode_document(report.report_id, document):
                connection.execute(
                    CompiledReportChunkRow.__table__.insert().values(**asdict(chunk))
                )
    monkeypatch.setattr(report_store, "load_report_compilation_in_session", lambda *_: compilation)
    try:
        yield engine, compilation, report
    finally:
        engine.dispose()


def test_load_avoids_duplicate_initial_decode_but_keeps_fresh_artifact_header(
    stored_header, monkeypatch
):
    engine, compilation, report = stored_header
    decodes, closure_inputs = [], []
    original = report_store._load_report_document

    def observe_decode(*args):
        decoded = original(*args)
        decodes.append(decoded[0])
        return decoded

    def controlled_closure(session, _loader, locator, proposed):
        # The real native closure remains a separately required proof. Retain
        # its later header-read boundary here rather than asserting one decode
        # globally or masking the artifact loader's fresh header validation.
        assert locator == compilation.compilation_id
        assert report_store._accepted_header_id(session, compilation) == report.report_id
        closure_inputs.append(proposed)
        return proposed, SimpleNamespace(next_state=ReportAttemptState.ACCEPTED)

    monkeypatch.setattr(report_store, "_load_report_document", observe_decode)
    monkeypatch.setattr(
        report_validation, "validate_compiled_report_in_session", controlled_closure
    )
    with Session(engine) as session:
        session.execute(text("BEGIN"))
        loaded = report_store.load_compiled_report_in_session(
            session, None, report.scope.assessment_id, report_id=report.report_id
        )
    assert loaded == report
    assert len(decodes) == 2, (
        "initial header acquisition must decode once, then artifact header once"
    )
    assert closure_inputs == [report]
    assert closure_inputs[0] is decodes[0]
    assert decodes[0] is not decodes[1]
    assert canonical_json(loaded) == canonical_json(report)


@pytest.mark.parametrize(
    "column",
    ["bundle_digest", "ir_digest", "context_id", "snapshot_id", "adjudication_id", "accepted_at"],
)
def test_corrupt_header_rejects_before_controlled_closure(stored_header, monkeypatch, column):
    engine, _, report = stored_header
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE compiled_reports SET {column}='corrupt'"))
    calls = []
    monkeypatch.setattr(
        report_validation, "validate_compiled_report_in_session", lambda *_: calls.append("closure")
    )
    with Session(engine) as session, pytest.raises(ReportAuthorityError, match="header columns"):
        session.execute(text("BEGIN"))
        report_store.load_compiled_report_in_session(
            session, None, report.scope.assessment_id, report_id=report.report_id
        )
    assert calls == []


def test_missing_compilation_header_retains_locator_rejection(stored_header, monkeypatch):
    engine, compilation, report = stored_header
    foreign = compilation.model_copy(update={"compilation_id": "foreign-compilation"})
    monkeypatch.setattr(report_store, "load_report_compilation_in_session", lambda *_: foreign)
    with (
        Session(engine) as session,
        pytest.raises(ReportAuthorityError, match="immutable manifest"),
    ):
        session.execute(text("BEGIN"))
        report_store.load_compiled_report_in_session(
            session, None, report.scope.assessment_id, report_id=report.report_id
        )


def test_foreign_assessment_cannot_acquire_the_stored_header(stored_header):
    engine, _, report = stored_header
    with (
        Session(engine) as session,
        pytest.raises(ReportAuthorityError, match="another assessment"),
    ):
        session.execute(text("BEGIN"))
        report_store.load_compiled_report_in_session(
            session, None, "asm_foreign", report_id=report.report_id
        )


def test_header_id_wrapper_retains_string_and_missing_result(stored_header):
    engine, compilation, report = stored_header
    with Session(engine) as session:
        session.execute(text("BEGIN"))
        assert report_store._accepted_header_id(session, compilation) == report.report_id
        foreign = compilation.model_copy(update={"compilation_id": "missing-compilation"})
        assert report_store._accepted_header_id(session, foreign) is None


@pytest.mark.parametrize("document", ["{}", ' {"invalid":true}'])
def test_malformed_header_document_never_reaches_closure(stored_header, monkeypatch, document):
    engine, _, report = stored_header
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM compiled_report_document_chunks WHERE report_id=:id"),
            {"id": report.report_id},
        )
        connection.execute(
            text("UPDATE compiled_reports SET document_json=:document"), {"document": document}
        )
    calls = []
    monkeypatch.setattr(
        report_validation, "validate_compiled_report_in_session", lambda *_: calls.append("closure")
    )
    with pytest.raises(ReportAuthorityError, match="authoritative validation"):
        report_store.load_compiled_report(
            engine, None, report.scope.assessment_id, report_id=report.report_id
        )
    assert calls == []


def test_noncanonical_valid_document_is_still_rejected(stored_header):
    engine, _, report = stored_header
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM compiled_report_document_chunks"))
        connection.execute(
            text("UPDATE compiled_reports SET document_json=:document"),
            {"document": " " + canonical_json(report)},
        )
    with pytest.raises(ReportAuthorityError, match="authoritative validation"):
        report_store.load_compiled_report(
            engine, None, report.scope.assessment_id, report_id=report.report_id
        )


def test_valid_compilation_header_does_not_authorize_a_different_locator(stored_header):
    engine, _, report = stored_header
    foreign = report.model_copy(update={"compilation_id": "foreign-compilation"})
    foreign = foreign.model_copy(update={"report_id": report_id(foreign)})
    # Controlled compilation lookup deliberately returns the original record;
    # both real header rows remain independently parseable and identity-correct.
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO compiled_reports SELECT :report, :compilation, assessment_id, "
                "adjudication_id, context_id, snapshot_id, bundle_digest, ir_digest, "
                ":document, accepted_at FROM compiled_reports WHERE report_id=:original"
            ),
            {
                "report": foreign.report_id,
                "compilation": foreign.compilation_id,
                "document": canonical_json(foreign),
                "original": report.report_id,
            },
        )
    with pytest.raises(ReportAuthorityError, match="immutable manifest"):
        report_store.load_compiled_report(
            engine, None, report.scope.assessment_id, report_id=foreign.report_id
        )
