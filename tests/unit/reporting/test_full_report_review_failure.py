"""ADR-062 F1: the full report (md/json/yaml) states a failed search-plan review too."""

import json

import pytest
import yaml

from novelty_harness.application.phase8_exports import export_compiled_report
from novelty_harness.reporting.rendering import render_compiled_report
from novelty_harness.reporting.review_failure_notice import ReviewFailureIssue, ReviewFailureNotice
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


NOTICE = ReviewFailureNotice(
    plan_hash="c" * 64,
    final_review_id="review_final",
    permission_id="owner-run-11",
    open_material_issues=(
        ReviewFailureIssue(
            issue_id="i_terms",
            category="TERMINOLOGY_GAP",
            explanation="Historical synonyms are missing",
        ),
    ),
)


class _Repository:
    def __init__(self, report):
        self.report = report

    def load_compiled_report(self, assessment_id, *, report_id):
        return self.report


def _export(tmp_path, report, notice):
    paths = export_compiled_report(
        report.scope.assessment_id,
        report_id=report.report_id,
        repository=_Repository(report),  # type: ignore[arg-type]
        artifact_writer=RunArtifactWriter(tmp_path),
        review_failure=notice,
    )
    return tuple(path.read_text(encoding="utf-8") for path in paths)


def test_without_a_notice_the_full_report_bytes_are_the_plain_rendering(tmp_path, report_shape):
    report = report_shape
    plain = render_compiled_report(report)
    assert _export(tmp_path, report, None) == (plain.json, plain.yaml, plain.markdown)


def test_full_report_states_the_failed_review_and_open_issues(tmp_path, report_shape):
    report = report_shape
    plain = render_compiled_report(report)
    json_text, yaml_text, markdown = _export(tmp_path, report, NOTICE)
    assert markdown.startswith("**The search plan failed its review.**")
    head = markdown[: len(markdown) - len(plain.markdown)]
    assert markdown.endswith(plain.markdown)
    assert "permission owner-run-11" in head
    assert "- Historical synonyms are missing (TERMINOLOGY\\_GAP, i\\_terms)" in head
    assert "[F" not in head
    for loaded in (json.loads(json_text), yaml.safe_load(yaml_text)):
        failure = loaded.pop("search_plan_review_failure")
        assert failure["failure_class"] == "SEARCH_PLAN_REVIEW_FAILURE"
        assert "failed its review" in failure["statement"]
        assert failure["permission_id"] == "owner-run-11"
        assert failure["plan_hash"] == "c" * 64
        assert failure["open_material_issues"] == [
            {
                "issue_id": "i_terms",
                "category": "TERMINOLOGY_GAP",
                "explanation": "Historical synonyms are missing",
            }
        ]
        assert loaded == json.loads(plain.json)
