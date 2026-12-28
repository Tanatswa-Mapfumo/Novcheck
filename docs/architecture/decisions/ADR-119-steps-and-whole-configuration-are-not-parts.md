# ADR-119: Steps and the whole configuration are not parts (selector part-scope-v3)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's request after run 17 stopped. NOT approved: selecting `part-scope-v3` in a run, and merging, need the owner's own card.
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

## Amendment: structural-scope-v2, a part both readings list never leaves both (28 Dec 2026, 21:09 UTC ruling)

The Mac's review found a no-loss gap. S1 looks at one reading at a time, so a featureless candidate inside its combination counts as a step even when it is a real part. If both readings list such a part as a member of their combination, and no link names it, S1 sets it aside in both. The part is then judged only inside the combination. The Mac's counterfactual on run 17: make the switch a member of A's combination with its sentence quoted. The test `test_v1_drops_a_part_both_readings_list_from_both` shows the drop.

Rule `structural-scope-v2` is named as a research rule in `verdict_rules` and passed to the understanding step. v1 stays selectable and the default is byte-identical.

1. The scope is applied, then its outcome is checked. Suppose S1 set aside, as steps, a reading-A candidate and a reading-B candidate that share text: one excerpt holds or lies inside the other's, or the two quote a common sentence. Then the A candidate is kept as a part (a member of its combination) and the scope is applied again. This repeats until no such pair has left both readings. Kept candidates only grow, so it ends. The check is on the outcome, so a chain is caught too: for example, a kept step that gives a combination back its second member, which then holds the other reading's steps (review F1). Reading B's step usually still folds, so the part is counted once. If B's step combination has nothing to hold it, B keeps its steps too, and the part is counted in both readings. That is the safe direction (review F3).
2. A step that only one reading lists still folds, even where it shares text with a part of the other reading. That part is already kept.

Why "shares text" and not label words: S1 itself works on quoted text, labels are worded freely, and a wider test only keeps more parts, which is the safe direction. The cost is that two readings that both list a step sequence keep reading A's steps as parts, which means more targets.

What separates a step from a featureless component: neither the candidate kind nor the mechanism does. The candidate model has no kind field. On run 17 all five of A's steps state a mechanism, the supply part (a component) states one too, and the switch states none. The cross-reading check is the only signal the saved data supports.

Replays at 0 calls on runs 11, 13, 15, 16 and 17: each is identical to v1. Run 17 still folds A's five steps and its step combination, because reading B lists no step: A has 6 parts and B has 5, with 7 set-aside records, so the target count stays 7 to 8. Runs 11 to 16 set nothing aside.

The preflight also gains a check: a live run with scoped-v1 must name `stated-unknown-limits-v1` or `-v2`. Under scoped-v1 a stated unknown blocks nothing (ADR-117 V1), so without Rule 4 a part could be called new although a stated unknown concerns it. Runs without scoped-v1 have no such line.

Tests: `tests/unit/mcu/test_structural_scope_v2.py` and a preflight test in `tests/unit/web/test_live_smoke_kit.py`.

Review of the amendment (cloud, adversarial): NOT CONFORMING in its first form, fixed.
- Material F1: a kept step could give a combination back its second member. That combination could then hold the other reading's steps, and a part quoted with a partly overlapping excerpt then left both readings; v1 had no such loss. Fixed by checking the outcome and repeating.
- Material F2: containment missed quotes that only partly overlap. Fixed: a common sentence counts as shared text.
- Minors: "counted once" is not always true (stated above). The report sentence is now conditional. The stated-unknown requirement is enforced only in the kit's preflight, not in the web settings or Phase 7 ports (stated here).
- Second round: NOT CONFORMING, fixed.
  - Material F4: a guarded A candidate could become eligible for S2, so the pair still left both readings. Fixed: an A candidate that S2 sets aside counts as dropped in the check, and a guarded candidate is out of S2 too.
  - Minor F5 fixed: sentences are compared without their closing punctuation.
  - Stated limits:
    - A paraphrased step that shares no sentence with its counterpart is still dropped from both readings, as in v1.
    - An overlap inside one sentence is not seen.
    - An abbreviation that splits a sentence, or a very short shared sentence, can guard unrelated text. That is the safe direction but adds targets.
  - Termination, the default path being byte-identical, and independence from candidate order (144 permutations) were confirmed.
