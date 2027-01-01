"""element-test-v1 (ADR-144, Proposed, opt-in): the element chart decides.

Under the rule a target's verdict is read from the element chart (ADR-143), not from the
debate:

- "already exists as described": one compared source shows every material element of
  the target (the blinded citation check SUPPORTED each one, with a passage), its whole
  verification is SUPPORTED, its classification names no missing element, relationship
  or configuration gap, it predates the cut-off, and its comparison is graph-authorized
  with cited passages. Gate A may block it only for what ADR-131 keeps (the idea-wide
  sufficiency check alone does not block it; an input request does).
- "potentially novel": every compared source has complete context and at least one
  material element not shown (or contradicted), and none shows them all, with the rule's
  own floor: at least ``FLOOR`` distinct compared sources, and for a combination the
  same for each member part. Gate A must allow it fully, Gate B must grant its positive
  permission, and no budget stop or provider failure may touch the target.
- otherwise Undecided; below the floor the finding records that the target was not
  found in the N sources compared.

Only counted columns decide (ADR-143 H3; ruling 9): one column a source, dated before
the cut-off, complete context, attested passages, and (here) every comparison graph-
authorized for the target. A counted source whose only elements not shown are purpose,
target, context or outcome makes the part Undecided (ruling 10): a new use of a known
thing is not settled by the silence of an abstract.

The debate still runs; where its verdict differs, the finding records it (it is not
applied). The rule needs typed-parts-v1. No model call.
"""

from dataclasses import dataclass, replace
from typing import Any, Literal

from novelty_harness.adjudication.disagreement_scope import ELEMENT_TEST as ELEMENT_TEST
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.domain.enums import PrecedentState
from novelty_harness.evidence.element_chart import (
    SECONDARY_KINDS,
    CellState,
    Column,
    Finding,
    TargetChart,
    build_element_chart,
)
from novelty_harness.evidence.graph.assessment_view import CommittedComparisonView
from novelty_harness.evidence.mapping.dimensions import build_proposition
from novelty_harness.evidence.verification.models import SupportVerificationState

FLOOR = 3  # ruling 3: distinct compared sources before "not found" can count
# Gate D marks (one per target under the rule; the policy checks each again).
ELEMENT_EXISTS_LIMIT = "element_test_one_source_shows_all"
ELEMENT_NOT_FOUND_LIMIT = "element_test_not_found_floor_met"
ELEMENT_BELOW_FLOOR_LIMIT = "element_test_not_found_below_floor"
ELEMENT_UNDECIDED_LIMIT = "element_test_undecided"
ELEMENT_MARKS = (
    ELEMENT_EXISTS_LIMIT,
    ELEMENT_NOT_FOUND_LIMIT,
    ELEMENT_BELOW_FLOOR_LIMIT,
    ELEMENT_UNDECIDED_LIMIT,
)
# The policy's record that the debate's verdict differs from the chart's (not applied).
DEBATE_DIFFERS_PREFIX = "element_test_debate_would_say_"

DecisionKind = Literal["EXISTS", "NOT_FOUND", "BELOW_FLOOR", "UNDECIDED"]


@dataclass(frozen=True)
class ElementDecision:
    kind: DecisionKind
    # EXISTS: the classification ids of the sources that show every element, and their
    # cited passage ids; NOT_FOUND / BELOW_FLOOR: every compared classification id.
    classification_ids: tuple[str, ...]
    passage_ids: tuple[str, ...]
    sources: int  # distinct counted sources

    @property
    def mark(self) -> str:
        return {
            "EXISTS": ELEMENT_EXISTS_LIMIT,
            "NOT_FOUND": ELEMENT_NOT_FOUND_LIMIT,
            "BELOW_FLOOR": ELEMENT_BELOW_FLOOR_LIMIT,
            "UNDECIDED": ELEMENT_UNDECIDED_LIMIT,
        }[self.kind]


_BAD_RELATIONS = frozenset(
    {
        PrecedentState.UNRESOLVED,
        PrecedentState.UNASSESSABLE,
        PrecedentState.CONTRADICTORY_EVIDENCE,
        PrecedentState.SUPERFICIAL_SIMILARITY,
        PrecedentState.NO_DIRECT_PRECEDENT_IDENTIFIED,
    }
)


def _target_items(
    packet: AdjudicationCasePacket | Any, target_id: str
) -> list[CommittedComparisonView]:
    return sorted(
        (
            item
            for item in packet.comparisons
            if str(item.comparison.comparison.mcu_id) == target_id
        ),
        key=lambda i: (
            str(i.comparison.comparison.source_id),
            str(i.commit_id),
            str(i.comparison.comparison.chain.verification.verification_id),
        ),
    )


_Wording = tuple[tuple[str, str], ...]


def _profile(packet: AdjudicationCasePacket | Any, target_id: str) -> Any | None:
    return next((p for p in packet.target_profiles if str(p.target_id) == target_id), None)


def _current_commitments(packet: AdjudicationCasePacket | Any, target_id: str) -> _Wording:
    profile = _profile(packet, target_id)
    if profile is None:
        return ()
    return tuple(
        (str(c.commitment_id), str(c.text)) for c in build_proposition(profile).commitments
    )


def _rule_reason(
    packet: AdjudicationCasePacket | Any, item: CommittedComparisonView, current: _Wording
) -> str:
    """The rule's own count on top of the chart's; empty when the rule counts the item:
    graph-authorized, and the proposition compared is the target's current one (never an
    older, narrower one)."""
    if item.projection_status != "GRAPH_AUTHORIZED":
        return "not authorized for this part in the evidence graph"
    compared = tuple(
        (str(c.commitment_id), str(c.text))
        for c in item.comparison.comparison.chain.proposition.commitments
    )
    if not current or compared != current:
        return "compared with another wording of this part than the current one"
    return ""


def rule_chart(
    packet: AdjudicationCasePacket | Any,
    target_id: str,
    *,
    target_kinds: dict[str, str] | None = None,
    names: dict[str, str] | None = None,
) -> TargetChart | None:
    """The chart the rule reads: ADR-143's chart with every column the rule does not
    count marked as left out (the reader shows the same chart), and its rows the current
    proposition's elements, material as the counted comparisons judged them, so a left-out
    comparison never shapes the finding. ``packet`` needs only ``comparisons`` and
    ``target_profiles``."""
    items = _target_items(packet, target_id)
    notice = build_element_chart(items, target_kinds, names)
    if notice is None:
        return None
    chart = notice.targets[0]
    current = _current_commitments(packet, target_id)
    columns: list[Column] = []
    material: set[str] = set()
    for col in chart.columns:
        group = [i for i in items if str(i.comparison.comparison.source_id) == col.source_id]
        reason = next((r for r in (_rule_reason(packet, i, current) for i in group) if r), "")
        if col.counted and reason:
            col = replace(col, not_counted=reason)
        if col.counted:
            for i in group:
                material |= set(i.comparison.comparison.chain.verification.material_commitment_ids)
        columns.append(col)
    ids = {c for c, _ in current}
    # Wording from the counted comparisons only (their proposition is the current one),
    # so a left-out older wording never names a row.
    counted_ids = {c.source_id for c in columns if c.counted}
    worded = build_element_chart(
        [i for i in items if str(i.comparison.comparison.source_id) in counted_ids],
        target_kinds,
        names,
    )
    wording = {r.commitment_id: r for r in worded.targets[0].rows} if worded else {}
    rows = tuple(
        replace(
            r,
            material=r.commitment_id in material,
            text=w.text,
            display=w.display,
            match_words=w.match_words,
            parent=w.parent,
        )
        if (w := wording.get(r.commitment_id)) is not None
        else replace(r, material=r.commitment_id in material)
        for r in chart.rows
        if r.commitment_id in ids
    )
    return replace(chart, columns=tuple(columns), rows=rows)


def real_gap(chart: TargetChart, i: int) -> bool:
    """Column ``i`` does not show (or contradicts) a mechanism, feature or link."""
    return any(
        r.kind not in SECONDARY_KINDS
        and r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED}
        for r in chart.material_rows()
    )


def _exists_guard(packet: AdjudicationCasePacket, item: CommittedComparisonView) -> bool:
    """Gate C's own eligibility for a decisive source (gates.py), item by item."""
    from novelty_harness.adjudication.gates import authorized_gate_c_relations

    compared = item.comparison.comparison
    classification = item.comparison.classification
    return (
        bool(authorized_gate_c_relations(packet, item))
        and compared.source_id == classification.source_id
        and compared.source_version_id is not None
        and compared.source_version_id == classification.source_version_id
        and compared.chain.verification.state == SupportVerificationState.SUPPORTED
        and bool(item.cited_passages)
        and all(
            p.passage.source_id == compared.source_id
            and p.passage.source_version_id == compared.source_version_id
            for p in item.cited_passages
        )
        and classification.decisive
        and classification.relation not in _BAD_RELATIONS
        and not classification.missing_elements
        and not classification.missing_relationships
        and not classification.configuration_gap
        and not classification.contradictions
        and not classification.unresolved
    )


def _floor_sources(chart: TargetChart) -> int:
    """Distinct counted sources with complete context that do not show a mechanism,
    feature or link (ruling 10: purpose, target, context or outcome alone never count,
    and a cell that cannot tell is no gap)."""
    return len(
        {chart.columns[i].source_id for i in chart.not_showing_columns() if real_gap(chart, i)}
    )


def held_by_ruling_10(chart: TargetChart) -> tuple[int, ...]:
    """Ruling 10: counted columns whose only elements not shown (or contradicted) are
    purpose, target, context or outcome, whatever else cannot be told in them."""
    return tuple(i for i in chart.not_showing_columns() if not real_gap(chart, i))


def element_decision(packet: AdjudicationCasePacket, target_id: str) -> ElementDecision:
    """The chart's decision for one target, from the sealed packet alone (0 calls)."""
    chart = rule_chart(packet, target_id)
    if chart is None:
        return ElementDecision("UNDECIDED", (), (), 0)
    items = _target_items(packet, target_id)
    counted = chart.counted_columns()
    sources = len(counted)
    showing: list[CommittedComparisonView] = []
    for i in counted:
        col = chart.columns[i]
        group = [x for x in items if str(x.comparison.comparison.source_id) == col.source_id]
        if (
            chart.material_rows()
            and all(r.cells[i].state == CellState.SHOWN for r in chart.material_rows())
            and all(_exists_guard(packet, x) for x in group)
        ):
            showing.extend(group)
    if showing:
        return ElementDecision(
            "EXISTS",
            tuple(str(x.comparison.classification.classification_id) for x in showing),
            tuple(
                dict.fromkeys(str(p.passage.passage_id) for x in showing for p in x.cited_passages)
            ),
            sources,
        )
    every = tuple(
        str(x.comparison.classification.classification_id)
        for x in items
        if any(
            chart.columns[i].source_id == str(x.comparison.comparison.source_id) for i in counted
        )
    )
    if chart.finding != Finding.NOT_SHOWN or held_by_ruling_10(chart):
        return ElementDecision("UNDECIDED", every, (), sources)
    floor_met = _floor_sources(chart) >= FLOOR
    profile = _profile(packet, target_id)
    if floor_met and profile is not None and profile.target_kind == "COMBINATION":
        # Ruling 3: for a combination, each member part is itself not found in at least
        # FLOOR counted sources.
        for member in profile.combination_members:
            member_chart = rule_chart(packet, str(member))
            if (
                member_chart is None
                or member_chart.finding != Finding.NOT_SHOWN
                or held_by_ruling_10(member_chart)
                or _floor_sources(member_chart) < FLOOR
            ):
                floor_met = False
                break
    return ElementDecision("NOT_FOUND" if floor_met else "BELOW_FLOOR", every, (), sources)
