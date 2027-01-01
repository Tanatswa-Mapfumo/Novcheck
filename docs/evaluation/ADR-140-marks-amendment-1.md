# ADR-140 typed decomposition batch: pass marks, amendment 1

Status: drafted by the cloud at 0 calls on 1 January 2027 and accepted by the build thread (marks 12 and 12m; mark 3's D10 clause as 3L). It is frozen when the build thread names this page's blob and the scorer's blob in one record, before any sample of the next batch exists. It applies to the NEXT batch only.

The frozen page (`docs/evaluation/ADR-140-marks.md`) stays as it is, and so do its results for the batch of 1 January. If a mark here or the scorer changes after a sample of the next batch is seen, a further batch must confirm the change.

## Why

The batch of 1 January failed mark 12 on one reading pair only: both labellers marked one D05 part WHOLE. That part states the idea's core mechanism in one sentence; it does not restate the idea's framing. Mark 12 as frozen cannot tell these apart. A part that is the idea again is a fault of the decomposition; for a one-mechanism idea, the mechanism may be the idea's one fair part. So the mark is split.

The same batch failed mark 3 on its D10 clause (8 or fewer targets as run, no refusal). D10's gold has 11 parts, so the clause cannot pass while the limit is 8 targets; the limit for long ideas is the owner's decision. The clause is therefore reported, not a mark, until a long-idea path exists.

## What changes

**Mark 3, narrowed.** The clause "D10: 8 or fewer targets as run and no refusal" is taken out of the mark. The rest of mark 3 is unchanged.

**3L (reported, not a mark), new.** The clause above, printed per D10 sample as held or not held, with its targets and refusals.

**Mark 12 (hard), replaced.** No reading of any complete sample has a top-level part labelled FRAMING or PARTLIST.
- FRAMING: the part restates the idea's framing (what the idea is for, who it is for, or the problem it answers) with no mechanism of its own.
- PARTLIST: the part lists the idea's other parts, or most of them, as one part.

**12m (reported, not a mark), new.** Every top-level part labelled CORE (a part whose one sentence carries the idea's core mechanism), per sample and reading, under each label file.

**Labels.** WHOLE is retired; the scorer refuses a file that still uses it. A labeller writes FRAMING, PARTLIST or CORE instead, alone or joined to a gold id with "+" (for example "P1+CORE"); the gold id then counts for every other mark as before. Tags on sub-parts, attached steps and operation sentences are not counted.
- Mark 12 passes only if it passes under both files.
- Where the two files differ on FRAMING, PARTLIST or CORE, a third reader, blind to both files and to the scores, labels those items only, into its own file (`--third`). Its tags stand for marks 12 and 12m, and the output names the file.

**Scorer (one commit with this page).** `scripts/typed_batch_score.py`:
- reads the tags and the third reader's file, and prints 12m and 3L;
- with `review-failed-parts-v1` selected in a sample's run settings (ADR-148), reads the saved structural review as ADR-148's native view (the scorer of 1 January would refuse that file);
- changes nothing else. On the batch of 1 January's pack with WHOLE relabelled FRAMING, its output differs from the frozen scorer's only in the lines of marks 3 and 12 and the new 3L and 12m lines.

## Unchanged

Marks 1, 2, 3b, 4 to 11 and 6b, the scoring rules and the record values stay as frozen. The process is the same: the same nine samples, two blind labellers each into its own file with hashes exchanged before either file is seen, and the third reader above for the tags of marks 12 and 12m only.

## Tests

`tests/unit/test_typed_batch_score_amendment_1.py`: mark 3 without the D10 clause and 3L printed; FRAMING and PARTLIST (alone or with a gold id) fail mark 12 and CORE does not; a tag keeps its gold id for the other marks; tags on sub-parts are not counted; the third reader's tags stand; WHOLE is refused and still fails on the strict side; the review is read as ADR-148's view only when that rule is selected. The frozen scorer's tests pass unchanged.
