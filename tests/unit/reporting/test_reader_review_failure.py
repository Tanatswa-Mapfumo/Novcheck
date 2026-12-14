"""ADR-062: the reader report states a failed search-plan review plainly."""

import pytest

from novelty_harness.reporting import reader
from novelty_harness.reporting.models import ReportProposalError
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

NOTICE = reader.ReviewFailureNotice(
    plan_hash="a" * 64,
    final_review_id="review_final",
    permission_id="owner-run-11",
    open_material_issues=(
        reader.ReviewFailureIssue(
            issue_id="i_terms",
            category="TERMINOLOGY_GAP",
            explanation="Historical synonyms are missing",
        ),
        reader.ReviewFailureIssue(
            issue_id="i_family",
            category="FAMILY_OMISSION",
            explanation="Patent sources are not searched",
        ),
    ),
    unlisted_material_count=1,
)


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def _with_unreviewed_limit(report):
    findings = list(report.ir.target_findings)
    findings[0] = findings[0].model_copy(update={"limiting_factors": ("research_plan_unreviewed",)})
    return report.model_copy(
        update={"ir": report.ir.model_copy(update={"target_findings": tuple(findings)})}
    )


def test_absent_notice_leaves_the_reader_bytes_unchanged(report_shape):
    default = reader.render_reader_report(report_shape, idea_text="A recorded idea.")
    unset = reader.render_reader_report(
        report_shape, idea_text="A recorded idea.", review_failure=None
    )
    assert unset == default
    assert "failed its review" not in default.summary
    assert "## F." not in default.evidence


def test_summary_says_the_plan_failed_lists_material_issues_and_the_permission(report_shape):
    renditions = reader.render_reader_report(
        report_shape, idea_text="A recorded idea.", review_failure=NOTICE
    )
    summary = renditions.summary
    # F5: the statement opens the report, before the idea and "Checked against".
    lines = summary.splitlines()
    assert lines[0] == "# Novelty report"
    assert lines[2].startswith("**The search plan failed its review.**")
    assert summary.index("failed its review") < summary.index("> A recorded idea.")
    assert summary.index("failed its review") < summary.index("Checked against")
    head = summary.split("## The answer")[0]
    assert "**The search plan failed its review.**" in head
    assert "3 material problems" in head
    assert "owner gave permission for this run (permission owner-run-11)" in head
    assert "no result here can be a strong finding that the idea is new" in head
    assert "- Historical synonyms are missing (TERMINOLOGY\\_GAP, i\\_terms) [F1]" in head
    assert "- Patent sources are not searched (FAMILY\\_OMISSION, i\\_family) [F2]" in head
    assert "- 1 further material problem the reviewer counted but did not list. [F]" in head
    evidence = renditions.evidence
    assert "## F. Search plan review failure" in evidence
    assert "- F1. i\\_terms (TERMINOLOGY\\_GAP): Historical synonyms are missing" in evidence
    assert "- Plan sha256: " + "a" * 64 in evidence
    assert "- Permission: owner-run-11" in evidence
    reader.validate_reader_renditions(
        report_shape, renditions, idea_text="A recorded idea.", review_failure=NOTICE
    )
    with pytest.raises(ReportProposalError):
        reader.validate_reader_renditions(report_shape, renditions, idea_text="A recorded idea.")


def test_unreviewed_limit_reads_as_a_failed_review_only_with_the_notice(report_shape):
    changed = _with_unreviewed_limit(report_shape)
    plain = reader.render_reader_report(changed)
    assert "The search plan was not reviewed" in plain.summary
    failed = reader.render_reader_report(changed, review_failure=NOTICE)
    assert "The search plan was not reviewed" not in failed.summary
    assert "The search plan was not reviewed" not in failed.evidence
    assert reader.FAILED_REVIEW_WORDS.rstrip(".") in failed.summary
    assert reader.FAILED_REVIEW_WORDS in failed.evidence


def test_recorded_issue_text_stays_inert(report_shape):
    hostile = reader.ReviewFailureNotice(
        plan_hash="b" * 64,
        final_review_id="review_final",
        permission_id="owner-run-11",
        open_material_issues=(
            reader.ReviewFailureIssue(
                issue_id="i_x",
                category="TERMINOLOGY_GAP",
                explanation="[click](http://x) <b>bold</b>\n# heading",
            ),
        ),
    )
    summary = reader.render_reader_report(report_shape, review_failure=hostile).summary
    assert "[click](" not in summary
    assert "<b>" not in summary
    assert "\n# heading" not in summary
