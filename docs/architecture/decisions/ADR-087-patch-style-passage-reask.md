# ADR-087: Under the passage rule, a batch re-ask asks only for the corrected lists (option P)

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJYgJyGRpmhffaKpMVWykfx answered 2026-12-19T01:01:06Z ("Done, adopt both and try again": a retry returns only the corrected list, and a passage that may not be cited is shown without an ID; then up to 24 calls, at most 2 dollars, normal price). Independent Mac review 19 Dec of febee37 and of the switch 52447b0: CONFORMING WITH FINDINGS. The merged answer is re-derived by the store from the persisted attempt 1 plus the observed patch and a mismatch is refused; patches must equal the named (item, finding) pairs; validators and guard unchanged. Minor: a patch may add allowed passage IDs not there before (within the passage rule); the rejected_findings context block shows the model its own attempt-1 finding as untrusted context; freezing, a provider failure on a patch attempt and the defence role end to end are untested; a render with no batch_recovery key reads as named-rule-v1 (fail-safe, undocumented). Merged into main (merges 016e726, 32dd69d, 393f077, 3f5ea42, 886a79d; ADR-085 and ADR-086 not merged). Earlier history: Needs the owner's card (it changes what a stored attempt-2 outcome holds and how the batch store judges it). Not merged; branch `claude/p7-batch-patch-reask` on `claude/job-continuation` 376b1e7 (which carries ADR-080 and ADR-081).
- Date: 18 December 2026
- Amends: ADR-056 (one guarded batch retry; the outcome record), ADR-072 (the named-rule-v1 re-ask), ADR-080 (the named citation items).

## Context

Run 15 stopped because the whole-answer re-ask rewrote the prosecution answer: it kept the refused passage and dropped the gate A input need on four targets, and the ADR-056 guard ended the run (STEP_VERDICT_CHANGED). ADR-080 now names the exact list and the allowed set, but the model still regenerates the whole answer, so it can still drift. Naming narrows; it cannot force.

For the role passage rule the repair is always the same shape: replace one or more `passage_ids` lists. That can be expressed as data the application applies, instead of an answer the model rewrites.

## Decision

A new value of the existing configuration selector, `batch_recovery_note: "patch-v1"`. It behaves exactly as `named-rule-v1`, except for one case: attempt 2 of a stated-rules batch method (`p7-batch-prosecution-v4`, `p7-batch-defense-v4`) whose persisted rule is the role passage rule and which carries ADR-080 `recovery_items`. That attempt is a **patch attempt**:

1. **Request.** The instruction is the role's attempt-1 instruction, the rejected rule, and fixed text (`PATCH_NOTE_HEAD`, the ADR-080 item lines, `PATCH_NOTE_TAIL`) asking for one object, `{"patches": [{"item_index", "finding_index", "passage_ids"}]}`, one entry per named finding in order. None of the whole-answer recovery text (`RECOVERY_INSTRUCTION`, the "may not change any finding" sentence, `NAMED_RULE_KEEP`) is sent, since the model no longer returns findings. The request's schema is `BatchCitationPatchV1`. One extra untrusted context block, `rejected_findings`, shows each named finding exactly as attempt 1 returned it (so the model can choose among allowed passages by its own text). The trusted instruction carries only packet-checked IDs and positions. The request hash covers all of it.
2. **Apply.** The application replaces each named finding's `passage_ids` in the stored attempt-1 answer with the patch's list (`apply_citation_patch`). It is mechanical: entries that are not exactly the named findings, in order, are refused (`CitationPatchMismatch`).
3. **Judge.** The applied answer is parsed with the role's response model, run through the ADR-056 guard against attempt 1, and through `validate_role_batch_response`, exactly as any attempt 2. Nothing is relaxed.
4. **Record.** The outcome's `response` stays the model's patch as observed (its hash is the audited response hash). A new optional field, `applied_response`, holds the applied answer. It is omitted when absent, so every earlier outcome keeps its bytes and ID.
5. **Store.** For a patch attempt the batch store re-derives the applied answer from the stored attempt-1 answer and the patch and refuses any `applied_response` that differs. ACCEPTED requires a schema-valid patch, an applied answer, and that answer passing `_items` (parse plus native validation). SCHEMA_REJECTED requires a patch that fails its schema. NATIVE_REJECTED requires a schema-valid patch that cannot be applied, or whose applied answer fails. GUARD_REJECTED re-runs the guard on the applied answer. On any other attempt `applied_response` must be absent. Published items, their item hashes and the report bundle's check read the applied answer (`outcome_answer`), and the report bundle re-derives it too.

Why this closes run 15's failure: the ADR-056 guard's facts do not include `passage_ids`, so an applied patch cannot change any guarded fact. GUARD_REJECTED cannot occur on a patch attempt; the store keeps the path only as a defence. The only ways a patch attempt fails are a malformed patch, entries that are not the named findings, or a list the passage rule still refuses.

Selector note: on published items, `RoleBatchItemExecutionV1.response_hash` is the patch's hash (the audited wire response), not the hash of the applied answer the item is selected from. The item is bound to the applied answer through the outcome ID, which hashes `applied_response`, and through `item_hash`. The report bundle re-derives the applied answer but does not re-run the validators (the store did when it recorded the outcome).

Every other rule, every other selector, attempt 1, and all earlier records keep their exact bytes. The whole-answer named re-ask stays the path for every rule a patch cannot express.

Changed: `batch_models.py` (patch models, `applied_response`, `outcome_answer`), `batch_prompts.py` (selector value, patch note, merge, request), `phase7_batch_model_adapter.py`, `phase7_batch_store.py`, `reporting/batch_bundle.py`. No validator, guard, limit, prompt of attempt 1 or method registry change. No profile turns `patch-v1` on: the reference profile and the continuation tool still set `named-rule-v1`. Turning it on is one metadata line, and is the owner's choice.

## Live evidence for it (18 Dec, the run 15 continuation on ref A)

The paid continuation of 18 Dec 23:23 UTC (3 calls, 0.229 dollars) stopped at the first passes exactly as run 15 did. Both roles cited pass_8c8843bc under cls_5aa1a7af again, despite the empty cited-passage row and the NOT CITABLE mark. The ADR-080 note then fired as built, and the prosecution attempt 2 did empty the named list. But it regenerated the whole batch: effects changed on 5 of 6 items, 4 input needs were added, 2 research gaps were removed, another allowed passage list was emptied, and the free text was reworded. The guard ended the run (GUARD_REJECTED, COMPONENT_CHALLENGE count 0 to 1 on mcu_comb_ab00fd9e). Sampling was already temperature 0 with thinking disabled and no seed, so a fixed setting does not prevent the drift. Whole-answer retries have now drifted 3 times out of 3 live.

Offline, an empty-list patch on each of that night's two live first answers passes the response model, `validate_role_batch_response` and the guard (prosecution items[1].challenges[0], defence items[1].points[0]; the prosecution's input need kept).

## Use

- The continuation tool takes `--batch-recovery patch-v1` (render and paid run must use the same selector; the first-pass bytes and pins are the same under either).
- The reference profile is switched by a separate commit (`claude/p7-patch-reference-profile`), so accepting ADR-087 and turning it on for every run are separate owner choices.

## Offline replay (run 15)

`scripts/job_final_stage_probe.py --render --batch-recovery patch-v1` on run 15's job (packet cabdb2ba…685f), no provider, nothing sent. Arm B answers each role's attempt 1 with run 15's saved first answer and attempt 2 with the patch that removes every refused passage ID:
- Both attempt 1s are rejected under the passage rule, as in run 15. The ADR-080 items name `items[1].challenges[0]` and `items[1].points[0]`, passage pass_8c8843bc…, allowed none.
- Both patch requests are built and bound: prosecution 17a803ac…685b (278,278 bytes), defence a2f6e505…c85c (277,658 bytes). The first-pass requests are unchanged (eb0c3bbd…fc67, 079e7fac…cd37).
- The patches are `{"patches":[{"item_index":1,"finding_index":0,"passage_ids":[]}]}` for each role. Both attempt 2s are ACCEPTED through the production adapter and batch store, and the role items are published.
- Each applied answer equals the saved first answer except that one list. Every input need is kept (prosecution 5 of 5, defence 3 of 3), where run 15's whole-answer attempt 2 dropped four.

## Limits

- The model can still answer wrongly (keep the refused ID, name other findings, or return the whole answer). Those are rejections of attempt 2 and end the run, as today. What the patch removes is the chance to change anything else.
- Only the passage rule. The source and source-version rules have the same shape and could follow. Rules about needs, gaps or IDs are not list replacements and stay whole-answer.
- A finding ADR-080 does not name (it also breaks an earlier rule) leaves the passage rule unrepaired; the applied answer then fails and the run ends, as today.
- `rejected_findings` shows model text (the finding) back to the same model as untrusted context. It is not shown to anyone else and is not journaled beyond the request body.
- The batch store now loads attempt 1's outcome when it checks a patch attempt's request hash (cached once per session), so loading a closure does a little more work.
- Not covered by tests: freezing and the frozen reload of a patch outcome, a provider failure on a patch attempt, and the defence role end to end (the merge is role-generic and unit-tested for the field name only through ADR-080's items).
