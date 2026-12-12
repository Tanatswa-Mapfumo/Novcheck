# Proposal: bounded re-ask for reference reconciliation plan and review rejections (2026-12-12)

Status: PROPOSAL, not implemented. Needs owner decision and an independent review before building.

## Problem

Live smoke run 01 (job `032d52f7`) ended on call 5. The model's `plan_mcu_reconciliation` output was valid against the schema, but the deterministic constructor (`construct_reconciliation`) rejected it. That ValueError ends the job.

The existing bounded recovery in `web/semantic.py` (`AlphaSemanticRunner`) allows 3 attempts. It feeds back a fixed, application-authored note chosen by the exact native message. It currently covers:

- `normalize_idea`
- `assess_sufficiency`
- `decompose_a` and `decompose_b`
- the legacy `criticize_mcus`

It does not cover:

- `plan_mcu_reconciliation`
- `review_mcu_structure`
- `align_mcus`

For the first two, the checks that reject the output run after `runner.run` returns, in `reference_critic.py`. The recovery loop never sees them. The plan task's context also lacks the CIR, which the constructor needs.

## Proposed design

1. **Validation hook.** Add an optional `native_check: Callable[[T], None]` parameter to `AlphaSemanticRunner.run`. It is a validation-only closure that the caller supplies, and it is never sent to the model. `reference_critic.reconcile_reference_decompositions` would pass a closure over `(idea, inventory)` that calls `construct_reconciliation`. The review task would get a closure that calls `_validate_review`.
2. **Fixed notes per message.** Map each exact constructor message to a fixed note in a new `_PLAN_NOTES` table, as `_GRAPH_NOTES` and `_CRITIC_NOTES` already do. Examples:
   - "context feature requires an exact actual output feature attachment"
   - "duplicate output material binding"
   - "output group requires one supported statement"
   - "meaningful combination collapse has fewer than two members"
   - "structural review is bound to foreign source/plan/construction"

   Any message not in the table stays terminal, and dynamic exception text never enters the prompt.
3. **Budget.** Every re-ask is a real wire call that the existing `WireBudget` reserves before dispatch, so it counts against the 33-call cap and the overall ledger. Keep the existing ceiling of at most 2 re-asks per task.
4. **Evidence.** Each rejection is appended to `recovery-attempts.jsonl`, using the existing row shape and policy id.

## Cost and risk

- Each re-ask costs about 1 call, roughly $0.02–0.05 at observed plan sizes (about 20k in, 14k out).
- The tables pick fixed feedback from exact messages, so authority is unchanged: the constructor and validator stay the only judges.
- Size: about 80–120 lines plus tests. It touches `web/semantic.py` and `mcu/reference_critic.py`, so it needs independent review under AGENTS.md.

## Already done instead (offline, tested)

- Plan prompt v2 (`mcu-reference-plan-v2`) states both rules the live plan broke, plus the other plan rules the code enforces but the prompt never stated: context_bindings exactness, statement and label requirements, merge field retention, and combination members.
- The review context now shows `construction_digest`. Before this, the validator required `canonical_hash(construction)`, which the model could not see or compute, so every live review would have failed.
