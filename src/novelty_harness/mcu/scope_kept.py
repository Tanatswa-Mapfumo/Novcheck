"""ADR-142 (Proposed, opt-in): after a part-scope re-ask (ADR-114, v4 answers), the
next answer keeps every open question and every input quote of the rejected answers.

ADR-114's retention holds a rejected answer's candidates by features, sentences,
relationships and combinations. It does not hold a candidate's unresolved questions,
the answer's global unknowns, or a quote that is not the candidate's statement, so a
re-asked answer could drop them silently. The typed answer (ADR-140) already holds
them (``typed_kept_faults``: QUESTION and QUOTE); this rule does the same for v4.

Held, from every answer a part-scope re-ask rejected (framing or summary naming):

- QUESTION: each unresolved question of each candidate, and each global unknown, is a
  question of some candidate or a global unknown of the new answer (held for named
  candidates too: the strict side, as ADR-140);
- QUOTE: each source quote of a candidate or combination that is an exact excerpt of
  the input is a quote of some candidate or combination of the new answer. Not held
  for a candidate named as framing: its quotes are background words, and it may be
  set aside. A quote that is not an excerpt may go (grounding refuses it anyway).

Faults name positions only, never text. Nothing else changes; off, nothing runs.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from novelty_harness.mcu.models import MCUDecomposition

RULE_NAME = "scope-retention-questions-quotes-v1"
KEPT_MESSAGE = "re-asked answer dropped a question or quote of a rejected proposal"
KEPT_CATEGORY = "PART_SCOPE_QUESTIONS_QUOTES"
KEPT_NOTE = (
    "Never drop an open question or an input quote of an earlier proposal named below. "
    "Each unresolved question and global unknown must stay a question of some candidate "
    "or a global unknown; each quote from the input must stay a source quote of some "
    "candidate or combination, except the quotes of a candidate set aside as background."
)
# ADR-142 review m2: the detail's own fix line (the grounding rule's text does not apply).
KEPT_RULE = (
    " Fix only these items: copy each listed question, exactly as it was, into some "
    "candidate's unresolved_questions or into global_unknowns, and each listed quote, "
    "exactly as it was, into some candidate's or combination's source_support."
)


@dataclass(frozen=True)
class HeldProposal:
    """One rejected answer as held: its number among the held proposals (1-based), the
    answer, and the positions of the candidates named as framing in it (by position,
    so a repeated id cannot lend one candidate's naming to another: review m6)."""

    number: int
    answer: MCUDecomposition
    framing_positions: frozenset[int]


def kept_faults(
    held: Sequence[HeldProposal], answer: MCUDecomposition, original: str
) -> tuple[str, ...]:
    """What ``answer`` lost of the held answers, by position (never text)."""
    questions = {q for c in answer.candidates for q in c.unresolved_questions}
    questions |= set(answer.global_unknowns)
    quotes = {q for c in answer.candidates for q in c.source_support}
    quotes |= {q for k in answer.combinations for q in k.source_support}
    found: list[str] = []
    for proposal in held:
        where = f"of held proposal {proposal.number}"
        for i, c in enumerate(proposal.answer.candidates):
            lost_q = [j for j, q in enumerate(c.unresolved_questions) if q not in questions]
            if lost_q:
                found.append(
                    f"candidates[{i}] {where}: unresolved_questions "
                    + ", ".join(str(j) for j in lost_q)
                    + " are no question or unknown of this answer"
                )
            if i in proposal.framing_positions:
                continue
            lost = [j for j, q in enumerate(c.source_support) if q in original and q not in quotes]
            if lost:
                found.append(
                    f"candidates[{i}] {where}: source_support "
                    + ", ".join(str(j) for j in lost)
                    + " are no quote of this answer"
                )
        for i, k in enumerate(proposal.answer.combinations):
            lost = [j for j, q in enumerate(k.source_support) if q in original and q not in quotes]
            if lost:
                found.append(
                    f"combinations[{i}] {where}: source_support "
                    + ", ".join(str(j) for j in lost)
                    + " are no quote of this answer"
                )
        gone = [j for j, u in enumerate(proposal.answer.global_unknowns) if u not in questions]
        if gone:
            found.append(
                f"global_unknowns {where}: "
                + ", ".join(str(j) for j in gone)
                + " are no question or unknown of this answer"
            )
    return tuple(found)
