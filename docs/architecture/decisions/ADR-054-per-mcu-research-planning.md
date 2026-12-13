# ADR-054: Per-MCU research planning and slice revision (reference profile only)

- Status: DRAFT. Needs owner acceptance and an independent review before any paid run uses it.
- Date: 12 December 2026
- Scope: `research/planning.py`, `research/revision.py`, `research/prompts.py`, `web/assessment.py` (wiring and the BEFORE_RESEARCH budget tail), `tests/fixtures/reference_alpha_transport.py`.
- Proposal: `docs/development/research-plan-batching-proposal-20261212.md`, option 1.

## Context

Live smoke run 04 stopped in `plan_research` at the 32,768-token output cap. One call had to account for 5 MCUs × 9 evidence families × 11 query families, which is 495 entries. `revise_search` has the same limit because it returns the complete plan.

## Decision

- `SearchStrategist(runner, per_mcu_batches=False)` and `SearchPlanReviser(runner, per_mcu_batches=False)` take a new keyword. The default keeps the single-call path unchanged: same prompt, same context blocks and same request bytes. Only `web/assessment.py` turns it on, and only for `execution_profile == "private-alpha-reference-batch-v1"`. The legacy profile, including the replayed real recording `tests/fixtures/alpha_magnet_recording.json`, never sends a batched request.
- **Planning.** `planning_batches` produces one batch per MCU in `graph.mcus` order. Each batch holds:
  - that MCU,
  - its applicability rows,
  - the combinations it is a member of.

  Each batch is one counted `plan_research` call through the same runner and wire budget. Its context has the same `idea`/`mcus`/`combinations`/`applicability` labels, with a one-MCU `mcus` list, plus a data block `planning_scope` = `{mcu_index, mcu_id, mcu_count}`.
- The prompt is `search-strategist-mcu-batch-v1` (`STRATEGIST_BATCH`), which is v1 plus "plan only for the supplied MCU branches". The schema is `BatchPlanProposal` with that literal version.
- An MCU whose rows are all NOT_APPLICABLE gets no call, because there is nothing to account for.
- A batch output is rejected (no repair) if any intent or omission names another MCU, or if it uses a combination outside the batch.
- **Merge** is deterministic, in MCU order and then the model's order. Every query ID of batch `i` is rewritten to `qry_m{i}_<model suffix>`. This is a bijection inside a batch, and the prefixes keep batches apart, so IDs are globally unique. No intent references another query ID, and critic issues are produced after the merge, so there are no cross-references to fix. The unchanged `validate_strategy` and the `ResearchPlan` validators then run on the merged plan.
- **Critic.** Unchanged. It reviews the whole plan.
- **Revision.** `affected_mcus` chooses which slices to revise, among plausible MCUs only (an MCU whose rows are all NOT_APPLICABLE is never revised):
  - MCUs named by a non-INFO issue's `mcu_id` or its `query_ids`;
  - all plausible MCUs if any non-INFO issue has neither, or if no MCU is selected.

  For each affected MCU, one counted `revise_search` call gets:
  - `idea`;
  - `planning_scope`;
  - `plan`, which is that MCU's slice: applicability rows, intents, omissions, and only the combination IDs that MCU belongs to. `review_and_revise` passes `graph.combinations`. Without them, the slice may use only the combination IDs it already references.
  - `review`, which holds the issues scoped to that MCU plus the plan-wide issues;
  - `mcus`, holding that MCU.

  The prompt is `search-reviser-mcu-slice-v1` (`REVISER_SLICE`) with schema `SliceRevisionProposal`. A slice output that names another MCU or a combination outside that list is rejected through the same `require_single_mcu_output` check as planning batches. The returned slice replaces only that MCU's intents and omissions. IDs that already carry `qry_m{i}_` are kept, and new IDs get the prefix. The merged plan is then validated again (`ResearchPlan` + `validate_strategy`).
- **DeepSeek supplement.** Batches keep the task names `plan_research` and `revise_search`, so the "Planner accounting contract: for EACH supplied plausible (mcu_id, evidence_family) branch …" supplement is still appended. In a batch the supplied branches are exactly one MCU's, so the wording holds as written. A contract test checks this on the wire.
- **Budget tail.** In the reference profile, the BEFORE_RESEARCH execution-budget plan counts one `PLANNER` obligation per MCU (`phase3:plan:{i}`) instead of one. This keeps `require_budget_feasible` honest. The gate and the tail are `web/assessment.py` `per_mcu_research_planning` and `phase3_known_tail`. Applicability is not known when this plan is made, so every MCU is counted. That is an upper bound: an MCU whose rows are all NOT_APPLICABLE later gets no call.

## Per-call size

Each batch accounts for at most 9 families × 11 query families = 99 entries. Run 04 needed 495 in one call. A unit test pins this for the run-04 shape. Expected output is roughly 15–20k tokens per call, under the 32,768 cap. That is an estimate from run 04's 82,608 characters for about 495 entries, and it is not measured.

## Call budget (reference profile, run-04 shape)

These numbers are counted from code, assuming 5 MCUs with T = 5 Phase 7 targets (one partition group, `max_targets=8`) and `max_report_calls=0`. "Expected" means no retries, with per-target Phase 6 and judge counts at the recorded reference ratio: 1 map + 1 verify per target and 2 judge orders per target, from 25 calls for 3 targets. "Code maximum" means every bounded retry fires.

| Step | Source | Old expected | New expected | New code max |
|---|---|---|---|---|
| normalize, sufficiency, decompose_a, decompose_b | `AlphaSemanticRunner`, up to 3 attempts each | 4 | 4 | 12 |
| reference plan and review | ADR-053, 2 attempts each | 2 | 2 | 4 (each attempt may also get schema recovery) |
| assess_families | 1 | 1 | 1 | 1 |
| plan_research | 1 call, now 1 per plausible MCU | 1 | 5 | 5 |
| criticize_search | `review_and_revise`, `max_revisions=2` | 1 | 1 | 3 |
| revise_search | 0 on a first PASS; now 1 per affected MCU per round | 0 | 0 | 10 (2 rounds × 5) |
| Phase 6 map_evidence + verify_support | `phase6_pipeline`: ≤ 3 sources per target; verify retry ≤ 2 expansions | 10 | 10 | 5 × 3 × (1 + 3) = 60 |
| Phase 7 first pass | `phase7_batches`: 1 prosecution + 1 defense per group; attempt ≤ 2 | 2 | 2 | 4 |
| Phase 7 rebuttal | `phase7_roles.run_rebuttals`: one pair per run, material disputes only | 2 | 2 | 2 |
| Phase 7 judges | `phase7_roles`: 1 per dispute, 2 orders if HIGH_IMPACT | 10 | 10 | not bounded by a constant (disputes × 2) |
| Phase 8 report | `max_report_calls=0`, p8-fallback-v2 | 0 | 0 | 0 |
| **Total** | | **33** | **37** | > 33 |

With one critic round and one revision of every MCU (critic REVISE → 5 slice revisions → critic PASS), the new design uses 1 + 5 + 1 = 7 research-review calls. The old design used 1 + 1 + 1 = 3, so that run is 41 calls instead of 37.

**Conclusion.** For a run-04-sized idea, per-MCU planning needs more than the 33-call live-smoke cap (`HARD_CALL_CAP` in `scripts/live_smoke.py`, `LIVE_SMOKE_MAX_MODEL_CALLS` in `web/config.py`) even with no retries. Neither constant is changed here. Without this ADR the old single-call design cannot finish a run of that size at all, but at the same size it would sit at exactly 33 with no margin. Either the owner raises the cap for such ideas, or live smoke runs use smaller ideas: the 2-MCU reference fixture idea fits, see below. The budget planner refuses before research when its known mandatory work exceeds the remaining calls. It cannot foresee Phase 6 or judge counts, so a run can still stop at the cap later.

## Recorded-test impact

- `tests/integration/test_reference_batch_alpha.py`, with the synthetic `ReferenceHTTPRecording`. The fixture graph has 2 MCUs (`mcu_control`, `mcu_timer`) and one combination, so `plan_research` goes from 1 call to 2.
  - The last recorded count was 25 reservations (status e2e02), so it should now be 26. The `<= 33` assertion is unchanged and should still hold.
  - The fake transport now returns `search-strategist-mcu-batch-v1` when the request has a `planning_scope` block. It already derives its plan from the supplied blocks, so each batch gets that MCU's rows.
  - The first `plan_research` observation is for `mcu_control`, which belongs to the combination. The `planning["combinations"]` assertion still holds.
  - The integration test was not run in this change, under the shared-host test restrictions. The counts above are expectations.
- `tests/fixtures/alpha_magnet_recording.json` (legacy profile, replayed by request hash): batching is off, so requests are byte-identical. No re-recording is needed.

## Consequences and risks

- Coverage judgment is split across calls. Cross-MCU consistency, such as sharing synonyms or avoiding duplicate queries across MCUs, is no longer in one model context. The critic still sees the whole plan.
- Combination context is per member. A combination's COMBINATION queries may appear once per member MCU, which is the same as before because they are anchored to member branches.
- In slice revision, a model that invents an ID such as `qry_m0_x` next to `qry_x` in batch 0 produces a duplicate. `ResearchPlan` then rejects it (fail closed, no repair).
- Research cost rises by about 4 planner calls per 5-MCU run, plus slice revisions.

## Independent review

Verdict on 3122a9d: CONFORMING WITH FINDINGS, no blocking findings. The coordinator ran `tests/integration/test_reference_batch_alpha.py` on the branch, and it passed 3/3.

Fixed in the follow-up commit (TDD, unit tests in `tests/unit/research/test_per_mcu_planning.py`):

- **MEDIUM, combination membership in slice revision.** A slice now receives only its MCU's combinations, and output naming any other combination is rejected (`require_single_mcu_output`).
- **MEDIUM, missing tests.** Added tests for:
  - a batch smuggling in a foreign combination;
  - a slice naming a foreign combination;
  - no planning call and no revision for an MCU whose rows are all NOT_APPLICABLE;
  - a duplicate ID inside a slice (`qry_x` next to `qry_m1_x`) failing closed;
  - the legacy reviser making exactly one whole-plan call when the flag is off;
  - the profile gate and the per-MCU `known_tail`.
- **LOW, `affected_mcus`.** It now skips MCUs whose rows are all NOT_APPLICABLE.

Still open:

- **LOW, budget counts every MCU.** This is deliberate: applicability is unknown when the BEFORE_RESEARCH plan is made, so counting all MCUs is the conservative bound.
- **LOW, ID wording.** The batch prompt says query IDs need only be "unique within this batch", while the DeepSeek supplement says "globally unique". Both are satisfiable at once (globally unique implies unique within the batch), and the merge re-keys anyway. Aligning the wording needs a new prompt version, so it is deferred.

## Owner decision on the per-run live-smoke cap (2026-12-12)

Owner decision card at 2026-12-12T23:54:59Z: "Yes, raise it to 45". The card text: "The per-run limit goes from 33 to 45 calls in scripts/live_smoke.py and web/config.py, still inside the 56 calls and 5 dollars you approved."
- `HARD_CALL_CAP` (scripts/live_smoke.py) and `LIVE_SMOKE_MAX_MODEL_CALLS` (web/config.py) are now 45. Tests show 45 is accepted and 46 refused.
- Unchanged: the web default deadline (1800 s), the extended-deadline gate (it still needs a marked reference-profile live smoke run), the 90-minute live-run limit, the overall approved ledger and the spend stop.
- The recorded reference test still asserts 33 or fewer reservations. Its fixture uses 26.
