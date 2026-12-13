# Design note: one shared retry for every model step that lacks one (2026-12-13)

- Status: BUILT as ADR-056 (owner card 2026-12-13T04:35Z) on branch `claude/shared-step-retry`; needs an independent review. Deviations from this note are listed in ADR-056 (no per-run re-ask pool; Phase 7 requests unchanged, only guarded).
- Inputs: `docs/development/reference-path-model-steps-audit-20261213.md` (the audit), ADR-053, ADR-055.

## Mechanism

- **Move the helper.** Move `run_with_reask` (`mcu/reference_reask.py:308-400`) unchanged to a neutral module, `runtime/semantic/reask.py`. ADR-053 and ADR-055 import it from there. Their request bytes stay identical, and the defaults are unchanged.
- **Each step supplies:**
  - `check`: the step's existing deterministic validator, unchanged;
  - `notes`: exact native message mapped to a fixed (category, note) pair;
  - `terminal`: the step's terminal message set;
  - `policy`: one id for all steps, `alpha-step-reask-v1`;
  - `rejected_label`: `step_rejected_proposal`;
  - `guard`: optional, see below.

  A unit test, built like ADR-055's AST scan, requires every constant `ValueError` message in the step's validators to be in `notes ∪ terminal`.
- **Rules carried over from ADR-053/055 unchanged:**
  - Re-ask only when the error type is exactly `ValueError` and the message is a key of `notes`. A pydantic error qualifies only through `native_value_error` (`research/plan_reask.py:131-143`), meaning exactly one `value_error` whose cause is exactly `ValueError`. Everything else is terminal: unknown or dynamic messages, subclasses, provider failures, budget denials, deadlines and cancellation.
  - `MAX_ATTEMPTS = 2` per call. The re-ask is an ordinary `runner.run` call, so it is reserved by the WireBudget before it is sent and counts against the cap.
  - Every noted rejection is journaled: `recovery-attempts.jsonl` through `NativeRejectionJournal`, or, for plain runners, a per-phase `*_recoveries.jsonl` as in ADR-055.
  - The rejected answer is only an untrusted context block. Raw exception text never enters the instruction or the journal.
  - Prompt versions are unchanged: the note is appended in ADR-053's feedback form.
- **New for plain-runner steps: schema rejection.** A `SemanticOutputValidationError` with `validation_state == "INVALID"` becomes category `STEP_SCHEMA_REJECTED`. It gets the fixed note plus sanitized paths, using AlphaSemanticRunner's `_safe_schema_issues` (`web/semantic.py:228-245`). It is caught around `runner.run`, which today raises outside the `try`. It shares the same 2-call budget as the check rejection, so it is not an extra attempt.
- **`align_mcus` and other AlphaSemanticRunner steps.** Do not nest the re-ask: 2 × 3 = 6 calls. Register the native check in `_check_native_grounding` (`semantic.py:248-315`) with an exact-message notes table. The native check then shares the runner's existing 3-attempt budget, so the worst case stays 3.
- **Dynamic messages are a prerequisite.** `verify_support` (`gates.py:112`, `:120`, `:124`) and `map_evidence` (`mapper.py:84`, `:111`) raise f-string messages. Until they raise a constant message (with the detail kept on an attribute that never reaches the prompt), they stay terminal under the exact-message rule. Never match by prefix.

## Guards: a retry may not drop or flip a verdict, a finding or required evidence

A guard compares the rejected first answer with the re-ask, before `check` runs. Any difference is terminal (`*_VERDICT_CHANGED`). The re-ask is still emitted, and one journal row is written, as in ADR-053 option (a). A guard is required on every step that carries a judgment:

| Step | What the guard compares (must be identical) |
|---|---|
| `assess_sufficiency` (add to the existing AlphaSemanticRunner loop) | `proposed_state`, every boolean in `signals`, `withheld_mechanism`, `contradictory_specification`, the `critical_unknowns` set |
| `assess_families` | Per (mcu_id, family) row of the first answer: `applicability`. A NOT_APPLICABLE row may not become applicable and vice versa. Only missing rows may be added |
| `criticize_search` | `status` may not move toward PASS. Every first issue with WARNING or MATERIAL severity reappears with the same `category`, `severity` and scope (`mcu_id`, `evidence_family`); only its references may be corrected |
| `verify_support` | For every `commitment_id` in the first answer: the same `state`. Only missing commitments may be added; only passage IDs and partial-support fields may change. A downgrade such as SUPPORTED to INSUFFICIENT is terminal, because it would weaken prior-art support, which is the direction that favours novelty |
| `map_evidence` | The same dimension set, and per dimension the same count of matching, missing and conflicting statements; only `passage_ids` and `relationship` may change |
| Phase 7 batch roles, rebuttal | No argument, challenge, concession, input need or research gap of the first answer may be dropped, and none may change its kind, target or comparison |
| `phase7_judge` | The partition of argument IDs into accepted, rejected and uncertain; `proposed_gate_c`; `proposed_gate_d`; whether a counterfactual is present |

These Phase 7 guards also apply to the **existing** generic Phase 7 recovery (`phase7_model_adapter.py:134-206`; `phase7_batches.py:254-289`). Today it accepts a second answer with a different verdict. The proposal is to convert it to the fixed-note, untrusted-block form without adding attempts.

## Excluded (never re-asked)

- `review_mcu_structure` "context applicability/scope is unresolved …": a scientific outcome. It is already terminal.
- A critic BLOCKED, or REVISE after `max_revisions`, which raises "Phase 3 search-plan review blocked" (`application/research.py:126`).
- Verifier outcomes NOT_SUPPORTED, CONTRADICTED and INSUFFICIENT_CONTEXT. The bounded context expansion stays the only follow-up.
- Gate decisions, in other words anything raised in `evaluate_gate_c` or in the gate C/D evaluation beyond scope or reference errors. It is unverified which `ValueError`s count as semantic; until each one is classified, they are terminal.
- Internal-consistency proofs: the merged-plan `validate_strategy`, `validate_context_retention`, prompt-version and strategy mismatches, and `PLAN_TERMINAL`.

## Call counts (run-5 shape) against the 45-call cap

| Case | Today | With the shared retry |
|---|---|---|
| Normal, critique passes first time | 37-38 | 37-38 (unchanged) |
| Normal, 1 revision round | 43-44 | 43-44 |
| Normal, 2 revision rounds | 49-50 | 49-50 |
| Expected with 1-3 slips fired | — | normal + 1-3 |
| Code worst case | about 224 | about 363 |

How the 363 is reached from 224:

| Step | Added calls |
|---|---|
| `assess_families` | +1 |
| `criticize_search` (3 rounds × 1) | +3 |
| `map_evidence` | +45 |
| `verify_support` | +90 |
| `align_mcus`, Phase 7 | +0 (shared or existing budgets) |

### Suspected error in ADR-054's Phase 6 worst case

ADR-054 gives Phase 6 as "5 × 3 × (1 + 3) = 60". Read from the code it is likely wrong twice:

- `verify_with_context_retry` makes at most 2 verifier calls with `max_expansions=2`, because the precheck already consumes expansion round 1 (`verifier.py:150-219`); so the verify factor is 2, not 3.
- `max_versions_per_source=3` (`phase6_pipeline.py:413`) multiplies the candidates: 5 targets × 3 sources × 3 versions = 45 candidates.

Corrected Phase 6 code maximum: 45 map + 90 verify = **135** calls before ADR-056 and **270** with one re-ask per call. With the metadata-only resolver (probably one version per source, unverified): 15 + 30 = 45 before, 90 after. Neither figure was tested.

**The worst case is far above 45, both today and with the retry.** Two revision rounds already exceed 45 with no retry at all. The 45-call WireBudget stays the hard stop: a run that needs more ends with `BudgetExhausted` and claims no assessment.

To keep the retry from consuming the budget that mandatory work needs, add a **per-run re-ask pool**:

- The pool is at most 4 calls, and never more than `cap − planned mandatory calls`.
- It is counted in the execution-budget plan, so `require_budget_feasible` still refuses up front.
- Under this pool, a run that passes its first critique fits: 38 + 4 = 42, which is under 45.
- A run with one revision round does not fit: 44 + 4 = 48. It needs the owner-approved 60, which means raising `HARD_CALL_CAP` and `LIVE_SMOKE_MAX_MODEL_CALLS`. Only the owner at the Mac can do that.

## Cheaper complement: close the prompt gaps

Stating each rule in the prompt prevents the slip, and a prompt change costs no calls. Each change needs a new prompt version.

| Step | Prompt change |
|---|---|
| `align_mcus` | List the unresolved pairs and allow one mapping per pair (alignment-v2, in progress) |
| `verify_support` | Describe PARTIALLY_SUPPORTED and its two fields; "each commitment exactly once"; "SUPPORTED, PARTIALLY_SUPPORTED and CONTRADICTED cite at least one passage" |
| `map_evidence` | Each dimension at most once and nonempty; RELATIONSHIPS and CONTROL_FLOW items need `relationship`; at least one dimension |
| `assess_families` | Exactly one row per (MCU, family) for all 9 families; `exclusion_reason` if and only if NOT_APPLICABLE |
| `criticize_search` | Unique issue IDs, never `guard_` or `carried_`; references only to IDs that exist |
| `review_mcu_structure` | `source_support` must contain the binding's `source_value` |
| decompositions | The combination support rules |

Recommended order:

1. alignment-v2.
2. The `verify_support` and `map_evidence` prompt fixes and their constant messages.
3. The shared re-ask for `assess_families`, `criticize_search`, `verify_support` and plain-runner schema rejections, with the guards above.
4. The Phase 7 guard retrofit.
