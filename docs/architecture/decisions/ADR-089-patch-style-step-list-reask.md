# ADR-089: A rebuttal or judge retry for a list rule asks only for the corrected lists

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmBxQ8DBqG58pSHFxZcKJQNf answered 2026-12-19T10:29:20Z ("Done, try a third time": after the Mac's review, paid work only from the rebuttals on, up to 20 calls, at most 2 dollars, normal price, up to 90 minutes; then the report is written at no cost; Mac open and plugged in). Merged into main at f664983 (claude/v4-card-but-090; ADR-085, 086, 090 not merged). Independent Mac review 19 Dec of claude/p7-step-patch-switch 1f52455b: CONFORMING WITH FINDINGS. MATERIAL FINDING: unlike ADR-087, the store does not re-derive the merged answer for rebuttal and judge patches (attempt 1 is not persisted in the store; recovery_patch is not bound to response_hash; the merge, guard and validators run in the adapter, as for the whole-answer named retry). Minor: the instruction never says the list order is required; no _record on the rejected_lists_block failure; the ADR-091 link rule is not in ITEM_RULES, so a link failure gets the whole-answer named retry. 93 tests passed. Earlier history: Needs the owner's card. Independent review 19 Dec: CONFORMING WITH FINDINGS (schema docstrings, journal marker, proposal binding, strict read, error labels, test gaps; all fixed). Re-review: CONFORMING WITH FINDINGS (judge store test added; patch-call failure paths untested, see Limits). Branch `claude/p7-step-patch-reask` on ADR-084 (`claude/p7-step-named-items` 860152fe). The switch that turns it on is a separate commit.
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
- The proposal stored is the applied answer, and its hash is bound as before. The store also checks that the proposal holds exactly each patched list.
- The merged answer is read as the runner reads an answer: from JSON, in strict mode.
- The patch models carry no docstrings, so no ADR text enters the schema sent to the model.
- The re-ask journal (reask-notes.jsonl) gains the marker "\nRejected rule: ", so a patch retry's note is journaled from the rule on. This also covers ADR-087's batch patch, once merged.

## What does not change

No validator, guard, limit, prompt, rubric or method version changes. Attempt-1 bytes are unchanged, and so are the generic, named-rule-v1 and named-items-v1 bytes.

## Limits

- The store re-derives the applied answer from attempt 1 since the review fixes below. It does not re-hash the patch against the patch call's own response_hash: the stored patch is the parsed model, not the raw reply. The trace records still carry that hash.
- The guard still refuses what it refused before. For example, removing a held basis ID ends the step, as it should.
- The model still chooses the IDs. A patch that keeps a refused ID ends the step. A patch may also add IDs the rule allows (for example another allowed passage, or a comparison of the same target). The validator accepts them, and the guard allows them where it does not pin the list (rebuttal citations). This is the same as ADR-087.
- The rejected_lists block shows the model its own lists as untrusted context, as ADR-087 shows its findings.
- Untested end to end: freezing a run that holds a patched artifact, and a provider failure or budget refusal on the patch call. That call goes through the same runner as any attempt 2, and a provider failure is passed through with its own message.
- Not live-tested. No run has reached rebuttals or judges. The tests drive the real adapter with queued answers.

## Review fixes (19 Dec, Mac)

The Mac's independent review (CONFORMING WITH FINDINGS) raised four points.

1. **The store re-derives the merged answer.** A patch record now also stores `recovery_first_response` (attempt 1's raw answer, exactly as its call audit hashed it) and `recovery_first_response_hash` (that audit's response_hash). Both are present exactly when `recovery_patch` is, are omitted otherwise (earlier records keep their bytes), and the record refuses a stored answer whose hash differs. The adapter reads the raw answer through a new `SemanticRunner.run_with_answer` (only on attempt 1 under patch-items-v1) and refuses the patch call if the answer's hash differs from the audit's. `phase7_store` (on record and on load or freeze) now re-derives the proposal: read attempt 1 strictly, apply the patch, read strictly again, project unproved gate D gaps, and compare to `proposal_hash`. A merged answer or an attempt 1 that does not re-derive is refused. This is a store schema change: two optional fields on `SemanticExecutionRecord`. A patch record written before this change has neither field and is now refused. No live run has written one.
2. **The instruction states the order.** The patch tail now says to give the lists in exactly the order named, that positions count from 0 in each list as shown in rejected_lists, and to keep unchanged entries in their original order. The list order was already enforced. The entry order inside a list is only asked for, not enforced; enforcing it would change what is accepted.
3. **The rejected_lists failure is journaled.** That path now records the fixed line "Phase 7 list patch could not be applied", as the other patch failures do.
4. **ADR-091's link rule stays a whole-answer retry.** "Rebuttal links differ from validated dispute arguments" is not added to ITEM_RULES. Making it patchable needs a new item reason (no existing reason fits an argument ID outside the named disputes), which changes the ADR-084 item schema and the named-items-v1 retry text. ADR-091's Limits also note that a link fix usually needs the research gap links changed too, which a list patch cannot do. A test now pins the pairing: under patch-items-v1 that rule gets the named whole-answer retry, with no items and no patch.

