# ADR-082: A judge's unproved Gate C claim is recorded and unused, not fatal

- Status: **Proposed**. Needs the owner's decision card, because the gate pass now accepts (as unused) an answer it used to refuse. Branch `claude/judge-gate-c-unproved` on 376b1e7. Not merged.
- Date: 18 December 2026
- Found by: the Phase 6 to 8 crash sweep of 16 and 17 Dec (rank 1b; OPTIONS-ASYMMETRIES.md, asymmetry 2, option A). No live run has hit it yet.
- Twin of ADR-078 (Gate D), and independent of it.

## Context
The judge-gates output rule tells the judge two things:
- it may propose Gate C DIRECT_ESTABLISHED only when the target has a qualifying Phase 6 direct chain;
- it may propose SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA only with a strong partial chain.

If the judge does it anyway, this is what happens today:
1. `evaluate_gate_c` raises "Judge cannot establish direct precedent absent Phase 6 direct chain" or "… substantial reproduction absent Phase 6 chain".
2. `validate_judge_finding` rejects the answer.
3. The judge's one re-ask cannot help. The retry guard (`reask_guard.judge_guard`) pins proposed_gate_c, so the retry is refused or repeats the claim.
4. The run ends.

Run 15's packet shows the exposure:
- Four of the six targets have no direct chain: comb_ab00, ref_102b, ref_98d8 and ref_f9ca.
- Gate C is evaluated whether or not Gate A is sufficient.
- So one overstepping judge ends the continuation at its last model step.

## Decision
**Gate C.** An unproved positive Gate C proposal is an unusable judge contribution. Gate C:
- keeps the Phase 6 baseline: the same state, comparison, passages and residual as a judge that proposed no Gate C;
- does not list the finding in `accepted_judge_finding_ids`;
- records the limiting factor `judge_gate_c_claim_unproved`.

A proved claim keeps today's behaviour, and so does a judge whose claim merely disagrees with a chain that exists (DISPUTED, `judge_scope_disagrees_with_phase6_chain`).

**Gate D: a self-contradicting judge.** A judge whose Gate C claim lacks its chain contradicts the evidence it rests on. Nothing else it proposes for that target is used: Gate D records `judge_contribution_unresolved` and stays UNRESOLVED, whatever its counterfactual says. When Gate C is DIRECT_ESTABLISHED by the Phase 6 chain itself, Gate D is NOT_APPLICABLE_TO_DIRECT, as for any judge.

**Report wording: the claim is stated, not hidden.** The reader report gives the new code its own sentence: "The judge claimed that earlier work already covers this part, but the checked evidence does not support that claim, so it was not used." It is not folded into the generic "could not settle" sentence.

**What is left alone.**
- The two now-unraised messages leave the judge-gates rule's message set.
- The rule text, the prompts, the request bytes, the validators' other checks, the retry guard and the limits are unchanged.

## Consequences
- A rule-breaking judge answer no longer ends the run, and it cannot raise any verdict:
  - Gate C keeps the Phase 6 baseline;
  - Gate D takes nothing from that judge;
  - the verdict policy reads only the gates.
- The re-ask that could never succeed is no longer spent on this rule. The answer is accepted the first time and its claim is set aside.
- **Judge ceiling.** In `resolve_judge_comparisons`, an unresolved pair of judge runs sets a language ceiling from the findings' proposed Gate C.
  - An unproved DIRECT_ESTABLISHED claim gives the conservative UNASSESSABLE ceiling.
  - An unproved SUBSTANTIALLY_REPRODUCED claim counts like NO_DIRECT_IN_REVIEWED_SCOPE, which a judge may already propose on any target today. A ceiling only caps language; it never sets a verdict.
- **Report.** The report may still list challenges that such a judge accepted (Question 5). Those are challenges against novelty, so listing them cannot overstate novelty.
- **Stored runs.** Only answers that used to end the run are affected, so no stored frozen run changes.
  - Frozen reverification calls the same functions and agrees.
  - The gate identity of an affected Gate C includes the new limiting factor.
- **Rejected alternatives:**
  - Release proposed_gate_c in the guard on this message, with a named re-ask. That is a guard change, it costs a call, and the model may repeat the slip.
  - Keep it fatal.
- **Tests:** `tests/unit/adjudication/test_judge_gate_c_unproved.py`. It covers:
  - every positive claim over 7 Phase 6 packet types (no match, contradicts, unresolved, component, scoped partial, strong partial, direct), with each Gate D proposal and each counterfactual shape: baseline kept, finding not accepted, Gate D takes nothing;
  - Gate D unresolved on the sufficient packets;
  - a proved direct claim unchanged;
  - the report sentence and the rule text kept.

  Before the change, no such answer passes validation.
