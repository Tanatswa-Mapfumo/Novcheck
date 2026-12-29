# ADR-133: An operating sequence is an element of the device, not a set of targets (core targets, first step)

- Status: **Withdrawn** (29 December 2026). Never merge. Four adversarial review rounds each found a way for the fold to remove a real component or break a true pair. Rounds 1 to 3 were patched, and round 4 found that an unlinked sub-assembly whose labels name a device member (such as a pump motor and a valve actuator) still passes every test. Shape and label tests cannot tell a step from a component, and nothing in today's data marks a step. The ranking cap replaces it: no part leaves the targets by shape; parts beyond 8 become elements by rank, and sequence wording is used only to rank. Positive step evidence (a component, step or attribute kind and the sequence order written by the decomposition) belongs with the element test and is noted for later.
- Previous status: Proposed. Built at 0 paid calls on the build thread's request after run 18 (29 Dec 2026). Tanatswa accepted the hierarchy in the research review (C21) and chose graded depth, provided every part is listed with the depth it received. NOT approved for use or merge: it changes what is judged, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-core-targets`, on `claude/v11-pair-guard` (18b2f382), on `claude/v11-typed-parts`, on main e49170a.
- Uses ADR-125's `verdict_rules`; rule name `core-targets-v1`.
- Date: 29 December 2026.

## Context

The same idea split into 24, 15 and 13 targets on runs 16, 17 and 18. The components were the same 5 every time. On runs 17 and 18 the count moved by 5 to 6 because one reading listed the idea's operating sequence as step parts and the other did not.

- On run 17 the steps had no features, and ADR-119's S1 set them aside.
- On run 18 they had features (3 to 11 each) and formed a combination of their own. S1 cannot set aside a combination left with fewer than 2 members unless another combination holds its text, so all 5 stayed and the run stopped at the finish check (13 targets against 8).

Both labellers' gold for run 18 is 6 targets: the 5 components plus one combination, the device, whose statement is the operating sequence.

## Decision

Rule `core-targets-v1`, named in `verdict_rules`. It is applied to each reading after the structural scope and typed parts, and before alignment.

1. A combination is a **sequence** when all of these hold:
   - every member is a step: a member of this combination only, with at least one feature to carry and no open questions, named by no link of the combination, and every quote of it lies inside the combination's quotes. A step with no features stays a part: folded, it would be checked nowhere. A part's own links name features, never parts, so only combination links can name a step;
   - no candidate of the other reading quotes a step's sentence, unless that candidate is itself a step of a sequence that FOLDS there. The folds of the two readings are settled together: begin with every sequence that could fold, and drop any that does not, until nothing changes. So one reading never folds steps that the other keeps as parts, and true pairs still meet.
2. A sequence folds into the **device** when its reading has exactly one other combination, and that combination:
   - keeps at least two members that are not steps;
   - has a link of its own between two of its members;
   - has every member matched by a DIFFERENT part of the other reading that is not a step there (review round 3). Two parts match when their labels share a plain word (as the ADR-120 amendment takes words: as written, with generic nouns and function words dropped) or one quote holds the other. A partial run of words is not enough here: "the pump opens the valve" and "the pump opens the tank" share one, and name different parts.

   Two more checks that the members really are steps (review round 3):
   - every part of the other reading that is not a step there matches a part this reading keeps (a device member or a part outside the combinations). A component the other reading lists, which this reading has only among the would-be steps, means they are not steps.
   - at least half of the steps name a device member in their labels. Steps tell what the device does.

   Shape alone cannot tell steps from components. The device is the combination with structure whose members both readings list as parts.

   A sentence counts as shared when one quote holds the other, or when a run of words they share covers at least half of the shorter quote.
   - The steps leave the parts and the sequence leaves the combinations.
   - Every feature of every step is carried onto the device, as ADR-128 carries features (feature id `seq:{reading}:{step}:{feature}`). Any feature already carried onto the sequence (ADR-128, ADR-130) moves with it. So a source must show them all before the device is found to exist. This is only stricter for the device.
3. Nothing is dropped.
   - Each step is recorded in `part-scope-v1.json` under `core_elements`, with its reading, id, label, sequence, device and the number of features carried.
   - The reader report lists each one under "Steps kept as elements of the device", followed by the depth each kind of part received: findings judged in full, steps checked as device features, constraints, benefits and context kept with the parts, and items set aside.
   - The rule is named in the report.
4. Otherwise everything stays as it was.

Without the rule every byte is unchanged.

**Why 6 and not 7.** The sequence is how the device works: its statement, not a contribution beside it. Keeping it as a target of its own would judge the same steps twice: once as the sequence, and again through the device's own statement.

**Not in this step: a ranking for graded depth.** Run 16 stays at 28 parts. Its extra parts state mechanisms, so no structural fold reaches them. Choosing which parts get full depth when there are more than 8 is left to the owner; an options note is written separately. A quote-containment fold (a part whose quotes lie inside one other part's) was tried and dropped: it folded the true switch into the timer on runs 17 and 18.

## Effect on saved runs (0 calls; saved alignment call; ids and counts only)

The count is the upper bound before reconciliation: settled pairs, plus unpaired parts, plus each reading's combinations.

| Run | Before | After | Gold pairs settled |
|---|---|---|---|
| 11, 13, 15, 16, 17 | unchanged | unchanged | unchanged |
| 18 | 10 parts, 3 combinations (13) | 5 parts, 2 combinations (7) | 5 of 5 both |

On run 18, B's 5 steps become elements of B's device combination, with 7, 7, 6, 3 and 11 features carried. The reconciliation plan then merges the two readings' device combinations, giving gold's 6.

## Review

One adversarial round (cloud, 29 Dec) found three ways a step could be lost or a true pair broken, all fixed before the first commit, each with a test:

- one reading could fold while the other kept the same steps;
- a step with no features was folded with nothing carried;
- features already carried onto the sequence were dropped.

A second round confirmed those fixes and found that shape alone could pick the device itself as the "sequence". With no link in the device and a link between the steps, components would have folded into the steps. It also found that a partial quote overlap slipped past the cross-reading test. Both are fixed with tests: the device needs a member link and members the other reading lists as parts, and partial overlaps count. A four-words-in-a-row overlap was tried first and dropped, because on run 18 a shared component name in one step's quote blocked the fold.

A third round (NOT CONFORMING) found that a combination of real components with no link, beside a linked device, could pass as a sequence when the other reading paraphrased those components (a battery and a solar panel; a power supply among three steps). It also found two minors on the device check: a quote differing only in a component name passed the partial-overlap test, and one whole-device part of the other reading could stand for every member. All are fixed with tests: the device members need distinct matches by label word or containment; every part of the other reading must match a part this reading keeps; and half the steps must name a device member. Run 18 still folds (4 of its 5 steps name a device member) and runs 11 to 17 are unchanged.

Minors fixed:

- a dead check on parts' own links was removed;
- the depth summary no longer claims "judged in full";
- the set-aside count now counts parts only.

## Risks

- **A step's own links leave with it.** The device keeps its own links, and the step's features stay checked on the device.
- **A real component written as a step of the sequence is folded.** The cross-reading test keeps it when the other reading lists that sentence as a part. If both readings write it only as a step that folds, it is checked only through its features on the device.
- **A typed constraint's record can name the sequence as where it was carried.** After the fold, those features are on the device. The record is not rewritten.
- **When the other reading lists the step-like members as its parts and the device's members too,** the steps are quoted elsewhere and nothing folds (safe side). When neither reading's structure shows which combination is the device, nothing folds.
- **The rule named without part-scope-v3 and the reference profile does nothing,** and the report then says the record could not be read. This is the same pattern as the sibling rules.
- **A component combination that only one reading lists, whose labels name a device member** (say "battery charges the pump"), can still pass as a sequence. Its features stay checked on the device. This was not closed: a positive sign of a step that the model does not write is not available without a schema change.
- **The checks are conservative.** A component that one reading lists and the other leaves out blocks the fold (run 18 with a supply part added to A only folds nothing); so do steps in both readings when one reading's device has no member link. Those cases keep today's count.
- **A reading with two device-like combinations folds nothing.** This is the safe side; the count stays as today.

## Tests

`tests/unit/mcu/test_core_targets.py`:

- A sequence folds into the device and nothing is dropped.
- When nothing folds, the same objects come back.
- With no single device, the sequence is kept.
- A combination link naming a step keeps the sequence.
- A sequence folds only when the other reading folds its own (or has no such steps).
- Steps with no features stay parts.
- Features already on the sequence go to the device.
- Components never fold into a linked step combination.
- A device without a member link folds nothing.
- A partial overlap with a part of the other reading keeps the steps.
- A component combination the other reading paraphrases is kept, and so are steps that name no device member.
- A paraphrased supply among the steps keeps the sequence.
- A quote differing only in a name does not stand for a device member.
- One whole-device part cannot stand for every member.
- A step quoting outside the sequence keeps it.
- An open question keeps it.
- A sentence the other reading makes a part keeps it.
- Both readings fold their own sequences.
- The report lists each element and refuses a malformed row.
- The pipeline refuses the rule without the structural scope.
