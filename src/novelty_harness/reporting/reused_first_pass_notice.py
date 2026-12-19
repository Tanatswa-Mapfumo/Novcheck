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


def _text(value: str) -> str:
    """Inert one-line text: recorded strings cannot open links, images or markup."""
    flat = " ".join(value.split())
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", flat)


def statement_lines(notice: ReusedFirstPassNotice) -> list[str]:
    """The plain statement, first in the reader report after any review failure."""
    return [
        "**How this run was made.** The prosecution and defence first passes were not "
        "asked of the model again in this run. Their answers were copied from an earlier "
        f"session ({_text(notice.source)}, started {_text(notice.source_started_at)}), "
        "whose requests were byte for byte the same as this run's. No model call was made "
        "for them here; every later step (rebuttals and judges) was asked afresh. [G]",
    ]


def appendix_lines(notice: ReusedFirstPassNotice) -> list[str]:
    answers = dict(notice.answers)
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
