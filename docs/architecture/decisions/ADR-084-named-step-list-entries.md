# ADR-084: A rebuttal or judge re-ask names the list entries a list rule refused

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJYgJyGRpmhffaKpMVWykfx answered 2026-12-19T01:01:06Z ("Done, adopt both and try again": a retry returns only the corrected list, and a passage that may not be cited is shown without an ID; then up to 24 calls, at most 2 dollars, normal price). Independent Mac review 19 Dec of 860152f: CONFORMING WITH FINDINGS (minor: a third copy of the judge basis set in step_recovery.judge_basis; derive's exception scope inside the ValueError handler; no forged-items test through record_phase7_artifact or freeze). 62 tests passed. Merged into main (merges 016e726, 32dd69d, 393f077, 3f5ea42, 886a79d; ADR-085 and ADR-086 not merged). Earlier history: Needs the owner's card. Branch `claude/p7-step-named-items` on ADR-083 (`claude/p7-step-named-rule` 53766323, on 376b1e7). It is built on ADR-083, so it needs ADR-083 first.
- Date: 18 December 2026
- Follows: ADR-080 (named batch passage findings), ADR-083 (named rebuttal and judge rule).

## Context

ADR-083 tells a rebuttal or judge retry which rule it broke. For a rule about an ID list, the model still has to find the bad entry itself. Run 15 showed that the batch path's rule-only note was not enough: the model kept the refused passage. ADR-080 fixed that for batches by naming each refused finding. Run 15's packet can produce the same passage fault in a rebuttal, because a rebuttal cites comparisons and passages under the same check (`roles._validate_citations`).

## Decision

A third selector value, `phase7_step_recovery_note: named-items-v1`, is named-rule-v1 plus the refused entries. The reference profile and `scripts/job_continuation.py` now set it on the rebuttal and judge runners.

When attempt 1 is refused by a list rule on the packet-check path, the adapter derives the refused entries from attempt 1's plain JSON. It appends, after the ADR-083 note:

```
Rejected entries (fix exactly these lists):
- passage_ids entries at positions 0, 1 are not allowed by the cited comparisons (packet IDs among them: pass_61f4…); comparisons cls_40ff… allow only these passage IDs: pass_3a6c….
Change only the lists named above. Return every other field exactly as before.
```

The closing line also permits what an item asks for. An argument listed in two groups adds "and uncertain_challenge_ids". A refused comparison adds "and any source, source version, passage or graph relation list that must change to match the allowed comparisons", because the rebuttal guard does not pin citations. Repeats are named in the order the validator checks the lists.

Rebuttal items are derived only when the answer's own target is the rebuttal's target. The citation check uses the answer's target, so for any other target the allowed set would be wrong; in that case nothing is named.

**List rules and what each names:**

| Task | Rule | Item |
|---|---|---|
| Rebuttal | Role comparison / source / source version / passage / graph relation ID absent | the field, refused positions, refused packet IDs, and the exact allowed set (named even when empty, `none`) |
| Rebuttal | Role citation IDs must be unique; Rebuttal links must be unique | the field and the positions of repeats |
| Judge | Judge proposal cites Phase 6 ID absent from target packet | `phase6_basis_ids` positions to remove (no allowed set: the guard pins the held basis IDs, so the only fix is removal) |
| Judge | Judge proposal cites an absent or contradictory argument | per group: positions that are not supplied argument IDs (remove), repeats (remove), and arguments listed in two groups (move to `uncertain_challenge_ids` only, as `judge_guard` allows) |

**What can be named:**
- App-generated text only. An entry is named by position. A refused entry is copied only when it is a packet ID. Argument IDs are never copied, because they are model-written. The allowed set is computed from the packet exactly as the validator computes it. A test checks every citation field against `validate_rebuttal_case` for every packet ID.
- If the answer cannot be read plainly, or the rule is not a list rule, no items are named, and the ADR-083 note stands alone.

**How the items are bound:**
- `SemanticExecutionRecord.recovery_items` holds the items on the attempt-2 record. It is omitted when absent, so every earlier record keeps its bytes and artifact ID.
- `execution.py` admits stored items only under named-items-v1 for a rebuttal or judge configuration.
  - The items must answer exactly one list rule of that kind (`rule_of_items`), and may hold at most one refused citation list.
  - The invocation hash must be that rule's ADR-083 note plus exactly the items' text.
  - An empty item list is refused by the record model.
- `phase7_store` checks the items against the packet on record and on freeze (`check_step_items`). The fields must fit the kind; every named ID must be a packet ID (and, for NOT_HELD, not a held basis ID); every allowed set must equal the validator's; and no list may repeat.
- The item model refuses inconsistent shapes.
- Failures raise `StepRecoveryItemsRejected`, a ValueError subclass kept out of the rule messages. The store's packet check wraps it as `Phase7AuthorityError`. A refusal from the execution check propagates as a ValueError, as every other `validate_semantic_execution` refusal does.

## What does not change

- No validator, guard, limit, prompt or method version changes.
- Attempt-1 bytes are unchanged.
- named-rule-v1 and generic bytes are unchanged.
- Positions are not checked against attempt 1's answer by the store, because the answer is not stored on the artifact. They are bounded integers (0 to 999), so they cannot carry text.

## Limits

- Naming narrows the retry but cannot force it.
- The pinned-field faults listed in ADR-083 still cannot be repaired.

## Tests

`tests/unit/adjudication/test_step_named_items.py` covers:
- the exact rebuttal and judge attempt-2 bytes with items, with model text never copied;
- named-rule-v1 bytes unchanged;
- allowed sets mirroring the validator;
- the items for each rule, including unreadable answers;
- argument IDs never copied;
- the store binding items to the hash, and refusing changed or dropped items and items under named-rule-v1;
- record bytes without items;
- the packet checks;
- inconsistent item shapes.

## Review

Independent review 18 Dec: CONFORMING WITH FINDINGS. Findings fixed:
- the closing line forbade the move to uncertain and the citation changes that follow a refused comparison;
- items were derived against the rebuttal's target, not the answer's;
- stored items were not tied to one rule;
- repeats were named in alphabetical, not validator, order;
- an empty item list was accepted by the model.

Tests were added for each.

Re-review: CONFORMING WITH FINDINGS. The cited comparison IDs printed in a citation item are now required to be packet comparisons of the target before the item is built (the validator order already guaranteed it; this is defence in depth), with a test. Still not added: a test through `record_phase7_artifact` and freeze with a forged item. Those paths call the unit-tested `check_step_items` and `validate_semantic_execution` directly.

## Review fixes (19 Dec, Mac)

Naming the refused entries is optional and meant to be fail-safe: it must never itself end a run. Follow-up 1f314024 caught only five exception types (`ValueError`, `TypeError`, `KeyError`, `AttributeError`, `IndexError`) around the item derivation in `Phase7ModelAdapter`, so any other fault there (for example a `RecursionError` or a `ZeroDivisionError`) ended the step. It now catches `Exception`, and any fault falls back to the ADR-083 rule note with no items, as before. `BaseException` (cancellation, `KeyboardInterrupt`, `SystemExit`) still propagates. Tests: the fall-back test now runs with four exception types, including one the code was never written to raise, and a new test checks that `KeyboardInterrupt` is not swallowed. Nothing else changes: the retry text, the stored items and every guard are as before.
