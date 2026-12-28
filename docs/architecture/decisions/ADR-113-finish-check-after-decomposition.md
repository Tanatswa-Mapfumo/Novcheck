# ADR-113: A paid run that cannot finish is refused right after decomposition

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmUrREipdqHXiLGHkf29Y9cN, 27 Dec 2026 17:09:20 UTC, "Yes, build both fixes". Merged on Mac main after an independent Mac review of 10e789ca: CONFORMING WITH FINDINGS, all minor (planning-revision term undercounts by one for run 16; report-phase calls not in the floor; tests feed the known count by hand; worker branch has no in-process test; summary does not show the finish-check outcome). Earlier status: Proposed. It was approved for building and merging after review by the owner's card of 27 Dec 2026, 17:09:20 UTC, which chose "Yes, build both fixes" on "Build the fix so only the idea itself is split into parts?". The option read: "Only what the idea is and does becomes a part; the rest stays as context. A run that cannot finish stops after about 10 calls, and you set a limit on parts per run. Merged after review. Nothing paid."
- Branch: `claude/v10-early-stop`, on Mac main 9a856a0. This is the first of the card's two fixes. The decomposition rule (only what the idea is and does becomes a part) is ADR-114, on its own ref on top of this one. The card's "limit on parts per run" is the limit on targets here, meaning parts plus combinations.
- Date: 27 December 2026.

## Context

Run 16 split a 3,965-byte idea into 24 parts and 3 combinations, so 27 targets. It went on for 43 calls, 1.37 USD and 56 minutes before the owner stopped it. It could never have finished in its 75 calls: Phase 6 alone needed 48.

The existing check (`require_budget_feasible`) stops a run only if the calls already KNOWN to be required exceed the calls left. That was 34 against 66. Everything else is an "unknown contingency" and is not counted:
- the planning re-asks;
- Phase 6, at 2 calls for each part and source;
- the rebuttals;
- the judges.

Two other limits were also not checked:
- **Request size.** Every Phase 7 request carries the whole case packet, so its size grows with every target. ADR-068's safe assumed input assumes at most 8 targets.
- **Number of parts.** Nothing limits it.

## Decision

The finish check is new code. It runs right after decomposition, after the existing check and before any research or planning call, on a marked reference-profile live smoke run (`application/execution_budget.py` `finish_check`, called from `web/assessment.py`).

1. **Finish floor.** The run counts what every run that finishes also needs:
   - the known calls;
   - planning re-asks at run 16's rate, 7 per 24 parts rounded up (amended 28 Dec 2026; it was one per four parts, which counted 6 for run 16);
   - Phase 6 at the run's own source limit for every part, 2 × parts × sources;
   - 2 rebuttals;
   - judges at two calls for each of two in three targets (run 15 judged 4 of its 6).

   The run is refused (`FINISH_FLOOR_ABOVE_CALLS_LEFT`) when the floor is above the calls left.
2. **Expected request size.** The run estimates a Phase 7 request at the expected item sizes measured on run 15's first Phase 7 request. The estimate for run 15 itself is 89,564 tokens; the real request was 89,563. The run is refused (`PHASE7_REQUEST_ABOVE_ASSUMED_INPUT`) when this estimate is above the spend stop's `--assumed-input-tokens-per-call`, because the spend stop would then under-price every Phase 7 call.
3. **Owner's maximum of targets.** live_smoke's `--max-targets` defaults to 8, which is one Phase 7 group and the size the cost papers price. It may be 1 to 32. The run is refused (`TARGETS_ABOVE_MAXIMUM`) above it. The approval record names any value other than 8 as `maximum_targets`. A record that names the key must match the run.
4. **Probe.** `--stop-after-decomposition` ends the run once the check passes (`ASSESSMENT_STOPPED_AFTER_DECOMPOSITION`). The record must say `stop_after_decomposition: true`. The probe shows the real part count for the price of Phases 1 to 2.

A refusal reuses the typed failure `ASSESSMENT_BUDGET_INFEASIBLE`. The check is written to `finish-check-v1.json` in the job, whether it passes or not.

The check only ever refuses more. It runs only when the kit sets the maximum, and live_smoke always sets it. The web app, ordinary runs and existing settings are unchanged. No limit is raised.

## Consequences

- An unfinishable run stops after Phases 1 to 2. For run 16 that is after call 9, about 0.80 USD, instead of 43 calls and 1.37 USD.
- The floor is a planning floor, not a proof. A run that finds no source for some parts needs fewer Phase 6 calls than counted, so the check may refuse a run that could have finished. The owner can raise the cap, lower the sources per part, or shorten the idea.
- The size estimate uses expected sizes, not the worst case. A run can still pass and then meet a larger request; the spend stop handles that, as before.

## Verification (0 calls)

- **Unit tests** (`tests/unit/application/test_finish_check.py`): run 16's recorded plan numbers are refused on all three counts (floor 126 against 66 left; 27 targets against 8; 323,624 expected tokens against 270,000). Run 15's numbers pass (floor 31 against 54; 6 targets; 89,564 tokens against 160,000). The estimate matches run 15's real request.
- **Integration** (`tests/integration/test_finish_check_live_smoke.py`): the recorded reference workflow with a maximum of 1 is refused right after decomposition, with no search or planning call. With the probe on, the run ends there without a refusal.
- **Kit** (`tests/unit/web/test_finish_check_kit.py`): the defaults, the overlay, and the record rules.
- Both runs used 1 source per part: run 15 by the owner's 13 Dec choice, and run 16 by its approval record. Run 15 had 12 documents and the 160,000 default assumed input. Run 16 had 36 documents and 270,000.
- **Proof on the saved evidence** (cloud, not committed): run 16's own execution-budget plan and graph are refused on all three counts, and run 15's pass.

## Amendment (27 Dec 2026, on `claude/v10-part-scope`)

Recorded as accepted with ADR-114 (owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmUrREipdqHXiLGHkf29Y9cN, 27 Dec 2026 17:09:20 UTC, "Yes, build both fixes"), after the Mac reviews of the part-scope change; merged on Mac main in the same squashed commit.

The probe had a flaw found while preparing its record: a probe runs with a small cap (for example 15 calls) to bound its spend, so the existing known-calls check and the finish floor, both counted against that small cap, would refuse every probe before it could report. Now:
- `--stop-after-decomposition` needs `--probe-full-run-cap N`, the cap of the full run the probe stands in for (1 to the kit's hard cap). The approval record names it as `probe_full_run_cap`, and a record that names it without the probe, or the probe without it, is refused.
- In a probe the calls left are counted as N minus the calls the probe has used, and the existing known-calls check (`require_budget_feasible`) is not applied, since the finish floor already includes the known calls.
- The probe's own cap and spend ceiling still bound what it can spend.
- The live smoke job summary now shows the finish check's outcome (Mac review minor 5).
Tests: `tests/integration/test_finish_check_live_smoke.py` (a 15-call probe judged against 75 ends as a probe; against a full run too small to finish it is refused with only the floor refusal), `tests/unit/web/test_finish_check_kit.py`.

## Amendment (28 Dec 2026, Mac review minors 1 to 4 of 10e789ca)

On `claude/v10-finish-check-minors`, one commit on main bdb56f8. Refuses at most one call earlier; nothing else changes. Accepted under the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmUrREipdqHXiLGHkf29Y9cN, 27 Dec 2026 17:09:20 UTC, "Yes, build both fixes", after the Mac review of eb82caf8 (CONFORMING WITH FINDINGS, minors only). Correction from that review: "at most one call earlier" holds for 1 to 24 parts; the floor rises by up to 2 calls from 28 parts and up to 3 from 52 parts (checked over 76,032 cases: never lower, no refusal lost). The worker tests for minor 4 guard existing behaviour (they pass on the old code); the re-ask rate tests fail on it.
- Minor 1: planning re-asks are counted at run 16's rate, 7 per 24 parts rounded up, so run 16's own numbers give its 7 (one per four parts gave 6). For 1 to 24 parts this adds at most one call to the floor.
- Minor 2: report calls stay out of the floor, and the docstring says why: a live smoke run allows none (`MAX_REPORT_CALLS` 0) and the report's full fallback needs none, so the least a finishing run spends on its report is 0.
- Minor 3: `tests/unit/application/test_finish_check.py` builds a real plan (graph, partition, pending work with the live path's Phase 3 tail) and checks that the known calls are the planner's own count.
- Minor 4: `tests/unit/web/test_typed_worker_boundary.py` runs the worker in process for a run the finish check refuses and for a probe that ends after decomposition; each leaves only its allowlisted typed failure.
