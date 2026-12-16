# Named structural-support re-ask and the re-ask audit of the pre-final steps

- Date: 16 December 2026. Branch `claude/review-named-support` from `a768bde`. ADR: [ADR-073](../architecture/decisions/ADR-073-named-structural-support-reask.md) (Proposed).
- No paid calls. Run 12's saved answers were read offline only; this note quotes IDs and rule texts, never the idea text.

## 1. What run 12 showed

Recovery rows of job `13532b3f…`: `decompose_a` attempt 1 schema-rejected at `candidates[2].mcu.unresolved_questions` (path named, recovered on attempt 2); `review_mcu_structure` attempts 1 and 2 both `REVIEW_STRUCTURAL_SUPPORT`, second answer byte-identical to the first. The construction had 0 context bindings. The classifier of ADR-073 reports RELATIONSHIP_PRESERVATION as JOINED and the other five tests as valid. Replacing only that excerpt (whole input, or each sentence it touched as its own excerpt) passes `_validate_review` and `preserve_structural_verdicts`, and a two-call re-ask with that repair is accepted.

## 2. Can each step's re-ask name the item that failed?

Two re-ask mechanisms exist on the reference path:

- **AlphaSemanticRunner** (normalize, sufficiency, decompose_a/b, align, and schema recovery inside the plan and review calls; `web/semantic.py:566-700`): up to 3 attempts (align 2). A schema rejection names sanitized paths (field names and indices), so the model knows the item. A native rejection adds a fixed category note and the sentence "Native extractive/decomposition grounding rejected the proposal": no item named.
- **run_with_reask / StepReask** (plan, review, family assessment, research planning, critique): 2 attempts. Schema rejections list paths; check rejections carry one fixed note per message: no item named, except the support re-ask after ADR-073.

| Rank | Step | Fixed-text re-ask (category) | Attempts | Names the item? | Why it can end a run |
|---|---|---|---|---|---|
| 1 | review_mcu_structure | context binding format: excerpt not literal, no excerpt holding `source_value`, `target_ids` order, `scope` differs (all raise the same "context applicability/scope is unresolved" message) | 1, terminal | no re-ask at all | Format slips are lumped with the scientific UNRESOLVED outcome, so they are never re-asked. The prompt does not state the `source_value` and order rules. Bites only when the plan has a CONTEXT_ONLY source (run 12 had none). Splitting the message is a validator change: owner decision. |
| 2 | research planning (per unit) | RESEARCH_RELATIONSHIP_TERMS, RESEARCH_HISTORICAL_TERMS, RESEARCH_PROVIDER_SYNTAX, RESEARCH_BRANCH_ACCOUNTING and 11 more | 2 | no (query and branch not named) | Lexical rules on every query of 5 to 8 unit calls; run 5 ended on the relationship rule before retries existed. A fault in one of dozens of queries is hard to find from a fixed note. |
| 3 | decompose_a / decompose_b | MATERIAL_MCU_NOT_IN_SUPPORT, FEATURE_CONCEPT_NOT_IN_SUPPORT, RELATION_NOT_IN_SUPPORT, SUPPORT_NOT_IN_ORIGINAL | 3 | no (candidate and field not named) | Same verbatim-substring class as run 12's failure, across about six material fields per candidate. Three attempts soften it. |
| 4 | plan_mcu_reconciliation | PLAN_RESOLUTION_INVENTORY, PLAN_SPLIT_GROUPS, PLAN_CONTEXT_BINDINGS and the rest | 2 | no (resolution or group not named) | Runs 1 and 2 ended here before retries; rules are structural and many. |
| 5 | normalize_idea | EXACT_ATTRIBUTION_REQUIRED | 3 | no (field_path not named) | Exact-match attribution for every populated field; one long note covers all. |
| 6 | align_mcus | ALIGNMENT_REFERENCES | 2 | no (pair not named) | Run 6 ended here; the context lists the unresolved pairs, and the guard bounds the retry. |
| 7 | critique | CRITIC_REFERENCES, CRITIC_ISSUE_CAP, CRITIC_ISSUE_TEXT, CRITIC_SEVERITY_ORDER, CRITIC_RESERVED_ID and the rest | 2 | no (issue not named) | Mostly countable rules; a failed plan review is recorded and the run continues (ADR-062), but a rejected critic answer is not. |
| 8 | family applicability | FAMILY_MATRIX, FAMILY_EXCLUSION_REASON | 2 | no (row not named) | Simple matrix; guarded. |
| 9 | sufficiency | DUPLICATE_SUFFICIENCY_ATTRIBUTION | 3 | no | One simple rule. |
| 10 | review_mcu_structure | REVIEW_DIGEST_BINDING, REVIEW_BINDING_INVENTORY, REVIEW_TEST_INVENTORY, REVIEW_TEST_REFERENCE | 2 | no | Copy-from-context rules; low risk. |

The ranking is a judgement from the rule count, how exact each rule is, past failures and attempts, not a measurement.

**How to name items without model text:** the ADR-073 pattern (re-run the failing check outside the validator and emit only enum values, schema field names, list positions and fixed phrases) fits ranks 2 to 5. Model-authored IDs (query_id, candidate IDs, group IDs) must not be echoed; positions such as "intents[4]" or "candidates[2].mcu.mechanism" carry the same information.

## 3. Should the review prompt also change?

Not now. The prompt already states the rule (`reference_prompts.py:54-79`), run 11 and every job from 12 to 15 December passed this step first time, and run 12's failure is a single near-miss quote that the named re-ask repairs for one extra call only when it happens. A prompt change alters the first request of every run and its hash-bound version, so it would need a new version, re-recorded fixtures and a re-probe. Worth adding one sentence ("quote one whole sentence, or the whole input; never join or shorten") the next time the review prompt is versioned for another reason.
