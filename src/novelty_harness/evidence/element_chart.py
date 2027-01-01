"""The element chart (element-chart-v1, ADR-143; read by the element rule, ADR-144):
for every target, each stated element against each compared source, read from Phase 6's
own support verifications. No model call; the chart itself changes nothing.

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

Columns (the Mac's read of 1 Jan 2027): one column a source; where one source was
compared more than once and its comparisons disagree on an element, that cell is
CANNOT_TELL (H2). A column is COUNTED only when every comparison of it is as Gate C
would count it: dated before the cut-off, complete context, and every compared passage
attested (H3). Findings are decided on counted columns only; an uncounted column is
still shown, with its reason.
"""

import re
from collections.abc import Iterable

from novelty_harness.domain.element_chart import (
    CHART_NAME as CHART_NAME,
)
from novelty_harness.domain.element_chart import (
    NEGATIONS as NEGATIONS,
)
from novelty_harness.domain.element_chart import (
    SECONDARY_KINDS as SECONDARY_KINDS,
)
from novelty_harness.domain.element_chart import (
    UNNAMED as UNNAMED,
)
from novelty_harness.domain.element_chart import (
    Cell as Cell,
)
from novelty_harness.domain.element_chart import (
    CellState as CellState,
)
from novelty_harness.domain.element_chart import (
    Column as Column,
)
from novelty_harness.domain.element_chart import (
    ElementChartNotice as ElementChartNotice,
)
from novelty_harness.domain.element_chart import (
    Finding as Finding,
)
from novelty_harness.domain.element_chart import (
    Row as Row,
)
from novelty_harness.domain.element_chart import (
    TargetChart as TargetChart,
)
from novelty_harness.domain.element_chart import (
    _words as _words,
)
from novelty_harness.domain.element_chart import (
    excerpt as excerpt,
)
from novelty_harness.domain.element_chart import (
    sentences as sentences,
)
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.evidence.graph.assessment_view import (
    CommittedComparisonView,
    Phase6AssessmentView,
)
from novelty_harness.evidence.mapping.models import PropositionCommitment
from novelty_harness.mcu.overrides import MCUVersion
from novelty_harness.runtime.tracing.hashing import canonical_hash


def _text_compared(items: list[CommittedComparisonView]) -> str:
    kinds = {
        p.access_state.value
        for item in items
        for p in item.comparison.comparison.chain.bundle.passages
    }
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


def _merged(items: list[CommittedComparisonView], commitment_id: str) -> Cell:
    """H2: one cell a source; comparisons that disagree on the element cannot tell."""
    cells = [_cell(i, commitment_id) for i in items]
    states = {c.state for c in cells}
    if len(states) == 1:
        return cells[0]
    passages = tuple(dict.fromkeys(p for c in cells for p in c.passage_ids))
    return Cell(cells[0].source_id, CellState.CANNOT_TELL, passages, None)


# J1: the one reason on a stored edge's eligibility that does not stop a source being
# counted: its verification state (a source that does not show an element is still
# counted). The prefix is the one verification/gates.py writes.
_STATE_REASON = "Verification state is "


def not_counted_reason(item: CommittedComparisonView) -> str:
    """H3/J1: why Gate C would not count this comparison's source; empty when it would.

    Read from the stored edge's eligibility, which verification/gates.py computed and
    validate_verified_chain rebuilds and checks field by field: chronology, complete
    context, and a cited passage attested as a complete unit. Any other reason it records
    leaves the source out too (the safe side), so the two cannot drift apart."""
    eligibility = item.comparison.comparison.chain.edge.eligibility
    if eligibility.chronology.state != "PREDATES_CUTOFF":
        return "not dated before the cut-off"
    reasons = [r for r in eligibility.reasons if not r.startswith(_STATE_REASON)]
    if any(r.startswith("Verification context is ") for r in reasons):
        return "the compared text is not complete"
    if any("complete evidence unit" in r for r in reasons):
        return "no cited passage is attested as a complete unit"
    if reasons:
        return "Gate C does not count it"
    return ""


def _order(item: CommittedComparisonView) -> tuple[str, str, str]:
    comparison = item.comparison.comparison
    return (
        str(comparison.source_id),
        str(item.commit_id),
        str(comparison.chain.verification.verification_id),
    )


def _name(value: str, names: dict[str, str]) -> tuple[str, str]:
    """(shown words, matched words) for one end of a link. A link names feature or part
    ids; an end with no recorded name is said so in words, never shown as an id."""
    if value in names:
        return names[value], names[value]
    if not any(ch.isspace() for ch in value.strip()):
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


def names_from_graph(graph: MCUGraph | MCUVersion) -> dict[str, str]:
    """The sealed decomposition's own names for every part, combination and feature id
    (the record every id form comes from, typed runs included)."""
    names: dict[str, str] = {}
    for mcu in graph.mcus:
        names.setdefault(str(mcu.mcu_id), mcu.label)
        for feature in mcu.features:
            names.setdefault(feature.feature_id, feature.concept)
    for combination in graph.combinations:
        names.setdefault(combination.combination_id, combination.label)
        for feature in combination.features:
            names.setdefault(feature.feature_id, feature.concept)
    return names


def names_from_view(
    view: Phase6AssessmentView, graph: MCUGraph | MCUVersion | None = None
) -> dict[str, str]:
    """Ids a link may name, with their recorded names: from the sealed decomposition
    when given, then the reconciliation's own feature ids rebuilt from the view."""
    names: dict[str, str] = {} if graph is None else names_from_graph(graph)
    for t in view.targets:
        names.setdefault(str(t.target_id), t.label)
        for concept in t.features:
            names.setdefault(_feature_id(str(t.target_id), concept), concept)
        for m in t.member_contributions:
            names.setdefault(str(m.mcu_id), m.label)
            for concept in m.features:
                names.setdefault(_feature_id(str(m.mcu_id), concept), concept)
    return names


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
        by_source: dict[str, list[CommittedComparisonView]] = {}
        for item in items:
            by_source.setdefault(str(item.comparison.comparison.source_id), []).append(item)
        groups = list(by_source.values())
        columns = tuple(
            Column(
                source_id=str(g[0].comparison.comparison.source_id),
                title=g[0].comparison.comparison.chain.source.canonical_title,
                text_compared=_text_compared(g),
                context_complete=all(
                    i.comparison.comparison.chain.verification.context_completeness == "COMPLETE"
                    for i in g
                ),
                verification_state="/".join(
                    dict.fromkeys(
                        str(i.comparison.comparison.chain.verification.state.value) for i in g
                    )
                ),
                source_type=str(g[0].comparison.comparison.chain.source.source_type),
                not_counted=next((r for r in map(not_counted_reason, g) if r), ""),
                comparisons=len(g),
                classification_ids=tuple(
                    str(i.comparison.classification.classification_id) for i in g
                ),
            )
            for g in groups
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
                    cells=tuple(_merged(g, c.commitment_id) for g in groups),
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


def element_chart_from_view(
    view: Phase6AssessmentView, graph: MCUGraph | MCUVersion | None = None
) -> ElementChartNotice | None:
    kinds = {
        str(t.target_id): "COMBINATION" if str(t.target_kind) == "COMBINATION" else "PART"
        for t in view.targets
    }
    return build_element_chart(view.committed_comparisons, kinds, names_from_view(view, graph))
