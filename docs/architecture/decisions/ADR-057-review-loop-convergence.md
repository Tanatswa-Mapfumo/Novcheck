# ADR-057: Review-loop convergence: the reviser must act on open MATERIAL issues

- Status: DRAFT. Part A is approved to build (owner, 2026-12-13) and needs an independent review before a paid run uses it.
- Date: 13 December 2026
- Scope (part A): `research/revision.py` (`_revise_slices`, new helpers `mcu_slice`, `open_material_categories`), `research/plan_reask.py` (`UNADDRESSED_*`, `unaddressed_note`, `reask_unit(extra_notes=...)`). Prompts, schemas, `validate_strategy`, the critic and the legacy whole-plan revision are unchanged.
- Builds on ADR-054 (per-MCU slice revision), ADR-055 (one re-ask per slice call; part B scoped re-critique and carried issues) and the critic status rule (option 1, `docs/development/critic-status-rule-note-20261213.md`).

## Why a new ADR and not an ADR-055 section

ADR-055 re-asks a slice call when a **deterministic plan check** rejects it. Part A re-asks when the reviser **did not act** on a critic finding. It reuses ADR-055's mechanism and two-call budget, but the trigger is a property of the review loop, not of the plan. Part B (prepared, not approved) changes how later critiques are read. Both are about one question, whether the bounded loop converges, so they share one ADR.

## Context

Live run 8 (`alpha-evidence/20261213/live-smoke-04`) ended BLOCKED after `max_revisions=2`. In round 2 the reviser was asked to revise `mcu_…24daa8` for the MATERIAL issue `crit_002` (CONCEPT_COVERAGE) and returned that slice unchanged (call 22). `scoped_recritique` then left the MCU out of the re-critique and the issue was carried as `carried_crit_002`, still MATERIAL, so the last review could not pass whatever the critic said about the changed MCU.

## Decision (part A, built)

- **Gate.** Per-MCU path only (`SearchPlanReviser(per_mcu_batches=True)`, reference profile). The legacy whole-plan `revise_search` call never re-asks (test).
- **Trigger.** In `_revise_slices`, for each slice the reviser is asked to revise:
  - `open_material_categories(plan, review, mcu_id)`: the categories of the review's MATERIAL issues whose scope (`issue_scope`: `mcu_id` or the owners of its `query_ids`) contains this MCU. Model, `guard_` and `carried_` issues all count. Plan-wide issues (no MCU, no query ID) do not: another slice may resolve them, and a plan-wide non-INFO issue already forces a full re-critique (ADR-055 part B).
  - "unchanged" is the comparison `scoped_recritique` uses: `mcu_slice` (intents and omissions, in order) of the checked, re-keyed slice equals the slice under review.
- **Re-ask.** The slice check raises the constant `ValueError("revised slice left a MATERIAL issue unaddressed")` after `check_unit` passes, on the first attempt only. That message is added (for this slice call only, and only when it has open MATERIAL categories) to the notes of `reask_unit` as category `RESEARCH_MATERIAL_UNADDRESSED` with a fixed note built from `UNADDRESSED_CATEGORY_NOTES` (one fixed sentence per category, in enum order). `run_with_reask` then re-asks exactly as for ADR-055: the original instruction plus the fixed note, the rejected (unchanged) proposal as the untrusted `research_rejected_proposal` block. The issues' own text stays in the untrusted `review` block of the same call; it never enters the instruction, nor do issue IDs.
- **Shared budget.** The re-ask uses ADR-055's `MAX_ATTEMPTS = 2` for that slice call. If attempt 1 was rejected by the plan check (or the schema), attempt 2 is final and an unchanged answer is accepted. A plan-check failure on the must-act re-ask is terminal as in ADR-055.
- **Still unchanged.** If the second call returns the slice unchanged, it is kept. No failure is added. The critic judges the plan as before; in a scoped round it carries the issue with its severity, and the loop's status rule decides.
- **Counting and logging.** The re-ask is an ordinary `runner.run` call through the same provider and `WireBudget`; a budget denial is terminal (test). Each noted rejection appends a `PlanRecovery` (`revise_search`, `mcu_id`, attempt 1, `RESEARCH_MATERIAL_UNADDRESSED`, `will_retry=True`) to `SearchPlanReviser.recoveries`, and a slice kept unchanged after its second call appends (`attempt 2`, `RESEARCH_MATERIAL_UNADDRESSED_KEPT`, `will_retry=False`). `Phase3ResearchComponents.prepare` already writes these to `phase3/plan_recoveries.jsonl`, also when the run stops (test).
- **Request bytes.** The first call of every slice is unchanged. A slice call without open MATERIAL categories gets exactly ADR-055's notes table.

## Call budget

- Expected: +1 `revise_search` call per stuck MCU per round (an MCU with an open scoped MATERIAL issue whose slice came back unchanged). With `max_revisions=2` and 5 MCUs: at most +10 calls in a run where every revised slice is stuck in both rounds.
- Code worst case: unchanged. Every slice call was already allowed 2 calls by ADR-055 (`revise_search` 0 / 20 in the run-04 shape); part A shares those calls.
- The 45-call live-smoke cap and the spend stop still bound every run.

## Consequences and limits

- A reviser that ignores a MATERIAL issue is told so once, by category. Whether the second answer resolves it is still judged by the critic, not by this code.
- A multi-MCU issue re-asks every one of its MCUs whose slice is unchanged, even if another MCU in its scope changed. That costs at most +1 per such MCU and is the conservative side (the reviser is pushed to act).
- A plan-wide MATERIAL issue that no slice acted on is not re-asked here; the following full critique judges it again.
- To revert: drop the commit; the flow returns to ADR-055.
