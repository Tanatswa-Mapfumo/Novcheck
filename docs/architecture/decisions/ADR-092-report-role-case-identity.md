# ADR-092: The report keys a role case by role and target as well as its case_id

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmBxQ8DBqG58pSHFxZcKJQNf answered 2026-12-19T10:29:20Z ("Done, try a third time": after the Mac's review, paid work only from the rebuttals on, up to 20 calls, at most 2 dollars, normal price, up to 90 minutes; then the report is written at no cost; Mac open and plugged in). Merged into main at f664983 (claude/v4-card-but-090; ADR-085, 086, 090 not merged). Independent Mac review 19 Dec of 858713fb: CONFORMING WITH FINDINGS (minor: is_role_ref accepts any non-role-tag path, safe because native_id and target are checked; two identical role-case copies now get a role path; no cross-version digest test or cross-target repeated-argument test). Fixture replay: bundle and JSON digests unchanged against 38da431a. 23 tests passed. Earlier history: Needs the owner's card. Independent review 19 Dec: CONFORMING WITH FINDINGS (cross-target challenge binding, saved-report digests, test wording; fixed). Branch `claude/report-role-identity` on the card set 38da431a.
- Date: 19 December 2026
- Follows: ADR-091 (found by the same zero-call replay).

## Context

A zero-call replay of run 15 (19 Dec, cloud) carried continuation B's accepted first passes, its rebuttal answers with the ADR-091 retry, and synthetic judge answers through judges, gates and freeze. The report then stopped: `ReportAuthorityError("native field dependency has conflicting content")` (`evidence/graph/report_input.py`, `add`).

Every live first answer of run 15 (17 Dec, the 18 Dec continuation and the 19 Dec continuation) set `case_id` of all six items, for both roles, to the packet's own case ID, `p7case_7f9b9aef…`. The compact display shows that ID in its SCOPE row, and nothing tells the model what an item's `case_id` should be. Phase 7 validators and the store accept the answers: no Phase 7 rule asks `case_id` to be unique, and stored artifacts have their own IDs. The report, however, keyed each role case by `case_id` alone, so 12 role cases had one key with 12 different contents. It was the only collision in the bundle.

## Decision

A role case is one role's record for one target. When a case_id is used by more than one role case of the run, the report references each of those cases by role, target and case_id:

- `reporting/bundle.py`: `role_path(case)` is `("PROSECUTION" | "DEFENSE", target_id)`; `role_ref_path(case, repeated)` is that path for a repeated case_id and the empty path otherwise. `role_ref(bundle, case)` returns the one ROLE reference with the case's case_id and target, with either path. `is_role_ref(ref, case)` also matches its field references (whose paths extend the case's path).
- `report_input.py`: ROLE references carry `role_ref_path` and the case's target. The conflict check in `add` is unchanged: two different contents under the same role, target and case_id are still refused.
- The four lookups by `native_id=case.case_id` (`obligations.py`, `uncertainty.py`, `fallback.py` twice) use `role_ref`; `fallback.py`'s obligation match uses `is_role_ref`.
- `obligations.py`: an accepted challenge ID of a judge resolution is bound only to a prosecution case of the resolution's own target (argument IDs are unique only within one case; before, a repeated argument ID on another target could be bound). Review finding, 19 Dec.

No Phase 7 prompt, validator, guard, store, limit or stored identity changes. First-pass, rebuttal and judge request bodies are unchanged.

## Effect

- A run whose role cases all have distinct case_ids gets a byte-identical bundle: every saved report (including the opt-in saved private-alpha archive of `tests/integration/test_private_alpha_saved_report.py`) and every pinned fixture digest still revalidates, unless that run bound an accepted challenge across targets (the obligation fix).
- A run with a repeated case_id (run 15 and both its continuations) now passes the report input step; those role references carry role and target in their path.

## Tests

`tests/unit/reporting/test_role_case_identity.py`: the fixture has both roles with distinct case_ids, each `role_ref` is its case's and keeps the empty path; every role case sharing one case_id (the live shape) loads, with one distinct reference per role and target; two different contents under one role, target and case_id are refused with "conflicting content"; a reference of the other role or another target does not match.

## Limits

- (Closed by the review fixes, 3.) A test now binds an accepted challenge with an argument ID repeated across targets.
- The model's `case_id` stays meaningless and repeated. The report does not show it as an identity; the reader sees role and target.
- A future step that keys anything else by `case_id` alone would meet the same collision; the replay to the report is the check.

## Review fixes (19 Dec, Mac)

1. **`is_role_ref` is exact.** It used to accept any path whose first element was not a role tag. It now accepts only what the report builds: the case's reference (path `()`, or `role_path(case)` for a repeated case_id, the two paths `role_ref` accepts) and the accepted-challenge field reference of a prosecution case (that path, then `"challenges"` and the index of an existing challenge). Every other path is refused (tests: other first elements, a string index, an index past the last challenge, deeper paths, `points`, the other role's tag, another target, a defence case with a field path). The report builds only these forms (`report_input` and `obligations`), and its one caller (`fallback`, the ACCEPTED_CHALLENGE obligation) receives only these, so no report the code builds for real inputs changes.
2. **Cross-version test.** With distinct case_ids, the bundle digest, the bundle and all nine fallback sections are identical between the current code and the pre-ADR-092 code restored in place (empty role path, lookup by case_id alone, obligation match by native_id). The fixture holds an accepted challenge, so the obligation path is covered.
3. **Cross-target test.** Every role case on two targets shares one case_id, and both targets carry the same prosecution argument ID and the same defence point ID. The report keeps four references (role × target) with distinct digests, each matching only its own case; the judge's accepted challenge binds only to its own target's prosecution case (`("PROSECUTION", target, "challenges", 0)`); fallback renders it. This closes the first Limit below.
