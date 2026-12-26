# ADR-091: A rebuttal request shows the dispute's argument IDs, and the validator checks them

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmBxQ8DBqG58pSHFxZcKJQNf answered 2026-12-19T10:29:20Z ("Done, try a third time": after the Mac's review, paid work only from the rebuttals on, up to 20 calls, at most 2 dollars, normal price, up to 90 minutes; then the report is written at no cost; Mac open and plugged in). Merged into main at f664983 (claude/v4-card-but-090; ADR-085, 086, 090 not merged). Independent Mac review 19 Dec of 7ba0c600: CONFORMING WITH FINDINGS. Findings: no prompt-version bump (the change is bound only by the request hash and an invocation-record key nothing reads); limit: a retry must also fix the same ID in research_gaps.linked_argument_ids, otherwise the step ends with 'Proposed research gap links absent role argument'. Replay on 19 Dec probe-01: both real rebuttals refused under rebuttal-links with will_retry true. 61 tests passed; slow slices not completed. Earlier history: Needs the owner's card. Independent review 19 Dec: CONFORMING WITH FINDINGS (low: test gaps, now partly covered; named items give no allowed IDs for this rule). Branch `claude/p7-rebuttal-dispute-args` on the card set 38da431a (ADR-080, 081, 083, 084, corrected 082, 087 with its switch, 088).
- Date: 19 December 2026
- Follows: ADR-083 and ADR-084 (named rebuttal retries).

## Context

The second continuation of run 15 (19 Dec 02:00 to 02:08 UTC, main 81f6137) passed both first passes and stopped at the rebuttals with `Phase7AuthorityError("Rebuttal scope or links differ from selected disputes")` (`phase7_roles.py`, authority check after both rebuttals return).

Cause, from the saved request and answer bodies: the dispute p7dispute_39b6f475… links one prosecution argument and one defence argument. A rebuttal must name, in `argument_ids`, argument IDs of the disputes it names. The prosecutor's request showed `selected_disputes` (dispute IDs only) and `other_case` (the defence's case, with defence argument IDs). It never showed the prosecution's own argument ID, so the prosecutor guessed it (`prosecution-…-1` instead of `prosecution-…-arg-1`); the defender did the same with its own ID. No validator checked this, so no retry fired; the authority check ended the run.

## Decision

1. `RebuttalPort.propose` gains a keyword `disputes` (the selected `Dispute` records). `run_rebuttals` passes them.
2. The rebuttal request adds one untrusted context block, `selected_dispute_arguments`, right after `selected_disputes`: `[{dispute_id, argument_ids}]`, the IDs exactly as stored on each dispute. No instruction or rule text changes.
3. The adapter's validator adds the store's own rule (`phase7_store`, "Rebuttal links differ from committed disputes"): every named dispute is a selected one, and every argument ID belongs to one of the named disputes. A breach raises the existing rule message "Rebuttal links differ from validated dispute arguments", so ADR-083/084's named retry fires (one retry). A repeated breach ends the step as before.
4. The authority check in `run_rebuttals` and the store check are unchanged; they now cannot fire on this shape after an accepted answer.
5. `disputes` empty (old callers, fakes): request bytes and validation are unchanged.

## Digests

The rebuttal request bodies change (one new block). First-pass bodies, judge bodies and display digests are unchanged. The invocation request record of a rebuttal gains a `dispute_arguments` key. No stored rebuttal exists in run 15's continuation stores, so no saved record is reread differently.

## Evidence

Replay on a copy of continuation B's store (zero calls, `r15/cb/replay_rebuttal.py`): both roles' requests now show their own argument ID; tonight's real answers fail attempt 1 with the named rule (will_retry True); a corrected attempt 2 is accepted. Under the old code the same answers reach the authority stop.

## Limits

- A retry must change the argument ID everywhere it appears. Each research gap carries argument links; correcting only `argument_ids` fails with "Proposed research gap links absent role argument". The named note now names both places (Review fixes, 2). A patch-style rebuttal retry (ADR-089, patch-items-v1) would not cover gap links either unless they are named items.
- Role and target are pinned by the rebuttal guard to attempt 1; a wrong role or target in attempt 1 still ends the step (ADR-083 Limits).
- Not measured live.

## Review fixes (19 Dec, Mac)

1. **Version.** The rebuttal request body changed, so the compact set's rebuttal method is now `p7-rebuttal-v6` (`prompts.REBUTTAL_PROMPT_VERSION_V6`). Its instruction is v5's byte for byte (same instruction hash `a85ba195…a669`, same output schema hash, same rule set `p7-validators-v2`); only the version names the new request shape. v5 stays registered, so a frozen v5 rebuttal configuration reverifies. A rebuttal case carries no `prompt_version`, so no model answer is accepted or refused differently; new rebuttal configurations name v6. The default method set (`p7-rebuttal-v3`) is not bumped: see Limits. First-pass request bodies are unchanged (the paid render pins `2f6989d2…2a1e` and `01188816…5476` still reproduce).
2. **Retry note names the gap links.** Under a named note (`named-rule-v1` and later), a rebuttal's attempt 2 for "Rebuttal links differ from validated dispute arguments" now adds one fixed sentence (`step_recovery.REBUTTAL_LINKS_NOTE`): correct each wrong argument ID in both `argument_ids` and every `research_gaps[].linked_argument_ids`, using only IDs that `selected_dispute_arguments` lists for a named dispute. Only the note text changes; what is accepted does not (a retry that corrects only `argument_ids` still ends the step with "Proposed research gap links absent role argument"). Judge notes and every other rule's note keep their bytes. Before ADR-091 no rebuttal attempt 1 could fail with this rule inside the adapter, so no stored rebuttal execution carries the old note for it.

Owner decision left open: the default method set's rebuttal requests (adapter without a projection) also show the new block but keep `p7-rebuttal-v3`, since live runs use `compact-role-display-v1` and the v4/v5 names are taken.

**Compatibility fix (19 Dec, cloud).** The gap-links sentence of the link-rule retry note is sent only by a rebuttal configuration of method `p7-rebuttal-v6`. A stored execution's approved texts are computed with its configuration's own method version. Without this, answers recorded under `p7-rebuttal-v5` with the old note (the v4 card set, including run 15's third try) failed verification on load ("Semantic invocation prompt hash is not the approved instruction/recovery"). Checked on the frozen run 15 replay store made by v4 code: it loads again on v5.
