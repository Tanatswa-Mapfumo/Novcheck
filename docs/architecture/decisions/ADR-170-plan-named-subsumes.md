# ADR-170: Name confirmed containment pairs to the plan in one re-ask

Status: Proposed (research rule `plan-named-subsumes-v1`, off by default; built at risk on the build thread's ruling of 2 January 2027, 01:02 UTC). Needs `call-confirmed-v2`. Reference profile with part-scope-v3 only.

## Context

In the typed batch of 1 January, one repeated sample came to 8 targets where one part, given by both readings, stood as two targets: the alignment call paired them one to one and found one contained in the other (RIGHT_SUBSUMES_LEFT), but the plan left each in a group of its own reading. ADR-120 settles such a pair for the disagreement scope, yet the plan's grouping, which makes the targets, never sees that finding. On run 17, all five gold-true pairs were settled as RIGHT_SUBSUMES_LEFT, not EQUIVALENT, so a rule that reads only EQUIVALENT pairs would miss them.

OVERLAPPING pairs are kept apart on purpose (ADR-120), and a part that holds another part (run 17's power part, which the other reading carries inside another part) must never be folded.

## Decision

With the rule selected, once the reference plan is accepted and constructed, the code names to the plan, in ONE plan re-ask, each pair that:

- the alignment call confirmed one to one (ADR-120's confirmation note);
- is LEFT_SUBSUMES_RIGHT or RIGHT_SUBSUMES_LEFT (never OVERLAPPING, EQUIVALENT or any other relation);
- has no other EQUIVALENT, SUBSUMES, OVERLAPPING or UNRESOLVED pair on either part (so a part that holds another part, shares with one, or is unsettled against one, is never named; DISTINCT and SEPARATE_PARTS_SHARED_TEXT pairs are settled and do not keep a part out; on the measured data this names the same 2 pairs as without OVERLAPPING);
- has each part's candidate REPRESENTED in exactly one group, the two groups different, each holding only its own reading's references, and neither group in another named pair.

At most 8 pairs are named. A pair is named by the inventory reference ids (made by the code), the part and group ids in their shown form only (`^[a-z][a-z0-9_]{0,47}$`, else "(id not shown)", as ADR-146's W-F2), the relation and the two groups. The first plan itself is shown only as the untrusted block `accepted_plan`. No pair to name: no call, no record, and everything is as with the rule off.

The re-ask is the plan task with its own answer version (`mcu-reference-plan-pairs-v1`): the first plan is shown as an untrusted block, and the plan returns the whole plan again plus one decision per named pair: ONE_GROUP (reason SAME_PART_ONE_READING_MORE_DETAILED) or KEPT_APART (DIFFERENT_ROLE_IN_THE_IDEA, ONE_HOLDS_A_FURTHER_PART or SUPPORT_NAMES_DIFFERENT_THINGS). The code never merges anything.

The second plan is accepted only if:
- it gives exactly one decision per named pair, with a reason of that decision's list;
- each ONE_GROUP pair's two candidates resolve to one of the pair's two groups, and the other group is gone;
- the groups and resolutions keep their order (the order of the targets), the removed group left out;
- once each removed group id is read as the kept one, every other group, every resolution (the two named candidates' reason text aside), every feature, edge and material route, every context binding and attachment, and the disagreement texts are unchanged. So nothing routed to either group is lost;
- the joined group's label and materials come only from the two groups and keep every material field either had;
- the constructor accepts it, as any plan.

Otherwise the first plan stands. A provider failure on the re-ask (budget, credential reflection, time limit, transport) ends the step as on every step, after the record is written with outcome PROVIDER_FAILURE and the pairs named; only an answer that cannot be read, or one refused by these checks, leaves the first plan standing. If the first plan step itself fails, or the step ends on the re-ask, the first proposals (and, after the re-ask, the first construction) keep their artifacts as with the rule off. The outcome is recorded in `mcu_reconciliation_plan_pairs_v1.json`: the pairs named, ACCEPTED, ANSWER_REFUSED (with a fixed reason), ANSWER_UNREADABLE or PROVIDER_FAILURE, the decisions, and for each joined group the material bindings of the two groups that it does not carry (`not_carried`). When a second plan is accepted, the first is kept as `mcu_reconciliation_plan_v1.before-pairs.json` and the second is the plan of record. The structural review then reviews the plan of record as today.

## Measure at 0 calls (gold runs 15 to 17, alignment replayed from the saved call under call-confirmed-v2 with the saved plan; the pack of 1 January, saved alignment and plan)

- Named: 2 pairs in 9 runs, both the same part by gold. Run 17: one gold part given by both readings (RIGHT_SUBSUMES_LEFT). The pack's sample 02 (a repeated sample): one part given by both readings (RIGHT_SUBSUMES_LEFT), the same gold part under both label files.
- Not named because the plan had already grouped them: 13 confirmed SUBSUMES pairs (2 in run 17; in the pack 1 each in samples 06 and 07, 2 each in 08 and 09, and 5 in sample 10), every one already in one group.
- Run 17's one-to-many pair (a part carried inside another reading's part): never named.
- Confirmed OVERLAPPING pairs in two groups: 1 (sample 09), never named.
- Runs 15 and 16: nothing named.

So on this data the rule can take at most one target off in two runs, and only by the plan's own answer.

## Limits

- ONE re-ask is one request to the plan, asked once; the web runner's own schema and grounding recovery applies to it as to every step, so it can spend up to 3 calls (typically 1). A refused or unreadable answer costs those calls and changes nothing. Its recovery rows carry the plan task's name; the pairs record tells the two plan requests apart.
- The PROVIDER_FAILURE record is written only when the failure comes as a failed call (a failure status the runner reports); an exception raised by the provider itself (or a cancellation by the run's deadline) ends the step with no pairs record (the Mac's read L-F3).
- The second plan is checked against the first exactly; an answer that joins the pair correctly but also rewords another resolution's reason is refused, and the first plan stands.
- A joined group keeps one material per field (the constructor allows one), taken from either group; the other reading's wording for that field stays in the record (`not_carried` in the pairs record, the first plan kept as `before-pairs`, and both decompositions), not in the target. The report does not show it: showing it as ADR-118 shows paired parts' wording would touch the report, so it is left for later (the Mac's read A10-F2). Every feature, edge and material route of both parts reaches the joined group.
- The pair's confirmation is the alignment call's; the rule adds no judgment of its own beyond the one-to-one and single-reading tests.
- A pair whose part ids are not in shown form is still named, by its reference ids, with "(id not shown)" in place of the part id.

## Tests

`tests/unit/mcu/test_plan_pairs.py`: which pairs are named (both directions; never OVERLAPPING, unconfirmed, EQUIVALENT, one-to-many, already grouped or mixed groups); a ONE_GROUP answer joins the two parts and KEPT_APART keeps the plan; each refusal (missing or doubled decision, a reason of the other decision, ONE_GROUP still in two groups, KEPT_APART that joins anyway, a change to another group or resolution, a joined group's foreign label or lost field, a new disagreement text); the step off (no call), on with nothing to name (no call, same artifacts), on with a ONE_GROUP answer (one extra call, the record, the plan of record), on with a refused answer (the first plan stands, recorded); the rule known everywhere and refused without call-confirmed-v2; after the separate review: a provider failure on the re-ask ends the step, an unreadable answer is recorded and changes nothing, group ids shown in shown form only, a reordered plan refused, a part with an OVERLAPPING sibling not named, and a first plan refused for good keeps its artifact with the rule on; after the Mac's read A10: a provider failure writes the record (PROVIDER_FAILURE, the pairs named), a part with an UNRESOLVED pair is not named while DISTINCT and SEPARATE_PARTS_SHARED_TEXT pairs do not keep it out, and a joined group's `not_carried` equals the two groups' bindings it lost (none for KEPT_APART).
