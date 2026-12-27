"""ADR-093: a run whose Phase 7 first passes were answered from an earlier session.

Built only by the continuation tool (``scripts/job_continuation.py``) when it reuses the
accepted first answers of an earlier paid continuation of the same job and packet, after
checking that this run's first-pass requests are byte for byte the earlier ones. Absent
for every other run, and then no report byte changes.
"""

import re
from dataclasses import dataclass

TASK_NAMES = {
    "phase7_batch_prosecution": "prosecution",
    "phase7_batch_defense": "defence",
}


@dataclass(frozen=True)
class ReusedFirstPassNotice:
    source: str
    source_started_at: str
    requests: tuple[tuple[str, str], ...]  # (task, request body sha256)
    answers: tuple[tuple[str, str], ...]  # (task, answer text sha256)
    # ADR-096: "session" when every earlier answer up to the earlier stop was reused
    # (labels are "NN-task" in walk order); the default keeps ADR-093's bytes.
    scope: str = "first-passes"
    # The number of requests this run actually sent after the reused answers, when the
    # tool knows it (the report-only step reads it from the paid summary). None keeps the
    # earlier bytes; 0 says that no other model step was needed instead of "asked afresh".
    later_sent: int | None = None


def _text(value: str) -> str:
    """Inert one-line text: recorded strings cannot open links, images or markup."""
    flat = " ".join(value.split())
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


def _later(notice: ReusedFirstPassNotice, asked: str) -> str:
    if notice.later_sent == 0:
        return "no other model step was needed, so no model call was made in this run."
    return asked + "."


def statement_lines(notice: ReusedFirstPassNotice) -> list[str]:
    """The plain statement, first in the reader report after any review failure."""
    if notice.scope == "session":
        return [
            "**How this run was made.** This run carried on from an earlier session "
            f"({_text(notice.source)}, started {_text(notice.source_started_at)}) that "
            f"stopped part-way. Its first {len(notice.requests)} model answers were not "
            "asked again: they were copied from that session's saved answers, after each "
            "request this run built was checked to be byte for byte the earlier one. No "
            "model call was made for them here; "
            + _later(notice, "every later step was asked afresh")
            + " [G]",
        ]
    return [
        "**How this run was made.** The prosecution and defence first passes were not "
        "asked of the model again in this run. Their answers were copied from an earlier "
        f"session ({_text(notice.source)}, started {_text(notice.source_started_at)}), "
        "whose requests were byte for byte the same as this run's. No model call was made "
        "for them here; "
        + _later(notice, "every later step (rebuttals and judges) was asked afresh")
        + " [G]",
    ]


def appendix_lines(notice: ReusedFirstPassNotice) -> list[str]:
    answers = dict(notice.answers)
    if notice.scope == "session":
        lines = [
            "## G. Reused earlier answers",
            "",
            "Copied from the continuation's own record, not from the accepted report: the "
            "answers below were taken from the earlier session's saved model results, in "
            "the order this run asked for them. Each request this run built was checked to "
            "be identical to the earlier session's sent request before its saved answer was "
            "used, whether that answer was accepted or refused then.",
            f"- Earlier session: {_text(notice.source)}, started {_text(notice.source_started_at)}",
        ]
        for label, request in notice.requests:
            lines.append(
                f"- {_text(label)}: request sha256 {_text(request)}; "
                f"answer sha256 {_text(answers.get(label, 'absent'))}; "
                "model calls in this run 0"
            )
        lines.append("")
        return lines
    lines = [
        "## G. Reused first passes",
        "",
        "Copied from the continuation's own record, not from the accepted report: the "
        "first-pass answers below were taken from the earlier session's saved model "
        "results. Each request this run built was checked to be identical to the earlier "
        "session's sent request before its saved answer was used.",
        f"- Earlier session: {_text(notice.source)}, started {_text(notice.source_started_at)}",
    ]
    for task, request in notice.requests:
        name = TASK_NAMES.get(task, task)
        lines.append(
            f"- {_text(name)}: request sha256 {_text(request)}; "
            f"answer sha256 {_text(answers.get(task, 'absent'))}; model calls in this run 0"
        )
    lines.append("")
    return lines
