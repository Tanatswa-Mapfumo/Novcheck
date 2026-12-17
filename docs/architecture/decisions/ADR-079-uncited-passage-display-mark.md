# ADR-079: The compact display marks a passage no verifier cited NOT CITABLE

- Status: **Accepted**. Owner cards: cmsg_013vPvbKqECnSwXDG4Wp1FhmD7qu39mSiHcFhhDnVz2Mny answered 2026-12-16T23:44:05Z ("At 4 AM, normal price") and cmsg_013vPvbKqECnSwXDG4Wp1FhmTtypQqeyrVXUMaLeR8JWRE answered 2026-12-17T05:26:46Z ("Done, the file is downloaded"): the Mac reviews the fix file and run 14 uses what passes. Independent Mac review 17 Dec: CONFORMING WITH FINDINGS (minor: the mark is global across comparisons; a passage metadata 'citable' key would override it). Run 11's packet renders byte-identically at 2de53ec and with the change (packet 4b5e4a26...9c01, prosecution 2f6989d2...2a1e, defence 011888167e...5476); reviewer's view: keep compact-role-display-v1. 381 tests passed. Merged into main as 72879cc (with ADR-078 excluded). Earlier history: Independent review: CONFORMING after one fix round (version argument narrowed). Branch `claude/display-uncited-mark`. Not merged. Needs the owner's card, with ADR-076.
- Date: 17 December 2026
- Follows: ADR-076 (an uncited verification no longer ends Phase 6).

## Context

Since ADR-076, a comparison whose verifier cited nothing reaches Phase 7. Its bundle passage, which only the mapper examined, still appears verbatim in the compact display (PASSAGES). Nothing tells the role that it must not be cited. A role that cites it is rejected by `roles.py:322`, "Role passage ID is absent from its packet comparison". The v5 citations rule lists that message. The named batch re-ask then fires and costs one call. If the model repeats the citation, the run ends. The cloud sweep of 16 Dec showed the re-ask firing and recovering.

## Decision

`compact_display.py` shows a passage that no comparison cites with `"citable":"NOT CITABLE"` first on its metadata line. That is the mark the ledger rows already carry, and the v5 citations rule already says "Rows marked NOT CITABLE are never cited". There is no change to the legend, any prompt, any validator, the guard, limits or stored identities.

## Version

The display keeps the name `compact-role-display-v1`. The owner may choose `compact-role-display-v2` instead. That would mean a new method-set entry and a new paid probe.

AGENTS.md requires versioning when a change would reinterpret persisted data. ADR-008 asks for a separate versioned decision for incompatible artifact shapes. The argument for keeping v1:
- The mark appears only on a shown bundle passage that no comparison's verifier cites.
- Every Phase 7 packet a live run has produced is unchanged. That is only run 11's packet: runs 1 to 10 and 12 never reached Phase 7, and run 13 ended in Phase 6.
- Run 11's packet renders byte-identically. On 17 Dec, the display digest stayed 2c85266c…, and prosecution request 2f6989d2…2a1e and defence request 01188816…5476 reproduced through `scripts/final_stage_probe.py --render`. So probe-03's evidence still stands.
- `display_digest` is not stored or rechecked outside the renderer. The version is bound only as the projection and method-set name.

What is not true: that no older packet could ever hold such a passage. A verifier may cite only an expansion (context) passage (`integrity.py:218`, `phase6_pipeline.py:598-614`). Its comparison then shows an uncited bundle passage, and code from before this ADR would render it without the mark. No live run produced that shape. Synthetic test fixtures are covered by the existing display tests.

## Known limits

- Inline `context_passages` that the verifier did not cite are not marked. They appear inside the comparison row, not in PASSAGES. The role validator already rejects citing them.
- The mark is global. A passage cited by one comparison is unmarked everywhere, while the validator allows it only in a record that cites that comparison. The v5 citations rule states this: "cited passages … of a comparison the same record cites".

## Consequences

- A rule-following role no longer cites the passage. If one does, the existing rule rejects it and the named re-ask says so.
- Tests:
  - `tests/unit/adjudication/test_compact_display.py::test_adr079_*` pins run 11's digest and checks the mark on an uncited comparison. It also checks that every unmarked passage is cited by some comparison in the edited view. The mark test fails without the change.
  - Reference end-to-end sweeps with uncited verifications: see the bundle REPORT.
