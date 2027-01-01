# ADR-147: The two readings' whole-idea combinations become one target

- Status: **Proposed, as option (b)** (build thread ruling, 1 January 2027, 23:18 UTC: unparked). It was parked at about 21:50 UTC for the reasons under "Parked" below; option (b) answers them. Built at 0 paid calls on the build thread's ruling of 1 January 2027 (about 21:14 UTC, item T1 of the typed batch's findings). A verdict rule, off by default; without it every request and record is byte-identical.
- Ref: `claude/v11-whole-idea-fold`, on ADR-146's tip `claude/v11-reask-faults` (0316110d).
- Rule name (verdict rule, named by the approval record under `verdict_rules`): `whole-idea-fold-v1`. It needs `typed-decomposition-v1` (ADR-140); the settings, the disagreement scope and the live-smoke kit refuse it alone.
- Date: 1 January 2027.

## Context

Under the typed decomposition each reading gives exactly one whole-idea combination (`whole_idea` set). Both stand for the same idea, but their statements are worded differently, so the reference construction keeps them as two combination targets. In the typed batch of 1 January this happened in 5 of the 6 samples that reached the construction. Targets are parts plus combinations, and the finish check (ADR-113) allows at most 8, so the doubled whole idea costs one target on every idea and, on long ideas, is one of the reasons the finish check refused the split.

## Decision

With `whole-idea-fold-v1`, when each reading has exactly one whole-idea combination among the combinations the construction sees, the construction builds ONE combination from both:

- the first reading's statement and label;
- every member and every link of both, mapped to targets as before (sorted, duplicates removed);
- the carried features of both (duplicates removed, re-validated);
- both readings' source quotes, the first reading's first (duplicates removed);
- an id derived from the rule name, the statement, the members and the links.

Both source combinations lead to it in the combination lineage. The native check that no meaningful combination is lost (`validate_criticism`) accepts the joined combination for either source combination only when it holds that combination's members, links, features and quotes, and that combination's statement lies inside one of its quotes; so nothing of either reading is lost, and a fold that drops anything is refused. The structure review is checked the same way. A fold that would give an id equal to another combination's is an internal fault and is never re-asked.

The whole-idea ids are those of the combinations that stand in each folded reading (the typed fold's rows of kind WHOLE_IDEA at depth 1), not the ids in the model's answer: when the typed fold joins the whole idea with an earlier combination on the same members, the one that stands keeps the earlier id (separate review, finding 1).

Nothing is folded when the rule is not named, when either reading has no whole-idea combination or more than one, or for any other combination (a combination with the same members that is not a whole-idea combination stays separate). In those cases the code paths and calls are the same as without the rule.

## Measure (0 calls, on the typed batch's pack)

The construction was rebuilt from each sample's saved inventory, plan and whole-idea ids, with the rule off and on (targets = parts + combinations):

| Sample | Off | On |
|---|---|---|
| 02 | 8 | 7 |
| 06 | 7 | 7 (one whole-idea combination already) |
| 07 | 9 | 8 |
| 08 | 7 | 6 |
| 09 | 11 | 10 |
| 10 | 8 | 7 |

With the rule off, the rebuilt construction equals the saved one in 5 of 6; sample 10 differs only in the order of its output, which is the known hash-seed order noise of the construction on main (the same difference appears on main itself with other seeds; ADR-160 fixes it). The counts are stable.

The rule alone does not bring the two longest samples under the limit of 8 (9 to 8 fits; 11 to 10 does not).

## Consequences

- One target fewer for the same idea in most typed runs, and a single whole-idea verdict instead of two that can disagree.
- Limit (separate review, finding 2): the rule changes the construction and the lost-combination check only. The disagreement step (`derive_reconciliation_result`) still compares the two readings' original combinations, so when both whole ideas cover the same members but give different links, a combination disagreement is still recorded and can still hold those members back. The rule does not hide a real difference between the readings; whether the disagreement step should see the joined combination is a separate decision.
- Limit (finding 3): like `typed-decomposition-v1`, the rule's dependency is refused by the settings, the disagreement scope and the kit, not by the adjudication port's own pair checks; with a decomposition scope other than part-scope-v3 the rule is named but has no effect, as for the typed decomposition itself.
- The joined combination carries the first reading's wording; the second reading's statement survives as a quote, not as a statement.
- It touches the verdict path (the construction and the lost-combination check), so it needs both reviews and Tanatswa's card, and a paid batch before it is adopted.

## Parked

Checked before building further, on the build thread's two questions:

1. Which target a recorded combination disagreement blocks: it holds. Reconciliation keys a combination disagreement by the two readings' mapped member set, and the disagreement scope gives it reach over every graph combination with exactly those members; when both whole ideas map to the same members, the folded combination has that set, so the item blocks the folded target, never nothing and never every target.
2. That no judge or gate reads the union of both readings' links as agreement: it does NOT hold. The folded combination's links are the configuration its comparison profile carries (`build_combination_comparison_profile`), which the evidence mapping, the judges and gate D read. When the two whole ideas map to the same members, a link difference is recorded and blocks the target; but when they map to different members, reconciliation never compares them, and the fold gives one target that asks a source to show every member and link of both readings, with nothing recorded. That makes "exists" harder to reach and leans toward "new".

On the typed batch's pack (Rule 5 on), the two whole ideas map to the same members in 2 samples (links equal in one, 1 against 0 in the other) and to different members in 4 (02, 07, 09, 10); no combination disagreement is recorded in any sample.

Options weighed: recording an item on the folded target whenever the sources' members or links differ is safe, but would hold the whole-idea target in 4 of 5 folded samples, which is worse than today's two decided targets; folding only when members and links are equal is safe but gains nothing on the pack. The rule also rescues no frozen mark: D10 stays above 8 targets, and D02's finish-check refusal is not a mark. The members differ because the readings' parts were not aligned, so the cure is upstream, in the alignment (the next item, T2).

## Option (b), unparked (build thread ruling, 1 January 2027, 23:18 UTC), narrowed by its review

This section supersedes the Decision's "every member and link of both", the Measure table above and the "one target fewer" line under Consequences.

As ruled, the two whole-idea combinations were first folded when their MAPPED member sets (each member mapped to its targets by the plan) were equal, on the ground that a link difference is then recorded as a combination disagreement keyed by that member set and blocks the folded target. The separate review (NOT CONFORMING) showed that under Rule 5 (`combination_links_rule5`, the pack's setting) a link one reading gives and the other does not, or the same direction worded differently, is NOT recorded, so the fold would ask a source for a link one reading never gave, with nothing recorded: the parked risk again.

Narrowed (at risk, pending the build thread): the two are folded only when their mapped member sets AND mapped links (direction and normalised relation) are equal; the folded combination then asks for exactly what each reading gave. Otherwise nothing is folded, byte-equal to the rule off. Validation is checked against the fold the construction actually made (the combination lineage), and a folded combination must hold exactly the members of each source combination.

Measure at 0 calls on the pack (the off path equals the saved construction in 5 of 6; 10's saved construction differs from the replay in both arms alike): NOTHING folds. 08 (D05), the one sample with equal members, has links on one reading and none on the other. The other way the ruling's intent can be met is for the construction itself to record a combination disagreement on the folded members whenever the mapped links differ (not built).

Tests: unequal mapped members are not folded and differing links are not folded (both byte-equal to the rule off); equal members and links fold; a disagreement text on the folded members names the folded combination (the reach only; the recording itself is reconciliation's, unchanged).

## Tests

`tests/unit/mcu/test_whole_idea_fold.py`: off gives two combinations and is byte-identical; on gives one combination holding both; two named ids in one reading or none fold nothing; another combination is never folded; the native check refuses a dropped quote and refuses the joined combination without the fold; the rule needs the typed decomposition in the scope, the kit and the pipeline. The message classification test covers the new internal fault.
