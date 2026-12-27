"""Actual recorded reference alpha through native acceptance; no authority substitutes."""

import asyncio
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.adjudication.batch_frozen import FrozenAdjudicationV2
from novelty_harness.application.evidence_phase5 import GRAPH_REF
from novelty_harness.application.phase8_exports import export_compiled_report
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.bundle import ReportInputBundleV3
from novelty_harness.reporting.reader import render_reader_report, validate_reader_renditions
from novelty_harness.reporting.repository import ReportAuthorityError
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.web.assessment import run_live_assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.reference_alpha_transport import COMPARATIVE, QUALIFIER, ReferenceHTTPRecording


@pytest.fixture(scope="module")
def reference_workflow(tmp_path_factory):
    directory = tmp_path_factory.mktemp("reference-alpha")
    recording = ReferenceHTTPRecording()
    original = httpx.AsyncClient

    def clients(**kwargs):
        return original(transport=httpx.MockTransport(recording), **kwargs)

    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only-key",
            "password": "recorded-only-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "model": "deepseek-v4-pro",
            "max_model_calls": 33,
            "max_report_calls": 0,
            "max_output_tokens": 32768,
        }
    )
    request = AssessmentRequest(
        idea_id="idea_reference_alpha", input_text=recording.input_text, as_of=date(2026, 11, 29)
    )
    progress = []
    progress_log_errors = []

    def checkpoint(label):
        record = {"checkpoint": label, "elapsed_seconds": time.monotonic() - started}
        try:
            with (directory / "reference-workflow-progress.jsonl").open("a") as stream:
                stream.write(json.dumps(record) + "\n")
        except OSError as error:
            # Diagnostic delivery must not replace the actual assessment outcome.
            progress_log_errors.append(type(error).__name__)

    def observe(stage):
        progress.append(stage)
        checkpoint("progress: " + stage)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", clients)
        started = time.monotonic()
        checkpoint("run_live_assessment.start")
        try:
            result = asyncio.run(
                run_live_assessment(
                    request, settings=settings, data_dir=directory, progress=observe
                )
            )
        finally:
            checkpoint("run_live_assessment.exit")
        elapsed = time.monotonic() - started
    assert elapsed <= settings.deadline_seconds
    checkpoint("run_live_assessment.returned_within_deadline")
    yield SimpleNamespace(
        directory=directory,
        recording=recording,
        result=result,
        elapsed=elapsed,
        request=request,
        checkpoint=checkpoint,
        progress_log_errors=progress_log_errors,
    )


def open_repository(workflow):
    return SqlAlchemyEvidenceGraphRepository(
        workflow.directory / "runs" / workflow.result.assessment_id / GRAPH_REF,
        read_only=True,
    )


def test_reference_workflow_request_bodies_name_intake_v2(reference_workflow):
    # ADR-071: the strict recording answers only v2; this pins that v2 was actually sent.
    assert reference_workflow.recording.intake_versions == [
        ("normalize_idea", "normalization-v2"),
        ("assess_sufficiency", "sufficiency-v2"),
    ]


def test_verified_context_binding_survives_research_and_sealed_case(reference_workflow):
    world = reference_workflow
    world.checkpoint("context_binding.start")
    planning = next(
        o["blocks"] for o in world.recording.model_observations if o["task"] == "plan_research"
    )
    assert QUALIFIER in planning["idea"]["constraints"]
    assert any(f["concept"] == COMPARATIVE for m in planning["mcus"] for f in m["features"])
    assert planning["combinations"]
    repository = open_repository(world)
    try:
        accepted = repository.load_compiled_report(
            world.result.assessment_id, report_id=world.result.report_id
        )
        bundle = repository.load_report_input_bundle(
            world.result.assessment_id,
            adjudication_id=accepted.scope.adjudication_id,
            bundle_version="p8-bundle-v3",
        )
        assert isinstance(bundle, ReportInputBundleV3)
        assert bundle.cited_passages
        assert all(p.passage.access_state.value == "ABSTRACT_ONLY" for p in bundle.cited_passages)
        packet = next(
            o["blocks"]["case_packet"]
            for o in world.recording.model_observations
            if o["task"] == "phase7_batch_prosecution"
        )
        # ADR-065: the reference profile sends the compact display, a text block that
        # shows every packet value once (its fidelity tests are in
        # tests/unit/adjudication/test_compact_display_fidelity.py).
        assert isinstance(packet, str) and packet.startswith("SCOPE ")
        assert "TARGET INDEX" in packet
        assert json.dumps(QUALIFIER)[1:-1] in packet
        assert json.dumps(COMPARATIVE)[1:-1] in packet
        assert "(COMBINATION)" in packet
        assert QUALIFIER in bundle.cir.constraints
        assert any(
            f.concept == COMPARATIVE for m in bundle.graph_or_version.mcus for f in m.features
        )
    finally:
        repository.close()
    world.checkpoint("context_binding.complete")


def test_recorded_reference_batch_workflow_freezes_accepts_reloads_exports(reference_workflow):
    world = reference_workflow
    world.checkpoint("accepted_reload_and_exports.start")
    recording = world.recording
    # ADR-051: the reference profile adds the reader report and evidence appendix.
    assert set(world.result.outputs) == {"json", "yaml", "md", "summary.md", "evidence.md"}
    assert all(p.is_file() and p.stat().st_size for p in world.result.outputs.values())
    repository = open_repository(world)
    try:
        accepted = repository.load_compiled_report(
            world.result.assessment_id, report_id=world.result.report_id
        )
        frozen = repository.load_frozen_adjudication(
            world.result.assessment_id, adjudication_id=accepted.scope.adjudication_id
        )
        assert isinstance(frozen, FrozenAdjudicationV2)
        assert tuple(s.question_id for s in accepted.ir.sections) == tuple(range(1, 10))
        assert all(
            b.origin == "DETERMINISTIC_FALLBACK" for s in accepted.ir.sections for b in s.blocks
        )
        assert not accepted.execution_refs
        assert accepted.ir.value_availability and accepted.ir.uncertainty_summary
        assert accepted.ir.citation_registry.citations
        exported = json.loads(world.result.outputs["json"].read_text())
        assert exported["report_id"] == accepted.report_id
        assert exported["ir"]["target_findings"] == [
            f.model_dump(mode="json") for f in frozen.target_findings
        ]
        assert QUALIFIER in world.result.outputs["md"].read_text().replace("\\.", ".")
        summary = world.result.outputs["summary.md"].read_text()
        evidence = world.result.outputs["evidence.md"].read_text()
        validate_reader_renditions(
            accepted,
            render_reader_report(accepted, idea_text=world.request.input_text),
            idea_text=world.request.input_text,
        )
        assert summary == render_reader_report(accepted, idea_text=world.request.input_text).summary
        assert len(summary.encode()) < 50_000 and len(evidence.encode()) < 1_000_000
    finally:
        repository.close()
    assert recording.tasks.count("phase7_batch_prosecution") == 1
    assert recording.tasks.count("phase7_batch_defense") == 1
    assert recording.tasks.count("phase7_rebuttal") >= 2
    judges = [
        o["blocks"]["blinded_arguments"]
        for o in recording.model_observations
        if o["task"] == "phase7_judge"
    ]
    assert len(judges) >= 2
    assert {tuple(a["label"] for a in row) for row in judges} >= {("A", "B"), ("B", "A")}
    assert all(not task.startswith("phase8") for task in recording.tasks)
    assert any("api.openalex.org" in url for url in recording.requests)
    assert any("api.crossref.org" in url for url in recording.requests)
    reservations = [
        json.loads(line)
        for line in (world.directory / "model-attempts.jsonl").read_text().splitlines()
    ]
    assert len(reservations) == len(recording.tasks) <= 33
    assert [r["attempt"] for r in reservations] == list(range(1, len(reservations) + 1))
    identified = [r for r in reservations if "invocation_id" in r]
    assert len(identified) == 2 and len({r["invocation_id"] for r in identified}) == 2
    plans = [
        json.loads(p.read_text())
        for p in (world.directory / "execution-budget-plans").glob("*.json")
    ]
    assert any(p["pending"]["current_stage"] == "BEFORE_RESEARCH" for p in plans)
    assert any(p["pending"]["current_stage"] == "BEFORE_PHASE7" for p in plans)
    assert any(p["pending"]["current_stage"] == "BEFORE_MANDATORY_WORK" for p in plans)
    assert all(p["snapshot"]["journal_id"] == plans[0]["snapshot"]["journal_id"] for p in plans)
    receipt = {
        "state": "RECORDED_NATIVE_WORKFLOW_PASS_NOT_LIVE",
        "operation_elapsed_seconds": world.elapsed,
        "actual_model_reservations": len(reservations),
        "identified_role_attempts": len(identified),
        "requests": [
            {k: v for k, v in o.items() if k != "blocks"} for o in recording.model_observations
        ],
        "outputs": {
            name: {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for name, p in world.result.outputs.items()
        },
        "provider_capacity": "UNQUALIFIED",
        "paid_readiness": "OPEN",
        "progress_log_errors": list(world.progress_log_errors),
    }
    (world.directory / "reference-workflow-measurements.json").write_text(
        json.dumps(receipt, indent=2)
    )
    world.checkpoint("accepted_reload_and_exports.complete")


def test_reference_report_revocation_blocks_further_exports(reference_workflow, tmp_path):
    world = reference_workflow
    world.checkpoint("revocation.start")
    original = world.directory / "runs" / world.result.assessment_id / GRAPH_REF
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    copied = tmp_path / "revoked.db"
    with closing(sqlite3.connect(original.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(copied)) as destination:
            source.backup(destination)
    repository = SqlAlchemyEvidenceGraphRepository(copied)
    try:
        accepted = repository.load_compiled_report(
            world.result.assessment_id, report_id=world.result.report_id
        )
        bundle = repository.load_report_input_bundle(
            world.result.assessment_id,
            adjudication_id=accepted.scope.adjudication_id,
            bundle_version="p8-bundle-v3",
        )
        edge_id = bundle.authorized_relations[0].edge.edge_id
        with closing(sqlite3.connect(copied)) as connection:
            connection.execute(
                "DELETE FROM phase6_graph_edge_memberships WHERE edge_id=?", (edge_id,)
            )
            connection.commit()
        with pytest.raises(ReportAuthorityError):
            repository.load_compiled_report(
                world.result.assessment_id, report_id=world.result.report_id
            )
        destination = tmp_path / "denied-exports"
        with pytest.raises(ReportAuthorityError):
            export_compiled_report(
                world.result.assessment_id,
                report_id=world.result.report_id,
                repository=repository,
                artifact_writer=RunArtifactWriter(destination),
            )
        assert not list(destination.rglob("report.*"))
    finally:
        repository.close()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before
    world.checkpoint("revocation.complete")
