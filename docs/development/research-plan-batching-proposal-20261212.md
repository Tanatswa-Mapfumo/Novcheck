# Proposal: per-MCU research planning batches (2026-12-12)

Status: PROPOSAL, not implemented. Needs owner sign-off and an independent review before it is built into the live path.

## Problem

Live smoke run 04 (job `ece71945`) got through intake, plan and review on the first try, and through family applicability. It then failed on `plan_research`:

- finish_reason `length` at exactly 32,768 output tokens (82,608 characters)
- reported as DEEPSEEK_INVALID_RESPONSE

In a single call the planner must account for every plausible (MCU, evidence family) branch × all 11 `QueryFamily` values, with intents or one omission each. Run 04 had 5 MCUs (one of them a combination) × 9 families, and all 45 branches were APPLICABLE. That is 495 accounting entries, roughly 80–100k output tokens, which is 3× the approved 32,768-token cap per call.

`revise_search` has the same problem, because it must return the complete plan. `criticize_search` produces small output and is not affected.

Earlier live runs never reached this step. Recorded tests use synthetic plans, so they cannot show it.

## Options

1. **Per-MCU batches (recommended).**
   - `ResearchPlanner.build_plan` calls `plan_research` once per MCU (and combination). Each call gets the same idea context, that MCU's applicability rows and the combinations list. About 99 entries per call, roughly 15–20k output tokens.
   - The batches are merged deterministically. Query IDs are re-keyed as `<mcu index>-<model id>` so they are globally unique.
   - The unchanged native `validate_strategy` runs on the merged plan. The independent critic still sees the whole plan.
   - Revision: the reviser is asked per affected MCU and returns that MCU's complete slice. The slice replaces only that MCU's intents and omissions.
   - Cost: 5 planner calls instead of 1. About $0.05–0.08 more per run, within the remaining budget.
   - Changes `research/planning.py` and `research/revision.py`. It needs a new strategist/reviser prompt version ("plan only the supplied MCU"), recorded-fixture updates and tests. This is a design change, so it needs an ADR and an independent review.
2. **Raise the per-call output cap to about 100k tokens.** One call would take about 10 minutes, and the worst-case cost per call roughly triples. It changes an owner-approved bound, and a slightly larger idea would still overflow. Not recommended.
3. **Fewer query families per branch.** This weakens research coverage (FR rules require accounting for every family), so it is a scientific downgrade. Not recommended.

## State

No paid run will start until a fix is tested offline. Option 1 can be built in a worktree, unmerged, with tests and an independent review, while the owner decides.
