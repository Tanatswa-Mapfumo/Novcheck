# ADR-075: Name the items at fault in the remaining fixed-note re-asks (ranks 6 to 10)

- Status: **Accepted**. Owner cards: cmsg_013vPvbKqECnSwXDG4Wp1FhmD7qu39mSiHcFhhDnVz2Mny answered 2026-12-16T23:44:05Z ("At 4 AM, normal price") and cmsg_013vPvbKqECnSwXDG4Wp1FhmTtypQqeyrVXUMaLeR8JWRE answered 2026-12-17T05:26:46Z ("Done, the file is downloaded"): the Mac reviews the fix file and run 14 uses what passes. Independent Mac review 17 Dec: CONFORMING WITH FINDINGS (minor: DUPLICATE_IDS locator checks raw issues, not post set-aside merge; ruff format on tests/unit/research/test_critique_faults.py:3). 120 tests passed. Merged into main as 72879cc (with ADR-078 excluded). Earlier history: First independent review CHANGES REQUIRED (8 findings), all fixed; second review CHANGES REQUIRED (1 should-fix, 2 nits), fixed; third review CONFORMING. Branch `claude/named-reasks-2` on top of `e3d26e8` (ADR-074, frozen for its decision card). Not approved, not merged. Needs owner acceptance and an independent review.
- Date: 16 December 2026
- Extends: ADR-074 (same pattern, same `fault_text.describe`) to alignment, search-plan critique, family applicability, sufficiency and the copy-from-context review notes. Amends ADR-056 only in the text of a re-ask.
- Development note: [review-named-support-20261216](../../development/review-named-support-20261216.md) (ranks 6 to 10 of the audit).

## Context

After ADR-074 five re-asks still told the model which rule it broke but not where. Live run 6 ended at `align_mcus`: the model mapped a pair the deterministic alignment had already settled, and the fixed note did not say which mapping.

## Decision

1. **Same pattern as ADR-074.** A locator re-runs the rule the check raised, item by item, with the same predicate, and lists " Items at fault: ...; ... ." plus a fixed rule line. Only positions, schema field names, schema enum values and fixed phrases; never model text or a model-authored ID. A locator error leaves the fixed note alone.
2. **Steps.**
   - Rank 6, `align_mcus` (`mcu/alignment_faults.py`, native recovery, reference profile only): `mappings[k]` whose pair is already settled or not in `unresolved_pairs`, and later copies of a repeated pair (the first copy is not named, unless the copies give different feature_pairs: the guard merges them, so every copy is named for removal). The rule line says to remove only those mappings, because the retry guard refuses any newly mapped pair.
   - Rank 7, search-plan critique (`research/critique_faults.py`, all critic versions in the reference profile): checklist categories missing or repeated (enum), the issue count against the cap, `issues[k].explanation` or `.required_correction` lengths, `issues[k]` out of severity order, reserved issue_id prefixes (application constants), unknown `issues[k].query_ids[j]`, and later repeats of an issue ID among the critic's own issues. An unknown mcu_id or evidence_family is not named (the note and the guard pin both), and a clash with an application issue ID is not located; the fixed note stands alone then. `run_step_reask` gains the same optional `detail` pass-through as `run_with_reask`.
   - Rank 8, family applicability (`research/applicability_faults.py`): repeated or foreign `assessments[k]` rows and `mcus[i]` (position in the supplied block) with no row for an evidence family. The exclusion-reason rule is a schema validator; in the reference profile native recovery already names its paths.
   - Rank 9, sufficiency (`intake/sufficiency_faults.py`, native recovery, reference profile only): `source_attributions[k]` repeating the field_path of an earlier entry.
   - Rank 10, structural review copy rules (`reference_critic.review_faults`): which digest field was not copied, `context_binding_reviews[k]` repeated or foreign, construction bindings with no entry, missing or repeated test names (the six fixed names), `structural_tests[k].mcu_ids[j]` unknown or repeated. The ADR-073 support detail is unchanged.
3. **Unchanged.** Prompts, schemas, validators, verdict and fact guards, call caps, time limits, journals and first-attempt requests. Legacy-profile native re-asks are byte-identical.

## Evidence (offline, no paid calls)

- Run 6's saved alignment answer (public fixture `live_smoke_06`): the re-ask names exactly the one mapping of the already settled pair, and the corrected retry is accepted.
- No other saved run has a rejection at ranks 7 to 10 (runs 7 to 11 failed elsewhere, run 12 at the support rule), so these are checked by unit tests with mutations of the fixtures: `test_alignment_faults.py`, `test_critique_faults.py`, `test_applicability_faults.py`, `test_sufficiency_faults.py`, `test_review_copy_faults.py`.

## Known limits

- Critique: an unknown `mcu_id` on a WARNING or MATERIAL issue cannot be repaired, because the note and the retry guard pin it; nothing is named for it and the step ends as before (owner decision if this should change).
- Alignment: when copies differ, every copy is named for removal even if one copy alone holds all the others' feature pairs (keeping that one would also pass the guard); cautious, never wrong.
- Family applicability: an unknown `mcu_id` or a row assessed two ways makes the guard's facts unreadable, so no re-ask happens; the locator only matters for missing rows and identical repeats.

## Consequences

- Only second requests change, and only when a noted rule is broken.
- If rejected: drop the `detail` arguments, the `run_step_reask` pass-through and the new `_native_detail` branches.
