# ADR-078: A judge's unproved NOT_APPLICABLE_TO_DIRECT is unresolved, not fatal

- Status: **Proposed**. Independent review CONFORMING. Needs the owner's decision card: it changes what the Gate D pass does with an answer it used to refuse. Branch `claude/judge-gate-d-unresolved` on 454ea22. Not merged.
- Date: 17 December 2026
- Found by: the Phase 6-8 crash sweep of 16-17 Dec (rank 1). No live run has hit it.

## Context

`validate_judge_finding` accepts a judge finding with `proposed_gate_d = NOT_APPLICABLE_TO_DIRECT` and a valid counterfactual on a target that has no Phase 6 direct chain. The final gate pass (`application/phase7.py`, `evaluate_gate_d`) then raised `ValueError("Judge cannot declare direct applicability without a Phase 6 direct chain")`, which ends the run. Frozen reverification (`phase7_store.py`) calls the same function. The raise is reached only when gate A is not INSUFFICIENT, the target has no input need, gate C is not DIRECT_ESTABLISHED, and the witness carries a counterfactual. On run 11's packet (probe-03), gate A is INSUFFICIENT on all 6 targets, so it cannot fire there. It can fire on any packet where the idea's meaning is sufficient.

The judge-gates output rule already tells the judge not to do this. Moving the check into the validator would not help. The judge retry guard (`reask_guard.judge_guard`) pins `proposed_gate_d` and the presence of the counterfactual, so a retry could not change the answer. The re-ask would cost one call and then end the run in the same way.

## Decision

`evaluate_gate_d` treats this proposal like every other unusable judge Gate D contribution. It records `judge_contribution_unresolved`, the state stays UNRESOLVED, and the judge finding is not accepted. The outcome is the same as for a judge that proposed no Gate D (tested). The now-unraised message is removed from the judge-gates rule's message set; the rule text, the prompts and the request bytes are unchanged.

## Consequences

- A rule-breaking judge answer no longer ends the run. It cannot raise any verdict: Gate D stays UNRESOLVED.
- No validator, guard, prompt, limit or stored identity changes. Only answers that used to end the run are affected, so no stored frozen run changes.
- This needs the owner because the gate pass now accepts (as unresolved) an answer it used to refuse.
- Rejected alternatives:
  - Add the check to `validate_judge_finding`. The guard makes the retry useless (see Context).
  - Let the guard release Gate D to null on this message. That is a guard change, and the call is wasted when the outcome is the same as this decision.
- Tests: `tests/unit/adjudication/test_judge_gate_d_applicability.py`. Without the fix, 3 of 3 fail. The sweep's exhaustive judge property check (gate C × gate D × counterfactual × basis × group on 8 packet types) failed 6 of 8 packet types before and passed 8 of 8 after.
