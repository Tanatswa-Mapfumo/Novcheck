"""Reader note for a part a checked source matched directly that stays undecided."""

import json
from types import SimpleNamespace
from typing import Any

import pytest

from novelty_harness.domain.enums import VerdictState
from novelty_harness.reporting import reader
from novelty_harness.reporting.direct_match_notice import (
    DirectMatch,
    DirectMatchNotice,
    build_direct_match_notice,
)
from tests.unit.reporting.test_ir import build_ir, compiled_shape
from tests.unit.reporting.test_ir import ir_case as _ir_case
from tests.unit.reporting.test_ir import report_case as _report_case

report_case = _report_case
ir_case = _ir_case

HEADING = "**A direct match that was not relied on.**"


@pytest.fixture(scope="module")
def report_shape(report_case, ir_case):
    return compiled_shape(build_ir(report_case, ir_case), ir_case)


def _notice(report, *, vague=True, count=1):
    parts = tuple(
        DirectMatch(
            target_id=f.target_id,
            gate_c_id=f.gate_c_id,
            comparison_ids=("cls_direct",),
            description_too_vague=vague,
        )
        for f in report.ir.target_findings[:count]
    )
    return DirectMatchNotice(parts)


def test_absent_notice_changes_no_byte(report_shape):
    assert reader.render_reader_report(report_shape) == reader.render_reader_report(
        report_shape, direct_matches=None
    )


def test_vague_description_note_in_summary_and_evidence(report_shape):
    notice = _notice(report_shape)
    renditions = reader.render_reader_report(report_shape, direct_matches=notice)
    reader.validate_reader_renditions(report_shape, renditions, direct_matches=notice)
    assert HEADING in renditions.summary
    assert "For the part marked [E1], a checked earlier source matched it directly" in (
        renditions.summary
    )
    assert "the description was not detailed enough to rely on that match" in renditions.summary
    assert "Direct match not relied on: Gate C" in renditions.evidence
    assert "Gate A found the description not detailed enough" in renditions.evidence
    # The re-render check refuses renditions made without the same notice.
    with pytest.raises(Exception, match="re-render"):
        reader.validate_reader_renditions(report_shape, renditions)


def test_other_reason_and_plural_wording(report_shape):
    count = len(report_shape.ir.target_findings)
    assert count > 1  # the fixture has several parts, so the plural is always checked
    notice = _notice(report_shape, vague=False, count=count)
    summary = reader.render_reader_report(report_shape, direct_matches=notice).summary
    assert "For each of the parts marked [E1], [E2]" in summary
    assert "other checks did not allow the result to rely on that match" in summary


def _frozen(*findings: Any) -> Any:
    return SimpleNamespace(run_id="p7run_x", target_findings=findings)


def _finding(target: str, verdict: VerdictState) -> Any:
    return SimpleNamespace(
        target_id=target, verdict=verdict, gate_a_id=f"a-{target}", gate_c_id=f"c-{target}"
    )


def _gate(gate_id: str, target: str, state: str, **extra: Any) -> Any:
    body = {"gate_id": gate_id, "target_id": target, "state": state, **extra}
    return SimpleNamespace(document_json=json.dumps(body))


def test_builder_keeps_only_undecided_direct_matches():
    frozen = _frozen(
        _finding("mcu_a", VerdictState.UNASSESSABLE),
        _finding("mcu_b", VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL),
        _finding("mcu_c", VerdictState.UNASSESSABLE),
        _finding("mcu_d", VerdictState.UNASSESSABLE),
    )
    artifacts = (
        _gate("c-mcu_a", "mcu_a", "DIRECT_ESTABLISHED", comparison_ids=["cls_1"]),
        _gate("a-mcu_a", "mcu_a", "INSUFFICIENT"),
        _gate("c-mcu_b", "mcu_b", "DIRECT_ESTABLISHED"),
        _gate("c-mcu_c", "mcu_c", "NO_DIRECT_IN_REVIEWED_SCOPE"),
        _gate("c-mcu_d", "mcu_d", "DIRECT_ESTABLISHED"),
        _gate("a-mcu_d", "mcu_d", "LIMITED"),
        SimpleNamespace(document_json="not json"),
    )
    notice = build_direct_match_notice(frozen, artifacts)
    assert notice is not None
    assert notice.parts == (
        DirectMatch("mcu_a", "c-mcu_a", ("cls_1",), True),
        DirectMatch("mcu_d", "c-mcu_d", (), False),
    )


def test_builder_returns_none_without_a_direct_match():
    frozen = _frozen(_finding("mcu_a", VerdictState.UNASSESSABLE))
    assert build_direct_match_notice(frozen, (_gate("c-mcu_a", "mcu_a", "DISPUTED"),)) is None


def test_builder_ignores_a_gate_of_another_target():
    frozen = _frozen(_finding("mcu_a", VerdictState.UNASSESSABLE))
    artifacts = (_gate("c-mcu_a", "mcu_b", "DIRECT_ESTABLISHED"),)
    assert build_direct_match_notice(frozen, artifacts) is None
