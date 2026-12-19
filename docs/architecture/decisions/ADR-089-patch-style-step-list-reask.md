# ADR-089: A rebuttal or judge retry for a list rule asks only for the corrected lists

- Status: **Proposed**. Needs the owner's card. Branch `claude/p7-step-patch-reask` on ADR-084 (`claude/p7-step-named-items` 860152fe). The switch that turns it on is a separate commit.
- Date: 19 December 2026
- Follows: ADR-083 (named rule), ADR-084 (named entries), ADR-087 (patch-style batch retry).

## Context

Whole-answer Phase 7 retries drifted in 3 of 3 live batch retries: run 11, run 15, and the run 15 continuation of 18 Dec, where the retry rewrote the whole batch and added a finding. ADR-087 answers that for the batch first passes. The rebuttal and judge retries (ADR-083, ADR-084) are still whole-answer retries.

The judge's retry guard pins gates C and D, the counterfactual, the held basis IDs and the needs. So any drift there ends the run, exactly as it did for batches. No live run has reached these steps yet.

## Decision

A fourth selector value, `phase7_step_recovery_note: patch-items-v1`, works like named-items-v1 except in one case. When attempt 1 broke a list rule and ADR-084 derived its items, attempt 2 asks only for the corrected lists:

- **Instruction.** The first instruction, then "Rejected rule: <rule>.", a fixed head saying the application keeps the answer, the ADR-084 entry lines, and a fixed tail naming the lists to return. None of the whole-answer recovery text is sent.
- **Schema.** `StepListPatchV1 {lists: [{field, ids}]}`. The context adds an untrusted `rejected_lists` block holding those lists exactly as attempt 1 wrote them.
- **Lists asked for** (`patch_fields`):
  - every named list;
  - `uncertain_challenge_ids` when an argument must move there;
  - every citation list when the comparison list itself is refused.
  - They are listed in a fixed order. A patch must return exactly these lists, in this order.
- **Applying the patch.** The application writes the lists into attempt 1's top-level answer (`apply_step_patch`). The result then meets the unchanged schema, the unchanged retry guard and the unchanged validator.
- **Failures are terminal, as on any attempt 2.** That covers a patch of other lists, a whole answer instead of a patch, a refused list still refused, or a guard difference. The patch's own failures log the fixed line "Phase 7 list patch could not be applied".
- **Rules with no items fall back.** Schema faults and non-list rules keep the ADR-083/084 whole-answer retry.

**Binding.** `SemanticExecutionRecord.recovery_patch` holds the patch on the attempt-2 record. It is omitted when absent, so earlier records keep their bytes. It requires `recovery_items`.
- `execution.py` admits a patch exactly when the configuration selects patch-items-v1 and items are stored.
- The approved invocation text is then exactly `patch_instruction(...)`, and the patch's lists must be exactly `patch_fields(items)`.
- `phase7_store` checks the same on record and freeze.
- The proposal stored is the applied answer, and its hash is bound as before.

## What does not change

No validator, guard, limit, prompt, rubric or method version changes. Attempt-1 bytes are unchanged, and so are the generic, named-rule-v1 and named-items-v1 bytes.

## Limits

- The store cannot re-derive the applied answer from attempt 1, because attempt 1's answer is not stored on the artifact (the ADR-084 limit). It checks the patch's shape and the final proposal.
- The guard still refuses what it refused before. For example, removing a held basis ID ends the step, as it should.
- The model still chooses the IDs. A patch that keeps a refused ID ends the step.
- Not live-tested. No run has reached rebuttals or judges. The tests drive the real adapter with queued answers.
