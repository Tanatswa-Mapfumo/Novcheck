"""ADR-062: the recorded search-plan review failure as the reports state it.

Built by the caller from the run's SEARCH_PLAN_REVIEW_FAILURE record after it was
checked against the plan sealed into the Phase 7 context. Absent for every other run,
and then no report byte changes.
"""

import re
from dataclasses import dataclass

from pydantic import JsonValue


@dataclass(frozen=True)
class ReviewFailureIssue:
    issue_id: str
    category: str
    explanation: str


@dataclass(frozen=True)
class ReviewFailureNotice:
    plan_hash: str
    final_review_id: str
    permission_id: str
    open_material_issues: tuple[ReviewFailureIssue, ...]
    unlisted_material_count: int = 0


def _text(value: str) -> str:
    """Inert one-line text: recorded strings cannot open links, images or markup."""
    flat = " ".join(value.split())
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


def statement_lines(notice: ReviewFailureNotice, *, anchors: bool) -> list[str]:
    """The plain statement: the plan failed review, its open MATERIAL problems, and
    that the run continued only on the owner's permission. ``anchors`` adds the reader
    report's appendix references ([F], [F1], ...)."""
    total = len(notice.open_material_issues) + notice.unlisted_material_count
    tag = " [F]" if anchors else ""
    lines = [
        "**The search plan failed its review.** After the last allowed revision the "
        "independent reviewer still found "
        f"{_count(total, 'material problem', 'material problems')} "
        "in the search plan, so the plan was never approved. The run was allowed to "
        "continue only because the owner gave permission for this run "
        f"(permission {_text(notice.permission_id)}). The searches below come from an "
        "unreviewed plan, so no result here can be a strong finding that the idea is new." + tag,
        "",
        "Material problems still open in the search plan:",
        "",
    ]
    for number, issue in enumerate(notice.open_material_issues, 1):
        lines.append(
            f"- {_text(issue.explanation)} ({_text(issue.category)}, "
            f"{_text(issue.issue_id)})" + (f" [F{number}]" if anchors else "")
        )
    if notice.unlisted_material_count:
        lines.append(
            "- "
            + _count(
                notice.unlisted_material_count,
                "further material problem",
                "further material problems",
            )
            + " the reviewer counted but did not list."
            + tag
        )
    return lines


def notice_record(notice: ReviewFailureNotice) -> dict[str, JsonValue]:
    """The JSON/YAML projection added to the full report exports."""
    return {
        "failure_class": "SEARCH_PLAN_REVIEW_FAILURE",
        "statement": (
            "The search plan failed its review. The run was allowed to continue only "
            "because the owner gave permission for this run; the plan is unreviewed, so "
            "no result can be a strong finding that the idea is new."
        ),
        "plan_hash": notice.plan_hash,
        "final_review_id": notice.final_review_id,
        "permission_id": notice.permission_id,
        "open_material_issues": [
            {
                "issue_id": issue.issue_id,
                "category": issue.category,
                "explanation": issue.explanation,
            }
            for issue in notice.open_material_issues
        ],
        "unlisted_material_count": notice.unlisted_material_count,
    }
