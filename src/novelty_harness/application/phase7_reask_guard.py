"""ADR-056: the verdict guard on the existing Phase 7 retries (reference profile only).

Before ADR-056 the Phase 7 retries (batch roles, rebuttal, judge) accepted a second
answer whose verdict or findings differed from the rejected first answer. The guard
compares the re-ask with the first answer whenever the first was schema-valid (so it
had a verdict to keep); any difference is terminal, including an added finding.

The retry requests themselves are unchanged: their instruction bytes are bound by
persisted hashes (``adjudication/execution.py`` approved-recovery hashes and the
batch store's ``role_batch_request`` digest), so fixed per-message notes and a
rejected-proposal block would need a versioned Phase 7 request protocol.
"""

from collections import Counter
from collections.abc import Hashable, Iterable

from novelty_harness.adjudication.batch_models import (
    BatchDefenseResponseV1,
    BatchProsecutionResponseV1,
)
from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase, RebuttalCase
from novelty_harness.runtime.semantic.reask import StepVerdictChanged

PHASE7_SCHEMA_CATEGORY = "PHASE7_SCHEMA_REJECTED"
PHASE7_NATIVE_CATEGORY = "PHASE7_NATIVE_REJECTED"
UNCLASSIFIED_MESSAGE = "<unclassified Phase 7 message>"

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


def _same(first: Iterable[Hashable], retry: Iterable[Hashable]) -> None:
    """ADR-056 review: no finding may be dropped, changed or added on a retry."""
    if Counter(first) != Counter(retry):
        raise StepVerdictChanged()


def _needs(case: ProsecutionCase | DefenseCase | RebuttalCase | JudgeFinding) -> list[Hashable]:
    return [
        *(("NEED", n.target_id, n.material_gate) for n in case.input_needs),
        *(("GAP", g.target_id, g.gap_type, g.requesting_stage) for g in case.research_gaps),
    ]


def _role_findings(
    case: ProsecutionCase | DefenseCase, *, with_target: bool = True
) -> list[Hashable]:
    if isinstance(case, ProsecutionCase):
        items: list[Hashable] = [
            ("CHALLENGE", c.target_id, c.effect, tuple(sorted(c.comparison_ids)))
            for c in case.challenges
        ]
    else:
        items = [
            ("POINT", p.target_id, p.disposition, tuple(sorted(p.comparison_ids)))
            for p in case.points
        ]
    target: list[Hashable] = [("TARGET", case.target_id)] if with_target else []
    return [*target, *items, *_needs(case)]


def guard_role_case(
    first: ProsecutionCase | DefenseCase, retry: ProsecutionCase | DefenseCase
) -> None:
    """No argument, concession, input need or research gap of the first answer may be
    dropped or change its kind (effect/disposition), target or comparison, and no new
    one may be added: a retry repairs form, it never adds findings."""
    if type(first) is not type(retry):
        raise StepVerdictChanged()
    _same(_role_findings(first), _role_findings(retry))


def guard_rebuttal(first: RebuttalCase, retry: RebuttalCase) -> None:
    if first.role != retry.role or first.target_id != retry.target_id:
        raise StepVerdictChanged()
    for before, after in (
        (first.dispute_ids, retry.dispute_ids),
        (first.argument_ids, retry.argument_ids),
        (first.comparison_ids, retry.comparison_ids),
    ):
        if set(before) != set(after):
            raise StepVerdictChanged()
    _same(_needs(first), _needs(retry))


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


def _counterfactual(finding: JudgeFinding) -> Hashable:
    item = finding.counterfactual
    if item is None:
        return None
    return (
        item.nearest_comparison_id,
        item.removed_element,
        tuple(item.remaining_differences),
        item.substantial_equivalence_after_removal,
    )


def guard_judge(
    first: JudgeFinding, retry: JudgeFinding, *, known: frozenset[str] | None = None
) -> None:
    """The accepted/rejected/uncertain partition, proposed Gate C and Gate D, the
    Phase 6 basis and the counterfactual's content (comparison, removed element,
    remaining differences, equivalence after removal) must be identical. With
    ``known`` (the packet's citable IDs) the retry may only drop basis IDs the
    packet does not hold; it may never add one."""
    basis = set(first.phase6_basis_ids)
    if known is not None:
        basis &= known
    if (
        set(first.accepted_challenge_ids) != set(retry.accepted_challenge_ids)
        or set(first.rejected_challenge_ids) != set(retry.rejected_challenge_ids)
        or set(first.uncertain_challenge_ids) != set(retry.uncertain_challenge_ids)
        or first.proposed_gate_c != retry.proposed_gate_c
        or first.proposed_gate_d != retry.proposed_gate_d
        or basis != set(retry.phase6_basis_ids)
        or _counterfactual(first) != _counterfactual(retry)
    ):
        raise StepVerdictChanged()
    _same(_needs(first), _needs(retry))


def guard_batch(
    first: BatchProsecutionResponseV1 | BatchDefenseResponseV1,
    retry: BatchProsecutionResponseV1 | BatchDefenseResponseV1,
    target_ids: tuple[str, ...],
) -> None:
    """Per selected target, the retry has exactly the first answer's findings."""
    if type(first) is not type(retry):
        raise StepVerdictChanged()
    after: list[Hashable] = [
        x
        for item in retry.items
        if item.target_id in target_ids
        for x in _role_findings(item, with_target=False)
    ]
    before: list[Hashable] = [
        x
        for item in first.items
        if item.target_id in target_ids
        for x in _role_findings(item, with_target=False)
    ]
    _same(before, after)
