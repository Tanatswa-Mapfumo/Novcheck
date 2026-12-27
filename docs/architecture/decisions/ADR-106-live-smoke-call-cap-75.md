# ADR-106: per-run call cap of 75 for a marked live smoke run

Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmVUMkkbkNWXu4qQLLgS5Hy1 answered 2026-12-27T15:53:24Z, "Yes, run the relay draft now" ("Per-run limit goes from 60 to 75 calls. Up to 75 calls and 3.50 dollars, 1.40 to 1.80 expected, about 45 minutes. Totals rise to 560 calls and 12 dollars. One source per part. Report free afterwards."). Merged on main from claude/v10-run-cap-plus 68837b1f. Mac review 27 Dec: ec0f7b36 CONFORMING; 68837b1f CONFORMING WITH FINDINGS (src/scripts/tests identical to ec0f7b36; 75 passed; minor stale 'Proposed' comments, fixed here). Earlier status: Proposed (27 Dec 2026, cloud), needed Tanatswa's card because it raises a limit.

## Context

ADR-054 (owner approval 13 Dec 2026 04:01 UTC) caps one live smoke run at 60 model calls: HARD_CALL_CAP in scripts/live_smoke.py, and AlphaSettings.max_model_calls (le=60) with LIVE_SMOKE_MAX_MODEL_CALLS in web/config.py.

A fresh full run on a detailed idea is sized at 45 to 60 calls, from run 15 (34 calls for Phases 1 to 6 and 12 for Phase 7) plus retries and the larger search. At 60, the largest size leaves no room for retries.

## Decision

- HARD_CALL_CAP becomes 75, and so does LIVE_SMOKE_MAX_MODEL_CALLS.
- AlphaSettings.max_model_calls may exceed 60 only on a marked reference-profile live smoke run (new validator bound_live_smoke_calls). Every other run keeps the ceiling of 60 (ORDINARY_MAX_MODEL_CALLS), and the default stays 60.
- The kit's --cap default stays 60 (DEFAULT_CALL_CAP). A run above 60 must name --cap, and its record's maximum_new_calls must cover it.
- Changed wording: the bound_extended_deadline message now reads "capped at 75 model calls". Older notes that cite a 60-call cap (docs/development/full-live-run-estimate-20261213.md, ADR-054) describe the limit as it stood then and are left as written.
- Nothing else changes:
  - the approval record still names maximum_new_calls, which must cover --cap;
  - prior_calls + cap must stay within the record's overall_cap;
  - the per-run --max-spend spend stop is unchanged.

## What the card decides

This change only allows a run of up to 75 calls. The cap for a given run is still the --cap and maximum_new_calls that Tanatswa approves on that run's card.

## Tests

tests/unit/web/test_live_smoke_kit.py:
- 75 is accepted and 76 refused, by the kit and by AlphaSettings;
- 61 is refused unless the run is a marked reference-profile live smoke run;
- the --cap default stays 60;
- an overlay at 75 calls reaches the settings.

## Independent review (27 Dec, cloud)

CONFORMING WITH FINDINGS, all minor. Fixed:
- the --cap default had silently become 75; it is 60 again;
- the changed message and the older documents are now listed here;
- an overlay round-trip test at 75 was added.
