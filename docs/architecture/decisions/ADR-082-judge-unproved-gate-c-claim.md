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
**Gate C.** A positive Gate C proposal (DIRECT_ESTABLISHED or SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA) on a target that has no qualifying Phase 6 chain of either kind is an unproved claim and an unusable judge contribution. Gate C:
- keeps the Phase 6 baseline: the same state, comparison, passages and residual as a judge that proposed no Gate C;
- does not list the finding in `accepted_judge_finding_ids`;
- records the limiting factor `judge_gate_c_claim_unproved`.

A proved claim keeps today's behaviour. Where the other positive chain exists (a SUBSTANTIALLY_REPRODUCED claim against a direct chain, or the reverse), the claim is a disagreement with that chain. It takes the existing DISPUTED branch (`judge_scope_disagrees_with_phase6_chain`), which was previously unreachable for these claims because they raised first. So an unproved claim can never leave a DIRECT_ESTABLISHED baseline standing, with Gate D NOT_APPLICABLE_TO_DIRECT, and allow "not novel" where a plain disagreement would not.

**Gate D: a self-contradicting judge.** A judge whose Gate C claim lacks its chain contradicts the evidence it rests on. No gate takes anything else from it for that target: Gate D records `judge_contribution_unresolved` and stays UNRESOLVED, whatever its counterfactual says.

The same holds for a positive claim that contradicts the other positive chain (DISPUTED above). Before ADR-082, both kinds of answer were refused at validation. Without this rule, a disagreeing judge that also proposed NOT_APPLICABLE_TO_DIRECT would reach the ADR-078 raise in the final gate pass instead. So ADR-082 does not depend on ADR-078.

Its input needs and research gaps are still read (`artifact_proposed_needs`), with the same effect as for any judge, so the claim gains nothing from them:
- an input need blocks a verdict;
- a gap may trigger research under the configured budget.

In the reference profile there is no research escalation port, so a gap is recorded as UNAVAILABLE and spends nothing. Dropping this judge's needs instead could unblock a verdict that a need would have held.

**Report wording: the claim is stated, not hidden.** The reader report gives the new code its own sentence: "The judge claimed that earlier work already covers this part, but the checked evidence does not support that claim, so it was not used."
- It is not folded into the generic "could not settle" sentence.
- It is the part's main reason in the summary table whenever it is recorded, so a baseline code listed before it (such as reviewed_scope_only) does not hide it.
- It is also listed in the evidence appendix.

**What is left alone.**
- The two now-unraised messages leave the judge-gates rule's message set.
- The rule text, the prompts, the request bytes, the validators' other checks, the retry guard and the limits are unchanged.

## Consequences
- A rule-breaking judge answer no longer ends the run, and it cannot raise any verdict:
  - Gate C keeps the Phase 6 baseline;
  - Gate D takes nothing from that judge;
  - the verdict policy reads only the gates.
- The re-ask that could never succeed is no longer spent on this rule. The answer is accepted the first time and its claim is set aside.
- **Judge ceiling.** `resolve_judge_comparisons` still computes `permitted_ceiling` from the findings' proposed gates, but no code reads that field today, so an unproved claim cannot change anything through it.
- **Report.** The report may still list challenges that such a judge accepted (Question 5). Those are challenges against novelty, so listing them cannot overstate novelty.
- **Stored runs.** Only answers that used to end the run are affected, so no stored frozen run changes.
  - Frozen reverification calls the same functions and agrees.
  - The gate identity of an affected Gate C includes the new limiting factor.
- **Rejected alternatives:**
  - Release proposed_gate_c in the guard on this message, with a named re-ask. That is a guard change, it costs a call, and the model may repeat the slip.
  - Keep it fatal.
- **Tests:** `tests/unit/adjudication/test_judge_gate_c_unproved.py`. It covers:
  - every positive claim over 7 Phase 6 packet types (no match, contradicts, unresolved, component, scoped partial, strong partial, direct), with each Gate D proposal and each counterfactual shape. With no chain: baseline kept, finding not accepted, Gate D UNRESOLVED. With a chain: a matching claim is proved and the other positive claim is DISPUTED, never unproved;
  - Gate D unresolved on the sufficient packets;
  - a proved direct claim unchanged;
  - the report sentence and the rule text kept;
  - the summary naming the claim as the main reason (test_reader.py);
  - the old raise test in test_gates.py, rewritten to the new behaviour.

  Before the change, no such answer passes validation.
