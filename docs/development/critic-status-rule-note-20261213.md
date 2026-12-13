# Search-plan critic status rule (2026-12-13)

- Scope: `research/critique.py` (search-plan critic), `providers/deepseek.py` (critic supplement), `research/revision.py` (review loop).
- Trigger: live run 7 stopped with "Phase 3 search-plan review blocked" although its last two reviews held no MATERIAL issue.
- Status: two options prepared on branch `claude/critic-status-rule`, neither merged: A (commit 1) and B (commits 2 and 3). The owner chooses.

## What the spec says

- §16, Search-plan critic: "The critic MUST return structured corrections, not simply a pass/fail opinion."
- FR-SRCH-004, Search review gate: a `DEEP` or `ESCALATED` search "MUST NOT start before the relevant search plan has passed critic review" (the requirement continues: or the failure is explicitly recorded and overridden).

The spec does not define the statuses PASS, REVISE or BLOCKED. It does not say how WARNING-only or INFO-only reviews are handled. The rule below is therefore a design decision for the owner, not a spec requirement.

## Behaviour before this change

- The `search-critic-v1` and `search-critic-changed-mcus-v1` prompts never say when to return PASS, REVISE or BLOCKED.
- `_review` (`critique.py`) changes the model's status in one case only: PASS with a MATERIAL issue becomes REVISE. `deterministic_issues()` adds only MATERIAL issues.
- `review_and_revise` (`revision.py`) stops after `max_revisions=2` revisions. If the last review is not PASS, it is persisted as BLOCKED, and the run stops.
- The DeepSeek critic supplement says "Do not force PASS, suppress a real issue or lower its severity". Without a stated status rule, a model can read this as a reason to avoid PASS.

## Option A: prompt rule (commit 1)

- New prompt versions `search-critic-v2` and `search-critic-changed-mcus-v2`. Every v1 sentence is kept. Both add:
  - PASS when no MATERIAL issue remains, while every WARNING and INFO issue is still recorded in full with faithful severity;
  - REVISE when any MATERIAL issue exists;
  - BLOCKED only when revising queries cannot correct the plan, for example because a required input or access is unavailable.
- The DeepSeek supplement keeps "Do not force PASS, suppress a real issue or lower its severity". It adds: "Choose status only by the task's status rule; WARNING and INFO issues alone do not require REVISE."
- Code is unchanged apart from the version constants. A live result depends on the model following the prompt.

## Option B: deterministic rule (commits 2 and 3, on top of A)

- In `_review`, a model REVISE with zero MATERIAL issues becomes PASS. The issue count includes guard and carried issues.
- A model BLOCKED stays BLOCKED. PASS with a MATERIAL issue still becomes REVISE.
- The result does not depend on the model.
- ADR-056 retry guard (commit 3, part of B): before comparing statuses, the guard treats a first answer of REVISE whose readable issues hold no MATERIAL issue as PASS, because `_review` would have turned it into PASS. A fixed retry that answers PASS on a warning-only first answer is therefore accepted.
  - The guard is otherwise unchanged. A retry PASS is still caught when the first answer's readable issues include a MATERIAL issue, or when its issues cannot be read.
- Under A alone, that edge case stops the step. The v2 prompt tells the model to answer PASS, but the fixed re-ask note says to keep the rejected answer's status, and the unchanged guard rejects REVISE → PASS. This is a point in favour of B.

## WARNING and INFO issues do not reach the report (gap)

The A prompt does not claim that WARNING and INFO issues reach the report's limitations, because today they do not.

- The final PASS review is bound into `ResearchPlan.review` (`bind_review`).
- It is persisted to `phase3/search_plan_reviews.jsonl`, `phase3/search_plan_review.json` and the screening `search_plan_review.json`.
- Nothing outside `research/critique.py` and `research/revision.py` reads `SearchPlanReview.issues`.
- `ScreeningRunResult.limitations` holds only fixed text plus coverage-cell limitations.
- `ReportIR.report_limitations` (`reporting/ir.py`) is built from `overall_finding.limiting_factors` and the language envelopes' `required_limitations`. The reader adds the Phase 6 coverage limitations.

Carrying the issues into the report would change persisted Phase 3 to Phase 8 contracts: the screening result, the Phase 6 coverage and the report bundle. Under AGENTS.md §7 that needs versioned schemas and probably an ADR. This change does not add that plumbing. It is reported as a gap.

## Offline replay of run 7

Source (read-only): `.novelty-harness/alpha-evidence/20261213/live-smoke-03/job/runs/asm_3de3b3ff16d340ff915fca4a2c0841c6/phase3/search_plan_reviews.jsonl`.

The persisted last review shows BLOCKED, which the loop writes when revisions are exhausted. Recomputing `review_id` from `canonical_hash([plan_hash, issues, status])` shows that the model's own status was REVISE.

| Round | Call | Prompt | Model status | MATERIAL | WARNING | INFO | Recorded outcome |
|---|---|---|---|---|---|---|---|
| 0 | 13 | `search-critic-v1` | REVISE | 2 | 4 | 6 | REVISE, then revision calls 14-17 |
| 1 | 18 | `search-critic-changed-mcus-v1` | REVISE | 0 | 6 | 8 (1 carried) | REVISE, then revision calls 19-21 |
| 2 | 22 | `search-critic-changed-mcus-v1` | REVISE | 0 | 5 (1 carried) | 16 (2 carried) | revisions exhausted, persisted as BLOCKED, run stopped |

What each rule does with the same saved reviews:

- **Current rule:** blocks at call 22.
- **Option B:** call 13 stays REVISE because of its 2 MATERIAL issues. Call 18 becomes PASS, and plan `8d19196d488f…` is bound for screening. Calls 19-22 (3 revisions and 1 critique) are not needed, which saves **4 calls**, and the run continues to screening instead of blocking.
- **Option A:** gives the same result only if the model returns PASS at call 18, as the v2 rule instructs. If the model still says REVISE, run 7 would block exactly as before.

Caveat: this replay keeps the saved issues fixed. A live v2 prompt could produce different issues at any round.

If the run passes at call 18, its 6 WARNING issues stay unaddressed. They are persisted with the review, but because of the gap above they do not appear in the report's limitations.
