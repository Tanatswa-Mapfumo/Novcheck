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
  own floor: at least ``FLOOR`` distinct works (ruling 12) among the counted sources
  the classifier found related with a named gap (ruling 11 a), and for a combination the
  same for each member part; no counted comparison may be unassessable, unresolved or
  contradictory (ruling 11 b). Gate A must allow it fully, Gate B must grant its positive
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
from novelty_harness.adjudication.disagreement_scope import TYPED_PARTS
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.domain.enums import PrecedentState, TraceStatus
from novelty_harness.evidence.element_chart import (
    CellState,
    Column,
    Finding,
    TargetChart,
    build_element_chart,
)
from novelty_harness.evidence.graph.assessment_view import CommittedComparisonView
from novelty_harness.evidence.mapping.dimensions import build_proposition
from novelty_harness.evidence.provenance.independence import independent_root_map
from novelty_harness.evidence.verification.models import SupportVerificationState

FLOOR = 3  # rulings 3, 11 and 12: distinct related works before "not found" can count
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
# Ruling 15 (a): one mark per source family not searched (no registered provider) beside a
# "potentially new" under the rule; the reader never prints that verdict without them.
UNSEARCHED_PREFIX = "element_test_not_searched_"

DecisionKind = Literal["EXISTS", "NOT_FOUND", "BELOW_FLOOR", "UNDECIDED"]


@dataclass(frozen=True)
class ElementDecision:
    kind: DecisionKind
    # EXISTS: the classification ids of the sources that show every element, and their
    # cited passage ids; NOT_FOUND / BELOW_FLOOR: every compared classification id.
    classification_ids: tuple[str, ...]
    passage_ids: tuple[str, ...]
    sources: int  # distinct counted sources
    # Why an UNDECIDED decision is undecided, for the reader's words: "GUARD" (one
    # source shows every element but its comparison is not decisive or fully supported,
    # m2), "OPEN" (a counted comparison is unassessable, unresolved or contradictory,
    # ruling 11 b), "HELD" (ruling 10), or "" (anything else).
    reason: str = ""
    floor_works: int = 0  # rulings 11 a, 12 and 13: distinct works on the floor (the target's)
    unrelated: int = 0  # counted sources with a gap left off the floor (not a near miss)
    # Ruling 13's record: each floor work of the target, recomputed from the sealed packet
    # at 0 calls (it is not stored); nothing in the rule reads it.
    floor: tuple["FloorWork", ...] = ()
    # Ruling 16: related works with a named gap that the target's own searches (or a
    # member's) did not find; recorded and counted by the reader, never on the floor.
    elsewhere: tuple["FloorWork", ...] = ()
    # Related works some source of which has no recorded routing: never on the floor.
    unrouted: tuple["FloorWork", ...] = ()

    @property
    def mark(self) -> str:
        return {
            "EXISTS": ELEMENT_EXISTS_LIMIT,
            "NOT_FOUND": ELEMENT_NOT_FOUND_LIMIT,
            "BELOW_FLOOR": ELEMENT_BELOW_FLOOR_LIMIT,
            "UNDECIDED": ELEMENT_UNDECIDED_LIMIT,
        }[self.kind]


# Ruling 11 (a): the relations the ADR-028 classifier gives a source that is related to
# the target and has a named gap (gates.py: STRONG_PARTIAL needs matched mechanism and
# more; COMPONENT_PRECEDENT_ONLY a supported component; ANALOGOUS a supported analogous
# commitment; each lists what is missing). NO_DIRECT_PRECEDENT_IDENTIFIED is left out:
# the classifier gives it when verification is not supported or nothing matched, so it
# says nothing of relatedness; SUPERFICIAL_SIMILARITY, UNRESOLVED, UNASSESSABLE and
# CONTRADICTORY_EVIDENCE say the source is not (or not knowably) related.
_FLOOR_RELATIONS = frozenset(
    {
        PrecedentState.STRONG_PARTIAL_PRECEDENT,
        PrecedentState.COMPONENT_PRECEDENT_ONLY,
        PrecedentState.ANALOGOUS_PRECEDENT,
    }
)
# Ruling 11 (b): while any counted comparison of the target (or of a combination's
# member) has one of these, the rule never calls the target potentially new.
_OPEN_RELATIONS = frozenset(
    {
        PrecedentState.UNASSESSABLE,
        PrecedentState.UNRESOLVED,
        PrecedentState.CONTRADICTORY_EVIDENCE,
    }
)
# n3: the kinds of row whose absence is a real gap (mechanism, feature or link).
GAP_KINDS = frozenset({"MECHANISM", "ARCHITECTURE", "FEATURES", "RELATIONSHIPS", "CONTROL_FLOW"})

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
    """Column ``i`` does not show (or contradicts) a mechanism, feature or link: an
    allow-list of kinds (n3), so a problem, constraint or test row is never a gap."""
    return any(
        r.kind in GAP_KINDS and r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED}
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


def rule_selected(packet: AdjudicationCasePacket | Any, scope: Any | None = None) -> bool:
    """m1: the rules in force (``scope``, a rescope's, else the packet's sealed ones)
    name element-test-v1 with typed-parts-v1."""
    scope = scope or packet.manifest.disagreement_scope
    rules = set(scope.rules) if scope is not None else set()
    return ELEMENT_TEST in rules and TYPED_PARTS in rules


def _column_items(
    items: list[CommittedComparisonView], col: Column
) -> list[CommittedComparisonView]:
    return [x for x in items if str(x.comparison.comparison.source_id) == col.source_id]


def related_with_gap(item: CommittedComparisonView) -> bool:
    """Ruling 11 (a): the classifier says related, and names what is missing."""
    c = item.comparison.classification
    return c.relation in _FLOOR_RELATIONS and bool(
        c.missing_elements or c.missing_relationships or c.configuration_gap
    )


def work_keys(packet: AdjudicationCasePacket | Any) -> dict[str, str]:
    """Ruling 12: the work each source belongs to, from the sealed Phase 5 lineage.

    Fusion already merges one DOI (or one provider id) into one source before Phase 5;
    lineage clusters then join versions, mirrors and other confirmed dependencies. A
    source maps to its cluster's one root; where any cluster it is joined to has more
    than one root, or a source's root is ambiguous, the whole joined group counts as one
    work (the safe side: it can only lower the floor count). A source in no cluster is its
    own work. Titles or equal text never join two sources (ADR on fusion identity)."""
    lineage = tuple(getattr(getattr(packet, "phase6_view", None), "lineage", ()) or ())
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for cluster in lineage:
        members = [str(s) for s in cluster.source_ids]
        for m in members[1:]:
            a, b = find(members[0]), find(m)
            if a != b:
                parent[max(a, b)] = min(a, b)
    roots = {
        str(k): (str(v) if v is not None else None)
        for k, v in independent_root_map(lineage).items()
    }
    group_roots: dict[str, set[str | None]] = {}
    for cluster in lineage:
        for sid in cluster.source_ids:
            group_roots.setdefault(find(str(sid)), set()).add(roots.get(str(sid)))
    keys: dict[str, str] = {}
    for sid in parent:
        g = find(sid)
        found = group_roots.get(g, {None})
        keys[sid] = (
            "root:" + next(iter(found))  # type: ignore[operator]
            if len(found) == 1 and None not in found
            else "group:" + g
        )
    return keys


def shows_gap_kind(chart: TargetChart, i: int) -> bool:
    """Ruling 13: column ``i`` shows at least one mechanism, feature or link of the
    target (read from the rule's chart, the one source of truth)."""
    return any(
        r.kind in GAP_KINDS and r.cells[i].state == CellState.SHOWN for r in chart.material_rows()
    )


def _floor_columns(packet: AdjudicationCasePacket | Any, chart: TargetChart) -> tuple[int, ...]:
    """Counted columns with complete context that do not show a mechanism, feature or
    link (ruling 10: purpose, target, context or outcome alone never count, and a cell
    that cannot tell is no gap), that show at least one (ruling 13: a near miss shares
    something real and lacks something real), and every comparison of which is related
    with a named gap (ruling 11 a)."""
    items = _target_items(packet, chart.target_id)
    return tuple(
        i
        for i in chart.not_showing_columns()
        if real_gap(chart, i)
        and shows_gap_kind(chart, i)
        and (group := _column_items(items, chart.columns[i]))
        and all(related_with_gap(x) for x in group)
    )


@dataclass(frozen=True)
class FloorWork:
    """One floor work, for scoring a stricter floor at 0 calls (the build thread's
    addition to ruling 13). Nothing in the rule reads it."""

    work: str
    source_ids: tuple[str, ...]
    relations: tuple[str, ...]
    shows: tuple[str, ...]  # allow-list element ids shown in the work's columns
    misses: tuple[str, ...]  # allow-list element ids not shown or contradicted


def routed_finds(
    packet: AdjudicationCasePacket | Any, target_id: str, priority: int
) -> frozenset[str]:
    """Ruling 16: the sources Phase 6 assessed for ``target_id`` with this routing
    priority in the sealed candidate ledger (0: found by a search for the target or a
    member; 1: found only by searches for other parts)."""
    outcomes = getattr(getattr(packet, "phase6_view", None), "candidate_outcomes", ()) or ()
    return frozenset(
        str(o.source_id)
        for o in outcomes
        if str(o.target_id) == target_id and o.routing_priority == priority
    )


def own_finds(packet: AdjudicationCasePacket | Any, target_id: str) -> frozenset[str]:
    """Ruling 16: the sources Phase 6 assessed for ``target_id`` that a search for the
    target or one of its members found (a discovery path with that part's id). Read from
    the sealed Phase 6 view's candidate ledger, whose routing priority 0 records exactly
    that (``select_candidate_sources``'s "wanted" set); a record without it is not own."""
    return routed_finds(packet, target_id, 0)


WorkSide = Literal["own", "elsewhere", "unrouted"]


def floor_record(
    packet: AdjudicationCasePacket | Any, chart: TargetChart, *, side: WorkSide = "own"
) -> tuple[FloorWork, ...]:
    """Each related work of ``chart`` with a named gap: its sources, relations, and the
    mechanism, feature and link elements it shows and misses, sorted by work. Sources
    are joined into works first (lineage, then ruling 14); then (ruling 16) a work is
    ``own`` (the floor) when any of its sources was found by the target's own searches,
    ``elsewhere`` when every source is recorded as found only for other parts, and
    ``unrouted`` otherwise (no routing recorded for some source)."""
    keys = work_keys(packet)
    items = _target_items(packet, chart.target_id)
    rows = [r for r in chart.material_rows() if r.kind in GAP_KINDS]
    mine = own_finds(packet, chart.target_id)
    theirs = routed_finds(packet, chart.target_id, 1)
    columns = list(_floor_columns(packet, chart))
    # Ruling 14: a source whose compared text is the same, after white space is
    # normalised, as another's is the same work (identical text cannot be several pieces
    # of evidence). Joined source by source, then with the lineage keys (union-find);
    # an empty text joins nothing.
    parent: dict[str, str] = {}

    def find(key: str) -> str:
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    def join(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for i in columns:
        sid = chart.columns[i].source_id
        key = keys.get(sid, "source:" + sid)
        join(f"col:{i}", key)
        text = _compared_text(items, [chart.columns[i]])
        if text:
            join(f"col:{i}", "text:" + text)
    by_work: dict[str, list[int]] = {}
    for i in columns:
        members = sorted(
            k for k in parent if find(k) == find(f"col:{i}") and not k.startswith(("col:", "text:"))
        )
        by_work.setdefault(members[0] if members else f"col:{i}", []).append(i)
    out: list[FloorWork] = []
    for work, cols in sorted(by_work.items()):
        ids = {chart.columns[i].source_id for i in cols}
        found = "own" if ids & mine else "elsewhere" if ids <= theirs else "unrouted"
        if found != side:
            continue
        out.append(
            FloorWork(
                work,
                tuple(sorted(chart.columns[i].source_id for i in cols)),
                tuple(
                    sorted(
                        {
                            str(getattr(x.comparison.classification.relation, "value", ""))
                            or str(x.comparison.classification.relation)
                            for i in cols
                            for x in _column_items(items, chart.columns[i])
                        }
                    )
                ),
                tuple(
                    r.commitment_id
                    for r in rows
                    if any(r.cells[i].state == CellState.SHOWN for i in cols)
                ),
                tuple(
                    r.commitment_id
                    for r in rows
                    if any(
                        r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED}
                        for i in cols
                    )
                ),
            )
        )
    return tuple(out)


def _compared_text(items: list[CommittedComparisonView], cols: list[Column]) -> str:
    """The text a work was compared on: every passage of its comparisons, white space
    normalised, in a fixed order."""
    return "\n".join(
        sorted(
            {
                " ".join(str(p.text).split())
                for col in cols
                for x in _column_items(items, col)
                for p in x.comparison.comparison.chain.bundle.passages
            }
        )
    )


def unsearched_only(packet: AdjudicationCasePacket | Any, target_id: str) -> tuple[str, ...] | None:
    """Ruling 15 (a): the source families left unsearched for the target and its members
    because no provider is registered for them, when that is the only provider or access
    limit on it; None when anything else (a provider failure, an access failure, another
    recorded access limit) limits it."""
    manifest = packet.manifest
    profile = _profile(packet, target_id)
    scope = {target_id} | {str(m) for m in getattr(profile, "combination_members", ())}
    if any(str(f) != "BLOCKED_NO_PROVIDER" for f in manifest.access_failures):
        return None
    cells = [c for c in manifest.coverage_cells if str(c.mcu_id) in scope]
    if any(_value(c.state) == "PROVIDER_FAILURE" for c in cells):
        return None
    return tuple(
        sorted(
            {_value(c.evidence_family) for c in cells if _value(c.state) == "BLOCKED_NO_PROVIDER"}
        )
    )


def planned_searches(
    packet: AdjudicationCasePacket | Any, target_id: str
) -> tuple[tuple[str, int, int], ...]:
    """Ruling 15 (b), for the reader: (part id, planned searches run, planned searches)
    for the part, or for each member of a combination, from the sealed research plan's
    intents planned for that part alone and the research record's answered requests (a
    query counts once, however many providers or pages it took). Empty when the run
    recorded no plan or no research."""
    manifest = packet.manifest
    plan = getattr(manifest, "research_plan", None)
    research = getattr(manifest, "research_result", None)
    if plan is None or research is None:
        return ()
    profile = _profile(packet, target_id)
    members = tuple(str(m) for m in getattr(profile, "combination_members", ())) or (target_id,)
    # A query counts as run when at least one of its requests (to any provider) was
    # answered; a query sent to two providers is one search.
    sent = {
        str(getattr(e.compiled_query, "query_id", ""))
        for e in research.request_events
        if e.compiled_query is not None
        and getattr(e, "failure_code", None) is None
        and getattr(getattr(e, "call", None), "status", None) == TraceStatus.SUCCESS
    }
    out = []
    for member in members:
        planned = {
            str(i.query_id)
            for i in plan.intents
            if str(i.mcu_id) == member and getattr(i, "combination_id", None) is None
        }
        out.append((member, len(planned & sent), len(planned)))
    return tuple(out)


def last_round_only(packet: AdjudicationCasePacket | Any) -> bool:
    """Ruling 15 (b), the Mac's M2b: True when the sealed manifest's query history holds
    queries sent in an earlier research round (a Phase 7 escalation replaces the research
    record, and the earlier round's answers are not sealed), so ``planned_searches``
    counts the last round's answered queries only.

    The first round writes the history as one entry per request event, in order; an
    escalation appends its own attempts. So the history differs from the research
    record's own list exactly when a later round ran, even one that sent every earlier
    query again (the Mac's n2: a set test missed that case)."""
    manifest = packet.manifest
    research = getattr(manifest, "research_result", None)
    history = tuple(str(q) for q in (getattr(manifest, "query_history", ()) or ()))
    if research is None or not history:
        return False
    current = tuple(
        str(getattr(e.compiled_query, "query_id", ""))
        for e in research.request_events
        if e.compiled_query is not None
    )
    return history != current


def _value(x: Any) -> str:
    return str(getattr(x, "value", x))


def floor_works(packet: AdjudicationCasePacket | Any, chart: TargetChart) -> int:
    """Ruling 12: distinct works among the floor columns."""
    return len(floor_record(packet, chart))


def unrelated_sources(packet: AdjudicationCasePacket | Any, chart: TargetChart) -> int:
    """Ruling 11 (c): counted sources with a real gap left off the floor as unrelated
    (not related with a named gap, or showing no mechanism, feature or link)."""
    floor = set(_floor_columns(packet, chart))
    return sum(1 for i in chart.not_showing_columns() if real_gap(chart, i) and i not in floor)


def _open(packet: AdjudicationCasePacket | Any, chart: TargetChart) -> bool:
    """Ruling 11 (b): a counted comparison is unassessable, unresolved or contradictory."""
    items = _target_items(packet, chart.target_id)
    return any(
        x.comparison.classification.relation in _OPEN_RELATIONS
        for i in chart.counted_columns()
        for x in _column_items(items, chart.columns[i])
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
    record = floor_record(packet, chart)
    works = len(record)
    unrelated = unrelated_sources(packet, chart)
    elsewhere = floor_record(packet, chart, side="elsewhere")
    unrouted = floor_record(packet, chart, side="unrouted")
    if chart.finding == Finding.ALL_IN_ONE:
        # m2: a source shows every element, but the rule's own guard (decisive, whole
        # verification supported, no named gap, Gate C's join) does not hold for it.
        return ElementDecision(
            "UNDECIDED", every, (), sources, "GUARD", works, unrelated, record, elsewhere, unrouted
        )
    if chart.finding != Finding.NOT_SHOWN:
        return ElementDecision(
            "UNDECIDED", every, (), sources, "", works, unrelated, record, elsewhere, unrouted
        )
    if held_by_ruling_10(chart):
        return ElementDecision(
            "UNDECIDED", every, (), sources, "HELD", works, unrelated, record, elsewhere, unrouted
        )
    profile = _profile(packet, target_id)
    members = (
        [rule_chart(packet, str(m)) for m in profile.combination_members]
        if profile is not None and profile.target_kind == "COMBINATION"
        else []
    )
    if _open(packet, chart) or any(m is not None and _open(packet, m) for m in members):
        return ElementDecision(
            "UNDECIDED", every, (), sources, "OPEN", works, unrelated, record, elsewhere, unrouted
        )
    floor_met = works >= FLOOR
    # Ruling 3: for a combination, each member part is itself not found in at least
    # FLOOR distinct works.
    for member_chart in members if floor_met else []:
        if (
            member_chart is None
            or member_chart.finding != Finding.NOT_SHOWN
            or held_by_ruling_10(member_chart)
            or floor_works(packet, member_chart) < FLOOR
        ):
            floor_met = False
            break
    return ElementDecision(
        "NOT_FOUND" if floor_met else "BELOW_FLOOR",
        every,
        (),
        sources,
        "",
        works,
        unrelated,
        record,
        elsewhere,
        unrouted,
    )
