"""ADR-083: the attempt-2 note of a rebuttal or judge step names attempt 1's rule.

Before this, a rebuttal or judge retry appended only the fixed
``RECOVERY_INSTRUCTION``, so the model was not told which rule it broke. Under the
``named-rule-v1`` selector (reference profile only) attempt 2 also carries the exact
rejected rule, as the batch named re-ask does (ADR-072), and says what the retry
guard keeps. Only an exact ``PHASE7_MESSAGES`` constant, or one of two fixed
phrases, is ever named: model or runtime text never enters an instruction.

Prosecution and defence single-target calls keep their generic bytes; absent the
selector every task keeps its exact attempt-2 bytes.
"""

from collections.abc import Mapping
from typing import Literal

from pydantic import JsonValue, ValidationError

from novelty_harness.adjudication.batch_prompts import (
    ALLOWED_RULES,
    SCHEMA_RULE,
    UNNAMED_RULE,
    shared_value_error,
)
from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION, UNTRUSTED_CONTEXT_SUFFIX
from novelty_harness.adjudication.rejection_messages import PHASE7_MESSAGES
from novelty_harness.runtime.semantic.reask import native_value_error

STEP_RECOVERY_KEY = "phase7_step_recovery_note"
StepRecoveryNote = Literal["generic-v1", "named-rule-v1"]

# The facts each task's retry guard compares (reask_guard.rebuttal_guard and
# judge_guard). A keep line never invites a change the guard refuses.
REBUTTAL_KEEP = (
    " Keep the role, the target, and each input need's target and gate and each "
    "research gap's target, gap_type and requesting_stage. Repair only what the rule "
    "names, for example a dispute, argument, comparison or passage ID list."
)
JUDGE_KEEP = (
    " Keep each supplied argument in the same accepted, rejected or uncertain group "
    "(an argument listed in two groups may move only to uncertain), the same "
    "proposed_gate_c and proposed_gate_d, the same phase6_basis_ids that the packet "
    "holds, the counterfactual's presence, removed_element, "
    "substantial_equivalence_after_removal and, when the packet holds it, "
    "nearest_comparison_id, and each input need's target and gate and each research "
    "gap's target, gap_type and requesting_stage. Repair only what the rule names."
)
NAMED_TASKS: Mapping[str, str] = {"phase7_rebuttal": REBUTTAL_KEEP, "phase7_judge": JUDGE_KEEP}
# The store's semantic kinds of the named tasks.
NAMED_KINDS: Mapping[str, str] = {"REBUTTAL": REBUTTAL_KEEP, "JUDGE_RUN": JUDGE_KEEP}


def step_recovery_note(metadata: Mapping[str, JsonValue]) -> StepRecoveryNote:
    """The rebuttal/judge attempt-2 selector; absent means the legacy generic bytes."""
    selected = metadata.get(STEP_RECOVERY_KEY, "generic-v1")
    if selected == "generic-v1":
        return "generic-v1"
    if selected == "named-rule-v1":
        return "named-rule-v1"
    raise ValueError("unsupported Phase 7 step recovery note")


def step_rejected_rule(error: BaseException, *, schema: bool) -> str:
    """Attempt 1's rule: an exact constant, else one of the two fixed phrases.

    A schema rejection is read from the pydantic error that caused it; a packet
    check rejection is named only when it is exactly a plain ``ValueError`` whose
    text is a ``PHASE7_MESSAGES`` constant.
    """
    cause = error.__cause__ if schema else None
    if isinstance(cause, ValidationError):
        inner = native_value_error(cause)
        if type(inner) is ValueError and str(inner) in PHASE7_MESSAGES:
            return str(inner)
        shared = shared_value_error(cause)
        return shared if shared is not None else SCHEMA_RULE
    if schema:
        return SCHEMA_RULE
    if type(error) is ValueError and str(error) in PHASE7_MESSAGES:
        return str(error)
    return UNNAMED_RULE


def named_step_note(keep: str, rule: str) -> str:
    """The text appended after ``RECOVERY_INSTRUCTION`` on a named attempt 2."""
    if rule not in ALLOWED_RULES:
        raise ValueError("step named recovery rule is not an allowed constant")
    return (
        "\nRejected rule: " + rule + ". A retry may not add, remove or change any finding." + keep
    )


def approved_invocation_texts(
    instruction: str, semantic_kind: str, metadata: Mapping[str, JsonValue]
) -> frozenset[str]:
    """Every system text a stored execution of this configuration may carry: the
    first instruction and the generic recovery; for a named rebuttal or judge
    configuration the first instruction and one named recovery per allowed rule
    instead (the generic recovery is then refused)."""
    first = instruction + UNTRUSTED_CONTEXT_SUFFIX
    note = step_recovery_note(metadata)  # an unknown value is refused for every kind
    keep = NAMED_KINDS.get(semantic_kind)
    if keep is None or note == "generic-v1":
        return frozenset({first, instruction + RECOVERY_INSTRUCTION + UNTRUSTED_CONTEXT_SUFFIX})
    return frozenset(
        {first}
        | {
            instruction
            + RECOVERY_INSTRUCTION
            + named_step_note(keep, rule)
            + UNTRUSTED_CONTEXT_SUFFIX
            for rule in ALLOWED_RULES
        }
    )
