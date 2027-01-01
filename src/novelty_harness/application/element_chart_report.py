"""The element chart and the element rule's display data for a report (ADR-143 and
ADR-144), worked out from the sealed context at 0 calls. This application-layer module
may read adjudication and evidence; it hands ``novelty_harness.reporting.element_chart``
and the reader plain values only (the chart, each decision, the floor), so the report
imports neither."""

from types import SimpleNamespace
from typing import Any

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.adjudication.disagreement_scope import ELEMENT_TEST, TYPED_PARTS
from novelty_harness.adjudication.element_test import (
    FLOOR,
    element_decision,
    last_round_only,
    planned_searches,
    rule_chart,
)
from novelty_harness.evidence.element_chart import names_from_view
from novelty_harness.reporting.element_chart import (
    ElementChartNotice,
    RuleChartNotice,
    anchored_names,
)

__all__ = ["element_chart_for_report"]


def element_chart_for_report(
    repository: Any, report: Any, *, required: bool = False
) -> ElementChartNotice | None:
    """ADR-144: the chart when the run's sealed rules name element-test-v1, else None
    (no byte changes). It is the rule's own chart (the same columns left out), so the
    reader sees what decided. Rules naming element-test-v1 without typed-parts-v1 are
    refused here too, so no untyped target can reach a reader through the chart."""
    context: SealedAssessmentContext = repository.load_phase7_context(
        report.scope.assessment_id, context_id=report.scope.assessment_context_id
    )
    scope = context.manifest.disagreement_scope
    rules: set[str] = set(scope.rules) if scope is not None else set()
    if ELEMENT_TEST not in rules:
        if required:  # n4: the run selected the rule, but its sealed rules do not name it
            raise ValueError("the run selects element-test-v1 but its sealed rules do not")
        return None
    if TYPED_PARTS not in rules:
        raise ValueError("element-test-v1 needs typed-parts-v1")
    view = repository.load_phase6_assessment(
        report.scope.assessment_id, snapshot_id=report.scope.phase6_snapshot_id
    )
    sealed = SimpleNamespace(
        comparisons=view.committed_comparisons,
        target_profiles=view.targets,
        authorized_relations=view.authorized_graph_relations,
        phase6_view=view,
        manifest=context.manifest,
    )
    # The reader's anchors (E1, E2, ...) in the report's own order of findings.
    anchors = {str(f.target_id): f"E{i}" for i, f in enumerate(report.ir.target_findings, 1)}
    names = anchored_names(names_from_view(view, context.manifest.mcu_graph), anchors)
    kinds = {
        str(t.target_id): "COMBINATION" if str(t.target_kind) == "COMBINATION" else "PART"
        for t in view.targets
    }
    target_ids = sorted({str(c.comparison.comparison.mcu_id) for c in view.committed_comparisons})
    charts = [
        chart
        for t in target_ids
        if (chart := rule_chart(sealed, t, target_kinds=kinds, names=names)) is not None
    ]
    if not charts:
        return None
    from novelty_harness.adjudication.gates import restates_framing

    return RuleChartNotice(
        tuple(charts),
        tuple((c.target_id, element_decision(sealed, c.target_id)) for c in charts),
        tuple(c.target_id for c in charts if restates_framing(sealed, c.target_id)),  # type: ignore[arg-type]
        tuple(
            (
                c.target_id,
                tuple(
                    (names.get(m, m), run, planned)
                    for m, run, planned in planned_searches(sealed, c.target_id)
                ),
            )
            for c in charts
        ),
        last_round_only(sealed),
        FLOOR,
    )
