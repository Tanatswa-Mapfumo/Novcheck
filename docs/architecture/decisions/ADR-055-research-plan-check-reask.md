# ADR-055: One bounded re-ask per per-MCU research planning or slice-revision call

- Status: DRAFT. Needs owner acceptance and an independent review before any paid run uses it.
- Date: 13 December 2026
- Scope: `research/plan_reask.py` (new), `research/planning.py`, `research/revision.py`, `application/research.py` (artifact only), `mcu/reference_reask.py` (keyword parameters with ADR-053 defaults). Part B adds `research/critique.py` (`review_changed`, new prompt `search-critic-changed-mcus-v1`) and the round logic in `research/revision.py`. Existing prompts, schemas, `validate_strategy`, the `ResearchPlan` validators and the legacy single-call path are unchanged.
- Builds on ADR-053 (re-ask style) and ADR-054 (per-MCU planning and slice revision).

## Context

Live run 5 (reference profile, ADR-054) failed after the second slice-revision round: the unchanged `validate_strategy` rejected the merged plan with "relationship search must include the relation, not only nouns" (`research/planning.py`). One slice's RELATIONSHIP query lost its relation, and the whole run was lost to a single lexical slip that a fixed note can name. The calls were plan_research 5, criticize_search 2 (REVISE twice) and revise_search 10 (5 slices × 2 rounds).

## Decision

- **Gate.** Only the `per_mcu_batches=True` path (ADR-054, reference profile) re-asks. The legacy single `plan_research` call and the whole-plan `revise_search` call are byte-identical and never re-ask.
- **Per-unit check.** Each unit's output (one MCU's planning batch, or one revised slice) is checked on its own by `planning.check_unit` before it is merged:
  1. `require_single_mcu_output` (foreign MCU, foreign combination);
  2. re-keying to `qry_m{i}_` exactly as before;
  3. a one-MCU `ResearchPlan` (that MCU, its applicability rows, its combination IDs);
  4. the unchanged `validate_strategy` on that one-MCU plan, with that MCU as context.

  Every rule of `ResearchPlan.valid_references` and `validate_strategy` is per branch `(mcu_id, evidence_family)` or per intent, and the `qry_m{i}_` prefixes keep units' IDs disjoint (`qry_m1_…` never equals `qry_m11_…`). So a rejection here is attributable to exactly this MCU, and units that each pass cannot make the merge fail. The merged plan is still validated unchanged afterwards (`ResearchPlan` + `validate_strategy`). If that merged check fails anyway, it is not attributable and is terminal, with no re-ask (a test forces this case).
- **Re-ask.** `check_unit` is the `check` of ADR-053's `run_with_reask`, called through `plan_reask.reask_unit` with:
  - policy `alpha-research-plan-reask-v1`, rejected-proposal label `research_rejected_proposal`, judge "research plan check (validate_strategy)";
  - `PLAN_CHECK_NOTES`: an exact native message selects a fixed, application-authored `(category, note)`. The note is appended to the unchanged instruction (`STRATEGIST_BATCH` or `REVISER_SLICE`) in ADR-053's feedback form, so the prompt versions are unchanged, as in ADR-053;
  - the rejected proposal only as an untrusted context block. Raw exception text never enters the instruction.
- **Terminal.** A rejection is re-asked only if the error's type is exactly `ValueError` and its message is a key of `PLAN_CHECK_NOTES`. Everything else is terminal: unknown or dynamic messages, subclasses, `PLAN_CHECK_TERMINAL`, provider failures, budget denials, deadlines and cancellation. A `ResearchPlan` validator error arrives as a pydantic `ValidationError`. Only when it holds exactly one `value_error` whose cause is exactly `ValueError` is that cause re-raised for lookup (`native_value_error`). Any other `ValidationError` is terminal.
- **One retry per unit call.** `MAX_ATTEMPTS = 2` per unit call. A second rejection is terminal. A run stops at the offending unit, so later MCUs are not called.
- **Counting and logging.** Each re-ask is an ordinary `runner.run` call through the same provider, `WireBudget` and audits. Each noted rejection:
  - appends a `PlanRecovery` (task, mcu_id, attempt, category, will_retry) to `SearchStrategist.recoveries` or `SearchPlanReviser.recoveries`;
  - `Phase3ResearchComponents.prepare` writes `phase3/plan_recoveries.jsonl` when there is at least one, also when the run stops there;
  - is journaled in `recovery-attempts.jsonl` when the runner implements `NativeRejectionJournal` (as `AlphaSemanticRunner` does). The live research runners are plain `SemanticRunner`s, so the artifact above is their log.
- `run_with_reask` gains `policy`, `rejected_label` and `on_rejection` keyword parameters. Their defaults are ADR-053's, so the reference plan and review requests are byte-identical.

## Message coverage

`tests/unit/research/test_plan_reask.py::test_every_plan_check_message_is_classified_exactly_once` scans the source with `ast`: it takes every constant `ValueError` message raised in `validate_strategy`, `require_single_mcu_output`, `validate_mcu_context` and the `ResearchPlan` class. It asserts that this set equals `PLAN_CHECK_NOTES ∪ PLAN_CHECK_TERMINAL`, that the two are disjoint, that no note repeats its message, and that every category is `RESEARCH_*`.

| Message | Classification |
|---|---|
| every plausible branch needs diverse queries and explicit omissions | note `RESEARCH_BRANCH_ACCOUNTING` |
| duplicate query-family omission | note `RESEARCH_DUPLICATE_OMISSION` |
| relationship search must include the relation, not only nouns | note `RESEARCH_RELATIONSHIP_TERMS` (run 5) |
| historical queries require changed terminology | note `RESEARCH_HISTORICAL_TERMS` |
| combination queries require a separate combination reference | note `RESEARCH_COMBINATION_REFERENCE` |
| filters need explicit CIR constraints; cutoff belongs to compilation | note `RESEARCH_FILTERS` |
| an MCU batch may plan only for its supplied MCU | note `RESEARCH_FOREIGN_MCU` |
| an MCU batch may reference only its supplied combinations | note `RESEARCH_FOREIGN_COMBINATION` |
| duplicate query IDs | note `RESEARCH_DUPLICATE_QUERY_ID` |
| duplicate normalized intent | note `RESEARCH_DUPLICATE_INTENT` |
| intent targets unknown or excluded branch | note `RESEARCH_EXCLUDED_BRANCH` |
| unknown combination reference | note `RESEARCH_UNKNOWN_COMBINATION` |
| unknown omission branch | note `RESEARCH_UNKNOWN_OMISSION_BRANCH` |
| MCU validation context must match the plan exactly | terminal (application input) |
| duplicate MCU IDs; duplicate applicability branch; unknown applicability MCU | terminal (application input) |
| actual PASS review artifact required; review does not bind this plan; orphan review reference | terminal (review binding, never set by a unit) |

The notes state each rule as the code enforces it. They never suggest weakening a query to pass. The critic still judges meaning, and its deterministic RELATIONSHIP_GAP and HISTORICAL_GAP guards are unchanged.

## Call budget (reference profile, run-04 shape: 5 plausible MCUs)

| Stage | Before (ADR-054) expected / worst | After expected / worst |
|---|---|---|
| plan_research | 5 / 5 | 5 / 10 (one re-ask per unit) |
| criticize_search | 1 / 3 | 1 / 3 (unchanged) |
| revise_search | 0 / 10 (2 rounds × 5) | 0 / 20 (2 rounds × 5 × 2) |

"Expected" assumes no rejection. Each re-ask is contingent and is reserved by the wire budget when it happens. It is not added to the BEFORE_RESEARCH known tail (`phase3_known_tail`), as in ADR-053. A run-5-like failure now costs one extra revise_search call (about the same size as the failed one) instead of the whole run. The 45-call live-smoke cap and the spend stop still bound the worst case.

## Consequences

- One lexical slip per unit call no longer ends the run. A unit that repeats it is terminal after 2 calls.
- Rejections are found before the merge. A rejected batch therefore stops planning at that MCU, while before this change all batches ran and the merged plan failed.
- If this ADR is rejected, revert the commit. The flow returns to ADR-054's single attempt per unit.

## Part B: re-critique only the MCUs a revision changed (per-MCU path only)

Run 5 spent $0.67 of $0.96 on revision and re-critique. One reason is that every `criticize_search` call re-reads the whole plan.

### Decision

- Round 0 of `review_and_revise` is always the full, unchanged critic call (`search-critic-v1`) on the whole plan.
- Before each later round, `revision.scoped_recritique(prior_plan, prior_review, plan)` computes `changed`: the MCUs whose slice (intents and omissions, in order) differs from the plan the prior review judged. The rest of that round is either a full critique or a scoped one.
  - **Full critique** (unchanged path) when any of these holds:
    - `changed` is empty;
    - every plausible MCU changed;
    - the MCU set or applicability differs;
    - the prior review has any non-INFO issue that is plan-wide, meaning it names no MCU and no query ID. Such an issue needs the whole plan judged again.
  - **Scoped critique** otherwise: `SearchPlanCritic.review_changed`. It is one `criticize_search` call with the new prompt `search-critic-changed-mcus-v1` (`CRITIC_SCOPED` = v1 + a scope paragraph, schema `ScopedCriticProposal`). Its context:
    - `idea`;
    - `critique_scope` = `{changed_mcu_ids, mcu_count}`;
    - `mcus` and `applicability` for the changed MCUs;
    - `plan`: the changed MCUs' complete slices;
    - `plan_context`: every other MCU's current queries as `{query_id, mcu_id, evidence_family, query_family, text}`.
- The scoped review's issues are made from three sources:
  1. the scoped critic's issues, validated as before: complete checklist, and every MCU and query reference must exist in the **whole** plan;
  2. **carried** issues: every issue of the prior review, of any severity, whose MCUs (from `mcu_id` and `query_ids`) are all unchanged. These keep their severity and are renamed `carried_<id>`. Prior deterministic-guard issues are excluded here because the guards are recomputed;
  3. `deterministic_issues` on the **whole** current plan.

  The status rule is unchanged: a model PASS with any MATERIAL issue (carried ones included) becomes REVISE. BLOCKED stays BLOCKED. The review binds the whole plan's hash.
- The task name stays `criticize_search`, so the DeepSeek critic supplement still applies. Its phrase "across the whole supplied plan" then covers the changed slices plus `plan_context`.
- Gate: only when `reviser.per_mcu_batches`. The legacy loop always makes full critic calls (test).
- Unchanged: the number of rounds (`max_revisions=2`), what counts as MATERIAL, `affected_mcus`, and the full critic prompt.

### Why no unit escapes critique

- **Every MCU is critiqued at least once in full-plan context.** Round 0 is always a full critique of the plan as planned, and any round may fall back to a full critique.
- **Any MCU whose slice changed is critiqued again.** A round's review is either full, which covers every MCU, or scoped with `critique_scope` equal to exactly the changed set. `changed_mcus` compares every MCU's slice, so no change goes uncompared, whichever unit the reviser was asked to revise.
- **An unchanged MCU** is identical to content that a review already judged. That review's issues about it are carried forward with their original severity, so a MATERIAL issue still blocks PASS and still selects that slice for revision. The deterministic guards are recomputed for it in every round.
- **Trade-off (stated, not hidden).** An unchanged MCU is not shown to the critic again in full, so a new problem the critic missed earlier in an unchanged slice is not looked for. Before this change, a fresh full call might have found it by chance. This is not a relaxation of any rule: no issue is dropped and no severity changes. But it does mean fewer chances for the critic to notice something.

### How cross-MCU issues stay detectable

1. The scoped critic sees every other MCU's queries (`plan_context`). It is told to report problems that involve a changed MCU together with another MCU, citing query IDs from both. Its issues may reference any MCU or query in the whole plan, and `affected_mcus` then selects every MCU they touch for revision (test).
2. A prior issue that touches both a changed MCU and an unchanged one is not carried. It is judged again with the changed slice in full and the others in `plan_context`.
3. A prior plan-wide non-INFO issue forces a full critique.
4. The deterministic guards always run on the whole plan.

### Measured input size (run-04 shape, test fixture texts)

Shape: 5 MCUs × 9 evidence families, 9 query families queried + 2 omitted per branch, so 405 intents and 90 omissions. The numbers are character counts of the actual context blocks. Tokens are estimated at about 4 characters per token, which is an estimate and was not measured on the wire.

| Critic call in a later round | Input chars | ≈ tokens | vs full |
|---|---|---|---|
| Full (today, every round) | 209,918 | 52.5k | 1.00 |
| Scoped, 1 of 5 MCUs changed | 96,744 | 24.2k | 0.46 |
| Scoped, 2 of 5 changed | 125,193 | 31.3k | 0.60 |
| Scoped, 3 of 5 changed | 153,642 | 38.4k | 0.73 |
| Scoped, 4 of 5 changed | 182,091 | 45.5k | 0.87 |
| All 5 changed | full call | 52.5k | 1.00 |

There is no saving when a round revises and changes every MCU. That is what run 5 did when every slice was revised. The saving appears when the critic's issues are scoped to some MCUs. `plan_context` is the price of cross-MCU detection: 52.8k characters when 4 MCUs are unchanged.

### Proposal (not built): smaller revise_search calls

One slice call in the same shape is about 42.2k input characters (≈10.5k tokens):

| Block | Chars |
|---|---|
| slice | 38,838 (intents 33,489, omissions 3,136, applicability 2,122) |
| idea | 988 |
| review (3 issues) | 830 |
| instruction | 768 |
| mcus | 672 |

Its output repeats the whole slice: ≈36.7k characters, about 9.2k tokens.

The call already carries only its own slice, its issues and the plan-wide issues. Dropping more of the input would remove intents the model must reproduce, so there is little left to cut on the input side. The real saving is on output, with a **patch** schema: return only the replaced or added intents, the IDs to drop, and the changed omissions. The application would merge the patch into the slice, and the per-unit check would run unchanged on the merged slice. For a typical 3-issue correction this would cut output from about 9k to under 1k tokens and the input by nothing.

It is not built here, because it needs a new prompt version, a new schema, merge rules (ID collisions, deletion of a branch's last query) and its own review. It is not "small and clearly safe".

### Call budget (Part B)

| Stage | Expected calls / worst | Input per later critic call |
|---|---|---|
| criticize_search | 1 / 3 (unchanged) | full, or 0.46 to 0.87 × full when 1 to 4 of 5 MCUs changed |
| plan_research, revise_search | as in Part A | unchanged |

Call counts do not change. Only the input of the second and third critic calls shrinks.
