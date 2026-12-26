"""ADR-099 (Proposed): a judge answer still refused after its one retry is recorded.

Before ADR-099 any refused judge answer ended the whole Phase 7 run. Under the new
``phase7_judge_no_decision`` metadata value ``record-v1`` (absent: today's behaviour,
byte for byte) a judge answer that a model-output check still refuses after its one
retry (a schema, validator, retry-guard or list-patch refusal, or a first answer whose
verdict facts cannot be read) is stored as a ``JUDGE_NO_DECISION`` record for that
dispute and order, and the run goes on. Transport and provider failures, budget,
spend and deadline stops, and authority or integrity errors still end the run.

The record can raise or support nothing. A dispute holding one is treated like a
judge pair whose two orders disagree: no comparison and no resolution are made for
it, the target's stability is ``MATERIAL_ORDER_INSTABILITY`` (so the verdict policy
gives UNASSESSABLE), no judge witness reaches Gates C and D, and the target finding
states the refusal rule as a limiting factor that the reader report puts in words.
Rules stored here are only exact application constants or fixed phrases, never
model or runtime text.
"""

from collections.abc import Iterable, Mapping
from typing import Literal

from pydantic import ConfigDict, Field, JsonValue

from novelty_harness.adjudication.batch_prompts import ALLOWED_RULES
from novelty_harness.adjudication.frozen import TargetFinding
from novelty_harness.adjudication.models import TargetScoped
from novelty_harness.adjudication.reask_guard import UNREADABLE_MESSAGE
from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import VerdictState
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CHANGED
from novelty_harness.runtime.tracing.hashing import canonical_hash

JUDGE_NO_DECISION_KEY = "phase7_judge_no_decision"
RECORD_NOTE = "record-v1"
JUDGE_NO_DECISION_KIND = "JUDGE_NO_DECISION"
JUDGE_TASK = "phase7_judge"
# ADR-089: the fixed log line of a list patch that could not be applied or read.
STEP_PATCH_REJECTED = "Phase 7 list patch could not be applied"
# ADR-098: the fixed log line of a field patch that could not be applied or read.
STEP_FIELD_PATCH_REJECTED = "Phase 7 field patch could not be applied"
# The limiting-factor code a target finding carries for each record (ADR-099).
JUDGE_NO_DECISION_CODE = "judge_no_decision"
CODE_SEPARATOR = ": "
RETRY_SEPARATOR = " | retry: "

RefusalKind = Literal["SCHEMA", "VALIDATOR", "GUARD", "UNREADABLE", "PATCH"]
# What attempt 1 may have been refused for: an exact rule constant or fixed phrase.
FIRST_RULES = frozenset(ALLOWED_RULES)
# What the step finally ended on.
FINAL_RULES: Mapping[RefusalKind, frozenset[str]] = {
    "SCHEMA": frozenset(ALLOWED_RULES),
    "VALIDATOR": frozenset(ALLOWED_RULES),
    "GUARD": frozenset({STEP_VERDICT_CHANGED}),
    "UNREADABLE": frozenset({UNREADABLE_MESSAGE}),
    "PATCH": frozenset({STEP_PATCH_REJECTED, STEP_FIELD_PATCH_REJECTED}),
}


class JudgeNoDecisionRejected(ValueError):
    """ADR-099: a selector value or stored record failed a system check. Never
    model-facing, so it is kept apart from the Phase 7 rule messages."""


def judge_no_decision_selected(metadata: Mapping[str, JsonValue]) -> bool:
    """Whether a refused judge answer is recorded (ADR-099). Absent: today's
    behaviour; any value other than ``record-v1`` is refused."""
    selected = metadata.get(JUDGE_NO_DECISION_KEY)
    if selected is None:
        return False
    if selected == RECORD_NOTE:
        return True
    raise JudgeNoDecisionRejected("unsupported judge no-decision selector")


class RefusedAttempt(ContractModel):
    """One refused model answer of the step, as its call audit hashed it."""

    model_config = ConfigDict(frozen=True)
    request_hash: str
    response_hash: str
    validation_state: Literal["INVALID", "VALIDATED"]


class JudgeRefusal(ContractModel):
    """What the adapter attaches to its terminal error when the step may be recorded."""

    model_config = ConfigDict(frozen=True)
    kind: RefusalKind
    first_rule: str
    final_rule: str
    attempts: tuple[RefusedAttempt, ...] = Field(min_length=1, max_length=2)

    def checked(self) -> "JudgeRefusal":
        if self.first_rule not in FIRST_RULES and not (
            self.kind == "UNREADABLE" and self.first_rule == UNREADABLE_MESSAGE
        ):
            raise JudgeNoDecisionRejected("judge refusal first rule is not a fixed rule")
        if self.final_rule not in FINAL_RULES[self.kind]:
            raise JudgeNoDecisionRejected("judge refusal final rule is not a fixed rule")
        if self.kind != "UNREADABLE" and len(self.attempts) != 2:
            raise JudgeNoDecisionRejected("judge refusal after a retry needs both attempts")
        return self


class JudgeNoDecision(TargetScoped):
    """ADR-099: no judge decision for one dispute, order and judge configuration."""

    contract_kind: Literal["phase7-judge-no-decision-v1"] = "phase7-judge-no-decision-v1"
    record_id: str
    # The p7judge_ ID the judge run would have had (binds dispute, arguments, order,
    # configuration and rubric exactly as a committed judge run does).
    run_id: str
    dispute_id: str
    packet_id: str
    argument_ids: tuple[str, str]
    order: tuple[Literal["A", "B"], Literal["A", "B"]]
    evidence_digest: str
    rubric_version: str
    model_config_id: str
    configuration_id: str
    refusal: JudgeRefusal


def no_decision_record_id(record: JudgeNoDecision) -> str:
    return "p7judgenone_" + canonical_hash(record.model_dump(mode="json", exclude={"record_id"}))


def with_record_id(record: JudgeNoDecision) -> JudgeNoDecision:
    return record.model_copy(update={"record_id": no_decision_record_id(record)})


def check_no_decision(record: JudgeNoDecision) -> JudgeNoDecision:
    """The record's own identity, order and rules (scope is checked by the store)."""
    record.refusal.checked()
    if set(record.order) != {"A", "B"} or len(set(record.argument_ids)) != 2:
        raise JudgeNoDecisionRejected("judge no-decision order or arguments are invalid")
    if record.record_id != no_decision_record_id(record):
        raise JudgeNoDecisionRejected("judge no-decision identity differs")
    return record


def no_decision_code(refusal: JudgeRefusal) -> str:
    """The target finding's limiting factor: the fixed code and the refusal rules."""
    text = JUDGE_NO_DECISION_CODE + CODE_SEPARATOR + refusal.first_rule
    if refusal.final_rule != refusal.first_rule:
        text += RETRY_SEPARATOR + refusal.final_rule
    return text


def parse_no_decision_code(code: str) -> tuple[str, str | None] | None:
    """(first rule, retry rule or None) of a no-decision code; None for other codes."""
    prefix = JUDGE_NO_DECISION_CODE + CODE_SEPARATOR
    if not code.startswith(prefix):
        return None
    first, _, final = code.removeprefix(prefix).partition(RETRY_SEPARATOR)
    return first, final or None


def with_no_judge_decisions(
    finding: TargetFinding, records: Iterable[JudgeNoDecision]
) -> TargetFinding:
    """The target finding with one limiting factor per distinct refusal, in record
    order (sorted by order then configuration). The verdict is already UNASSESSABLE
    (the target is order-unstable); anything else is refused."""
    ordered = sorted(records, key=lambda r: (r.order, r.model_config_id, r.record_id))
    if not ordered:
        return finding
    if finding.verdict != VerdictState.UNASSESSABLE:
        raise JudgeNoDecisionRejected("a target without a judge decision must stay unassessable")
    codes = tuple(dict.fromkeys(no_decision_code(r.refusal) for r in ordered))
    return finding.model_copy(
        update={"limiting_factors": tuple(dict.fromkeys((*finding.limiting_factors, *codes)))}
    )
