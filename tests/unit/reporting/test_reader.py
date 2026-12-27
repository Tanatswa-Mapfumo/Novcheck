"""ADR-051 reader report: short, inert, traceable, and never above the recorded ceiling."""

import re
from pathlib import Path

import pytest

from novelty_harness.adjudication.frozen import LanguagePermissionClass
from novelty_harness.domain.enums import EvidenceFamily, ValueMaturity, VerdictState
from novelty_harness.evidence.normalization.models import SourceAccessState
from novelty_harness.reporting import reader
from novelty_harness.reporting.models import ReportProposalError
from novelty_harness.research.coverage import CoverageState
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

ADJUDICATION = Path(__file__).parents[3] / "src" / "novelty_harness" / "adjudication"


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def _with_ir(report, **update):
    return report.model_copy(update={"ir": report.ir.model_copy(update=update)})


def _with_finding(report, index, **update):
    findings = list(report.ir.target_findings)
    findings[index] = findings[index].model_copy(update=update)
    return _with_ir(report, target_findings=tuple(findings))


def test_reader_report_is_deterministic_and_every_reference_resolves(report_shape):
    first = reader.render_reader_report(report_shape, idea_text="A recorded idea.")
    second = reader.render_reader_report(report_shape, idea_text="A recorded idea.")
    assert first == second
    assert first.renderer_version == "p8-render-reader-v1"
    reader.validate_reader_renditions(report_shape, first, idea_text="A recorded idea.")


def test_reader_report_answers_the_nine_questions_in_order_after_the_answer(report_shape):
    summary = reader.render_reader_report(report_shape).summary
    headings = re.findall(r"^## (.+)$", summary, re.M)
    assert headings[:2] == ["The answer", "Your idea, part by part"]
    assert [int(h.split(".")[0]) for h in headings[2:]] == list(range(1, 10))


def test_every_part_is_shown_with_its_own_verdict_and_no_internal_id(report_shape):
    summary = reader.render_reader_report(report_shape).summary
    body = summary.split("\n---\n")[0]
    for finding in report_shape.ir.target_findings:
        assert finding.target_id not in body
        assert finding.verdict.value not in body
        scope = finding.claim_scope.strip().rstrip(".")
        assert f'"{scope}": {reader.VERDICT_SHORT[finding.verdict].lower()}.' in body


def test_overall_mixed_result_is_never_flattened_into_one_answer(report_shape):
    mixed = _with_ir(
        report_shape,
        overall_finding=report_shape.ir.overall_finding.model_copy(
            update={"verdict": VerdictState.MIXED_CONTRIBUTION_SPECIFIC}
        ),
    )
    summary = reader.render_reader_report(mixed).summary
    assert "**Mixed.**" in summary and "no single answer for the whole idea" in summary


def test_wording_follows_each_recorded_permission_class_and_never_exceeds_it(report_shape):
    summary = reader.render_reader_report(report_shape).summary
    for wording in report_shape.ir.supported_and_qualified_wording:
        scope = '"' + wording.claim_scope.strip().rstrip(".") + '"'
        expected = reader.PERMISSION_WORDING[wording.language_class].format(
            scope=scope, as_of=report_shape.ir.as_of.isoformat()
        )
        assert f"- Say: {expected}" in summary
    unassessable = _with_finding(
        report_shape,
        0,
        verdict=VerdictState.UNASSESSABLE,
        language_permission=(LanguagePermissionClass.ABSTENTION,),
        decisive_phase6_ids=(),
    )
    text = reader.render_reader_report(unassessable).summary
    scope = unassessable.ir.target_findings[0].claim_scope.strip().rstrip(".")
    line = next(x for x in text.splitlines() if x.startswith(f'- "{scope}":'))
    assert "undecided" in line and "not new as described" not in line
    assert "not a sign that it is new or that it is not" in line


def test_unassessable_and_absence_are_not_reported_as_novelty_or_as_prior_art(report_shape):
    undecided = _with_ir(
        report_shape,
        target_findings=tuple(
            f.model_copy(
                update={
                    "verdict": VerdictState.UNASSESSABLE,
                    "language_permission": (LanguagePermissionClass.ABSTENTION,),
                    "decisive_phase6_ids": (),
                }
            )
            for f in report_shape.ir.target_findings
        ),
    )
    summary = reader.render_reader_report(undecided).summary
    assert "No part survived as a novelty candidate." in summary
    assert "Undecided, not ruled out:" in summary
    assert "That is not proof that none exists." in summary


def test_long_recorded_records_are_named_once_not_copied(report_shape):
    record = 'research_result: {"batches":[' + ",".join(['{"x":1}'] * 3000) + "]}"
    bloated = _with_ir(
        report_shape, report_limitations=(*report_shape.ir.report_limitations, record)
    )
    renditions = reader.render_reader_report(bloated)
    assert record not in renditions.evidence and record not in renditions.summary
    assert renditions.evidence.count("research\\_result: recorded record of") == 1
    assert f"{len(record):,} characters" in renditions.evidence
    reader.validate_reader_renditions(bloated, renditions)


def test_untrusted_recorded_text_stays_inert(report_shape):
    hostile = "[click](https://evil.example) <script>x</script> ![i](a) # h | `c`"
    changed = _with_finding(report_shape, 0, claim_scope=hostile)
    renditions = reader.render_reader_report(changed, idea_text=hostile)
    for text in (renditions.summary, renditions.evidence):
        assert "[click](" not in text and "<script>" not in text and "![i](" not in text
        assert "\\[click\\]" in text and "\\<script\\>" in text


def test_tampered_or_unresolvable_renditions_are_rejected(report_shape):
    renditions = reader.render_reader_report(report_shape)
    edited = renditions.__class__(
        **{**renditions.__dict__, "summary": renditions.summary + "\nNew claim. [E99]\n"}
    )
    with pytest.raises(ReportProposalError, match="re-render"):
        reader.validate_reader_renditions(report_shape, edited)


def test_unknown_limitation_codes_are_shown_verbatim_and_flagged(report_shape):
    changed = _with_finding(report_shape, 0, limiting_factors=("brand_new_code",))
    renditions = reader.render_reader_report(changed)
    assert "Other recorded limitation: brand\\_new\\_code." in renditions.evidence
    assert "1 other recorded limitation." in renditions.summary


def test_phrase_tables_cover_every_recorded_code():
    source = "\n".join(p.read_text() for p in ADJUDICATION.glob("*.py"))
    produced = set(re.findall(r'limits\.append\(\s*"([a-z0-9_]+)"', source))
    produced |= set(re.findall(r'\*gate\.limiting_factors, "([a-z0-9_]+)"', source))
    assert {"budget_stopped", "phase6_coverage_limited"} <= produced, "vocabulary scan is broken"
    assert produced <= set(reader.LIMITATION_WORDS)
    assert set(VerdictState) == set(reader.VERDICT_SHORT) == set(reader.VERDICT_SENTENCE)
    assert set(LanguagePermissionClass) == set(reader.PERMISSION_WORDING)
    assert set(EvidenceFamily) == set(reader.FAMILY_WORDS)
    assert set(ValueMaturity) == set(reader.MATURITY_WORDS)
    assert {s.value for s in CoverageState} == set(reader.COVERAGE_WORDS)
    assert {s.value for s in SourceAccessState} == set(reader.ACCESS_WORDS)


def test_reader_report_stays_within_two_pages_for_the_fixture(report_shape):
    summary = reader.render_reader_report(report_shape, idea_text="A recorded idea.").summary
    assert len(summary.encode()) < 50_000
    assert len(summary.split()) < 1_200


def test_reader_states_a_per_run_source_limit_and_default_bytes_are_unchanged(report_shape):
    """ADR-059: stated only when a per-run limit was applied; default bytes unchanged."""
    default = reader.render_reader_report(report_shape, idea_text="A recorded idea.")
    unset = reader.render_reader_report(
        report_shape, idea_text="A recorded idea.", sources_per_unit=None
    )
    assert unset == default
    assert "per unit" not in default.summary
    one = reader.render_reader_report(
        report_shape, idea_text="A recorded idea.", sources_per_unit=1
    )
    assert "- One source per unit was compared (a per-run limit; the default is 3). [U]" in (
        one.summary
    )
    assert one.evidence == default.evidence
    reader.validate_reader_renditions(
        report_shape, one, idea_text="A recorded idea.", sources_per_unit=1
    )
    with pytest.raises(ReportProposalError):
        reader.validate_reader_renditions(report_shape, one, idea_text="A recorded idea.")


@pytest.mark.parametrize("claim", ["judge_gate_c_claim_unproved", "judge_gate_d_claim_unproved"])
def test_an_unproved_judge_claim_is_the_summary_reason(report_shape, claim):
    """ADR-082: the claim is stated in the summary, not hidden behind a baseline code."""
    finding = report_shape.ir.target_findings[0]
    if finding.verdict == "NOT_NOVEL_AT_CLAIMED_LEVEL":
        pytest.skip("fixture's first part is decided by a decisive precedent")
    changed = _with_finding(report_shape, 0, limiting_factors=("reviewed_scope_only", claim))
    renditions = reader.render_reader_report(changed)
    reader.validate_reader_renditions(changed, renditions)
    words = reader.LIMITATION_WORDS[claim].rstrip(".")
    assert words in renditions.summary
    assert words in renditions.evidence
