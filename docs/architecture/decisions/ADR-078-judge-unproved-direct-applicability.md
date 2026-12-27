# ADR-078: A judge's unproved NOT_APPLICABLE_TO_DIRECT is unresolved, not fatal

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec: b689e7d1 NOT CONFORMING (unproved claim reported as 'could not settle'); corrected v9-adr078 59f89ab6 CONFORMING WITH FINDINGS (own record judge_gate_d_claim_unproved, plain wording, reporting test; 48 passed). Minor: docs/architecture/judge-rules-table.md:111 still says the run ends. Earlier status: Status: **Proposed**. Needs the owner's decision card: it changes what the Gate D pass does with an answer it used to refuse. Branch `claude/v9-adr078` (on claude/v7-adr102-test-fix 0a362378; first built as `claude/judge-gate-d-unresolved` on 454ea22). Not merged.
- Reviews: CONFORMING (17 Dec). The Mac's review of 27 Dec found the claim was recorded only as `judge_contribution_unresolved`, which the report renders as "the judge could not settle what the contribution is", when in fact the judge claimed a direct match the evidence does not show. Fixed on 27 Dec: Gate D now records `judge_gate_d_claim_unproved`, and the report states it in ADR-082's style.
- Date: 17 December 2026
- Found by: the Phase 6-8 crash sweep of 16-17 Dec (rank 1). No live run has hit it.

## Context

`validate_judge_finding` accepts a judge finding with `proposed_gate_d = NOT_APPLICABLE_TO_DIRECT` and a valid counterfactual on a target that has no Phase 6 direct chain. The final gate pass (`application/phase7.py`, `evaluate_gate_d`) then raised `ValueError("Judge cannot declare direct applicability without a Phase 6 direct chain")`, which ends the run. Frozen reverification (`phase7_store.py`) calls the same function. The raise is reached only when gate A is not INSUFFICIENT, the target has no input need, gate C is not DIRECT_ESTABLISHED, and the witness carries a counterfactual. On run 11's packet (probe-03), gate A is INSUFFICIENT on all 6 targets, so it cannot fire there. It can fire on any packet where the idea's meaning is sufficient.

The judge-gates output rule already tells the judge not to do this. Moving the check into the validator would not help. The judge retry guard (`reask_guard.judge_guard`) pins `proposed_gate_d` and the presence of the counterfactual, so a retry could not change the answer. The re-ask would cost one call and then end the run in the same way.

## Decision

`evaluate_gate_d` treats this proposal as an unusable judge Gate D contribution, as ADR-082 treats an unproved Gate C claim:
- it records `judge_gate_d_claim_unproved` (gates.JUDGE_GATE_D_UNPROVED);
- the state stays UNRESOLVED;
- the judge finding is not accepted.

The outcome is that of a judge that proposed no Gate D, except for the named reason (tested).

The reader report states the reason in ADR-082's style: "The judge claimed that earlier work matches this part directly, which the checked evidence does not show, so that claim was not used." Like ADR-082's claim, it is the part's main reason in the summary.

The now-unraised message is removed from the judge-gates rule's message set (an empty `frozenset()`). The rule text, the prompts and the request bytes are unchanged.

**How it fits with ADR-082.** ADR-082's branch comes first. If the judge's Gate C claim is unproved, Gate D takes nothing from the judge and records `judge_contribution_unresolved`, as before. ADR-078's record applies only when Gate C is not DIRECT_ESTABLISHED and the judge's Gate C claim is not itself unproved. The new code appears only on answers that used to end the run, so no stored frozen run changes.

## Consequences

- A rule-breaking judge answer no longer ends the run. It cannot raise any verdict: Gate D stays UNRESOLVED.
- No validator, guard, prompt, limit or stored identity changes. Only answers that used to end the run are affected, so no stored frozen run changes.
- This needs the owner because the gate pass now accepts (as unresolved) an answer it used to refuse.
- Rejected alternatives:
  - Add the check to `validate_judge_finding`. The guard makes the retry useless (see Context).
  - Let the guard release Gate D to null on this message. That is a guard change, and the call is wasted when the outcome is the same as this decision.
- Tests:
  - `tests/unit/adjudication/test_judge_gate_d_applicability.py`: without the fix, 3 of 3 fail;
  - `tests/unit/reporting/test_reader.py::test_an_unproved_judge_claim_is_the_summary_reason[judge_gate_d_claim_unproved]`: the summary and the evidence file state the claim. The sweep's exhaustive judge property check (gate C × gate D × counterfactual × basis × group on 8 packet types) failed 6 of 8 packet types before and passed 8 of 8 after.
