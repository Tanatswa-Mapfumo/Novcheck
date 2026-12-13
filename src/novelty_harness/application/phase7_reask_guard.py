"""ADR-056: the verdict guard on the existing Phase 7 retries (reference profile only).

Before ADR-056 the Phase 7 retries (batch roles, rebuttal, judge) accepted a second
answer whose verdict or findings differed from the rejected first answer. The guard
reads the verdict-bearing facts of the first answer from plain JSON (so an answer
rejected by a nested validator is guarded too) and requires the retry to keep them.
Citation and link fields may change: the unchanged deterministic checks validate
them. Unreadable facts are terminal; only a non-object answer retries unguarded.

The retry requests themselves are unchanged: their instruction bytes are bound by
persisted hashes (``adjudication/execution.py`` approved-recovery hashes and the
batch store's ``role_batch_request`` digest), so fixed per-message notes and a
rejected-proposal block would need a versioned Phase 7 request protocol.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, cast, get_args

from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.roles import ChallengeEffect
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepVerdictChanged,
    json_text,
)

PHASE7_SCHEMA_CATEGORY = "PHASE7_SCHEMA_REJECTED"
PHASE7_NATIVE_CATEGORY = "PHASE7_NATIVE_REJECTED"
UNCLASSIFIED_MESSAGE = "<unclassified Phase 7 message>"
UNREADABLE_MESSAGE = "Phase 7 rejected answer has unreadable verdict facts"

# Every constant ValueError message of the Phase 7 validators a retry can follow
# (roles.py, judge.py, needs.py and batch_prompts.py; a test keeps this set exact).
# Only these exact constants are journaled; anything else is logged as unclassified.
PHASE7_MESSAGES = frozenset(
    {
        "Challenge IDs must be unique",
        "Challenge scope differs from prosecution case",
        "Defense IDs must be unique",
        "Defense point scope differs from defense case",
        "Unbounded dispute cannot assert a candidate pair",
        "Bounded dispute needs exactly two candidates",
        "Dispute candidates must be distinct",
        "Candidate scope differs from dispute",
        "Role proposal scope differs from the case packet",
        "Role citation IDs must be unique",
        "Role comparison ID is absent from the packet target",
        "Role citation requires a packet comparison ID",
        "Role source ID is absent from its packet comparison",
        "Role source version ID is absent from its packet comparison",
        "Role passage ID is absent from its packet comparison",
        "Role graph relation ID is absent from authorized packet relations",
        "Prosecution prompt version is stale",
        "One direct challenge cannot stitch multiple comparisons",
        "Defense prompt version is stale",
        "Rebuttal must name a dispute and an argument",
        "Rebuttal links must be unique",
        "First-pass roles address different targets",
        "Rebuttal links differ from validated dispute arguments",
        "Judge argument order must contain A and B once",
        "Judge finding differs from run scope",
        "Judge proposal contains forbidden authority fields",
        "Judge proposal scope differs from packet arguments",
        "Judge proposal cites an absent or contradictory argument",
        "Judge proposal cites Phase 6 ID absent from target packet",
        "Judge counterfactual lacks its decisive nearest comparison",
        "Dispute candidate cites foreign Phase 6 comparison",
        "Substantial candidate has no Phase 6 residual difference",
        "Supplied dispute omits or replaces a validated resolution candidate",
        "Impact gate facts have foreign dispute scope",
        "Impact requires the complete validated candidate pair",
        "Counterbalance pair differs in scope, packet, arguments, evidence, rubric or model",
        "Counterbalance needs two distinct runs in reversed orders",
        "Counterbalance needs distinct arguments and an explicit configuration",
        "Judge reconciliation requires a full counterbalance comparison pair",
        "Comparison stability, normalized resolution or identity differs from actual findings",
        "Alternate comparison differs from the primary sealed dispute",
        "Heterogeneous comparison requires a different configured model",
        "Alternate comparison reuses a primary judge run",
        "Input clarification must name missing input or structure",
        "Gate D research needs a missing prior-art reference",
        "Input clarification scope differs from packet",
        "Research gap scope differs from packet",
        "Research gap comparison link is absent from packet target",
        "Research gap argument links must be unique",
        "Gate D external basis cannot label another gate",
        "Gate A does not permit a comparable Gate D target",
        "Gate D research requires a typed external fact basis",
        "Gate D external fact basis has foreign scope",
        "Gate D external fact basis does not bind a defined contribution",
        "Gate D external fact basis differs from request references",
        "Gate D external fact basis lacks an unassessed source in Phase 6",
        "Gate D external fact basis lacks a verified source contradiction",
        "Gate D external fact basis lacks uncertain external chronology",
        "Gap references differ from typed proposed content",
        "Research outcome differs from updated bound state",
        "Research request differs from sealed assessment context",
        "Need/gap references must exactly match typed proposed content",
        "Proposed need/gap IDs must be unique",
        "Proposed need/gap has foreign target",
        "Proposed research gap links absent role argument",
        "Proposed input need ID conflicts",
        "Proposed research gap ID conflicts",
        "Research disposition differs from request scope",
        "Unavailable research disposition requires an explicit limitation",
        "Research disposition lacks its cumulative budget policy",
        "Research disposition differs from deterministic dispatch permission",
        "unsupported explicit batch packet projection",
        "unsupported batch packet projection",
        "batch method permits at most one observed-rejection recovery",
        "batch configuration requires an explicit provider",
        "Batch must cover each exact selected target once",
        "Batch output differs from its selected semantic role",
        "Role response differs from the explicitly selected target",
    }
)


def logged_message(error: BaseException) -> str:
    """The exact constant, or a fixed placeholder: never runtime or model text."""
    text = str(error)
    return text if text in PHASE7_MESSAGES else UNCLASSIFIED_MESSAGE


_EFFECTS = frozenset(get_args(ChallengeEffect))
_DISPOSITIONS = frozenset({"CONCESSION", "OBJECTION", "UNRESOLVED"})
_ROLES = frozenset({"PROSECUTOR", "DEFENDER"})
_GROUPS = ("accepted_challenge_ids", "rejected_challenge_ids", "uncertain_challenge_ids")

Facts = tuple[Any, ...]


def _object(data: Any) -> dict[str, Any] | None:
    return cast(dict[str, Any], data) if isinstance(data, dict) else None


def _list(record: Mapping[str, Any], key: str, *, required: bool = False) -> list[Any]:
    value = record.get(key)
    if value is None and not required:
        return []
    if not isinstance(value, list):
        raise FactsUnreadable()
    return cast(list[Any], value)


def _rows(record: Mapping[str, Any], key: str, *, required: bool = False) -> list[dict[str, Any]]:
    rows = _list(record, key, required=required)
    if not all(isinstance(row, dict) for row in rows):
        raise FactsUnreadable()
    return cast(list[dict[str, Any]], rows)


def _texts(record: Mapping[str, Any], key: str) -> list[str]:
    values = _list(record, key)
    if not all(isinstance(value, str) for value in values):
        raise FactsUnreadable()
    return cast(list[str], values)


def _needs(record: Mapping[str, Any]) -> tuple[Any, ...]:
    """Input needs and research gaps: kind, target and gate/type/stage."""
    needs = [
        ("NEED", json_text(row, "target_id"), json_text(row, "material_gate", optional=True))
        for row in _rows(record, "input_needs")
    ]
    gaps = [
        (
            "GAP",
            json_text(row, "target_id"),
            json_text(row, "gap_type"),
            json_text(row, "requesting_stage"),
        )
        for row in _rows(record, "research_gaps")
    ]
    return tuple(sorted(needs, key=repr)) + tuple(sorted(gaps, key=repr))


Held = Mapping[str, frozenset[str]]
_DIRECT = "DIRECT_CHALLENGE"


def role_comparison_ids(packet: AdjudicationCasePacket) -> dict[str, frozenset[str]]:
    """Per target, the packet comparison IDs a role may cite (mirror of the role
    citation check, used only to tell which cited IDs the packet holds)."""
    held: dict[str, set[str]] = {}
    for item in packet.comparisons:
        target = item.comparison.comparison.chain.edge.mcu_id
        held.setdefault(target, set()).add(str(item.comparison.classification.classification_id))
    return {target: frozenset(ids) for target, ids in held.items()}


def _case_facts(record: Mapping[str, Any], prosecution: bool, held: Held) -> Facts:
    """Target; per finding kind (challenge effect or point disposition) the count and
    the set of packet-held comparison IDs cited; each direct challenge's held set (the
    stitched-challenge repair is checked per row); and needs. IDs, thesis and wording
    may change; comparison IDs the packet does not hold are not facts (the unchanged
    check rejects them)."""
    key, field, allowed = (
        ("challenges", "effect", _EFFECTS)
        if prosecution
        else ("points", "disposition", _DISPOSITIONS)
    )
    target = json_text(record, "target_id") or ""
    known = held.get(target, frozenset())
    counts: dict[str, int] = {}
    cited: dict[str, frozenset[str]] = {}
    direct: list[frozenset[str]] = []
    for row in _rows(record, key, required=True):
        kind = json_text(row, field) or ""
        if kind not in allowed:
            raise FactsUnreadable()
        ids = _texts(row, "comparison_ids")
        if kind == _DIRECT:
            direct.append(frozenset(ids) & known)
        counts[kind] = counts.get(kind, 0) + 1
        cited[kind] = cited.get(kind, frozenset()) | (frozenset(ids) & known)
    return (target, counts, cited, tuple(sorted(direct, key=sorted)), _needs(record))


MAX_STITCHED_ROWS = 8  # above this the split exception is refused (exact rows only)

Rows = tuple[frozenset[str], ...]


def _canonical(rows: Iterable[frozenset[str]]) -> Rows:
    return tuple(sorted(rows, key=lambda row: tuple(sorted(row))))


def _split_possible(pieces: Rows, rows: Rows) -> bool:
    """Cheap necessary conditions, checked before any search."""
    if any(not piece for piece in pieces):
        return False
    if len(pieces) > sum(len(row) for row in rows):
        return False
    if not all(any(piece <= row for row in rows) for piece in pieces):
        return False
    held = Counter(x for row in rows for x in row)
    cited = Counter(x for piece in pieces for x in piece)
    return held == cited


def _split(pieces: Rows, rows: Rows) -> bool:
    """Whether ``pieces`` partition ``rows`` exactly: every piece is a non-empty
    subset of one row, the pieces of a row are disjoint and cover it. Memoized on
    the canonical (sorted) remaining pieces and rows."""
    memo: dict[tuple[Rows, Rows], bool] = {}

    def search(left: Rows, open_rows: Rows) -> bool:
        if not left:
            return all(not row for row in open_rows)
        key = (left, open_rows)
        if key not in memo:
            piece, rest = left[0], left[1:]
            memo[key] = any(
                piece <= row
                and search(
                    rest,
                    _canonical((*open_rows[:index], row - piece, *open_rows[index + 1 :])),
                )
                for index, row in enumerate(open_rows)
                if index == 0 or row != open_rows[index - 1]  # identical rows: try once
            )
        return memo[key]

    pieces, rows = _canonical(pieces), _canonical(rows)
    return _split_possible(pieces, rows) and search(pieces, rows)


def _keep_direct(first: Rows, retry: Rows) -> None:
    """Direct challenges, per row. A row citing at least two distinct packet-held
    comparisons (the stitched-challenge repair) may become several direct challenges,
    each citing a non-empty subset of its held IDs, disjoint and together exactly
    those IDs (at most one challenge per held ID). Every other direct row keeps
    exactly its held set; no uncited direct challenge may be added. With more than
    ``MAX_STITCHED_ROWS`` stitched rows the split exception is refused."""
    if sum(len(row) >= 2 for row in first) > MAX_STITCHED_ROWS:
        if Counter(first) != Counter(retry):
            raise StepVerdictChanged()
        return
    remaining = list(retry)
    stitched: list[frozenset[str]] = []
    for row in first:
        if len(row) >= 2:
            stitched.append(row)
        elif row in remaining:
            remaining.remove(row)
        else:
            raise StepVerdictChanged()
    if not _split(tuple(remaining), tuple(stitched)):
        raise StepVerdictChanged()


def _keep_case(first: Facts, retry: Facts) -> None:
    """Same target and needs; per kind the same count and held comparisons, except
    direct challenges, which are checked per row (``_keep_direct``)."""
    target, counts, cited, direct, needs = first
    after_target, after_counts, after_cited, after_direct, after_needs = retry
    if (target, needs) != (after_target, after_needs):
        raise StepVerdictChanged()
    for kind in (set(counts) | set(after_counts)) - {_DIRECT}:
        before, after = counts.get(kind, 0), after_counts.get(kind, 0)
        was, now = cited.get(kind, frozenset()), after_cited.get(kind, frozenset())
        if before != after or was != now:
            raise StepVerdictChanged()
    _keep_direct(direct, after_direct)


def _equal(first: Facts, retry: Facts) -> None:
    if first != retry:
        raise StepVerdictChanged()


def role_case_guard(*, prosecution: bool, held: Held) -> StepGuard[Facts]:
    """First-pass role: no finding may be added, removed, change its kind or move to
    other prior art (see ``_keep_case``)."""

    def facts(data: Any) -> Facts | None:
        record = _object(data)
        return None if record is None else _case_facts(record, prosecution, held)

    return StepGuard(facts, _keep_case)


def rebuttal_guard() -> StepGuard[Facts]:
    """Rebuttal: same role, target and needs. Dispute, argument and comparison links
    may change (the unchanged checks validate them)."""

    def facts(data: Any) -> Facts | None:
        record = _object(data)
        if record is None:
            return None
        role = json_text(record, "role")
        if role not in _ROLES:
            raise FactsUnreadable()
        return (role, json_text(record, "target_id"), _needs(record))

    return StepGuard(facts, _equal)


def judge_basis_ids(packet: AdjudicationCasePacket, target_id: str) -> frozenset[str]:
    """The Phase 6 IDs a judge finding for ``target_id`` may cite (read-only mirror of
    ``validate_judge_finding``'s basis set, used only to tell which cited IDs exist)."""
    comparisons = [
        item for item in packet.comparisons if item.comparison.classification.mcu_id == target_id
    ]
    comparison_ids = {str(item.comparison.classification.classification_id) for item in comparisons}
    return frozenset(
        comparison_ids
        | {str(p.passage.passage_id) for item in comparisons for p in item.cited_passages}
        | {
            r.edge.edge_id
            for r in packet.authorized_relations
            if str(r.classification_id) in comparison_ids
        }
    )


def judge_guard(arguments: frozenset[str], basis: frozenset[str]) -> StepGuard[Facts]:
    """Judge: each supplied argument keeps its accepted/rejected/uncertain group (an
    argument the first answer put in two groups may settle only as uncertain; one it
    left unclassified stays so; IDs that are not exactly a supplied argument are
    dropped), the same proposed Gate C and Gate D, exactly the same packet-held Phase
    6 basis IDs, the counterfactual's presence, removed element, conclusion and (when
    the packet holds it) nearest comparison, and the same needs. Only IDs the packet
    does not hold may change."""

    def facts(data: Any) -> Facts | None:
        record = _object(data)
        if record is None:
            return None
        groups: dict[str, frozenset[str]] = {}
        for group in _GROUPS:
            for argument in _texts(record, group):
                if argument in arguments:
                    groups[argument] = groups.get(argument, frozenset()) | {group}
        counterfactual = record.get("counterfactual")
        conclusion: Any = None
        if counterfactual is not None:
            item = _object(counterfactual)
            if item is None:
                raise FactsUnreadable()
            equivalent = item.get("substantial_equivalence_after_removal")
            if equivalent is not None and not isinstance(equivalent, bool):
                raise FactsUnreadable()
            nearest = json_text(item, "nearest_comparison_id", optional=True)
            conclusion = (
                "COUNTERFACTUAL",
                json_text(item, "removed_element"),
                equivalent,
                nearest if nearest in basis else None,  # a held nearest comparison stays
            )
        return (
            groups,
            json_text(record, "proposed_gate_c", optional=True),
            json_text(record, "proposed_gate_d", optional=True),
            frozenset(_texts(record, "phase6_basis_ids")) & basis,
            conclusion,
            _needs(record),
        )

    def keep(first: Facts, retry: Facts) -> None:
        groups, gate_c, gate_d, cited, conclusion, needs = first
        after_groups, after_c, after_d, after_cited, after_conclusion, after_needs = retry
        for argument in arguments:
            before = groups.get(argument, frozenset())
            after = after_groups.get(argument, frozenset())
            if len(before) > 1:  # listed in two groups: may settle only as uncertain
                if after != {"uncertain_challenge_ids"}:
                    raise StepVerdictChanged()
            elif before != after:
                raise StepVerdictChanged()
        if (gate_c, gate_d, cited, needs) != (after_c, after_d, after_cited, after_needs):
            raise StepVerdictChanged()
        if (conclusion is None) != (after_conclusion is None):
            raise StepVerdictChanged()
        if conclusion is not None and (
            conclusion[:3] != after_conclusion[:3]
            or (conclusion[3] is not None and conclusion[3] != after_conclusion[3])
        ):
            raise StepVerdictChanged()

    return StepGuard(facts, keep)


def batch_guard(
    target_ids: tuple[str, ...], *, prosecution: bool, held: Held
) -> StepGuard[dict[str, Facts]]:
    """Batch roles: every selected target the first answer gave keeps exactly its
    role-case facts. Like families, a retry may add a case for a selected target the
    first answer omitted (or gave under a target ID matching no selected target)."""

    def facts(data: Any) -> dict[str, Facts] | None:
        record = _object(data)
        if record is None:
            return None
        cases: dict[str, Facts] = {}
        for row in _rows(record, "items", required=True):
            case = _case_facts(row, prosecution, held)
            if case[0] in target_ids and cases.setdefault(case[0], case) != case:
                raise FactsUnreadable()  # one target stated two different ways
        return cases

    def keep(first: dict[str, Facts], retry: dict[str, Facts]) -> None:
        for target, case in first.items():
            if target not in retry:
                raise StepVerdictChanged()
            _keep_case(case, retry[target])

    return StepGuard(facts, keep)
