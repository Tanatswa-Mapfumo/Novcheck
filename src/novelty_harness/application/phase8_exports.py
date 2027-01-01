"""Derived exports only after repository-authoritative report loading."""

import logging
from pathlib import Path

from pydantic import JsonValue

from novelty_harness.domain.enums import AssessmentStage, TraceStatus
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.reporting.background_notice import BackgroundNotice
from novelty_harness.reporting.direct_match_notice import DirectMatchNotice
from novelty_harness.reporting.element_chart import ElementChartNotice
from novelty_harness.reporting.ir import CompiledAssessmentReport
from novelty_harness.reporting.reader import (
    ReusedFirstPassNotice,
    ReviewFailureNotice,
    render_reader_report,
    validate_reader_renditions,
)
from novelty_harness.reporting.rendering import (
    ReportRenditions,
    render_compiled_report,
    with_review_failure,
)
from novelty_harness.reporting.repository import ReportRepository
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.runtime.tracing.models import TraceEvent
from novelty_harness.runtime.tracing.sinks import TraceSink


class Phase8ReportingError(RuntimeError):
    """An operational report failure after upstream adjudication is frozen."""


def export_compiled_report(
    assessment_id: AssessmentId,
    *,
    report_id: str,
    repository: ReportRepository,
    artifact_writer: RunArtifactWriter,
    trace_sink: TraceSink | None = None,
    review_failure: ReviewFailureNotice | None = None,
) -> tuple[Path, Path, Path]:
    report = repository.load_compiled_report(assessment_id, report_id=report_id)
    renditions: ReportRenditions | None = None
    directory = f"reports/{report.report_id}"
    paths: list[Path] = []
    completed: list[JsonValue] = []
    try:
        renditions = render_compiled_report(report)
        if review_failure is not None:
            # ADR-062: the full report states the failed search-plan review too.
            renditions = with_review_failure(report, renditions, review_failure)
        for format_name, filename, content in (
            ("json", "report.json", renditions.json),
            ("yaml", "report.yaml", renditions.yaml),
            ("markdown", "report.md", renditions.markdown),
        ):
            paths.append(
                artifact_writer.write_text(assessment_id, f"{directory}/{filename}", content)
            )
            completed.append(format_name)
    except Exception:
        if trace_sink is not None:
            _trace_export(report, renditions, completed, trace_sink, failed=True)
        raise
    if trace_sink is not None:
        _trace_export(report, renditions, completed, trace_sink, failed=False)
    return paths[0], paths[1], paths[2]


def export_reader_report(
    assessment_id: AssessmentId,
    *,
    report_id: str,
    repository: ReportRepository,
    artifact_writer: RunArtifactWriter,
    idea_text: str | None = None,
    sources_per_unit: int | None = None,
    review_failure: ReviewFailureNotice | None = None,
    reused_first_passes: ReusedFirstPassNotice | None = None,
    direct_matches: DirectMatchNotice | None = None,
    background: BackgroundNotice | None = None,
    element_chart: ElementChartNotice | None = None,
) -> tuple[Path, Path]:
    """ADR-051: write the reader report and evidence appendix beside the full exports.

    Both files are re-derived from the repository-authoritative report and checked
    against a deterministic re-render; they never replace or alter report.md/json/yaml.
    """
    report = repository.load_compiled_report(assessment_id, report_id=report_id)
    renditions = render_reader_report(
        report,
        idea_text=idea_text,
        sources_per_unit=sources_per_unit,
        review_failure=review_failure,
        reused_first_passes=reused_first_passes,
        direct_matches=direct_matches,
        background=background,
        element_chart=element_chart,
    )
    validate_reader_renditions(
        report,
        renditions,
        idea_text=idea_text,
        sources_per_unit=sources_per_unit,
        review_failure=review_failure,
        reused_first_passes=reused_first_passes,
        direct_matches=direct_matches,
        background=background,
        element_chart=element_chart,
    )
    directory = f"reports/{report.report_id}"
    summary = artifact_writer.write_text(
        assessment_id, f"{directory}/summary.md", renditions.summary
    )
    evidence = artifact_writer.write_text(
        assessment_id, f"{directory}/evidence.md", renditions.evidence
    )
    return summary, evidence


def _trace_export(
    report: CompiledAssessmentReport,
    renditions: ReportRenditions | None,
    completed: list[JsonValue],
    sink: TraceSink,
    *,
    failed: bool,
) -> None:
    # Export/trace delivery never certifies authority or changes report identity.
    reason = "REPORT_EXPORT_FAILED" if failed else "REPORT_EXPORT_COMPLETE"
    digests: list[JsonValue] | None = (
        [renditions.json_digest, renditions.yaml_digest, renditions.markdown_digest]
        if renditions is not None
        else None
    )
    event = TraceEvent(
        event_id="trace_"
        + canonical_hash(
            {
                "projection": "p8-export-trace-v1",
                "report_id": report.report_id,
                "reason": reason,
                "completed_formats": completed,
                "digests": digests,
            }
        ),
        assessment_id=report.scope.assessment_id,
        occurred_at=report.accepted_at,
        stage=AssessmentStage.REPORTED,
        component="phase8.exports",
        status=TraceStatus.FAILURE if failed else TraceStatus.SUCCESS,
        reason_code=reason,
        data={
            "report_id": report.report_id,
            "compilation_id": report.compilation_id,
            "adjudication_id": report.scope.adjudication_id,
            "assessment_context_id": report.scope.assessment_context_id,
            "phase6_snapshot_id": report.scope.phase6_snapshot_id,
            "renderer_version": renditions.renderer_version if renditions is not None else None,
            "completed_formats": list(completed),
            "rendition_digests": digests,
            "failure_stage": ("RENDERING" if renditions is None else "WRITE") if failed else None,
        },
    )
    try:
        sink.emit(event)
    except Exception:
        logging.getLogger(__name__).warning(
            "Report export trace delivery failed; retry export_compiled_report",
            extra={"report_id": report.report_id, "failed_event_id": event.event_id},
        )
