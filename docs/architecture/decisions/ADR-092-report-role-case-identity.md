# ADR-092: The report keys a role case by role and target as well as its case_id

- Status: **Proposed**. Needs the owner's card. Branch `claude/report-role-identity` on the card set 38da431a.
- Date: 19 December 2026
- Follows: ADR-091 (found by the same zero-call replay).

## Context

A zero-call replay of run 15 (19 Dec, cloud) carried continuation B's accepted first passes, its rebuttal answers with the ADR-091 retry, and synthetic judge answers through judges, gates and freeze. The report then stopped: `ReportAuthorityError("native field dependency has conflicting content")` (`evidence/graph/report_input.py`, `add`).

Every live first answer of run 15 (17 Dec, the 18 Dec continuation and the 19 Dec continuation) set `case_id` of all six items, for both roles, to the packet's own case ID, `p7case_7f9b9aef…`. The compact display shows that ID in its SCOPE row, and nothing tells the model what an item's `case_id` should be. Phase 7 validators and the store accept the answers: no Phase 7 rule asks `case_id` to be unique, and stored artifacts have their own IDs. The report, however, keyed each role case by `case_id` alone, so 12 role cases had one key with 12 different contents. It was the only collision in the bundle.

## Decision

A role case is one role's record for one target. The report now references it by role, target and case_id:

- `reporting/bundle.py`: `role_path(case)` is `("PROSECUTION" | "DEFENSE", target_id)`. `role_ref(bundle, case)` returns the one ROLE reference with the case's `case_id` and that path. `is_role_ref(ref, case)` also matches its field references (whose paths extend the case's path).
- `report_input.py`: ROLE references carry `path=role_path(case)` and the case's target. The conflict check in `add` is unchanged: two different contents under the same role, target and case_id are still refused.
- The four lookups by `native_id=case.case_id` (`obligations.py`, `uncertainty.py`, `fallback.py` twice) use `role_ref`; `fallback.py`'s obligation match uses `is_role_ref`.

No Phase 7 prompt, validator, guard, store, limit or stored identity changes. First-pass, rebuttal and judge request bodies are unchanged.

## Effect

- Report dependency IDs of ROLE references, and so the bundle digest, change for every report (their path is no longer empty). A report compiled before this change no longer revalidates (`revalidate_report_bundle_in_session`: "report upstream bundle or scope changed"). No live run has compiled a report yet (run 15 is the furthest), so no saved report is affected; test fixtures that pin bundle digests are updated with this change.
- Run 15's saved answers (and both continuations') now pass the report input step.

## Tests

`tests/unit/reporting/test_role_case_identity.py`: the fixture has both roles and each `role_ref` is its case's; every role case sharing one case_id (the live shape) loads, with one distinct reference per role and target; two different contents under one role, target and case_id are refused with "conflicting content"; a reference of the other role or another target does not match.

## Limits

- The model's `case_id` stays meaningless and repeated. The report does not show it as an identity; the reader sees role and target.
- A future step that keys anything else by `case_id` alone would meet the same collision; the replay to the report is the check.
