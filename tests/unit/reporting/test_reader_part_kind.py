"""ADR-071 (Proposed): the reader says which part kinds the description leaves open."""

import asyncio
from datetime import date

import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.intake.normalization import FaithfulIdeaNormalizer
from novelty_harness.reporting import reader
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM, normalization_draft
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

REFERENCE = (
    "Sensor controls relay. Timer controls lamp. Sensor enables Timer. Only indoors. "
    "The relay controller uses less energy than a fixed timer."
)
LINE = "- The kind of sensor is not stated. The findings depend on which kind is meant. [U]"


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


@pytest.fixture(scope="module")
def stub_unknown() -> str:
    """The unknown exactly as a stubbed v2 normalization answer records it."""
    answer = normalization_draft(
        prompt_version="normalization-v2",
        explicit_unknowns=["The kind of sensor is not stated."],
    )
    normalizer = FaithfulIdeaNormalizer(
        SemanticRunner(RecordedLLM({"normalize_idea": answer})), intake_prompts="intake-v2"
    )
    result = asyncio.run(
        normalizer.normalize_result(
            AssessmentRequest(idea_id="idea_reader", input_text=REFERENCE, as_of=date(2026, 11, 29))
        )
    )
    return result.cir.unknowns[0]


def _with_part_kind(report, unknown: str, *, code: bool):
    ir = report.ir
    template = next(iter(ir.uncertainty_summary))
    item = template.model_copy(
        update={
            "upstream_kind": "INPUT_UNKNOWN",
            "state": "UNSPECIFIED",
            "reason": unknown,
            "uncertainty_id": "p8unc_part_kind_fixture",
        }
    )
    findings = list(ir.target_findings)
    if code:
        findings[0] = findings[0].model_copy(
            update={"limiting_factors": (*findings[0].limiting_factors, "unstated_part_kind")}
        )
    return report.model_copy(
        update={
            "ir": ir.model_copy(
                update={
                    "uncertainty_summary": (*ir.uncertainty_summary, item),
                    "target_findings": tuple(findings),
                }
            )
        }
    )


def test_reader_names_the_open_part_kind_and_that_findings_depend_on_it(report_shape, stub_unknown):
    shown = _with_part_kind(report_shape, stub_unknown, code=True)
    renditions = reader.render_reader_report(shown, idea_text=REFERENCE)
    summary = renditions.summary
    assert LINE in summary
    # Listed under what the description leaves open, right after that count.
    lines = summary.splitlines()
    index = lines.index(LINE)
    assert "the description leaves open" in lines[index - 1]
    assert reader.LIMITATION_WORDS["unstated_part_kind"] in summary + renditions.evidence
    reader.validate_reader_renditions(shown, renditions, idea_text=REFERENCE)


def test_reader_bytes_are_unchanged_without_the_v2_limitation(report_shape, stub_unknown):
    """A v1 run may hold the same sentence; without the v2 code it is only counted."""
    plain = _with_part_kind(report_shape, stub_unknown, code=False)
    summary = reader.render_reader_report(plain, idea_text=REFERENCE).summary
    assert "The findings depend on which kind is meant" not in summary
    assert "The kind of sensor is not stated." not in summary
