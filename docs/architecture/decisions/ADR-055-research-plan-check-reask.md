# ADR-055: One bounded re-ask per per-MCU research planning or slice-revision call

- Status: DRAFT. Needs owner acceptance and an independent review before any paid run uses it.
- Date: 13 December 2026
- Scope: `research/plan_reask.py` (new), `research/planning.py`, `research/revision.py`, `application/research.py` (artifact only), `mcu/reference_reask.py` (keyword parameters with ADR-053 defaults). Prompts, schemas, `validate_strategy`, the `ResearchPlan` validators and the legacy single-call path are unchanged.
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
