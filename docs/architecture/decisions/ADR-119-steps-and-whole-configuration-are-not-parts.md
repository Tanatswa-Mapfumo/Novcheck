# ADR-119: Steps and the whole configuration are not parts (selector part-scope-v3)

- Status: **Proposed**. Built at 0 paid calls on the build thread's request after run 17 stopped. NOT approved: selecting `part-scope-v3` in a run, and merging, need the owner's own card.
- Branch: `claude/v10-structural-set-aside`, on ADR-118 (`claude/v10-alignment-mutual-best`, c49ba9af).
- Amends: ADR-118 (a new selector value: everything in part-scope-v2, plus this). ADR-115 (the report adds one list for this selector). ADR-114's part-scope record gains one key for this selector.
- Date: 28 December 2026.

## Context

Run 17 stopped at the finish check: 15 targets against 8. Two kinds of candidate were not parts of the idea:
- Reading A listed each operating step (5) as a candidate with no features, all inside a "steps" combination. B's combination holds the whole steps text.
- Reading B listed the whole arrangement as one candidate. Its one excerpt is exactly the excerpt of reading A's "what is new" combination.

Each formed cross pairs with real parts and counted as a target.

## Decision

Under `part-scope-v3` only, after both decompositions are accepted and before alignment (`mcu/structural_scope.py`, `apply_structural_scope`), two rules run on the idea's own quoted text, never on ids or labels.

1. **S1, a step.** A candidate is a step when all of these hold:
   - it has no features and no open questions;
   - it is a member of exactly one combination;
   - no link of that combination names it;
   - every one of its excerpts lies inside that combination's excerpts.
   Otherwise it stays a part. That includes a step with a feature and a step with text outside its combination.
   - A combination that keeps two or more members simply loses its steps.
   - A combination that would keep fewer than two is set aside too, but only if another combination that is kept, in either reading, holds all of its excerpts. If none does, none of its steps is set aside.
2. **S2, the whole configuration given as a part.** A candidate is set aside when all of these hold:
   - it has no open questions;
   - its excerpts are exactly the excerpts of a kept combination of the other reading;
   - no candidate of the other reading, as answered (a step S1 sets aside included), shares any text with it: none of its excerpts holds, or lies inside, one of this candidate's excerpts. Such a candidate may be its counterpart (reviews M2, R1, R1', R1'');
   - no other candidate of its own reading quotes exactly the same excerpts, and its own reading has no combination with them;
   - no link in its own reading names it;
   - S2 sets aside candidates in at most one reading. If both readings have such candidates, none is set aside, so no chain of combinations can take a part out of both readings (review R1'');
   - all eligible candidates are judged first, and a combination they would leave with fewer than two members keeps every one of them, so the answer's order never decides which part goes (review R2).
3. **Written down and shown.** Every set-aside candidate and combination is written to the job's `part-scope-v1.json` under `structural_set_asides`, with its rule, kind, id, label and the combination whose excerpts hold its text.
   - The report lists each one under "Steps and the whole arrangement, not counted as parts", beside the background list.
   - The list says "none" when it is empty, and "could not be read" on its own when the record is malformed. Under part-scope-v3 an unreadable list never hides another one, in either direction (review M1). Part-scope-v1 and v2 reports are unchanged.
   - Other runs get no new key and no report bytes.
4. **What changes downstream.** Alignment, the reference plan, construction and review see the reduced readings. The model's answers stay recorded unchanged in `mcu_candidates_A/B.json`.

## Evidence (0 calls, saved answers)

- **Run 17:**
  - S1 set aside A's 5 steps and A's steps combination, held by B's combination.
  - S2 set aside B's whole-arrangement candidate, held by A's "what is new" combination.
  - A keeps 6 candidates and 1 combination; B keeps 5 and 1.
  - Under ADR-118 alignment: 10 pairs, of which 6 are UNRESOLVED (5 cross pairs and the tied switch pair); A's supply candidate is unmatched.
- **Run 15:** nothing set aside.
- **Run 16** (answers from before ADR-114): nothing set aside. Two of B's candidates equal A's combinations, but A's candidates share text with them, so S2 keeps them.

## Consequences and remaining risks

- (a) A featureless step carrying a mechanism loses that mechanism as a part. Its text stays in the combination's excerpts, and the report lists it so the reader can object.
- (b) S2 trusts exact excerpt equality. Each S2 set-aside takes that candidate out of the graph as a part: by construction no candidate of the other reading shares its text, so its features are carried by no part, and only the holding combination keeps the text. A real part that quotes exactly the other reading's combination text is lost as a part this way. The report says so on its line, so the reader can object.
- (d) A step is found by raw substring containment, so a featureless candidate quoting a short phrase inside its combination's text counts as a step.
- (e) A run stopped after decomposition never reaches this step; its report would say the list could not be read.
- (c) The plan and review are model calls, so the target count after this change is a projection until a paid run.
- No call, prompt, validator, store or limit change. The finish check (ADR-113) still stops a run above 8 targets.
