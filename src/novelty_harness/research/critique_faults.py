"""ADR-074 rank 7: name the issues a search-plan critique check rejected.

``critique._check_proposal`` and the ``SearchPlanReview`` validator stay the only
judges and raise one constant message per rule. When one rejects a critic answer,
``critique_faults`` re-runs that rule issue by issue, with the same predicates, and
names each issue at fault by its position (``issues[3]``), a schema field name, a
schema enum value (checklist categories, severities) and a fixed reason phrase. It
never copies model text: no issue_id, query_id, mcu_id, explanation or correction.
"""

from collections.abc import Sequence

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research.contract_demands import RESERVED_PREFIXES_V5
from novelty_harness.research.models import ResearchPlan, SearchPlanIssue
from novelty_harness.research.models import SearchPlanIssueCategory as Category
from novelty_harness.research.scope_set_aside import RESERVED_ID, RESERVED_PREFIXES

RULE = " Change only these items; the note above says what must stay unchanged."

CHECKLIST = "critic must examine the complete checklist"
TOO_MANY = "critic listed more issues than the cap"
TEXT_TOO_LONG = "critic issue text exceeds the length limit"
ORDER = "critic listed a MATERIAL issue after a lesser one"
REFERENCES = "critic issue has unknown references"
DUPLICATE_IDS = "duplicate review issue IDs"
_RANK = {"MATERIAL": 0, "WARNING": 1, "INFO": 2}


def critique_faults(
    message: str,
    checked_categories: Sequence[Category],
    issues: Sequence[SearchPlanIssue],
    plan: ResearchPlan,
    *,
    max_issues: int,
    max_text: int,
    v5: bool = False,
) -> tuple[str, ...]:
    """Items at fault for ``message``; empty when the message is not one of these."""
    if message == CHECKLIST:
        counts = {c: list(checked_categories).count(c) for c in Category}
        missing = [f"checked_categories: {c.value} is missing" for c in Category if not counts[c]]
        repeated = [
            f"checked_categories: {c.value} is listed {n} times" for c, n in counts.items() if n > 1
        ]
        return (*missing, *repeated)
    if message == TOO_MANY:
        return (f"issues: {len(issues)} are listed and the cap is {max_issues}",)
    if message == TEXT_TOO_LONG:
        found: list[str] = []
        for k, issue in enumerate(issues):
            if len(issue.explanation) > max_text:
                found.append(f"issues[{k}].explanation: {len(issue.explanation)} characters")
            correction = issue.required_correction or ""
            if len(correction) > max_text:
                found.append(f"issues[{k}].required_correction: {len(correction)} characters")
        return tuple(found)
    if message == ORDER:
        worst = 0
        found = []
        for k, issue in enumerate(issues):
            rank = _RANK[issue.severity]
            if rank < worst:
                found.append(f"issues[{k}]: a {issue.severity} issue after a less severe one")
            worst = max(worst, rank)
        return tuple(found)
    if message == RESERVED_ID:
        reserved = RESERVED_PREFIXES_V5 if v5 else RESERVED_PREFIXES
        return tuple(
            f"issues[{k}].issue_id: starts with the reserved prefix {prefix}"
            for k, issue in enumerate(issues)
            for prefix in reserved
            if issue.issue_id.startswith(prefix)
        )
    if message == REFERENCES:
        known = {q.query_id for q in plan.intents}
        found = []
        for k, issue in enumerate(issues):
            if issue.mcu_id is not None and issue.mcu_id not in plan.mcu_ids:
                found.append(f"issues[{k}].mcu_id: not an MCU ID of the plan")
            if issue.evidence_family is not None and issue.evidence_family not in EvidenceFamily:
                found.append(f"issues[{k}].evidence_family: not an evidence family")
            found.extend(
                f"issues[{k}].query_ids[{j}]: not a query ID of the plan or plan_context"
                for j, query_id in enumerate(issue.query_ids)
                if query_id not in known
            )
        return tuple(found)
    if message == DUPLICATE_IDS:
        found = []
        first: dict[str, int] = {}
        for k, issue in enumerate(issues):
            if issue.issue_id in first:
                found.append(f"issues[{k}].issue_id: repeats issues[{first[issue.issue_id]}]")
            else:
                first[issue.issue_id] = k
            if issue.issue_id.startswith(("guard_", "carried_")):
                found.append(f"issues[{k}].issue_id: starts with a reserved prefix")
        return tuple(found)
    return ()
