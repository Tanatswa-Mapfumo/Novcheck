# ADR-141: the finish check counts every combination's Phase 6 comparisons

- Status: Proposed (cloud, 30 Dec 2026). Stricter only. Merges only on the owner's card, after the typed split batch has run and been scored (build thread, 30 Dec: the frozen ADR-140 marks read the finish check's refusals, so the floor must not change under them).
- Ref: claude/v11-finish-combinations, on claude/v11-typed-stack bd4fefee.

## Context

ADR-113's finish check refuses, right after decomposition, a run whose least number of calls to the freeze is above the calls left. Its Phase 6 term is `2 * parts * sources_per_part` (map_evidence and verify_support for each part at its source limit), with `parts = len(graph.mcus)` (web/assessment.py). But Phase 6 compares every target with its sources: evidence/phase6_pipeline.py adds one target per combination beside the parts, under the same source limit. So the floor leaves out `2 * combinations * sources_per_part` calls, and a run its cap cannot carry can pass the check and stop later, after more spend.

At 0 calls on saved runs: run 15 (5 parts, 1 combination, 1 source) made 12 Phase 6 calls (6 map_evidence, 6 verify_support) against 10 counted, the missing 2 being its combination's. Run 18 (10 parts, 3 combinations, 1 source) counted 20 against 26 due; its floor was 67 against 67 calls left, and with its combinations counted it is 73, which also refuses FINISH_FLOOR_ABOVE_CALLS_LEFT (it was refused anyway for 13 targets). Run 15's other differences (4 search revisions against 2 counted, 3 critics against 1) are contingencies the floor takes at an average rate by design; unchanged here.

## Decision

- `FinishCheck` gains `combination_phase6_calls = 2 * max(0, targets - parts) * sources_per_part` (targets from the plan's partition, which holds every part and every combination), added to `finish_floor`. It is written to finish-check-v1.json as an added key, always, as its last key: 0 when there is no combination (a 0 shows the count was made). Every existing value is unchanged when there is no combination; the one added key is the only difference. No existing key is removed or changes meaning (`phase6_calls` stays the parts' count); `finish_floor` and `refusals` change value as intended, since the floor now holds the combinations.
- The refusal is unchanged: FINISH_FLOOR_ABOVE_CALLS_LEFT, at the same place (right after the split). The record holds the number (`finish_floor`, `combination_phase6_calls`), and the live-smoke job summary shows the added key when recorded. The worker's typed failure still carries the code only (it never carries numbers).
- It applies to every run that reaches the finish check; there is no opt-in, since the looser count has no use. No verdict, gate, partition or report change.
- It agrees with claude/v12-search-patents (d95d3e27), which estimates Phase 6 still to come as `phase6_calls * (parts + combinations) // parts` = `phase6_calls + combination_phase6_calls`.

## Consequences

What it changes for a run: a run that could not have been carried by its cap is now stopped right after the split instead of later, after more spend. A run whose floor was within `2 * combinations * sources` of its calls left, and passed before, is now refused (in the tests, run 15's numbers at 3 sources a part: 57 against 54).

## Review

- Cloud review (30 Dec, at 7ccd363f): CONFORMING WITH FINDINGS, no material. Premise confirmed (every combination is a Phase 6 target under the same source limit, two calls per selected source; `targets - parts` is exactly the combinations, since the partition must equal `graph_target_ids`); stricter only (3,000 random inputs: floor = old + a term never below 0). The count runs high or low only through what the parts' term already assumes (fewer eligible sources than the limit, a failed map, extra versions). Minors fixed: the wording on keys (finish_floor and refusals change value, no key changes meaning); the too-many-targets case is the build thread's (12 parts, no combinations), and the clamp below 0 is covered by the targets=3, parts=5 case.
- The Mac's short read: owed (it changes when a run is refused).

## Tests

tests/unit/application/test_finish_check.py (run 18 refused at 73; no combinations, no change; never a negative count, also on a refusal for too many targets; agrees with the patent ref's estimate; the existing run 15, run 16 and two-part floors raised by their combinations), tests/unit/adjudication/test_live_disagreement_scope.py (floors raised by 2 combinations), tests/unit/web/test_part_scope_kit.py (the summary shows the key only when recorded), tests/unit/application/test_finish_check_scorer_fields.py (the frozen ADR-140 batch scorer reads a saved finish check the same with and without the added key).
- The Mac's read (1 Jan 2027, at 0ef79441): CONFORMING WITH FINDINGS, one minor (D1): "no combination: byte-identical" was not exact, since the record always carries the added key. The build thread's ruling: keep the key always written and correct the wording. Doc only.
