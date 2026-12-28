# ADR-128: A set-aside candidate's features are checked with the combination holding it

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 (18:53 UTC, item g). NOT approved. It needs its own owner card.
- Branch: `claude/v10-research-rules`, one commit after ADR-127 v2.
- Amends: ADR-119 (S1 and S2), the reference reconciliation constructor, the combination comparison profile. Uses ADR-125's `verdict_rules` as its selector.
- Date: 28 December 2026.

## Context

Under part-scope-v3, ADR-119 sets aside a step (S1) or a candidate that restates the other reading's combination (S2) before alignment. Its text stays with the combination that holds it, but its features were dropped with it. On run 17, reading B's whole-device candidate `mcu_arch` (11 features) is set aside under S2 as A's `combo_what_is_new`. Its 11 features then appeared nowhere in what Phase 6 and Phase 7 judge. The ruling: the set-aside candidate's feature concepts must be copied onto the holding combination as limitations that the comparison checks, and listed in the report.

## Decision

Rule `set-aside-features-v1`, named in `verdict_rules` (it needs scoped-v1, which needs part-scope-v3):

1. When the structural scope sets a candidate aside, its features are copied onto the combination named in the record (`held_by_reading`, `held_by_combination`). Each copy gets the id `carried:<reading>:<candidate>:<feature id>`, so copies from two candidates never collide. S1 steps have no features by S1's own test, so in practice this is S2. A holding combination that does not survive the scope is refused rather than losing the features.
2. `MCUCombination` gains `features`. The field is left out of every model-answer schema (checked: the 34 answer schemas are byte-identical). It is left out of the serialized combination when empty, so default graphs, hashes and packets are unchanged. An answer that gives a combination features anyway is refused (decomposition and critic, native and web paths; re-ask note `GRAPH_COMBINATION_FEATURES`).
3. The reference constructor keeps the features on the combination it builds. When two copies merge, equal features are kept once. Two different features under one id are refused, never one silently dropped. The critic-shape check (`validate_criticism`) refuses a reconciliation whose combination lost a carried feature.
4. The combination comparison profile puts the carried concepts into `features`, so `build_proposition` gives each one a `feat:i` FEATURES commitment that Phase 6 maps and Phase 7 judges, exactly like a part's feature.
5. The report has a section "Features of set-aside items, checked with their combination": one line per carried feature, naming the combination, the concept, and the reading and candidate it came from. The rule's sentence names it at the top.

Without the rule, nothing changes.

## Effect (saved runs, 0 calls)

- Runs 11, 13, 15 and 16: the structural scope sets nothing aside, so nothing is carried.
- Run 17: S1 sets aside A's five steps and their combination (no features). S2 sets aside B's `mcu_arch`. Its 11 features go to A's `combo_what_is_new`, which then has 11 `feat:` commitments. The source inventory still builds.

## Risks

- More commitments on one combination. The whole-device combination is held to 11 more features, so it is harder to call "already exists" on a source that shows only some of them. That is the intent: the features are part of what the idea claims.
- The alignment, plan, review and research-planning calls see the carried features in the decompositions, inventory, construction or combinations JSON (rule on only). They are not asked to route them; the constructor copies them. A review that comments on them is read as today.
- Phase 6 and Phase 7 input grows by the carried concepts (about 11 short phrases on run 17).
- The carry relies on ADR-119's holder being right. A wrong S2 match would carry features onto the wrong combination; S2's own guards (exact excerpt equality, one reading only) are unchanged.

## Tests

`tests/unit/mcu/test_set_aside_features.py`:
- without the rule, nothing is carried;
- S2's features land on the holding combination and become `feat:` commitments;
- an empty carry serializes and hashes as before;
- an answer giving combination features is refused, and the schema has no such field;
- the constructor keeps carried features;
- a reconciliation that drops them is refused;
- two merged copies keep both sets;
- the pipeline refuses the carry without the structural scope;
- the report lists each feature and names the rule.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS, nothing material. Default byte identity was checked under every dump option, nested, and through `canonical_hash`; no path lets a model answer give combination features; `MCUCombination(` is built in one place and every later step keeps the field. Minors fixed: merged copies are re-validated (so two different features under one id are refused); the pipeline refuses the carry outside the reference profile; the ADR lists every call that sees the features. Minors left: the serializer makes the serialization-mode JSON schema of a combination open (nothing uses that mode); operator overrides (`mcu/overrides.py`, not called by any run) may set or drop combination features; a candidate id containing ":" would be shown wrongly in the report line (the stored feature is unaffected).
