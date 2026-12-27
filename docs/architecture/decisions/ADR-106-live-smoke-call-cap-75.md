# ADR-106: per-run call cap of 75 for a marked live smoke run

Status: Proposed (27 Dec 2026, cloud). NEEDS TANATSWA'S CARD: this raises a limit.

## Context

ADR-054 (owner approval 13 Dec 2026 04:01 UTC) caps one live smoke run at 60 model calls: HARD_CALL_CAP in scripts/live_smoke.py, and AlphaSettings.max_model_calls (le=60) with LIVE_SMOKE_MAX_MODEL_CALLS in web/config.py.

A fresh full run on a detailed idea is sized at 45 to 60 calls, from run 15 (34 calls for Phases 1 to 6 and 12 for Phase 7) plus retries and the larger search. At 60, the largest size leaves no room for retries.

## Decision

- HARD_CALL_CAP becomes 75, and so does LIVE_SMOKE_MAX_MODEL_CALLS.
- AlphaSettings.max_model_calls may exceed 60 only on a marked reference-profile live smoke run (new validator bound_live_smoke_calls). Every other run keeps the ceiling of 60 (ORDINARY_MAX_MODEL_CALLS), and the default stays 60.
- Nothing else changes:
  - the approval record still names maximum_new_calls, which must cover --cap;
  - prior_calls + cap must stay within the record's overall_cap;
  - the per-run --max-spend spend stop is unchanged.

## What the card decides

This change only allows a run of up to 75 calls. The cap for a given run is still the --cap and maximum_new_calls that Tanatswa approves on that run's card.

## Tests

tests/unit/web/test_live_smoke_kit.py:
- 75 is accepted and 76 refused, by the kit and by AlphaSettings;
- 61 is refused unless the run is a marked reference-profile live smoke run.
