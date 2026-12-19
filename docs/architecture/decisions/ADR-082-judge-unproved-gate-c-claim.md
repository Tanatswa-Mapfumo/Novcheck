# ADR-082: A judge's unproved Gate C claim is recorded and unused, not fatal

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmAUB4a11wexirEmmcChtT7b answered 2026-12-18T21:06:01Z ("Yes, record it and carry on") and cmsg_013vPvbKqECnSwXDG4Wp1FhmJYgJyGRpmhffaKpMVWykfx answered 2026-12-19T01:01:06Z ("Done, adopt both and try again": a retry returns only the corrected list, and a passage that may not be cited is shown without an ID; then up to 24 calls, at most 2 dollars, normal price). Independent Mac review 19 Dec of d88feb7: CONFORMING WITH FINDINGS. The condition is exactly the old raise; the claim is recorded (judge_gate_c_claim_unproved), the judge is not accepted, and the Phase 6 baseline is kept. DECIDED by owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmAzGSkr9jpZYeYPDoyRCh38 answered 2026-12-19T10:30:44Z ("Keep it in the order check": as now, the claim never supports a verdict, but a judge who makes it in only one order is reported as unstable; that can only make a result more cautious), formerly an open point: the unproved finding still passes validate_judge_finding, so the claim still feeds the order-stability check (phase7.py:118, judge.py gate_c dimension) and can lower a result to MATERIAL_ORDER_INSTABILITY; permitted_ceiling (judge.py:755-763) is also set but read by nothing. Both can only weaken a result. Minor: with no judge Gate D records contribution_not_localized, with an unproved judge judge_contribution_unresolved; no committed test asserts the self-contradicting judge still raises (checked by script). Merged into main (merges 016e726, 32dd69d, 393f077, 3f5ea42, 886a79d; ADR-085 and ADR-086 not merged). Earlier history: Needs the owner's decision card, because the gate pass now accepts (as unused) an answer it used to refuse. Branch `claude/judge-gate-c-unproved` on 376b1e7. Not merged.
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
**Gate C.** A positive Gate C proposal whose own chain kind the checked evidence does not hold is an unproved claim and an unusable judge contribution: DIRECT_ESTABLISHED without a qualifying direct chain, or SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA without a qualifying strong partial chain, whatever other chain the target has. These are exactly the answers that ended the run before. Gate C:
- keeps the Phase 6 baseline: the same state, comparison, passages and residual as a judge that proposed no Gate C;
- does not list the finding in `accepted_judge_finding_ids`;
- records the limiting factor `judge_gate_c_claim_unproved`.

A proved claim keeps today's behaviour.

**Correction of 18 Dec (Mac review).** The first version sent a positive claim against the *other* positive chain (for example SUBSTANTIALLY_REPRODUCED on a target with only a direct chain) to the DISPUTED branch. There the claim was used: it turned the Phase 6 baseline into DISPUTED, the judge stayed in the accepted Gate C findings, and the report showed the "scope disagrees" wording. The owner approved "recorded as unproven, not used" (card of 18 Dec, 21:06 UTC), so that case is now treated exactly like the approved one: baseline kept, finding not accepted, `judge_gate_c_claim_unproved` recorded, the unproven-claim sentence in the report.

One consequence follows. On a target with a Phase 6 direct chain, an unproved SUBSTANTIALLY_REPRODUCED claim leaves the DIRECT_ESTABLISHED baseline standing, and Gate D is then NOT_APPLICABLE_TO_DIRECT from that evidence (not from the judge). That is what the checked evidence says, and it gives the same verdict as a judge that proposed no Gate C (the gate IDs and limiting factors differ, only towards weaker wording).

**Which claims remain a real dispute (unchanged from before ADR-082).** The judge's proposal differs from the Phase 6 state and still takes the DISPUTED branch (`judge_scope_disagrees_with_phase6_chain`) when:
- it is a positive claim that has its own chain while the state is the other one. That is SUBSTANTIALLY_REPRODUCED on a target holding both a strong partial and a direct chain, where the state is DIRECT_ESTABLISHED;
- it is a non-positive proposal (DISPUTED, NO_DIRECT_IN_REVIEWED_SCOPE or UNASSESSABLE) that differs from the state.

Neither was refused at validation before ADR-082, and ADR-082 does not change either of them. One shape of the first still ends the run, exactly as on the base: SUBSTANTIALLY_REPRODUCED on a both-chains target together with Gate D NOT_APPLICABLE_TO_DIRECT and a counterfactual passes validation, Gate C becomes DISPUTED, and the final gate pass raises the ADR-078 message. That is ADR-078's case, outside this approval, and is left to it.

**Gate D: a self-contradicting judge.** A judge whose Gate C claim lacks its chain contradicts the evidence it rests on. No gate takes anything else from it for that target. When Gate A is ready, a counterfactual is given and the baseline is not direct, Gate D records `judge_contribution_unresolved` and stays UNRESOLVED, whatever the counterfactual says. Otherwise Gate D gives what it gives with no judge contribution (`contribution_not_localized`, `input_clarification_required`, or NOT_APPLICABLE_TO_DIRECT on a direct baseline).

Before ADR-082 every such answer was refused at validation. A real dispute (above) is left as it was, including its Gate D handling. So ADR-082 does not depend on ADR-078.

Its input needs and research gaps are still read (`artifact_proposed_needs`), with the same effect as for any judge, so the claim gains nothing from them:
- an input need blocks a verdict;
- a gap may trigger research under the configured budget.

In the reference profile there is no research escalation port, so a gap is recorded as UNAVAILABLE and spends nothing. Dropping this judge's needs instead could unblock a verdict that a need would have held.

**Report wording: the claim is stated, not hidden.** The reader report gives the new code its own sentence: "The judge claimed a kind of earlier work that the checked evidence does not show, so that claim was not used." (Worded by the kind of claim, so it does not contradict a NOT_NOVEL part whose Phase 6 direct chain stands.)
- It is not folded into the generic "could not settle" sentence.
- It is the part's main reason in the summary table whenever it is recorded, so a baseline code listed before it (such as reviewed_scope_only) does not hide it. The exception is a NOT_NOVEL part (a direct baseline with an unproved SUBSTANTIALLY_REPRODUCED claim): there "Earlier work was judged to cover this part" stays the main reason, and the claim is stated in the appendix.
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
- **Order stability.** If the two judge orderings disagree (one makes the unproved claim, the other does not), the order check reports instability and no single finding is used, so Gate C may not record `judge_gate_c_claim_unproved` and the report may not state the claim. The part is then UNASSESSABLE, which is weaker, not stronger. Before ADR-082 this could not happen, because validation raised.
- **Test gap.** The gate tests use one-comparison packets. A both-chains packet is covered by the predicate test only; a hand-built both-chains check in review gave: DIRECT claim proved and accepted; SUBSTANTIALLY claim DISPUTED (a real dispute); non-positive claims DISPUTED.
- **Judge ceiling.** `resolve_judge_comparisons` still computes `permitted_ceiling` from the findings' proposed gates, but no code reads that field today, so an unproved claim cannot change anything through it.
- **Report.** The report may still list challenges that such a judge accepted (Question 5). Those are challenges against novelty, so listing them cannot overstate novelty.
- **Stored runs.** Only answers that used to end the run are affected, so no stored frozen run changes.
  - Frozen reverification calls the same functions and agrees.
  - The gate identity of an affected Gate C includes the new limiting factor.
- **Rejected alternatives:**
  - Release proposed_gate_c in the guard on this message, with a named re-ask. That is a guard change, it costs a call, and the model may repeat the slip.
  - Keep it fatal.
- **Tests:** `tests/unit/adjudication/test_judge_gate_c_unproved.py`. It covers:
  - every positive claim over 7 Phase 6 packet types (no match, contradicts, unresolved, component, scoped partial, strong partial, direct), with each Gate D proposal and each counterfactual shape. A claim matching the Phase 6 chain is proved and accepted. Any other positive claim (no chain, or only the other chain) has its baseline kept, the finding not accepted, never DISPUTED, and Gate D taking nothing from the judge (NOT_APPLICABLE_TO_DIRECT only where the baseline is direct);
  - the predicate for every combination of chains, including both chains present;
  - Gate D unresolved on the sufficient packets;
  - a proved direct claim unchanged;
  - the report sentence and the rule text kept;
  - the summary naming the claim as the main reason (test_reader.py);
  - the old raise test in test_gates.py, rewritten to the new behaviour.

  Before the change, no such answer passes validation.
