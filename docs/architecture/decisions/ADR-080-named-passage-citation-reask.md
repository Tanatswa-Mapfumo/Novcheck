# ADR-080: A batch role re-ask names each finding the passage rule refused

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmQf8mFcJBnub99MTNMHpGQ5 answered 2026-12-18T21:44:55Z ("Done, finish run 15 (up to 24 calls)": the Mac reviews the fix, then carries run 15 on from its saved evidence to a report) and the owner's message "do it now" (2026-12-18T21:45:05Z). Independent Mac review 18 Dec: CONFORMING WITH FINDINGS (minor: a locator failure in begin_role_batch_attempt aborts the attempt instead of falling back, paths look unreachable, untested; no explicit item cap; a finding that also breaks another passage rule is still named; the ADR's attempt-2 hashes differ from the reviewer's replay, unexplained). Offline replay of run 15: both roles name the refused passage under its comparison with an empty allowed set. Merged into main as 1dc0c75 (ADR-082 excluded). Earlier history: Independent review 18 Dec: CONFORMING WITH FINDINGS (load check pooled comparisons across targets; unbounded item index; duplicate-comparison findings); all fixed, with tests that check the items against the validator finding by finding. Re-review of the fixes and of RecoveryItemsRejected (a ValueError subclass for system checks, kept out of the rule messages): CONFORMING WITH FINDINGS (info only). Branch `claude/p7-named-citation` on main 23ce483.
- Date: 18 December 2026
- Follows: ADR-072 (stated rules, named-rule-v1 batch re-ask), ADR-073 to ADR-075 (named re-asks before Phase 7), ADR-076 and ADR-079.

## Context

Run 15 (job 02cbe196, main 23ce483) stopped in Phase 7. Prosecution and defence attempt 1 were both rejected with "Role passage ID is absent from its packet comparison" (`roles.py:322-323`). In each answer one finding, `items[1].challenges[0]` and `items[1].points[0]`, cited a passage under a comparison whose verifier cited nothing (the ADR-076 shape), so the comparison allows no passage.

The named-rule-v1 re-ask names the rule and, for the v4 batch methods, says what to keep (NAMED_RULE_KEEP). It does not say which finding broke the rule or what the comparison allows. Prosecution attempt 2 rewrote the whole answer. It still cited the refused passage. It dropped the gate A input need on four targets, and the batch guard (`reask_guard.py:256`) ended the run with STEP_VERDICT_CHANGED. The defence re-ask was never sent.

## Decision

For a named-rule-v1 attempt 2 of the stated-rules batch methods (`p7-batch-prosecution-v4`, `p7-batch-defense-v4`), when the persisted rule is the role passage rule, the batch store derives the refused findings once, when it creates attempt 2. It persists them on the attempt as `recovery_items` (`RecoveryCitationItemV1`). The instruction appends fixed text naming each one:

```
Rejected findings (fix exactly these lists):
- items[1].challenges[0].passage_ids names pass_8c88…; it cites comparison cls_5aa1…, which allows only these passage IDs: none.
Change only each passage_ids list named above: remove every passage ID it does not allow, or use only allowed passage IDs; an empty list is valid. Return every other field of every item exactly as before: every input_need, every research_gap, and each finding's effect and comparison_ids.
```

(The defence text says `points` and `disposition`.)

- **App-generated only.** A finding is named only if its target is a selected packet target and every comparison it cites is that target's packet comparison. Otherwise an earlier rule applies and nothing is named. A refused passage ID is copied only if the packet itself carries it. Any other entry is named by its position ("has entries at positions 2 that are not packet passage IDs"). The allowed set is computed from the packet as the validator does (the cited comparisons' `cited_passages`), and it is named even when empty ("none").
- **Bound.** The items enter `role_batch_request`, so the attempt-2 request hash covers them. On load, the store checks them against the packet without re-deriving them from the response. They must come from a v4 configuration under named-rule-v1, carry the passage rule, use only the role's field, an item index within the selected targets, and comparison IDs of one packet target, give exactly the allowed set the validator computes for them, name only packet passages, and be ordered and unique. A forged list is refused (`Phase7AuthorityError`).
- **Byte-stable.** `recovery_items` is omitted when absent. Every earlier attempt record, including run 15's three, keeps its bytes and request hash. With no items, attempt 2 keeps the named-rule-v1 text exactly. Attempt-1 requests and configurations are unchanged, so the probe request digests are unchanged.

There is no change to any validator, the retry guard, limits, the prompt of attempt 1, the configuration selector or the method registry. The store gains one optional field and its load check.

## Offline replay (run 15)

`replay_named.py` on run 15's store and stored attempts, with no provider:
- All three stored attempts re-derive their request hashes with the new code.
- Prosecution names `items[1].challenges[0]` and defence names `items[1].points[0]`: passage pass_8c8843bc…, comparison cls_5aa1a7af…, allowed none. The new attempt-2 request hashes are fefb30ff… and 958c8210….
- A repair that does exactly what the note says (it empties that one list) passes `validate_role_batch_response` and the batch guard for both roles.
- Run 15's actual attempt 2 still cited the refused passage at (1, 0).

## Limits

- The note asks; it cannot force. Run 15's attempt 2 already carried the NAMED_RULE_KEEP sentence and still dropped input needs. Naming the exact list should narrow the rewrite, but a whole-answer re-ask can still drift, and the guard will still end the run if it does. The patch-style option (the model returns only the corrected lists) is sized separately and is not built.
- A finding that also breaks an earlier rule (for example duplicate comparison IDs) is not named, because the note's "return comparison_ids exactly as before" would keep that violation.
- The item index is range-checked only; an item stores no target, so the load check cannot tie row i to its comparison's target. The note still names only packet-held comparisons and passages.
- Only the passage rule is itemised. The source and source-version rules have the same shape and could follow.
- Older batch methods (v1 to v3) keep their exact attempt-2 bytes.

## Amendment (18 Dec 2026, Proposed, ADR-087)

The patch-style option named under Limits is now built as ADR-087, behind the selector value `patch-v1`. Under `named-rule-v1` this ADR is unchanged: the item lines were moved into a helper and the note's bytes are identical.
