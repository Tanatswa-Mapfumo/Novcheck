# ADR-056: One guarded, fixed-note retry for every reference-path model step

- Status: DRAFT. Needs an independent review before any paid run uses it.
- Date: 13 December 2026
- Owner approval (card terms, 2026-12-13T04:35Z): "Each model step on this path gets one retry with the error named, counted against the call limit and logged. The checks stay unchanged, and a retry can never change a verdict or finding."
- Inputs: `docs/development/shared-model-step-retry-design-20261213.md` (design), `docs/development/reference-path-model-steps-audit-20261213.md` (audit), ADR-053, ADR-055.
- Scope: execution profile `private-alpha-reference-batch-v1` only. Every legacy profile keeps byte-identical requests and its old behaviour (tested per step).

## Decision

### Mechanism

- `run_with_reask` moved unchanged to `runtime/semantic/reask.py`. `mcu/reference_reask.run_with_reask` keeps ADR-053's defaults and delegates, so ADR-053 and ADR-055 request bytes are identical. New opt-in parameters: an exact error-type set (`type(error) in error_types`, never `isinstance`), plain-runner schema re-ask, an always-on guard, and a message-bearing observer.
- `run_step_reask` (policy `alpha-step-reask-v1`, rejected label `step_rejected_proposal`) is the shared entry point. Per call: at most 2 attempts; the original instruction is unchanged and the fixed note is appended in ADR-053's feedback form; the rejected proposal is only an untrusted context block; raw exception text never enters the instruction.
- A rejection is re-asked only if its exact message is a key of the step's notes table. Unknown, runtime-built and subclassed errors, provider failures, budget denials, deadlines and cancellation are terminal. A pydantic error qualifies only through `native_value_error` (one `value_error` whose cause is exactly `ValueError`).
- **Schema rejection** (`SemanticOutputValidationError`, `INVALID`) on a plain runner is now re-asked inside the same 2 calls: the note of the unwrapped exact validator message, or `STEP_SCHEMA_REJECTED` with sanitized schema paths (schema-owned field names and indices only). No rejected block is sent (no parsed proposal exists). A runner that implements `NativeRejectionJournal` (`AlphaSemanticRunner`) owns its own schema loop and is never nested.
- **Guards read plain JSON (review B1).** A validator-rejected answer still states verdicts (e.g. a `PARTIALLY_SUPPORTED` judgment missing its fields, a duplicated dimension, a stray exclusion reason). `SemanticOutputValidationError` therefore carries the rejected answer as plain JSON (`.data`, `INVALID` only), and each step guard is a `StepGuard(facts, keep)`: `facts` reads only the guarded identifiers and verdicts from plain JSON with no model validation (commitment ID → state for `verify_support`; (MCU, family) → applicability for `assess_families`; dimension → matching/missing/conflicting counts for `map_evidence`; status and non-INFO issue keys for `criticize_search`). The same reader is applied to a parsed first answer and to every retry, so validator-rejected and check-rejected answers are guarded identically. If the facts cannot be read reliably (a guarded field that is not a string, a verdict value outside its enum, one commitment judged twice with different states, one dimension stated twice with different counts), the rejection is **terminal** with no retry. **Only a first answer with a wrong top-level shape** (not an object, or the guarded list missing or not a list) **may be re-asked unguarded**; there is no verdict in it to keep. Invalid JSON never reaches the step (the provider rejects it first). An empty dimension states no finding and may be omitted by the retry.
- **Counting.** Every re-ask is an ordinary `runner.run` call, reserved by the run's `WireBudget` before dispatch. `BudgetExhausted` on a re-ask is terminal and no assessment is claimed. `HARD_CALL_CAP` and `LIVE_SMOKE_MAX_MODEL_CALLS` are unchanged (45).
- **Logging.** One `StepReask` per reference run appends each noted rejection immediately to `<data_dir>/step-recoveries.jsonl` (`policy`, `task`, `scope` = an application identifier, `attempt`, `category`, `message` = the exact constant, `will_retry`). It never holds model or idea text. `AlphaSemanticRunner` rows stay in `recovery-attempts.jsonl`; ADR-055 rows stay in `phase3/plan_recoveries.jsonl`.

### Steps covered (reference profile)

| Step | Change | Guard (a difference is terminal, `STEP_VERDICT_CHANGED`) |
|---|---|---|
| `assess_families` | new retry; `FAMILY_NOTES` | every first (known MCU, family) row keeps its applicability; only missing rows may be added (a missing row is not a finding, it is the rejection itself) |
| `criticize_search` (full and scoped) | new retry; `CRITIC_NOTES` | status never moves toward PASS; every WARNING/MATERIAL issue reappears with the same category, severity, `mcu_id`, `evidence_family` |
| `plan_research`, `revise_search` (per MCU) | schema rejection now shares ADR-055's 2 calls | none (no verdict) |
| `verify_support` | new retry; 3 runtime-built messages made constant (detail on `.detail`); `VERIFY_NOTES` | every judged commitment keeps its state; only missing commitments may be added |
| `verify_support` prompt | `support-verifier-v2` (reference only): states each-commitment-once, PARTIALLY_SUPPORTED and its two fields, the citation rule | — |
| `map_evidence` | new retry; 2 runtime-built messages made constant; `MAP_NOTES` | same dimension set and per-dimension matching/missing/conflicting counts (an empty first answer may add dimensions) |
| `assess_sufficiency` | existing `AlphaSemanticRunner` loop gains a guard (`step_guards=True`) | proposed state, all signal booleans, `critical_unknowns` set |
| Phase 7 batch roles, rebuttal, judge | existing retry now guarded and journaled | see below |
| `align_mcus` | exactly one retry for `ALIGNMENT_REFERENCES` inside `AlphaSemanticRunner` (see below) | no mapping for a pair the first answer left out; the feature pairs of every kept pair unchanged |

What each check rejects is unchanged; the message and coverage tables are enforced by AST scans in the step tests (every constant message classified exactly once; no runtime-built message left in the scanned validators).

### Phase 7: a retried answer with a different verdict was accepted until now

**Before this ADR the existing Phase 7 retries accepted a second answer whose verdict or findings differed from the rejected first answer** (batch roles: attempt 2; rebuttal and judge: `Phase7ModelAdapter._run`). This ADR closes that on the reference profile: when the first answer was schema-valid, the retry must keep it:

- batch roles and first-pass roles: exactly the same challenges (target, effect, comparison IDs), defense points (target, disposition, comparison IDs), input needs and research gaps;
- rebuttal: role, target, exactly the same dispute, argument and comparison links, needs and gaps;
- judge: the accepted/rejected/uncertain partition, proposed Gate C, proposed Gate D, the `phase6_basis_ids` set (the retry may only drop IDs the packet does not hold, never add one) and the counterfactual's content (nearest comparison, removed element, remaining differences, equivalence after removal; its ID, reason and limiting factors are wording).

**No new findings on a retry (review).** Earlier drafts let a role, rebuttal or batch retry *add* challenges, points, links or arguments. That is now forbidden: the multisets must be equal. A retry exists to repair the form of the first answer, not to extend its argument; an added challenge would be a new finding the first answer did not make. Consequence: a first answer whose only fault is a bad link (e.g. an unknown comparison ID inside a challenge key) cannot be repaired by the retry and ends the step; this is the conservative side.

**First-pass single-role ports (review M3).** On the reference profile `batch_roles_factory` is always bound, so `_run_phase7_attempt` takes the batch branch and never calls `Phase7Ports.prosecutor`/`defender`. Those ports are `_BatchOnlyRolePort` sentinels that raise if called, and `test_reference_composition.py` asserts it. The batch adapters carry the guard.

A change is terminal (`Phase7ModelOutputError` "Phase 7 re-ask changed a verdict or finding", or `StepVerdictChanged` from the batch orchestrator) and journaled. Each Phase 7 rejection is journaled with its exact constant message, or a fixed placeholder for anything not in `PHASE7_MESSAGES`.

**Not changed, and why:** the Phase 7 retry *requests* still carry the generic `RECOVERY_INSTRUCTION` without a per-message note or rejected block, and still retry any validation `ValueError`. Their bytes are bound by persisted hashes that the frozen Phase 7 authority checks re-verify (`adjudication/execution.py` approved instruction/recovery hashes; `phase7_batch_store` recomputes `role_batch_request` digests). Fixed notes there need a versioned Phase 7 request protocol, which touches the frozen legacy path; this is left to the owner.

### `map_evidence` drop after the retry

Unchanged and not fatal: a mapping still rejected after its re-ask (or whose re-ask changed a finding) is recorded as `FAILED_MAPPING` in the candidate ledger, `phase6.failures` and an `EVIDENCE_MAPPING_FAILED` trace event, and reaches the report through the existing `CANDIDATE_LIMITATION` row (`reporting/uncertainty.py`; `tests/unit/reporting/test_uncertainty.py::test_failed_mapping_candidate_is_a_report_limitation_row`). The report wording is unchanged; the only new artifact is the journal row.

### Error identifiers moved to `.detail`

`VerificationValidationError` and `MappingValidationError` used to put runtime identifiers (missing/unknown commitment IDs, passage IDs, the directed relationship) into `str(error)`. They now raise a constant message and carry those identifiers on `.detail`. Anything that parsed `str(error)` for IDs must read `.detail` instead; the Phase 6 failure strings record only the exception type, so no persisted artifact changes. `tests/unit/evidence/mapping/test_mapper.py` was updated accordingly.

### Report-visible changes (reference profile)

- Phase 6 records carry `verifier_prompt_version = support-verifier-v2`.
- Verification identities include that version, so verification IDs differ from v1 runs.
No legacy golden file or reviewed recording references the reference verifier: `tests/golden/phase8/*` are legacy (v1) and `tests/fixtures/alpha_harness_reference_recording.json` contains no `verify_support` call. The offline reference transport fixture (`tests/fixtures/reference_alpha_transport.py`) now answers `support-verifier-v2`; `tests/integration/test_reference_batch_alpha.py` was not run here.

## Call counts (run-5 shape: 5 MCUs incl. 1 combination, 9 families, about 5 Phase 7 targets)

| Case | Before | After |
|---|---|---|
| Normal, critique passes first time | 37-38 | 37-38 |
| Normal, 1 revision round | 43-44 | 43-44 |
| Normal, 2 revision rounds (run 5) | 49-50 | 49-50 |
| Expected, 1-3 slips re-asked | — | normal + 1-3 (38-41 when the critique passes first time) |
| Code worst case | about 224 | about 363 |

Worst-case additions: `assess_families` +1, `criticize_search` +3 (3 rounds), `map_evidence` +45, `verify_support` +90; planning schema, sufficiency, Phase 7 and `align_mcus` +0 (shared budgets). The Phase 6 code maximum uses `max_versions_per_source=3`: 5 targets × 3 sources × 3 versions = 45 candidates, each 1 map + up to 2 verify calls (135 before, 270 after). ADR-054's "5 × 3 × (1 + 3) = 60" is likely wrong on both counts (see the design note). With the metadata-only resolver probably 1 version per source: 15 + 30 = 45 before, 90 after.

Both worst cases are far above 45, and two revision rounds already exceed 45 with no retry. The 45-call `WireBudget` stays the hard stop. The design's per-run re-ask pool (at most 4, counted in the execution-budget plan) is **not** built here: it changes `require_budget_feasible` planning and was not part of the approval card. Without it, a re-ask can consume a call that mandatory later work needs; the run then ends with `BudgetExhausted` and claims nothing.

## `align_mcus`

`align_mcus` runs inside `AlphaSemanticRunner`, whose loop did not see the alignment check (`alignment.py` raised after the runner returned; run 6). On the reference profile (`step_guards=True`) the unchanged check (`check_alignment_references(proposal, candidate_pairs(left, right))`, shared with `align_decompositions`) runs inside the loop. An `ALIGNMENT_REFERENCES` rejection gets **exactly one** retry: the next attempt is the last, whatever it fails on (review M1; the runner's 3-attempt schema/grounding behaviour is otherwise unchanged). The retry is guarded: it may drop mappings (a foreign pair must go, and a dropped pair stays `UNRESOLVED`), but may not map a pair the first answer left out or change the feature pairs it gave for a pair. A violation writes a `STEP_VERDICT_CHANGED` row to `recovery-attempts.jsonl` and is terminal. Rebased onto alignment-v2: v2's instruction and `unresolved_pairs` block are kept.

## Consequences

- One named slip per step call no longer ends the run; a repeat, an unknown message, a changed or added verdict, or an answer whose verdicts cannot be read does.
- Each retry is a paid call within the same 45-call cap.
- To revert: drop the commits; the legacy profile is unaffected either way.
