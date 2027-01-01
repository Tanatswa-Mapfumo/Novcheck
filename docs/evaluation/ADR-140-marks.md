# ADR-140 typed decomposition batch: pass marks (frozen)

Frozen with `scripts/typed_batch_score.py` in one commit, before any sample of this batch exists. If a mark, the scorer or the v5 prompt text changes after a sample is seen, a second batch must confirm the change (from this commit on, the v5 prompt's text is pinned; any change needs a new version name). Ids and rules only.

## The batch

Nine probe samples (stop after decomposition, at the finish check), cap NOT selected: 5 of the relay draft, 1 each of yardstick development ideas D07, D02, D05 and D10. Run from main after the card merges ADR-139 and ADR-140.

## How samples are scored

- The scorer replays each reading's saved typed answer through ADR-140's reshape and fold at 0 calls and checks it equals the saved folded reading ("REPLAY DIFFERS" is reported).
- Targets as run and refusals are the finish check's own (`finish-check-v1.json`).
- Blocking disagreements are derived again at 0 calls from the sample's own reconciliation, version, construction and structural review, under the verdict rules the sample named. An item blocks a target when it reaches every target or names that target among its parts and is not a note (notes, stated unknowns and general notes withhold only "new" and are not counted as blocks).
- Labels: the mapping of items to gold parts is done blind by the cloud and by the Mac, each into its own file. An item is a candidate as answered (sub-parts and attached steps included) or an operation sentence of the whole-idea combination. Besides gold ids a labeller may write STEP, BEHAVIOUR, WHOLE (a part that restates the whole idea) or nothing; blocks on relay component targets are marked FOLDONLY when the block comes only from a difference in the whole-idea combination's step or behaviour features (FOLDONLY:DOUBLE when that difference is a word-for-word double of a sentence both readings gave; it counts as FOLDONLY). A mark that needs labels passes only if it passes under both files; both results are printed.
- Gold ids: relay R1 to R5 (its five components; the mapping to names is private, in /mnt/project-files/split-samples/, never committed); D02 P1 to P4 (P4 the novel step, carried by the channels P3); D05 P1 and P2; D07 P1 to P5; D10 P1 to P11 (yardstick rev 2 ids; the whole idea is the whole-idea combination, not a gold part here).
- A failed sample is one that ended before the finish check, for any cause. A failed relay sample counts as a miss in every "at least 4 of 5" mark; a failed development sample fails that idea's own mark. Marks over "every sample" are scored on the complete samples.

## Marks

1. Relay: the same gold parts are targets in every complete sample (a gold part is a target when an item labelled with it resolves to an output of the reconciliation).
2. No gold part is lost in either reading of any complete sample: each gold part of the idea labels at least one item of each reading (a part, a sub-part, an attached step or an operation sentence).
3. Relay: targets as run are 7 or fewer in at least 4 of 5 samples and never above 8, with no finish-check refusal in at least 4 of 5. D10: 8 or fewer targets as run and no refusal.
3b. Relay: no item labelled STEP or BEHAVIOUR is a target in any complete sample.
4. Relay: no settled pair (EQUIVALENT, or confirmed by the call and not UNRESOLVED or DISTINCT) joins two different gold parts.
5. Relay: the target count as run is equal in at least 4 of 5 samples and within 1 in the others.
6. At most 1 of the 9 samples ends early.
6b. Early ends at decomposition (build thread, 30 Dec, before any sample exists): at most 1 of the 9 samples ends early at decomposition; and no reading's decomposition ends on a retention refusal that is a DEAD END. A retention refusal that ends a step means one of two things, which the scorer cannot tell apart and the labellers can: the last answer really lost something the retention table protects (the check did its job; an ordinary early end, counted by mark 6 only), or it kept everything protected and no allowed repair was left (a limit met on real text; the design's fault). Each labeller, blind, in its own file, marks every reading that ended on a retention refusal LOSS (the last answer dropped or changed something protected that the refusal did not ask for; say what, after "LOSS:") or DEADEND (it kept everything protected). 6b fails if either file says DEADEND; a reading with no label counts as DEADEND (the strict side). LOSS readings are listed with what was lost. A sample listed under "?" (no decomposition call shows) counts as an early end at decomposition.
7. D07: in both readings every gold part the reading holds labels a top-level part (not only an attached step, an operation sentence or a sub-part), and each reading has at least 4 top-level parts.
8. D02: P4 labels an item in both readings, and both treat it alike (both a part or sub-part, or both attached or an operation sentence). Which is reported.
9. D05: no refusal, and P1 and P2 each label a top-level part in both readings.
10. The two readings' idea kinds differ in at most 1 of the 9 samples.
11. Relay: the number of component targets (outputs labelled with a gold relay id) carrying a blocking disagreement is 0 in at least 4 of 5 samples; and a block that comes only from a difference in the combination's step or behaviour features (marked FOLDONLY) fails the mark on its own.
12. No reading of any complete sample has a top-level part labelled WHOLE (ADR-140's stated limit: a part restating the whole idea in its own reading).

## Early ends at decomposition, by cause

For every failed sample the scorer lists each reading whose decomposition step ended it, with the cause read from the refusal that ended it (recovery-attempts.jsonl): "retention refusal (kind)", the kind being PART_SCOPE_RETENTION or the typed not-kept category; "typed refusal (category)", a typed check still failing on the last answer after the re-asks; "attempts used up (category)", any other refusal on the last attempt (grounding, schema, part scope); "stopped before the last attempt (category)", an unreadable answer after its one retry or a changed verdict; "no final refusal (worker cause)", a called reading whose last refusal was to be retried or that has none (a provider failure, or retention failing closed when it could not read the answer). It prints them per sample and reading and counts them by cause (mark 6b). Labels for 6b go in each labeller's file as `"ends": {"A": "LOSS: <what>"|"DEADEND"}` under the sample. A reading that was saved, or never called, is not listed.

## Reported, not marks

Per sample: shapes (AS_ANSWERED, LIFTED) and top-level parts per reading, lifted sub-parts, attached steps, the number of features on the whole-idea combination per reading (steps, behaviours, merged statements and links; D10 shows the worst case), parts set aside by ADR-119's S2, whether the replay matches, and every refused attempt of the run by task, attempt number and refusal kind (a dead end on any typed refusal shows; failed samples included); the number of word-for-word doubles among the fold features of the reconciled combinations (ADR-140's stated limit: a sentence both readings gave stands twice) and which blocks the labellers marked FOLDONLY:DOUBLE; samples with more than 8 targets as run (for the ADR-134 decision); for each relay reading, whether it leaves the operating steps out altogether; on D10 the sub-parts per reading and the alignment pairs between the two readings' top-level parts.

## Known gap

The development half has no pure process idea, so "steps stand as parts on a method idea" is not tested by this batch.

## Record values for the batch (for the card)

- Code: main after the merge of claude/v11-typed-stack (ADR-139 and ADR-140) and the follow-up commit.
- Verdict rules: call-confirmed-v2, combination-statement-v1, existence-only-mechanism-v1, general-note-new-only-v2, link-differences-to-combination-v1, set-aside-features-v1, stated-unknown-limits-v2, structural-scope-v2, typed-decomposition-v1. Answer recovery: decomposition-unreadable-retry-v1, duplicate-keys-identical-v1. Decomposition scope part-scope-v3, disagreement scope scoped-v1, maximum targets 8, stop after decomposition with the probe's full-run cap 75, no cap rule.
- Caps: 15 calls and 0.60 USD a sample; 90 calls and 4.00 USD for the batch; ledger ceiling 640 (543 used). Normal price only; deadline 3600 s a sample; one submission per sample record.
- Ideas: the relay draft (input sha256 11b868656c397f8aa84da62ce6a36c00c4b935d9f663c939fb3eba2b7541f366, as in the last batch) x5; yardstick ideas/D07.md (e31d6c6b3e7a10fead15f417ed6ec3ac78670c142492c2c1e41abd1a17807421), ideas/D02.md (67975d87d6015ec4f4d5cc7c4215a3718f78436fe9044d1725813a4dc4637fbc), ideas/D05.md (462f43baf10cb28d6213d4a3f99a1345b2b6f977253b07158da284b5b4275b4a), ideas/D10.md (6f9e463ba56d289c23cd64dbbe69fa2ba43324913ec0bb4507f5058d5007cb59).
