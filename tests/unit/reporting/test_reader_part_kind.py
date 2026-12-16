"""ADR-071 (Proposed): the reader says which part kinds the description leaves open."""

import asyncio
from datetime import date

import pytest

from novelty_harness.adjudication.models import TargetRef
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


TIMER = "The kind of timer is not stated."


def _item(template, kind: str, reason: str, finding=None):
    update = {
        "upstream_kind": kind,
        "state": "UNSPECIFIED" if kind == "INPUT_UNKNOWN" else "UNRESOLVED",
        "reason": reason,
        "uncertainty_id": f"p8unc_part_kind_{kind}_{reason}",
    }
    if finding is not None:
        update["target"] = TargetRef(kind=finding.target_kind, id=finding.target_id)
    return template.model_copy(update=update)


def _with_part_kind(report, unknown: str, *, code: bool, other: str | None = None):
    """Finding 0 carries the code and its gate recorded ``unknown``.

    ``other`` is a second open kind recorded by finding 1's gate, whose finding does
    not carry the code; the reader must not attach any finding to it.
    """
    ir = report.ir
    template = next(iter(ir.uncertainty_summary))
    findings = list(ir.target_findings)
    items = [
        _item(template, "INPUT_UNKNOWN", unknown),
        _item(template, "GATE_LIMITATION", unknown, findings[0]),
    ]
    if other is not None:
        items += [
            _item(template, "INPUT_UNKNOWN", other),
            _item(template, "GATE_LIMITATION", other, findings[1]),
        ]
    if code:
        findings[0] = findings[0].model_copy(
            update={"limiting_factors": (*findings[0].limiting_factors, "unstated_part_kind")}
        )
    return report.model_copy(
        update={
            "ir": ir.model_copy(
                update={
                    "uncertainty_summary": (*ir.uncertainty_summary, *items),
                    "target_findings": tuple(findings),
                }
            )
        }
    )


def _line(report, sentence: str) -> str:
    scope = report.ir.target_findings[0].claim_scope.strip().rstrip(".")
    return f'- {sentence} The findings for "{scope}" depend on which kind is meant. [U]'


def test_reader_names_the_open_part_kind_and_the_parts_whose_findings_depend_on_it(
    report_shape, stub_unknown
):
    shown = _with_part_kind(report_shape, stub_unknown, code=True)
    renditions = reader.render_reader_report(shown, idea_text=REFERENCE)
    summary = renditions.summary
    line = _line(shown, stub_unknown)
    assert line in summary
    # Listed under what the description leaves open, right after that count.
    lines = summary.splitlines()
    assert "the description leaves open" in lines[lines.index(line) - 1]
    assert reader.LIMITATION_WORDS["unstated_part_kind"] in summary + renditions.evidence
    reader.validate_reader_renditions(shown, renditions, idea_text=REFERENCE)


def test_reader_lists_only_kinds_carried_by_parts_with_the_limit(report_shape, stub_unknown):
    shown = _with_part_kind(report_shape, stub_unknown, code=True, other=TIMER)
    summary = reader.render_reader_report(shown, idea_text=REFERENCE).summary
    assert _line(shown, stub_unknown) in summary
    assert TIMER not in summary  # its part has no limit, so it is only counted
    assert summary.count("depend on which kind is meant") == 1


def test_reader_bytes_are_unchanged_without_the_v2_limitation(report_shape, stub_unknown):
    """A v1 run may hold the same sentence; without the v2 code it is only counted."""
    plain = _with_part_kind(report_shape, stub_unknown, code=False)
    summary = reader.render_reader_report(plain, idea_text=REFERENCE).summary
    assert "depend on which kind is meant" not in summary
    assert "The kind of sensor is not stated." not in summary
