"""ADR-110 (Proposed): set aside only the broken piece of a judge answer.

Four judge mistakes can never be corrected by the one retry: the retry guard keeps
exactly the value the rule refused (NEVER-PASSING-RETRIES-OPTIONS.md). Under ADR-099
such an answer becomes "no judge decision" and the whole answer is lost. Under the
``phase7_judge_set_aside`` metadata value ``drop-v1`` (absent: today's behaviour, byte
for byte) the application removes only the broken piece of attempt 1's answer, with
no model call, and runs the unchanged validator on the rest:

- the counterfactual, for the three counterfactual rules (it is set to null);
- the needs and research gaps filed under another part, for the foreign-target rule.

It only removes content. Without a counterfactual Gate D cannot take the judge's
SUBSTANTIVE or NON_SUBSTANTIVE, and a need or gap of another part was never read by
this part's result. The answer records what was set aside as a fixed application
sentence in its ``limitations``, so the report states it.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, JsonValue

from novelty_harness.domain.base import ContractModel

if TYPE_CHECKING:  # models.py imports this module; judge.py imports models.py
    from novelty_harness.adjudication.judge import JudgeFinding

JUDGE_SET_ASIDE_KEY = "phase7_judge_set_aside"
SET_ASIDE_NOTE = "drop-v1"

SetAsidePiece = Literal["COUNTERFACTUAL", "FOREIGN_NEEDS"]
REMOVED_ELEMENT_RULE = "Counterfactual removed element is not a localized Phase 6 difference"
NEAREST_NOT_CITED_RULE = "Judge counterfactual lacks its decisive nearest comparison"
NO_COMPARISON_RULE = "Counterfactual equivalence needs a nearest Phase 6 comparison"
FOREIGN_TARGET_RULE = "Proposed need/gap has foreign target"
# The exact validator messages a retry can never correct, and the piece each removes.
SET_ASIDE_RULES: Mapping[str, SetAsidePiece] = {
    REMOVED_ELEMENT_RULE: "COUNTERFACTUAL",
    NEAREST_NOT_CITED_RULE: "COUNTERFACTUAL",
    NO_COMPARISON_RULE: "COUNTERFACTUAL",
    FOREIGN_TARGET_RULE: "FOREIGN_NEEDS",
}
# The fixed sentence added to the answer's limitations; the report shows it.
SET_ASIDE_SENTENCES: Mapping[SetAsidePiece, str] = {
    "COUNTERFACTUAL": (
        "The judge's 'what if this difference were removed' test was set aside and not "
        "used, because it broke a rule a retry cannot fix: "
    ),
    "FOREIGN_NEEDS": (
        "The judge's notes filed under another part of the idea were set aside and not "
        "used, because they broke a rule a retry cannot fix: "
    ),
}


class JudgeSetAsideRejected(ValueError):
    """ADR-110: a selector value or stored set-aside failed a system check. Never
    model-facing."""


class StepSetAsideV1(ContractModel):
    """What the application removed from attempt 1's answer, and the rule that refused
    it. Stored on the execution record together with attempt 1's answer."""

    model_config = ConfigDict(frozen=True)
    rule: str
    piece: SetAsidePiece

    def model_post_init(self, __context: object) -> None:
        if SET_ASIDE_RULES.get(self.rule) != self.piece:
            raise JudgeSetAsideRejected("unsupported judge set-aside rule")


def judge_set_aside_selected(metadata: Mapping[str, JsonValue]) -> bool:
    """Whether a broken piece is set aside (ADR-110). Absent: today's behaviour; any
    value other than ``drop-v1`` is refused."""
    selected = metadata.get(JUDGE_SET_ASIDE_KEY)
    if selected is None:
        return False
    if selected == SET_ASIDE_NOTE:
        return True
    raise JudgeSetAsideRejected("unsupported judge set-aside selector")


def set_aside(finding: "JudgeFinding", rule: str) -> tuple["JudgeFinding", StepSetAsideV1] | None:
    """Attempt 1's answer with only the broken piece removed, or None when ``rule`` is
    not one of the four or there is nothing of that piece to remove."""
    piece = SET_ASIDE_RULES.get(rule)
    if piece is None:
        return None
    note = StepSetAsideV1(rule=rule, piece=piece)
    limitations = (*finding.limitations, SET_ASIDE_SENTENCES[piece] + rule)
    if piece == "COUNTERFACTUAL":
        if finding.counterfactual is None:
            return None
        return (
            finding.model_copy(update={"counterfactual": None, "limitations": limitations}),
            note,
        )
    needs = tuple(n for n in finding.input_needs if n.target_id == finding.target_id)
    gaps = tuple(g for g in finding.research_gaps if g.target_id == finding.target_id)
    if len(needs) == len(finding.input_needs) and len(gaps) == len(finding.research_gaps):
        return None
    kept_needs = {n.need_id for n in needs}
    kept_gaps = {g.request_id for g in gaps}
    return (
        finding.model_copy(
            update={
                "input_needs": needs,
                "research_gaps": gaps,
                "input_need_ids": tuple(i for i in finding.input_need_ids if i in kept_needs),
                "research_gap_ids": tuple(i for i in finding.research_gap_ids if i in kept_gaps),
                "limitations": limitations,
            }
        ),
        note,
    )
