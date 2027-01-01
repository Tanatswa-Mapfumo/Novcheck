"""The element chart (report section only, element-chart-v1, Proposed): for every target,
each stated element against each compared source, read from Phase 6's own support
verifications. No model call, no verdict, gate or request change.

Phase 6 already tests each target element by element: ``build_proposition`` turns every
stated field of a target (mechanism, purpose, target, context, outcome, each feature,
each relationship) into a commitment, and the blinded ``verify_support`` call gives each
commitment a state with the passages it relied on. The chart reads those states out:

- SHOWN: the commitment is SUPPORTED and cites at least one passage (its quote is the
  passage's exact text, as stored);
- NOT_SHOWN: NOT_SUPPORTED, with the comparison's context COMPLETE;
- CONTRADICTED: CONTRADICTED, with the context COMPLETE (its own mark; it counts as
  not shown);
- CANNOT_TELL: anything else (PARTIALLY_SUPPORTED, INSUFFICIENT, a SUPPORTED state with
  no passage, or a context that is not COMPLETE). It helps neither side.

Per target it states one finding (never a verdict):

- ALL_IN_ONE: some compared source shows every element;
- PIECES_SPREAD: each stated element appears in some compared source, but no compared
  source shows them together;
- NOT_SHOWN: no element pattern above, and every compared source has at least one
  element not shown (or contradicted) with complete context;
- CANNOT_TELL: otherwise.

Every finding names the text that was compared (abstract or full text) and, where the
only elements a source does not show are purpose, target, context or outcome, says so.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from novelty_harness.evidence.graph.assessment_view import (
    CommittedComparisonView,
    Phase6AssessmentView,
)
from novelty_harness.evidence.mapping.models import PropositionCommitment
from novelty_harness.runtime.tracing.hashing import canonical_hash

CHART_NAME = "element-chart-v1"
# Kinds a finding names apart: when they are the only elements a source does not show,
# the source shows the mechanism, features and links (ruling of 1 Jan 2027, point 4).
SECONDARY_KINDS = frozenset({"PURPOSE", "CONTEXT", "INTENDED_OUTCOME", "TARGET"})
QUOTE_LIMIT = 280  # characters of a passage shown in the reader report
ELEMENT_LIMIT = 120  # characters of an element's own text shown in the reader report


class CellState(StrEnum):
    SHOWN = "SHOWN"
    NOT_SHOWN = "NOT_SHOWN"
    CONTRADICTED = "CONTRADICTED"
    CANNOT_TELL = "CANNOT_TELL"


class Finding(StrEnum):
    ALL_IN_ONE = "ALL_IN_ONE"
    PIECES_SPREAD = "PIECES_SPREAD"
    NOT_SHOWN = "NOT_SHOWN"
    CANNOT_TELL = "CANNOT_TELL"


@dataclass(frozen=True)
class Cell:
    source_id: str
    state: CellState
    passage_ids: tuple[str, ...]
    quote: str | None  # the first cited passage's exact text (SHOWN only)


@dataclass(frozen=True)
class Row:
    commitment_id: str
    kind: str  # the comparison dimension: MECHANISM, FEATURES, RELATIONSHIPS, ...
    text: str
    material: bool
    cells: tuple[Cell, ...]  # one per compared source, in the chart's source order
    # Reader layout (summary only): the element in words (a link's features by name,
    # an arrangement's name once), the words an excerpt is matched on, and the
    # arrangement a member's feature or link sits under in a combination.
    display: str = ""
    match_words: str = ""
    parent: str | None = None

    @property
    def shown_anywhere(self) -> bool:
        return any(c.state == CellState.SHOWN for c in self.cells)


@dataclass(frozen=True)
class Column:
    source_id: str
    title: str
    text_compared: str  # "abstract", "full text" or "abstract and full text"
    context_complete: bool
    verification_state: str


@dataclass(frozen=True)
class TargetChart:
    target_id: str
    target_kind: str  # PART or COMBINATION
    columns: tuple[Column, ...]
    rows: tuple[Row, ...]

    def material_rows(self) -> tuple[Row, ...]:
        return tuple(r for r in self.rows if r.material) or self.rows

    def shows_all(self) -> tuple[str, ...]:
        """Sources that show every material element."""
        rows = self.material_rows()
        return tuple(
            col.source_id
            for i, col in enumerate(self.columns)
            if rows and all(r.cells[i].state == CellState.SHOWN for r in rows)
        )

    def not_showing(self) -> tuple[str, ...]:
        """Sources whose compared text does not show the target: complete context and at
        least one material element not shown or contradicted."""
        return tuple(self.columns[i].source_id for i in self.not_showing_columns())

    def not_showing_columns(self) -> tuple[int, ...]:
        rows = self.material_rows()
        return tuple(
            i
            for i, col in enumerate(self.columns)
            if col.context_complete
            and any(r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED} for r in rows)
        )

    def only_secondary_missing(self, i: int) -> bool:
        """True when the only material elements column ``i`` does not show are purpose,
        target, context or outcome (it shows the mechanism, every feature and link)."""
        missing = [r for r in self.material_rows() if r.cells[i].state != CellState.SHOWN]
        return bool(missing) and all(r.kind in SECONDARY_KINDS for r in missing)

    @property
    def finding(self) -> Finding:
        rows = self.material_rows()
        if not self.columns or not rows:
            return Finding.CANNOT_TELL
        if self.shows_all():
            return Finding.ALL_IN_ONE
        if all(r.shown_anywhere for r in rows):
            return Finding.PIECES_SPREAD
        if len(self.not_showing_columns()) == len(self.columns):
            return Finding.NOT_SHOWN
        return Finding.CANNOT_TELL


@dataclass(frozen=True)
class ElementChartNotice:
    targets: tuple[TargetChart, ...]

    def get(self, target_id: str) -> TargetChart | None:
        return next((t for t in self.targets if t.target_id == target_id), None)


def _text_compared(item: CommittedComparisonView) -> str:
    kinds = {p.access_state.value for p in item.comparison.comparison.chain.bundle.passages}
    if kinds == {"ABSTRACT_ONLY"}:
        return "abstract"
    if kinds == {"FULL_TEXT"}:
        return "full text"
    return "abstract and full text"


def _cell(item: CommittedComparisonView, commitment_id: str) -> Cell:
    chain = item.comparison.comparison.chain
    verification = chain.verification
    source_id = str(verification.source_id)
    record = next(
        (c for c in verification.commitment_states if c.commitment_id == commitment_id), None
    )
    if record is None:
        return Cell(source_id, CellState.CANNOT_TELL, (), None)
    complete = verification.context_completeness == "COMPLETE"
    passages = tuple(str(p) for p in record.passage_ids)
    if record.state == "SUPPORTED" and passages:
        texts = {str(p.passage_id): p.text for p in chain.bundle.passages}
        texts.update({str(c.passage.passage_id): c.passage.text for c in item.cited_passages})
        quote = texts.get(passages[0])
        if quote is not None:
            return Cell(source_id, CellState.SHOWN, passages, quote)
        return Cell(source_id, CellState.CANNOT_TELL, passages, None)
    if record.state == "NOT_SUPPORTED" and complete:
        return Cell(source_id, CellState.NOT_SHOWN, passages, None)
    if record.state == "CONTRADICTED" and complete:
        return Cell(source_id, CellState.CONTRADICTED, passages, None)
    return Cell(source_id, CellState.CANNOT_TELL, passages, None)


def _order(item: CommittedComparisonView) -> tuple[str, str, str]:
    comparison = item.comparison.comparison
    return (
        str(comparison.source_id),
        str(item.commit_id),
        str(comparison.chain.verification.verification_id),
    )


_ID_LIKE = re.compile(r"^[a-z]+(?:_[a-z]+)*_[0-9a-f]{12,}$")
UNNAMED = "a feature whose name is not in the record"


def _name(value: str, names: dict[str, str]) -> tuple[str, str]:
    """(shown words, matched words) for one end of a link."""
    if value in names:
        return names[value], names[value]
    if _ID_LIKE.match(value):
        return UNNAMED, ""
    return value, value


def _same_words(a: str, b: str) -> bool:
    def norm(x: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", x.casefold()))

    return norm(a) == norm(b)


def _layout(c: PropositionCommitment, names: dict[str, str]) -> tuple[str, str, str | None]:
    """L1, L3 and L4 of the build thread's layout ruling (1 Jan 2027)."""
    parent = None
    parts = c.commitment_id.split(":")
    if parts[0] == "member" and len(parts) > 2:
        parent = f"member:{parts[1]}"
    if c.relationship is not None:
        subject, subject_words = _name(c.relationship.subject, names)
        obj, obj_words = _name(c.relationship.object, names)
        words = " ".join(w for w in (subject_words, obj_words) if w)
        return f"{subject} {c.relationship.relation} {obj}", words, parent
    if parts[0] == "member" and len(parts) == 2 and ": " in c.text:
        label, detail = c.text.split(": ", 1)
        if _same_words(label, detail):
            return label, label, parent
    return c.text, c.text, parent


def _feature_id(owner: str, concept: str) -> str:
    # The reconciliation's own feature id (mcu/reference_reconciliation.py).
    return "ref_feature_" + canonical_hash([owner, concept])[:24]


def names_from_view(view: Phase6AssessmentView) -> dict[str, str]:
    """Ids a link may name, with their recorded names: parts, members, features."""
    names: dict[str, str] = {}
    for t in view.targets:
        names.setdefault(str(t.target_id), t.label)
        for concept in t.features:
            names.setdefault(_feature_id(str(t.target_id), concept), concept)
        for m in t.member_contributions:
            names.setdefault(str(m.mcu_id), m.label)
            for concept in m.features:
                names.setdefault(_feature_id(str(m.mcu_id), concept), concept)
    return names


_STOP = frozenset(
    "the a an and or of to in on for with by from as at is are be its it this that "
    "which when into than then each per via not no".split()
)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 2 and w not in _STOP}


def _sentences(text: str) -> list[str]:
    return [
        m.group(0).strip() for m in re.finditer(r"[^.!?]+(?:[.!?]+|$)", text) if m.group(0).strip()
    ]


def excerpt(passage: str, match_words: str) -> str | None:
    """The sentence of the cited passage that holds the most of the element's own words,
    the earliest on a tie; None when no sentence holds any. Exact text of the passage."""
    wanted = _words(match_words)
    if not wanted:
        return None
    best: tuple[int, str] | None = None
    for sentence in _sentences(passage):
        score = len(wanted & _words(sentence))
        if score and (best is None or score > best[0]):
            best = (score, sentence)
    return None if best is None else best[1]


def build_element_chart(
    comparisons: Iterable[CommittedComparisonView],
    target_kinds: dict[str, str] | None = None,
    names: dict[str, str] | None = None,
) -> ElementChartNotice | None:
    """One chart per target that has at least one committed comparison; None when there
    is none. Sources are ordered by source id, targets by target id (replays match)."""
    by_target: dict[str, list[CommittedComparisonView]] = {}
    for item in comparisons:
        by_target.setdefault(str(item.comparison.comparison.mcu_id), []).append(item)
    charts: list[TargetChart] = []
    for target_id in sorted(by_target):
        items = sorted(by_target[target_id], key=_order)
        commitments: dict[str, PropositionCommitment] = {}
        for item in items:  # the union, in first-seen order (one proposition in practice)
            for c in item.comparison.comparison.chain.proposition.commitments:
                commitments.setdefault(c.commitment_id, c)
        material: set[str] = set()
        for item in items:
            material |= set(item.comparison.comparison.chain.verification.material_commitment_ids)
        columns = tuple(
            Column(
                source_id=str(i.comparison.comparison.source_id),
                title=i.comparison.comparison.chain.source.canonical_title,
                text_compared=_text_compared(i),
                context_complete=i.comparison.comparison.chain.verification.context_completeness
                == "COMPLETE",
                verification_state=str(i.comparison.comparison.chain.verification.state.value),
            )
            for i in items
        )
        rows: list[Row] = []
        for c in commitments.values():
            display, words, parent = _layout(c, names or {})
            rows.append(
                Row(
                    commitment_id=c.commitment_id,
                    kind=c.dimension.value,
                    text=c.text,
                    material=c.commitment_id in material,
                    cells=tuple(_cell(i, c.commitment_id) for i in items),
                    display=display,
                    match_words=words,
                    parent=parent,
                )
            )
        kind = (target_kinds or {}).get(target_id) or (
            "COMBINATION" if target_id.startswith("mcu_comb_") else "PART"
        )
        charts.append(TargetChart(target_id, kind, columns, tuple(rows)))
    return ElementChartNotice(tuple(charts)) if charts else None


def element_chart_from_view(view: Phase6AssessmentView) -> ElementChartNotice | None:
    kinds = {
        str(t.target_id): "COMBINATION" if str(t.target_kind) == "COMBINATION" else "PART"
        for t in view.targets
    }
    return build_element_chart(view.committed_comparisons, kinds, names_from_view(view))


def inert(value: str) -> str:
    """Recorded strings (titles, quotes, element text) as inert one-line markdown: they
    cannot open links, images or markup (the reader report's own rule)."""
    flat = " ".join(value.split())
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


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


def finding_sentence(chart: TargetChart) -> str:
    """One plain sentence: the finding, the number of sources, and the text compared."""
    texts = sorted({c.text_compared for c in chart.columns})
    n = len({c.source_id for c in chart.columns})
    compared = f"{n} compared source" + ("" if n == 1 else "s") + f" ({', '.join(texts)})"
    sentence = f"Across {compared}, {_FINDING_WORDS[chart.finding]}."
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
    best = max(
        range(len(chart.columns)),
        key=lambda i: (sum(r.cells[i].state == CellState.SHOWN for r in material), -i),
    )
    col = chart.columns[best]
    out.append(f"  - Closest compared source: {inert(col.title)} ({col.text_compared}).")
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


def evidence_lines(chart: TargetChart, label: str) -> list[str]:
    """The evidence file: every cell, with the quote of every shown cell."""
    out = [f"### Element chart: {label}", "", finding_sentence(chart), ""]
    for i, col in enumerate(chart.columns, 1):
        out.append(
            f"- Source {i}: {inert(col.title)} (`{col.source_id}`), {col.text_compared}, "
            f"context {'complete' if col.context_complete else 'not complete'}, "
            f"verification {col.verification_state}."
        )
    out.append("")
    for row in chart.rows:
        tag = "" if row.material else " (not material)"
        shown = "shown somewhere" if row.shown_anywhere else "shown nowhere"
        words = row.display or row.text
        out.append(f"- {_kind(row)} `{row.commitment_id}`{tag}, {shown}: {inert(words)}")
        for i, cell in enumerate(row.cells, 1):
            line = f"  - source {i}: {_STATE_WORDS[cell.state]}"
            if cell.quote:
                line += f'. "{inert(cell.quote)}"'
            if cell.passage_ids:
                line += " (" + ", ".join(f"`{p}`" for p in cell.passage_ids) + ")"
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
                "shown_somewhere": sum(r.shown_anywhere for r in chart.rows),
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
