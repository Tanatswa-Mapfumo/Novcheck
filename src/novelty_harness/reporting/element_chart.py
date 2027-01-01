"""The element chart's reader lines (ADR-143, element-chart-v1). The chart itself is
built in ``novelty_harness.evidence.element_chart`` (shared with the element rule,
ADR-144); this module only renders it."""

import re as _re
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.adjudication.disagreement_scope import ELEMENT_TEST, TYPED_PARTS
from novelty_harness.adjudication.element_test import (
    DEBATE_DIFFERS_PREFIX,
    ELEMENT_BELOW_FLOOR_LIMIT,
    ELEMENT_EXISTS_LIMIT,
    ELEMENT_NOT_FOUND_LIMIT,
    ELEMENT_UNDECIDED_LIMIT,
    UNSEARCHED_PREFIX,
    ElementDecision,
    element_decision,
    held_by_ruling_10,
    last_round_only,
    planned_searches,
    rule_chart,
)
from novelty_harness.evidence.element_chart import (
    CHART_NAME,
    SECONDARY_KINDS,
    UNNAMED,
    Cell,
    CellState,
    Column,
    ElementChartNotice,
    Finding,
    Row,
    TargetChart,
    build_element_chart,
    element_chart_from_view,
    excerpt,
    names_from_graph,
    names_from_view,
    sentences,
)

__all__ = [
    "CHART_NAME",
    "EXCERPT_RULE",
    "SECONDARY_KINDS",
    "UNNAMED",
    "Cell",
    "CellState",
    "Column",
    "ElementChartNotice",
    "Finding",
    "Row",
    "RuleChartNotice",
    "TargetChart",
    "build_element_chart",
    "chart_counts",
    "code",
    "element_chart_for_report",
    "element_chart_from_view",
    "evidence_lines",
    "excerpt",
    "finding_sentence",
    "inert",
    "names_from_graph",
    "names_from_view",
    "rule_lines",
    "rule_scope",
    "sentences",
    "summary_lines",
]

QUOTE_LIMIT = 280  # characters of a passage shown in the reader report
ELEMENT_LIMIT = 120  # characters of an element's own text shown in the reader report


def inert(value: str) -> str:
    """Recorded strings (titles, quotes, element text) as inert one-line markdown: they
    cannot open links, images or markup (the reader report's own rule)."""
    flat = " ".join(value.split())
    return _re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


def code(value: str) -> str:
    """An id as a code span; an id holding a backtick cannot end the span, so it is
    shown as inert text instead."""
    flat = " ".join(value.split())
    return inert(flat) if "`" in flat else f"`{flat}`"


def _element(text: str) -> str:
    one = " ".join(text.split())
    return inert(one if len(one) <= ELEMENT_LIMIT else one[: ELEMENT_LIMIT - 1].rstrip() + "…")


def _short(text: str) -> str:
    one = " ".join(text.split())
    return inert(one if len(one) <= QUOTE_LIMIT else one[: QUOTE_LIMIT - 1].rstrip() + "…")


_FINDING_WORDS = {
    Finding.ALL_IN_ONE: "one compared source shows every stated element",
    Finding.PIECES_SPREAD: (
        "each stated element appears in some compared source, but no compared source "
        "shows them together"
    ),
    Finding.NOT_SHOWN: "no compared source shows every stated element",
    Finding.CANNOT_TELL: "the compared text cannot tell whether every element is shown",
}
_STATE_WORDS = {
    CellState.SHOWN: "shown",
    CellState.NOT_SHOWN: "not shown",
    CellState.CONTRADICTED: "contradicted",
    CellState.CANNOT_TELL: "cannot tell",
}
_KIND_WORDS = {
    "MECHANISM": "mechanism",
    "PURPOSE": "purpose",
    "TARGET": "target",
    "CONTEXT": "context",
    "INTENDED_OUTCOME": "outcome",
    "FEATURES": "feature",
    "RELATIONSHIPS": "link",
    "CONTROL_FLOW": "control link",
    "ARCHITECTURE": "arrangement",
    "CONSTRAINTS": "constraint",
    "PROBLEM": "problem",
    "EVALUATION_TARGET": "evaluation target",
}


def _kind(row: Row) -> str:
    return _KIND_WORDS.get(row.kind) or inert(row.kind.lower())


_ONE_SOURCE_WORDS = {
    Finding.ALL_IN_ONE: "shows every stated element",
    Finding.NOT_SHOWN: "does not show every stated element",
    Finding.CANNOT_TELL: "cannot tell whether every stated element is shown",
}


def _uncounted(chart: TargetChart) -> str:
    left = [c for c in chart.columns if not c.counted]
    if not left:
        return ""
    reasons = ", ".join(dict.fromkeys(c.not_counted for c in left))
    n = len(left)
    return (
        f" {n} compared source"
        + ("" if n == 1 else "s")
        + f" left out of this finding ({reasons})."
    )


def finding_sentence(chart: TargetChart) -> str:
    """One plain sentence: the finding, the number of sources, and the text compared.
    Only counted sources decide it; the others are named with their reason."""
    counted = [chart.columns[i] for i in chart.counted_columns()]
    texts = sorted({c.text_compared for c in counted})
    n = len(counted)
    if n == 0:
        sentence = "No compared source can be counted, so the chart cannot tell." + _uncounted(
            chart
        )
    elif n == 1:
        sentence = f"The one compared {texts[0]} {_ONE_SOURCE_WORDS[chart.finding]}." + _uncounted(
            chart
        )
    else:
        compared = f"{n} compared sources ({', '.join(texts)})"
        sentence = f"Across {compared}, {_FINDING_WORDS[chart.finding]}." + _uncounted(chart)
    if chart.uncounted_showing_all():
        sentence += " A source left out of this finding shows every stated element."
    secondary = [i for i in chart.not_showing_columns() if chart.only_secondary_missing(i)]
    if chart.finding != Finding.ALL_IN_ONE and secondary:
        sentence += (
            " "
            + ("One source shows" if len(secondary) == 1 else f"{len(secondary)} sources show")
            + " the mechanism, every feature and every link; only the stated purpose, "
            "target, context or outcome is not shown there or cannot be told."
        )
    return sentence


EXCERPT_RULE = (
    "Where an element is shown, the excerpt is the sentence of the cited passage that "
    "holds the most of the element's own words (for a link, its features' names), the "
    "earliest on a tie, quoted exactly; when no sentence holds any of them, the passage "
    "as a whole was cited and is given in the evidence appendix."
)


def _row_line(row: Row, cell: Cell, indent: str, source_number: int, said: set[str]) -> str:
    line = f'{indent}- {_kind(row)} "{_element(row.display or row.text)}": '
    line += f"{_STATE_WORDS[cell.state]}."
    if cell.state == CellState.SHOWN and cell.quote:
        sentence = excerpt(cell.quote, row.match_words)
        if sentence is None:
            line += (
                f" The passage as a whole was cited (evidence appendix, element chart, "
                f"source {source_number})."
            )
        elif sentence in said:
            line += " (Same sentence as above.)"
        else:
            said.add(sentence)
            line += f' "{_short(sentence)}"'
    return line


def summary_lines(chart: TargetChart, label: str) -> list[str]:
    """The reader's section: the finding and, for the closest compared source (the first
    source showing every element, else the one showing the most), one line per element;
    in a combination each arrangement's features and links sit under it."""
    out = [f"- **{label}**: {finding_sentence(chart)}"]
    if not chart.columns:
        return out
    material = chart.material_rows()
    pool = chart.counted_columns() or tuple(range(len(chart.columns)))
    best = max(
        pool,
        key=lambda i: (sum(r.cells[i].state == CellState.SHOWN for r in material), -i),
    )
    col = chart.columns[best]
    head = "Compared source" if len(chart.columns) == 1 else "Closest compared source"
    note = "" if col.counted else f"; left out of the finding: {col.not_counted}"
    out.append(f"  - {head}: {inert(col.title)} ({col.text_compared}{note}).")
    said: set[str] = set()
    heads = {r.commitment_id for r in material}
    children: dict[str, list[Row]] = {}
    for row in material:
        if row.parent is not None and row.parent in heads:
            children.setdefault(row.parent, []).append(row)
    for row in material:
        if row.parent is not None and row.parent in heads:
            continue
        out.append(_row_line(row, row.cells[best], "  ", best + 1, said))
        for child in children.get(row.commitment_id, []):
            out.append(_row_line(child, child.cells[best], "    ", best + 1, said))
    return out


# ADR-144: the reader's line for the element rule's own decision, from the finding's
# recorded marks (the chart changes no verdict; this line only states the one made).
_KIND_NAMES = {
    "PAPER": "papers",
    "PREPRINT": "preprints",
    "PATENT": "patents",
    "REPOSITORY": "code repositories",
    "PRODUCT": "products",
    "STANDARD": "standards",
    "WEB": "web pages",
}
_FAMILY_NAMES = {
    "scholarly": "scholarly papers",
    "patent": "patents",
    "software": "software",
    "product": "products",
    "general_web": "the web",
    "standards": "standards",
    "regulatory_government": "regulatory and government documents",
    "grey_literature": "grey literature",
    "historical_archival": "historical archives",
}


def rule_scope(finding: Any) -> str | None:
    """Ruling 15 (a): the scope a "potentially new" under the element rule always carries,
    or None when the finding is not one. Families are named from the finding's marks."""
    factors = tuple(finding.limiting_factors)
    verdict = str(getattr(finding.verdict, "value", finding.verdict))
    if verdict != "POTENTIALLY_NOVEL" or ELEMENT_NOT_FOUND_LIMIT not in factors:
        return None
    families = [
        _FAMILY_NAMES.get(m[len(UNSEARCHED_PREFIX) :], inert(m[len(UNSEARCHED_PREFIX) :]))
        for m in factors
        if m.startswith(UNSEARCHED_PREFIX)
    ]
    if not families:
        return "among the sources compared"
    return (
        "among the sources compared; "
        + ", ".join(families)
        + (" was" if len(families) == 1 else " were")
        + " not searched"
    )


_RULE_MARKS = {
    ELEMENT_EXISTS_LIMIT: "EXISTS",
    ELEMENT_NOT_FOUND_LIMIT: "NOT_FOUND",
    ELEMENT_BELOW_FLOOR_LIMIT: "BELOW_FLOOR",
    ELEMENT_UNDECIDED_LIMIT: "UNDECIDED",
}
_DEBATE_PREFIX = DEBATE_DIFFERS_PREFIX
_DEBATE_WORDS = {
    "not_novel_at_claimed_level": "already exists",
    "potentially_novel": "potentially new",
    "strong_evidence_of_novelty": "strong evidence of novelty",
    "unassessable": "undecided",
}


def _kinds(chart: TargetChart) -> str:
    compared = {c.source_type for c in chart.columns if c.counted and c.source_type}
    named = sorted(_KIND_NAMES[k] for k in compared if k in _KIND_NAMES) or ["other sources"]
    absent = [v for k, v in _KIND_NAMES.items() if k not in compared]
    text = "Kinds of source compared: " + ", ".join(named) + "."
    if absent:
        text += " Not among the compared sources: " + ", ".join(absent) + "."
    return text


@dataclass(frozen=True)
class RuleChartNotice(ElementChartNotice):
    """ADR-144: the rule's charts with the rule's decision for each target, recomputed
    from the sealed view at 0 calls, so the reader can give its counts and reasons."""

    decisions: tuple[tuple[str, ElementDecision], ...] = ()
    framing: tuple[str, ...] = ()  # targets that only restate the idea's framing
    # Ruling 15 (b): per target, (part name, planned searches run, planned searches) for
    # the part or each member of a combination.
    searches: tuple[tuple[str, tuple[tuple[str, int, int], ...]], ...] = ()
    last_round_only: bool = False  # the Mac's M2b: an earlier research round's answers

    def searches_for(self, target_id: str) -> tuple[tuple[str, int, int], ...]:
        return next((s for t, s in self.searches if t == target_id), ())

    def decision(self, target_id: str) -> ElementDecision | None:
        return next((d for t, d in self.decisions if t == target_id), None)

    def restates_framing(self, target_id: str) -> bool:
        return target_id in self.framing


def anchored_names(names: dict[str, str], anchors: dict[str, str]) -> dict[str, str]:
    """A part or combination whose recorded name another one shares is named with its
    report anchor too ("Name [E2]"), so a link's two ends can be told apart."""
    shared: dict[str, int] = {}
    for target_id in anchors:
        if target_id in names:
            shared[names[target_id]] = shared.get(names[target_id], 0) + 1
    return {
        key: f"{value} [{anchors[key]}]" if key in anchors and shared.get(value, 0) > 1 else value
        for key, value in names.items()
    }


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def rule_lines(
    chart: TargetChart,
    finding: Any,
    floor: int,
    decision: ElementDecision | None = None,
    framing: bool = False,
    searches: tuple[tuple[str, int, int], ...] = (),
    last_round_only: bool = False,
) -> list[str]:
    """ADR-144 (element-test-v1): what the rule decided for this target, in words,
    from the finding's recorded mark, verdict and decisive ids. ``decision`` (the rule's
    own, recomputed from the sealed view) gives the counts and reasons only when its
    mark is the one recorded."""
    factors: tuple[str, ...] = tuple(finding.limiting_factors)
    kind = next((_RULE_MARKS[m] for m in factors if m in _RULE_MARKS), None)
    if kind is None:
        return []
    # Gate D writes "undecided" when its other checks block an "exists" the rule made.
    blocked_exists = decision is not None and decision.kind == "EXISTS" and kind == "UNDECIDED"
    if decision is not None and decision.kind != kind:
        decision = None
    n = len(chart.counted_columns())
    sources = _count(n, "counted source")
    verdict = str(getattr(finding.verdict, "value", finding.verdict))
    decisive = set(finding.decisive_phase6_ids)
    secondary = [chart.columns[i] for i in held_by_ruling_10(chart)]
    reason = decision.reason if decision is not None else ""
    if decision is not None and decision.unrelated:
        left_out = (
            f" {_count(decision.unrelated, 'further compared source')} "
            + ("was" if decision.unrelated == 1 else "were")
            + " left out as unrelated (not related to it with a named gap, or sharing no "
            "mechanism, feature or link with it)."
        )
    else:
        left_out = ""
    if decision is not None and decision.unrouted:
        n = len(decision.unrouted)
        left_out += (
            f" {_count(n, 'further related work')} "
            + ("has" if n == 1 else "have")
            + " no recorded search route and "
            + ("is" if n == 1 else "are")
            + " not counted toward the floor."
        )
    if decision is not None and decision.elsewhere:
        n = len(decision.elsewhere)
        left_out += (
            f" {_count(n, 'further related work')} "
            + ("was" if n == 1 else "were")
            + " found only by the searches for other parts and "
            + ("is" if n == 1 else "are")
            + " not counted toward the floor."
        )
    compared = (
        f"the {_count(decision.floor_works, 'distinct work')} compared that are related to it"
        " and found by its own searches"
        if decision is not None
        else f"the {sources} compared"
    )
    scope = rule_scope(finding)
    if kind == "EXISTS" and verdict == "NOT_NOVEL_AT_CLAIMED_LEVEL":
        col = next((c for c in chart.columns if decisive & set(c.classification_ids)), None)
        title = inert(col.title) if col is not None else "one compared source"
        line = f"Already exists as described: {title} shows every stated element."
    elif kind == "NOT_FOUND" and verdict == "POTENTIALLY_NOVEL":
        line = (
            (
                f"Potentially new {scope}. " * bool(scope) + f"Not found in {compared}: each has "
                "complete context in the text compared, is related to this part with a "
                "named gap, shows at least one of its stated mechanisms, features or links, "
                f"and does not show at least one.{left_out} {_kinds(chart)}"
            )
            if decision is not None
            # No decision to read counts from: the neutral words, claiming no relatedness.
            else (
                f"Potentially new {scope}. "
                * bool(scope)
                + f"Not found in the {sources} compared (not necessarily independent): each "
                "has complete context in the text compared and does not show at least one "
                f"stated mechanism, feature or link. {_kinds(chart)}"
            )
        )
    elif blocked_exists and framing:
        line = (
            "One compared source shows every stated element, but this part only restates "
            "the idea's own framing (its problem, constraint, benefit or context), so the "
            "element rule does not call it already existing; it stays undecided."
        )
    elif (
        kind == "NOT_FOUND"
        and "budget_stopped" in factors
        and searches
        and any(run < planned for _, run, planned in searches)
    ):
        # Ruling 15 (b): a floor met but held by the search budget says, in numbers,
        # how much of the planned search was run.
        counts = "; ".join(
            (f"{inert(name)}: " if len(searches) > 1 else "")
            + f"{run} of {planned} planned {'search' if planned == 1 else 'searches'} "
            + ("was" if planned == 1 else "were")
            + " run"
            for name, run, planned in searches
        )
        whose = "its parts" if len(searches) > 1 else "this part"
        if last_round_only:
            counts += ", counting the last research round only"
        line = (
            f"Not found in {compared}, but the run's search budget ended before its "
            f"planned searches were all run (for {whose}, {counts}).{left_out} The "
            "element rule "
            "does not call a part potentially new on a search cut short (nor while any "
            "other check holds it), so this part stays undecided."
        )
    elif (
        kind in {"EXISTS", "NOT_FOUND"}
        or blocked_exists
        or (decision is None and chart.finding == Finding.ALL_IN_ONE)
    ):
        line = (
            "The chart alone would decide this part, but the other checks (the "
            "description, a request for input, or the search coverage) do not allow it, "
            "so it stays undecided."
        )
    elif reason == "GUARD":
        line = (
            "One compared source shows every stated element, but its comparison is not "
            "decisive, not wholly supported, or names a gap, so the element rule does not "
            "call this part already existing; it stays undecided."
        )
    elif reason == "OPEN":
        line = (
            "At least one compared source could not be assessed, was left unresolved, or "
            "contradicts itself on this part, so the element rule does not call it "
            "potentially new; it stays undecided."
        )
    elif kind == "BELOW_FLOOR":
        line = (
            f"Not found in {compared}.{left_out} The "
            f"element rule needs at least {floor} distinct works, each related with a named "
            "gap, showing a mechanism, feature or link and missing one (for a combination, "
            "as many for each of its parts, none of which any counted source shows in full), "
            "before it "
            "can call a part potentially new, so this part stays undecided."
        )
    elif secondary:
        line = (
            f"In {inert(secondary[0].title)} the only elements not shown are not a "
            "mechanism, feature or link (the stated purpose, target, context, constraint or "
            "outcome); every mechanism, feature and link is shown in it "
            "or cannot be told. The element rule does not settle a new use of a known thing "
            "from that silence, so this part stays undecided."
        )
    else:
        line = "The element rule could not decide this part from the counted sources."
    debate = next(
        (m[len(_DEBATE_PREFIX) :] for m in factors if m.startswith(_DEBATE_PREFIX)),
        None,
    )
    out = [f"  - Element rule: {line}"]
    if debate is not None:
        words = _DEBATE_WORDS.get(debate, inert(debate))
        out.append(
            f"  - The debate would have said {words}; that is recorded here and not applied."
        )
    return out


def evidence_lines(chart: TargetChart, label: str) -> list[str]:
    """The evidence file: every cell, with the quote of every shown cell."""
    out = [f"### Element chart: {label}", "", finding_sentence(chart), ""]
    for i, col in enumerate(chart.columns, 1):
        counted = "counted" if col.counted else f"left out of the finding: {col.not_counted}"
        merged = "" if col.comparisons == 1 else f", {col.comparisons} comparisons merged"
        out.append(
            f"- Source {i}: {inert(col.title)} ({code(col.source_id)}), {col.text_compared}, "
            f"context {'complete' if col.context_complete else 'not complete'}, "
            f"verification {inert(col.verification_state)}, {counted}{merged}."
        )
    out.append("")
    for row in chart.rows:
        tag = "" if row.material else " (not material)"
        shown = "shown somewhere" if chart.shown_somewhere(row) else "shown nowhere"
        words = row.display or row.text
        out.append(f"- {_kind(row)} {code(row.commitment_id)}{tag}, {shown}: {inert(words)}")
        for i, cell in enumerate(row.cells, 1):
            line = f"  - source {i}: {_STATE_WORDS[cell.state]}"
            if cell.quote:
                line += f'. "{inert(cell.quote)}"'
            if cell.passage_ids:
                line += " (" + ", ".join(code(p) for p in cell.passage_ids) + ")"
            out.append(line)
    out.append("")
    return out


def chart_counts(notice: ElementChartNotice) -> list[dict[str, object]]:
    """Ids, kinds and counts only (never text): what a replay prints."""
    rows: list[dict[str, object]] = []
    for chart in notice.targets:
        states: dict[str, int] = {}
        for row in chart.rows:
            for cell in row.cells:
                states[cell.state.value] = states.get(cell.state.value, 0) + 1
        rows.append(
            {
                "target_id": chart.target_id,
                "target_kind": chart.target_kind,
                "sources": len(chart.columns),
                "elements": len(chart.rows),
                "cells": states,
                "shown_somewhere": sum(chart.shown_somewhere(r) for r in chart.rows),
                "not_counted": [c.source_id for c in chart.columns if not c.counted],
                "finding": chart.finding.value,
                "shows_all": list(chart.shows_all()),
                "not_showing": list(chart.not_showing()),
                "only_secondary_missing": [
                    chart.columns[i].source_id
                    for i in chart.not_showing_columns()
                    if chart.only_secondary_missing(i)
                ],
            }
        )
    return rows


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
    )
