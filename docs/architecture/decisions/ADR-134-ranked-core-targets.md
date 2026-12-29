# ADR-134: At most N core targets; the rest kept as elements by rank (graded depth)

- Status: **Proposed**. Built at 0 paid calls on the build thread's request (29 Dec 2026), after ADR-133 was withdrawn. Tanatswa accepted the hierarchy in the research review (C21) and chose graded depth, provided every part is listed with the depth it received. NOT approved for use or merge: it changes what is judged, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-rank-cap`, on `claude/v11-pair-guard` (18b2f382), on `claude/v11-typed-parts`, on main e49170a.
- Uses ADR-125's `verdict_rules`; rule name `ranked-core-v1`. Uses the run's own `max_targets` (ADR-113).
- Date: 29 December 2026.

## Context

A fresh decomposition of the same idea can split into more parts than the run can judge in full. Run 18 split into 13 targets against a maximum of 8, so the finish check stopped it (its job: it can only refuse). Run 16 split into 31.

ADR-133 tried to remove the operating steps by their shape. Four adversarial rounds each found a way for it to remove a real component, and nothing in today's data marks a part as a step, so it was withdrawn.

This ADR takes the other road. Nothing is removed by its shape. When there are too many targets, a fixed order decides which ones are judged in full. Every other part is kept as an element and is listed with the depth it received.

## Decision

Rule `ranked-core-v1`, named in `verdict_rules`. It is applied after the alignment call and before the reconciliation plan, on the reference profile with part-scope-v3 only.

1. **The count.** The count is the upper bound the finish check can reach:
   - every settled pair (equivalent, or confirmed by the alignment call), counted once;
   - every unpaired part of either reading;
   - every combination of both readings.

   When the count is within the maximum, nothing changes and the record holds an empty list.
2. **The order.** When the count is over the maximum, the targets are ranked in this order, and the first ones up to the maximum stay core:
   1. combinations;
   2. settled pairs whose parts are not step-like;
   3. unpaired parts that are members of a combination and not step-like;
   4. step-like parts (pairs first, then unpaired);
   5. the rest.

   Inside a tier:
   - combinations by reading (A first), then id;
   - pairs are ordered by how many combination links name their two parts, then by their features;
   - an unpaired part comes first when the other reading has a part whose label shares a plain word with its own (ADR-120 amendment words), then by links, features, reading and id.
3. **Step-like** means every quote of the part is written as a sequence: "step 2" or "step two" anywhere, a numbered or lettered item at the start ("1.", "(2)", "(i)", "(a)", "b)"), or first, then, next, finally, afterwards, thereafter or subsequently where it opens the sentence or a clause (after ".", ";", ":" or ", and"). So "a first valve", "next to the tank" and "the pump then fills" are not step-like. Step-like is only a rank signal: it moves a part later in the order and never removes it. A wrong mark costs depth only above the maximum, and the report shows it.
4. **An open pair never moves a target** (review round 2, the owner thread's choice A). Every target keeps its own place. A weak open partner does not ride in on a true part, and does not drag one beyond the cut. When the cut falls between the two parts of any pair (open, shown as separate, or contained), the element's record names the core part and the relation (`cut_pairs`), and the report lists it under the elements: an open question as "set aside by the cap", any other pair as "shown here only".

   **Principle: the cap changes depth, never a verdict limit, as judged against the same run uncapped at a larger maximum** (the owner thread, 29 Dec; restated after the Mac's review). A capped run may never give a verdict that run would withhold; that would loosen a check and would need the owner's card by itself.

   **Step 2: a run whose cap would cut a tie is refused.** Most verdict limits come after the alignment, from the reconciliation plan and the structural review (run 18: no open alignment pair, six disagreements after reconciliation), and a disagreement between an element and a core part cannot arise once the element is cut. So the cap applies only when no element is tied to a core part (`cut_ties`):
   - no alignment pair of any relation between an element and a core part;
   - no shared quote between an element and a core part of either reading (one excerpt holding the other);
   - no open pair (UNRESOLVED or DISTINCT) with either side, or both, beyond the cut;
   - no element that is a member of, or named in a link of, a combination that stays a target (`COMBINATION_MEMBER`; cutting it would change the members and links reconciliation compares);
   - no element with its own unresolved question (`ELEMENT_QUESTION`; uncapped, the question reaches every output and lowers the run's ceiling);
   - no pair with a side beyond the cut whose links differ (`LINK_DIFFERENCE`; ADR-129 turns that difference into an item);
   - no combination the cap drops whose members are paired with members of a combination in the other reading (`DROPPED_COMBINATION`; uncapped, their links are compared and a difference is an item on the members).

   Because of the member test, a run that goes on never carries an element's features onto a kept combination: every such holder is a tie. The carrying below applies only where the cap is used without the tie test, which no setting allows.

   Otherwise the cap cuts nothing: the readings go on whole, the ties are recorded under `ranked_refusal` in part-scope-v1.json (ids and relations only), and the finish check refuses the run with its own reason, `CAP_WOULD_CUT_A_TIE`, where such a run stops today for too many targets (usually beside `TARGETS_ABOVE_MAXIMUM`). No gate or policy changes.

   Ties the test cannot see are stated as risks below: a reconciliation choice or structural test the model would make because of an element with no pair and no shared quote; and any other item reconciliation would add for an element alone, which lowers the run-wide ceiling. Each route found by a review was closed by adding a refusal, never by letting a refused run go on.

   An earlier version of step 2 limited the core part at Gate A instead (3c9d7039). Review rounds 5 and 6 showed the uncapped graph's limits cannot be rebuilt once reconciliation sees fewer parts (a combination that held the element, a pair between two elements, a merge the model would have made), so the owner thread chose the refusal and that gate code was taken out.
5. **Combinations that lose their members.** A combination left with fewer than two core members is no longer a target, and its place goes to the next part in line. This repeats until nothing changes.
6. **Nothing is lost.**
   - A part beyond the cut is an element. If it has features, its features are carried onto every remaining combination of its reading that held it, as ADR-128 carries features (feature id `rank:{reading}:{part}:{feature}`). A source must then show them before that combination is found to exist. It leaves the combination's members, and so do the combination's links that name it.
   - A part with no features, or one that no remaining combination held, is listed only.
   - A combination beyond the cut is listed only, and the report says that the features carried onto it by earlier rules (set-aside items, constraints) were not checked either. An earlier rule's line in the report that names such a combination says it is beyond the cut.
   - Each element is written to `part-scope-v1.json` under `ranked_elements`, with its reading, id, label, kind, tier, place in the order, the combinations it was carried onto, its feature count, and the pairs the cut fell across (`cut_pairs`, rule 4).
   - The reader report lists every element with its depth under "Parts kept as elements (beyond the maximum of targets)", and names the rule.
7. **The alignment is not asked again.** Pairs between two core parts stay as they were. A core part whose only pairs went with elements is listed as unmatched. No pair is newly settled by the cap.

8. **A reading left with no parts stops the run** with an explicit error, as the finish check would have stopped it, rather than go on with one reading empty.

Without the rule every byte is unchanged.

**How combinations count inside the maximum.** Combinations count as the total of both readings, because the reconciliation plan has not run yet. When it merges two readings' combinations into one, the reconciled count is lower than the maximum, and one place is unused. So the maximum holds by construction, at the cost of sometimes judging one target fewer than it could.

## Effect on saved runs (0 calls; saved alignment answer; ids and counts only)

Gold is the hand-labelled set of true parts (runs 16 to 18).

| Case | Before | After | Gold parts core | Gold pairs settled | Step 2 (tie test) |
|---|---|---|---|---|---|
| run 16 | 31 | 8 | all present (none demoted) | 3, unchanged | refused: 13 ties (open, overlapping, shared-quote, combination member) |
| run 17 | 10 | 8 | 5 of 5 | 3, unchanged | refused: 6 ties (A relay and A timer open against B sensor; a contained pair; shared quotes; a combination member) |
| run 18 | 13 | 8 | 5 of 5 | 5, unchanged | not refused |
| run 18, steps in both readings | 14 | 8 | 5 of 5 | 5 | refused: 22 ties |
| run 18, step features stripped | 13 | 8 | 5 of 5 | 5 | not refused |
| run 18, a supply part in A only / in both | 14 / 15 | 8 | 5 of 5 | 5 | not refused / refused (1 open pair) |
| run 18, a whole-device part in A only / in B only | 14 | 8 | 5 of 5 | 5 | not refused |

The columns Before to Gold pairs settled are the cap's order (frozen at 636eef48); the Step 2 column is whether the run would be refused.

On run 18 the five steps are step-like. Four of them become elements, along with the step combination, which keeps fewer than two core members. One step keeps the eighth place.

## Review

Round 1 (cloud, 29 Dec) was NOT CONFORMING. A fuzz of 4,000 random reading pairs found no cap breach, no lost part, no invalid model and no non-termination, and the order matched this text. Three material findings were fixed, each with a test:

- **M1:** a member with no features was reported as "checked with" its combination, though nothing was carried. It is now listed only.
- **M2:** an earlier rule's line (typed parts, structural scope) could still say "checked with" a combination the cap had cut. Those lines now say it is beyond the cut, and the cut combination's line says its carried features were not checked.
- **M3:** restricting the alignment dropped an open pair between a core part and an element, which quietly took away the core part's open question. Open pairs now keep their two parts on the same side of the cut (rule 4).

Minor findings fixed:

- a reading could be left with no parts (rule 8);
- ordinal and spatial uses of "first" and "next" counted as sequence wording (rule 3);
- the combination tie-break is now stated.

In the scorer, mark 4 now checks every pair the replay treats as settled, and the text says what marks 2 and 3 measure. Writing the fix found one more bug: a group's places were not reserved when it was taken. It was fixed and tested.

Round 2 (cloud, 29 Dec) was NOT CONFORMING. The cap held: a fuzz of 3,000 cases found no breach. But M3's groups had become the main way to demote a true part. A weak partner could ride in on a settled pair's place (F1). A group holding a gold pair could fail to fit (F2). Open pairs could chain settled pairs into a group that never fits (F3). Under the stop rule, the owner thread chose A+, in two steps. Step 1 (this commit) drops the groups for rule 4. It records and reports every pair the cut falls across, including the guard's separate pairs, which were dropped from the display before. It adds "step one" and lettered and roman items to the sequence wording. Step 2 (the verdict limit) follows with its own review.

Round 3 (cloud, 29 Dec, on step 1; material limited to more than N core, a missing report row, a non-step settled pair beyond the cut while a lower tier is core, or an open question dropped without a word) was CONFORMING WITH FINDINGS. A fuzz of 4,000 cases found no violation of any of the four. Minors: the scorer now reports a replay stopped by rule 8 as a failed sample instead of crashing; `cut_pairs` is now named in rule 6. Stated, not changed: the scorer replays at a maximum of 8 (the batch's); mark 4 checks every settled pair, which is stricter than the count; a pair between two elements is not reported; rule 8 stops a run that a lower-ranked part of the empty reading could have saved; "I." and "a)" count as numbering whatever follows.

Step 2, first version (3c9d7039, a Gate A limit on the core part): round 4 CONFORMING WITH FINDINGS. The owner thread then set the principle above. A stricter version (block exactly as uncapped) failed rounds 5 and 6 (NOT CONFORMING: a surviving combination that held the element, pairs between two elements, model merges cannot be rebuilt). Under the stop rule the owner thread chose the refusal; the gate code was removed. Round 7 on the open-pair refusal (material only: a run goes on although an open pair crosses the cut) was CONFORMING WITH FINDINGS, nothing material: every path that turns the cap on also runs the finish check and refuses before research; a pair with both sides beyond the cut is caught; the scorer uses the same function on the same alignment; marks 1 to 5 and the order are unchanged; bytes are unchanged without the rule. Fixed: two tests added (both sides cut; a cap that cuts with nothing crossing). Stated, not changed: a run that would both empty a reading (rule 8) and cut an open pair stops with the rule-8 error, before research either way; the report's open-pair wording from step 1 can no longer appear in a run that goes on; no end-to-end test drives the web assessment into the refusal (the finish check and the pipeline are tested separately).

The Mac's independent review at d2d62c0c was NOT CONFORMING, one material finding (M1): the open-pair refusal does not hold the principle by construction, since the plan and the structural review create most limits after the alignment. Fixed as the Mac proposed: any alignment pair or shared quote between an element and a core part is a tie too (`cut_ties`, reason `CAP_WOULD_CUT_A_TIE`). Its minors: m1, the rule named without part-scope-v3, a maximum or the reference profile, was already refused by the settings and the kit through the scoped rule; both now also refuse it by name, with a test; the Phase 7 ports cannot see the decomposition scope, so they rely on those two. m2, a combination dropped because fewer than two of its members are core stays dropped when a member enters later: stated, by design (the order is frozen; re-entry would only add a combination target, never free a limit). Round 8 (cloud) on the tie test: CONFORMING WITH FINDINGS, one material route: an element cut out of a kept combination changes its members and links (`COMBINATION_MEMBER` added). Round 9 (cloud): NOT CONFORMING, two material routes: a dropped combination whose links reconciliation would compare with the other reading's (`DROPPED_COMBINATION`), and an element's own question (`ELEMENT_QUESTION`); and a minor, a cut pair with link differences (`LINK_DIFFERENCE`). All four only add refusals, under the owner thread's standing permission; they were not reviewed again before the push. Replays: runs 16 and 17 stay refused, run 18 stays not refused, under both orders; the variants are unchanged.

## Risks

- **The tie test is closed route by route.** Under the principle, reconciliation's output depends on every part, so each review round found another route; each was closed by a refusal. A route not yet found would let a capped run lose a limit that the uncapped run has. Moving the cap after reconciliation (limits from the full graph, the cap choosing only which targets are judged) would hold the principle by construction; it is a new order and is not built.

- **A true part ranked beyond the cut** is judged only through the combination that holds it, or is listed only. The report shows it, with its place in the order. The sampling batch measures how often this happens to a gold part (mark 2, "none demoted").
- **Sequence wording is a closed list.** A step written without it ranks like a component. A component written with it ("then a valve opens") ranks after components. Either way it is depth above the maximum, never removal.
- **A link that names an element leaves the combination with it.** The element's features stay checked on the combination; its link is no longer compared.
- **A refused run costs what a sample costs.** A run whose cap would cut a tie stops after decomposition and reconciliation, as it does today without the cap. On saved runs 16 and 17 and two of the run 18 variants this happens (see the effect table); the sampling batch's mark 6 measures how often.
- **Numbered component lists** ("1. The pump fills the tank.") are marked step-like and rank after combination members; "Pump: first stage" counts too (a word after a colon). Real steps written with "when", "after" or "once" are not marked, by choice: when in doubt, do not mark. Either way the cost is depth above the maximum.
- **One place can go unused** when the reconciliation merges two readings' combinations into one.
- **The order is fixed before the samples.** If the order changes after the sampling batch has been seen, a second small batch must confirm it.

## Tests

`tests/unit/mcu/test_ranked_core.py`:

- Within the maximum nothing changes.
- The order is combinations, pairs, members, step-like parts, then the rest.
- Beyond the cut, parts become elements and nothing is lost. A combination with fewer than two core members gives up its place.
- A member beyond the cut is checked on its combination; a linked member ranks first.
- Sequence wording only lowers the rank.
- The records carry rank and depth.
- The report lists each element and refuses a malformed row; a carried member is named with its combination.
- The pipeline needs the structural scope and the record together.
- The rule is a known verdict rule name.
- The restricted alignment keeps pairs between core parts only.
- A member with no features is listed only.
- An open pair never moves a part, and a cut one is reported.
- A shown pair across the cut is still shown.
- A reading left with no parts stops the run.
- Ordinary component wording is not step-like.
- An earlier rule's line says when its combination was cut.
- Step 2: open pairs across the cut are found on either side (and a settled pair is not one); any pair or shared quote between an element and a core part is a tie, and so are an element held by a kept combination, an element's own question, a cut pair with link differences and a dropped combination paired with the other reading's; the pipeline cuts nothing and records the refusal when a tie would be cut, and caps as before when none would; the cap and its two records go together; the kit refuses the rule without part-scope-v3 or a maximum.

`tests/unit/application/test_finish_check.py`: `CAP_WOULD_CUT_A_TIE` stands alone as a refusal.

`tests/unit/test_split_stability_script.py` covers the scorer, which replays this rule on saved samples.
