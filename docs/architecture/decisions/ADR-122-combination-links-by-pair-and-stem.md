# ADR-122: Compare combination links by member pair, direction and relation stem (selectable, off by default)

- Status: **Proposed**. Built at 0 paid calls on the build thread's request ("C1"); NOT approved and NOT part of the 28 Dec card. Selecting it needs the owner's own card.
- Branch: `claude/v10-combination-links-stem`, one commit on `claude/v10-run18-stack-v3` (b8ec37ad).
- Amends: reconciliation's combination-links comparison (`mcu/reconciliation.py`, ADR-116's COMBINATION_DISAGREEMENT), only when selected.
- Date: 28 December 2026.

## Context

For each set of resolved members that both readings make a combination of, reconciliation compares the exact sets of (subject, normalized relation, object) links. Any difference adds a "combination directed interpretations disagree" item, which makes the decomposition MATERIAL_DISAGREEMENT. Two readings rarely word the same steps alike.

## Decision

1. **Selector.** `combination_links` is `exact-v1` (default, unchanged) or `stem-v1`. Settings allow `stem-v1` only with `decomposition_scope` `part-scope-v3`; the live-smoke kit takes `--combination-links`, and the approval record must name `combination_links: "stem-v1"` (absent means exact-v1). run-settings.json names it.
2. **stem-v1**, per member set that both readings make a combination of. Each combination's links become (subject, object, key); the key is the relation's stem when the relation is exactly one word of a fixed vocabulary (`RELATION_STEMS`: activates, controls, switches, powers, feeds, measures, signals, stops, resets, holds, contains, in their listed forms; verbs that can name a different behaviour, such as latches, detects, restarts, drives and cuts, are left out), ignoring only "to", "into", "the", "a" and "an"; any other relation (a particle, an object, a negation, a noun phrase) keys on its exact normalized text. The readings agree only when their sets of keyed link sets are equal, exactly as exact-v1 compares the raw ones. So direction, every link, every combination and every unknown verb still count; only a known verb's wording is forgiven. One exception: a reading that gives no links at all for that member set never disagrees (the other reading's links stand).
3. The disagreement text, the graph, ADR-117's COMBINATION reach and everything else are unchanged.

## Consequences

- 0-call replay on every saved live reconciliation with both decompositions (runs 11, 13, 15, 16, 17): **0 combination-link disagreements under either rule**; the readings' combinations never shared a member set with links on both sides. So this rule frees nothing on any saved run; it only matters if a future run gives both readings the same combination with links worded differently.
- Loosens a check, so it needs the owner's card like V1 and V2.
- Risks: (a) a fixed English vocabulary maps different verbs to one stem (for example triggers and starts to activates); a difference between such verbs is forgiven. (b) Passive wording ("is powered by") keeps its subject and object, so it reads as the opposite direction of an active reading and disagrees (the safe side). (c) A reading with no links for a member set never disagrees, so the other reading's links stand unchallenged; they are not merged into the graph.

## Review

Cloud adversarial review of the first version: NOT CONFORMING (direction and stem checked apart, extra links on a linked pair, negation lost, combinations of one member set merged, unknown verbs as wildcards). Rebuilt (keyed sets compared whole, combinations kept apart). Second round: NOT CONFORMING ("switches on"/"switches off", "receives power from", "fails to trigger" took a stem). Rebuilt again: only a relation that is exactly one vocabulary word takes a stem. Every counterexample of both rounds is a test. Third round: CONFORMING WITH FINDINGS; the verb groups it named as not true synonyms were split out of the vocabulary.

## Tests

`tests/unit/mcu/test_combination_links_stem.py`; `tests/unit/web/test_decomposition_reask_all.py::test_the_counted_disagreement_opening_is_the_reconciliation_text` (stem-v1 cases); `tests/unit/web/test_part_scope_kit.py::test_stem_compared_combination_links_are_named_and_need_part_scope_v3`.
