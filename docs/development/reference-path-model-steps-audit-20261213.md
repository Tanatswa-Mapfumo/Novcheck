# Reference path: audit of every model step (2026-12-13)

- Scope: execution profile `private-alpha-reference-batch-v1` (forced by `scripts/live_smoke.py:40`), traced from `web/assessment.py:_run_with_clients` (lines 618-852) through Phase 8.
- Source: branch `claude/model-step-audit` at `5c2fc3e`. Documentation only: no product code or tests were changed.
- Method: the code was read. Nothing was executed. "Unverified" marks a claim that was not confirmed in code.
- Call shape: run-5 (5 MCUs including 1 combination, 9 evidence families, about 5 Phase 7 targets). Baseline counts are from `docs/development/full-live-run-estimate-20261213.md`.

## Which runner each step uses

- **Intake through structural review:** one `AlphaSemanticRunner` (`assessment.py:674-692`) runs every understanding stage, including `align_mcus`, `plan_mcu_reconciliation` and `review_mcu_structure`, because `UnderstandingComponents.reconcile` passes its own runner (`intake/pipeline.py:160-176`).
- **Every later step:** a plain `SemanticRunner` from `runner()` (`assessment.py:653-668`).
  - `run_structured_semantic_task` (`runtime/semantic/structured.py:37-108`) never retries.
  - `DeepSeekProvider` has no transport retry. It counts every dispatch (`providers/deepseek.py:384-386`).
  - An unfinished or truncated completion is a provider failure (`deepseek.py`, "completion is not finished"), and that failure is terminal everywhere.
- **Retries that exist today:**
  - **`AlphaSemanticRunner` (`web/semantic.py:377-544`):** up to 3 attempts per `runner.run`. It retries:
    - `SemanticOutputValidationError` (schema), on any task that uses this runner;
    - `GroundingError` (normalize and decompose only);
    - the exact-message wrappers `_GraphRejection`, `_SufficiencyRejection` and `_CriticRejection` (`semantic.py:248-315`).

    Exact messages select fixed notes. A dynamic message gets a generic note. Every rejection is journaled to `recovery-attempts.jsonl`, and the rejected answer goes back as an untrusted `alpha_rejected_proposal` block. **This runner does not see checks that run after `runner.run` returns.** That is why run 6 died: `alignment.py:189` raises after the runner had already accepted the answer.
  - **ADR-053 `run_with_reask`** (`mcu/reference_reask.py:308-400`): 2 calls, fixed notes keyed by exact message, journaled, with an optional verdict guard.
  - **ADR-055 `reask_unit`** (`research/plan_reask.py:146-182`): the same mechanism, per MCU unit. It covers only the per-unit `check_unit` rejection. A schema rejection is raised by `runner.run` outside the `try` (`reference_reask.py:340`), so on a plain runner it is terminal.
  - **Phase 7 generic recovery:**
    - Batch roles: attempt 2 adds `RECOVERY_INSTRUCTION` (`adjudication/prompts.py:66-69`; `phase7_batches.py:254-289`).
    - Rebuttal and judge: `Phase7ModelAdapter._run`, 2 attempts (`phase7_model_adapter.py:127-206`).

    Neither form has a category, a rejected-proposal block or a verdict guard, and both retry **any** `ValueError` from validation.

## Step table (in run order)

Calls are given as "normal / code worst case (current code)" for the run-5 shape. Column "Prompt states rules?" compares the instruction text the model receives against every check the code applies to the answer. That text includes the runtime contract appended by `AlphaSemanticRunner` (`semantic.py:398-455`) and the DeepSeek task supplements (`deepseek.py:222-280`).

| # | Task (prompt version) | Answer validated at | Prompt states rules? (missing rules) | Retry with feedback today | Deterministic rejection that can end the run | Calls normal / worst |
|---|---|---|---|---|---|---|
| 1 | `normalize_idea` (`normalization-v1`) | In-runner `semantic.py:255-261`. Native: `intake/normalization.py:23-50`, `:64-66` | **Yes.** The exact-attribution contract is appended (`semantic.py:398-402`). One gap: the dynamic `unsupported material field: <path>` gets only the generic note | AlphaSemanticRunner, 3 attempts (schema + grounding) | "normalization prompt version mismatch" (`normalization.py:65`, after the runner returns); the 3rd rejection; provider failure | 1 / 3 |
| 2 | `assess_sufficiency` (`sufficiency-v1`) | In-runner `semantic.py:280-294`. Native: `intake/sufficiency.py:60-62`, `:139-140` | **Yes.** One excerpt per signal, plus the duplicate-attribution contract. An ungrounded signal silently lowers the ceiling and is not rejected (`sufficiency.py:65-89`) | AlphaSemanticRunner, 3 attempts (schema + "duplicate sufficiency attribution"). **There is no structural guard on `proposed_state` or the signals.** Only the note text asks the model to preserve them | "sufficiency prompt version mismatch" (`sufficiency.py:140`); the 3rd rejection | 1 / 3 |
| 3 | `decompose_a` (`decomposition-a-v2`) | In-runner `semantic.py:262-279`. Native: `mcu/decomposition.py:48-132`, `:185-187` | **Partial.** The contract lists the candidate grounding and graph rules. Missing: (a) a combination's statement must lie inside one of its own `source_support` excerpts, each of which is in the input ("unsupported combination", `:117`); (b) a combination relationship predicate needs support ("combination relationship predicate lacks input support", `:132`). Both are retried, but only with the generic note | AlphaSemanticRunner, 3 attempts | "decomposition strategy or prompt mismatch" (`decomposition.py:186`); the 3rd rejection | 1 / 3 |
| 4 | `decompose_b` (`decomposition-b-v2`) | As row 3 | As row 3 | As row 3 | As row 3 | 1 / 3 |
| 5 | `align_mcus` (`alignment-v1`), called only when an UNRESOLVED pair exists (`alignment.py:172`) | `mcu/alignment.py:183-189` | **No.** The prompt (`alignment.py:175-177`) does not list which pairs are UNRESOLVED: they are computed in code and never sent. It does not say "at most one mapping per (left, right) pair". A silent rule (`:128-141`) uses a mapping only if it is a complete feature bijection with identical scope and an identical directed-relation set; otherwise it is ignored, not rejected. **Being fixed (alignment-v2, other worktree).** | Schema only (AlphaSemanticRunner has no native hook for this task) | "alignment version mismatch" (`:184`); **"invalid semantic alignment references"** (`:189`), which ended run 6 | 0-1 / 3 |
| 6 | `plan_mcu_reconciliation` (`mcu-reference-plan-v3`) | `reference_critic.py:242-251`, which calls `construct_reconciliation` (`reference_reconciliation.py:84`, 36 constant `ValueError`s) | **Partial.** Most rules are in `REFERENCE_PLAN_INSTRUCTION`. These exist only as re-ask notes (`reference_reask.py:42-208`), not in the first prompt: <ul><li>route both endpoint features of a routed edge (`PLAN_EDGE_ENDPOINTS`)</li><li>a feature attachment must be inside its binding's scope (`PLAN_ATTACHMENT_SCOPE`)</li><li>GLOBAL means empty targets plus a CIR destination; TARGET needs at least 1 group</li><li>a carrier's text must contain the source fact verbatim</li><li>a CIR destination index must exist</li></ul> | ADR-053 (2 calls), and each call also gets AlphaSemanticRunner schema recovery | `PLAN_TERMINAL` (`reference_reask.py:212-237`); any unlisted or dynamic message; the 2nd noted rejection | 1 / 6 |
| 7 | `review_mcu_structure` (`mcu-structural-review-v3`) | `reference_critic.py:160-205`, guard `:146-157`. Post-step: `validate_context_retention` (`intake/pipeline.py:211`; `context_retention.py:31-87`) | **Partial.** Not stated: a context judgment must equal the binding's `scope` and `target_ids`, and its `source_support` must contain the binding's `source_value` verbatim (`reference_critic.py:178-189`). That check is terminal by design | ADR-053, plus the verdict guard `preserve_structural_verdicts` for `REVIEW_STRUCTURAL_SUPPORT` only | "context applicability/scope is unresolved; do not publish context-only graph"; "structural review re-ask changed a verdict"; the conservation messages (`REVIEW_TERMINAL`, `reference_reask.py:274-289`); every `context_retention.py` message | 1 / 6 |
| 8 | `assess_families` (`family-applicability-v1`) | `research/applicability.py:43-46`; inside schema validation, `research/models.py:32-37` | **Partial.** The prompt says "complete assessment matrix". It does not say exactly one row per (MCU, family) for all 9 families with no duplicates and only supplied MCU IDs. It does not say `exclusion_reason` must be set if and only if the row is NOT_APPLICABLE (a schema-level `ValueError`). Silent rule: an exclusion without SEMANTIC_INCOMPATIBILITY and verbatim quotes is downgraded to UNRESOLVED | **None** | "applicability must assess all families exactly once per known MCU" (`:46`); any schema error, including "exclusion is required only for NOT_APPLICABLE", surfaced as "invalid structured semantic output" | 1 / 1 |
| 9 | `plan_research` ×N, one per plausible MCU (`search-strategist-mcu-batch-v1`) | `planning.py:273-299`, `check_unit` `:112-151`, `validate_strategy` `:154-200`. Merged plan: `:233-242` | **Partial** (prompt plus the planner supplement, `deepseek.py:222-259`, covers most). Not stated: no two intents with the same branch, family and normalized text ("duplicate normalized intent"); intents never target a NOT_APPLICABLE row (only implied by "plausible") | ADR-055 for check rejections. **A schema rejection is terminal** (plain runner) | `PLAN_CHECK_TERMINAL`; unknown messages; the 2nd noted rejection; a merged-plan rejection (not attributable, terminal) | 5 / 10 |
| 10 | `criticize_search` (`search-critic-v1`; later rounds may use `search-critic-changed-mcus-v1`) | `critique.py:212`, `:285`; `_check_proposal` `:305-321`; `SearchPlanReview` validator `models.py:100-105` | **Partial.** The checklist-once rule is in the supplement (`deepseek.py:261-280`). Not stated: an issue's `mcu_id` and `query_ids` must exist in the whole plan; issue IDs must be unique and must not collide with application IDs `guard_<n>` and `carried_<id>` | **None** | "critic must examine the complete checklist"; "critic issue has unknown references"; "duplicate review issue IDs" (pydantic). **Verdict end, which must stay terminal:** BLOCKED, or still REVISE after 2 revisions, which raises "Phase 3 search-plan review blocked; see persisted reviews" (`application/research.py:126`) | 1 / 3 |
| 11 | `revise_search` ×(affected MCUs per round) (`search-reviser-mcu-slice-v1`) | `revision.py:213-232` (`check_unit`). Merged plan: `:277-287` | **Partial**, as row 9 | ADR-055 for check rejections; schema rejection terminal | As row 9 | 0 / 20 (2 rounds × 5 × 2) |
| — | Phase 4/5 retrieval, screening and evidence graph | — | — | — | No model call: no runner in `research_phase4.py`, `evidence_phase5.py` or `research/screening.py` | 0 / 0 |
| 12 | `map_evidence` (`evidence-mapper-v1`), per (target, source, version) | `evidence/mapping/mapper.py:95-127`; schema validators `mapping/prompts.py:49-69` | **Partial.** Not stated: each dimension at most once; each stated dimension needs a match, gap or conflict; RELATIONSHIPS and CONTROL_FLOW items need a `relationship`; at least one dimension. The prompt's "omit it rather than guessing" can produce an empty, rejected proposal | **None** | **Does not end the run.** The rejection degrades the candidate to `FAILED_MAPPING`, which is unassessable (`phase6_pipeline.py:462-497`). This is silent evidence loss. Messages are partly dynamic (`mapper.py:84-86`, `:111-113`) | about 5 / 45 (5 targets × 3 sources × 3 versions) |
| 13 | `verify_support` (`support-verifier-v1`) | `verifier.py:72`, which calls `gates.py:105-146`; schema validators `verification/prompts.py:46-72` | **Partial, close to no.** The prompt never mentions `PARTIALLY_SUPPORTED`, although the schema allows it, nor that it needs `supported_subset` and `unsupported_remainder` while every other state must omit them. Not stated: judge each commitment exactly once; SUPPORTED, PARTIALLY_SUPPORTED and CONTRADICTED must cite at least 1 passage | **None for rejections.** INSUFFICIENT_CONTEXT triggers at most 1 extra call with an expanded context (`verifier.py:126-250`). That is an outcome rule, not a rejection retry | **Ends the run**: it is not caught in `_assess_candidate`, and the run then fails in `vertical_slice.py:1223`. Messages: <ul><li>"Each commitment must be judged at most once"</li><li>"PARTIALLY_SUPPORTED requires the supported subset and the unsupported remainder"</li><li>"Scoped support fields belong only to PARTIALLY_SUPPORTED judgments"</li><li>dynamic: "Verifier must judge every material commitment exactly once; missing=[..] unknown=[..]", "Verifier cited passages that were not supplied: [..]", "Evidential judgment for <id> must cite at least one supplied passage"</li></ul> | about 5 / 90 (45 candidates × 2) |
| 14 | `phase7_batch_prosecution` (`p7-batch-prosecution-v2`) | `phase7_batch_model_adapter.py:131`, which calls `batch_prompts.py:171-199`, then `roles.py:282-303`; `needs.py:370-376` and `:540-634` | **Partial.** `IDENTITY_RULES` and `_BATCH` cover scope and IDs. Not stated: the Gate D external-fact-basis rules (`needs.py:147-237`) | Other: generic attempt 2 (no category, no rejected block, **no verdict guard**) | Two rejected rounds end Phase 7, and with it the run. The exact exception was not verified: it is probably a `StopIteration`/`RuntimeError` from `next()` at `phase7_batches.py:305-316` | 1 / 2 |
| 15 | `phase7_batch_defense` (`p7-batch-defense-v2`) | As row 14 (`roles.py:306`) | As row 14 | As row 14 | As row 14 | 1 / 2 |
| 16 | `phase7_rebuttal` (`p7-rebuttal-v3`), 1 per role per run | `phase7_model_adapter.py:265`; `roles.py:326-345` | **Partial**, as row 14 | Other: `Phase7ModelAdapter._run`, 2 attempts, generic | `Phase7ModelOutputError`: "Phase 7 proposal failed packet membership validation" or "Phase 7 model recovery exhausted"; the run fails (`phase7.py:691-727`) | 2 / 4 |
| 17 | `phase7_judge` (`p7-judge-rubric-v3`), 1 or 2 orders per dispute | `phase7_model_adapter.py:302`; `judge.py:273-337`, including `evaluate_gate_c` (`gates.py` around `:458-504`) | **Partial.** States the partition, basis and counterfactual rules. Not stated: the Gate D external-basis rules and the Gate C scope | Other, as row 16; **no verdict guard** | As row 16 | about 10 / about 20 (no constant bound) |
| — | Phase 8 report (`p8-fallback-v2`) | — | — | — | `max_report_calls=0` (`live_smoke.py:43`; `assessment.py:794-805`) | 0 / 0 |

## Totals (run-5 shape)

| Case | Calls |
|---|---|
| Normal, the critique passes first time | 37-38 |
| Normal, one revision round | 43-44 |
| Normal, two revision rounds (like run 5) | 49-50, **already over the 45 cap with no retry** |
| Current code worst case, every bounded retry firing | about 224. See the breakdown below |

Breakdown of the worst case:

| Stage | Calls |
|---|---|
| Intake | 12 |
| Alignment | 3 |
| Plan and review | 12 |
| Families | 1 |
| Planning | 10 |
| Critique | 3 |
| Revision | 20 |
| Phase 6 map | 45 |
| Phase 6 verify | 90 |
| Phase 7 batch | 4 |
| Phase 7 rebuttal | 4 |
| Phase 7 judges | about 20 |
| **Total** | **about 224** |

- The Phase 6 figure is a code maximum. With the metadata-only resolver there is probably one version per source, which gives 5 × 3 × 3 = 45 for Phase 6. That is unverified.
- ADR-054's figure of "5 × 3 × (1 + 3) = 60" for Phase 6 looks wrong on two counts. `verify_with_context_retry` makes at most 2 verifier calls with `max_expansions=2`, because the precheck already uses round 1 (`verifier.py:150-219`). And `max_versions_per_source=3` (`phase6_pipeline.py:413`) multiplies the candidates. This is a reading of the code and was not tested.
- The WireBudget (`assessment.py:326-328`) makes 45 the real bound: any run past it stops with `BudgetExhausted`.

## Steps with no feedback retry for their deterministic rejection

| Step | Effect of a rejection | Severity |
|---|---|---|
| `align_mcus` | Native check is outside the runner; ends the run (run 6) | being fixed by the prompt (alignment-v2) |
| `assess_families` | No retry at all | ends the run |
| `criticize_search` | No retry | ends the run |
| `verify_support` | No retry | ends the run; **riskiest**, because it runs about 5 times per run, the prompt omits PARTIALLY_SUPPORTED's rules, and 3 of its messages are dynamic |
| `map_evidence` | No retry | does not end the run, but silently loses candidate evidence |
| `plan_research`, `revise_search` | Schema rejection only (ADR-055 covers check rejections) | ends the run |

The Phase 7 roles do have a retry, but it is generic. It has no fixed note, no rejected block and no guard, and it retries any `ValueError`, including gate-adjacent ones. In effect it already re-asks with no protection against a changed verdict.
