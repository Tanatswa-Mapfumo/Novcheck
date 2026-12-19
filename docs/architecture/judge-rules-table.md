# Judge (and rebuttal) rules: where they are, what retry they get, what follows

Derived from the code on branch `claude/v5-fix-e` (ADR-099 commit), 19 December 2026, by reading `output_rules.py`, `rejection_messages.py`, the validators, `reask_guard.py`, `step_recovery.py` and `phase7_model_adapter.py`. Line numbers are of that commit. Referenced from [ADR-099](decisions/ADR-099-judge-no-decision-recorded.md).

## How to read the retry columns

A judge or rebuttal step makes at most two model calls (`phase7_model_adapter.py` `_run`). What attempt 2 is depends on the selector `phase7_step_recovery_note` (`step_recovery.py:44`):

| Selector | Attempt 2 (whole answer unless stated) |
| --- | --- |
| `generic-v1` (default; legacy profile) | The instruction plus the fixed `RECOVERY_INSTRUCTION` (`prompts.py:68`). No rule is named. |
| `named-rule-v1` | As generic, plus `Rejected rule: <rule>.` and the judge keep line `JUDGE_KEEP` (`step_recovery.py:50`, `named_step_note` `:107`). `<rule>` is the exact message if it is in `PHASE7_MESSAGES` (marked **N** below), otherwise the phrase "an unnamed validation check" (**U**). A schema refusal names its inner validator message when that message is in `PHASE7_MESSAGES`, else "the response did not match the output schema" (**S**) (`step_rejected_rule` `:76`). |
| `named-items-v1` | As named-rule-v1; for the two judge list rules (**L** below) it also lists the refused entries by field and position (`judge_items` `step_recovery.py:436`, `items_note`). |
| `patch-items-v1` (reference profile, `web/assessment.py:899`) | As named-rule-v1, except that for the two **L** rules with derivable entries attempt 2 asks only for the corrected lists, which the application writes into attempt 1 (`patch_instruction` `step_recovery.py:575`, `_run_patch`). |

Two profile facts apply on top of the selector:
- **Retry guard** (`reask_guard.judge_guard`, `rebuttal_guard`) runs only when the adapter has a `StepReask` (reference profile, `web/assessment.py:840`). It compares attempt 2 with attempt 1's facts; a difference ends the step.
- **Unreadable first answer**: with the guard on, if attempt 1's guarded facts cannot be read (`FactsUnreadable`), there is **no retry** (`phase7_model_adapter.py:468`, `:503`).

"After a failed retry": **today** every judge and rebuttal refusal after its retry raises `Phase7ModelOutputError` and the run ends (state FAILED). **ADR-099** (only with `phase7_judge_no_decision=record-v1`, judge task only) records a `JUDGE_NO_DECISION` for that dispute and order and continues; the refusal kind it stores is given in the last column. Without that selector, nothing changes.

## 1. Judge step validators (`validate=` of `EvidenceJudgeModelAdapter.judge`, `phase7_model_adapter.py:886`)

Order of checks: `clarify_unproved_gate_d` (needs.py:370), then `validate_judge_finding` (judge.py:273). Every row gets the same retry by selector: G = generic note; R/I/P = rule named as in the N/U column (I and P add entries or a patch only on **L** rows).

| Rule (exact message) | Where | Output rule | Named? | Today after retry | ADR-099 (record-v1) |
| --- | --- | --- | --- | --- | --- |
| Gap references differ from typed proposed content | needs.py:376 | need-gap-ids | N | run ends | recorded, VALIDATOR |
| Research gap scope differs from packet (gap origin check) | needs.py:343 | scope | N | run ends | recorded, VALIDATOR |
| Judge proposal contains forbidden authority fields | judge.py:281 | judge-groups | N | run ends | recorded, VALIDATOR |
| Judge proposal scope differs from packet arguments | judge.py:291 | scope | N | run ends | recorded, VALIDATOR |
| Judge proposal cites an absent or contradictory argument | judge.py:301 | judge-groups | N, **L** (ARGUMENT_RULE) | run ends | recorded, VALIDATOR, or PATCH if the patch fails |
| Judge proposal cites Phase 6 ID absent from target packet | judge.py:307 | judge-basis | N, **L** (BASIS_RULE) | run ends | recorded, VALIDATOR, or PATCH if the patch fails |
| Counterfactual scope differs from case packet | counterfactual.py:41 | scope | **U** | run ends | recorded, VALIDATOR |
| Counterfactual target is absent from packet | counterfactual.py:51 | scope | **U** | run ends | recorded, VALIDATOR |
| Counterfactual equivalence needs a nearest Phase 6 comparison | counterfactual.py:59 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR |
| Counterfactual nearest comparison is absent from target packet | counterfactual.py:63 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR |
| Counterfactual removed element is not a localized Phase 6 difference | counterfactual.py:71 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR |
| Counterfactual must completely account for remaining Phase 6 differences | counterfactual.py:73 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR |
| Judge counterfactual lacks its decisive nearest comparison | judge.py:318 | judge-counterfactual | N | run ends | recorded, VALIDATOR |
| Need/gap references must exactly match typed proposed content | needs.py:540 | need-gap-ids | N | run ends | recorded, VALIDATOR |
| Proposed need/gap IDs must be unique | needs.py:544 | need-gap-ids | N | run ends | recorded, VALIDATOR |
| Proposed need/gap has foreign target | needs.py:555 | scope | N | run ends | recorded, VALIDATOR |
| Input clarification scope differs from packet | needs.py:118 | scope | N | run ends | recorded, VALIDATOR |
| Research gap scope differs from packet | needs.py:132 | scope | N | run ends | recorded, VALIDATOR |
| Research gap comparison link is absent from packet target | needs.py:141 | gap-links | N | run ends | recorded, VALIDATOR |
| Research gap argument links must be unique | needs.py:143 | gap-links | N | run ends | recorded, VALIDATOR |
| Gate D external basis cannot label another gate | needs.py:147 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate A does not permit a comparable Gate D target | needs.py:166 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D research requires a typed external fact basis | needs.py:169 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis has foreign scope | needs.py:181 | scope | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis does not bind a defined contribution | needs.py:187 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis differs from request references | needs.py:192 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis lacks an unassessed source in Phase 6 | needs.py:205 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis lacks a verified source contradiction | needs.py:222 | gap-gate | N | run ends | recorded, VALIDATOR |
| Gate D external fact basis lacks uncertain external chronology | needs.py:237 | gap-gate | N | run ends | recorded, VALIDATOR |
| Proposed research gap links absent role argument | needs.py:561 | gap-links | N | run ends | recorded, VALIDATOR |
| Gate C target is absent from the sealed packet | gates.py:502 | none (not reachable from an answer that passed the scope check) | U | run ends | recorded, VALIDATOR (not expected) |
| Gate C judge finding has foreign scope | gates.py:519 | scope | **U** | run ends | recorded, VALIDATOR |
| Gate C judge cites absent Phase 6 evidence | gates.py:535 | judge-basis | **U** (judge.py:307 fires first for the same IDs, so in practice it is not reached) | run ends | recorded, VALIDATOR |

Since ADR-082 (in this branch) an unproved Gate C claim is no longer refused at gates.py; it is accepted and recorded as `judge_gate_c_claim_unproved`.

## 2. Judge schema constraints (attempt rejected by the runner, `structured.py:126`, strict JSON)

Retry: G generic; R/I/P name **S** "the response did not match the output schema", unless every error is one model-validator message in `PHASE7_MESSAGES` (then that message, `shared_value_error` batch_prompts.py:174). No items or patch for schema refusals. A schema refusal of attempt 2 → today run ends; ADR-099 recorded, SCHEMA.

| Constraint | Where |
| --- | --- |
| No extra keys anywhere; `schema_version` "0.1"; no NaN/inf | domain/base.py:8 (`ContractModel`) |
| `JudgeFinding` fields and types: `contract_kind` "phase7-judge-finding-v2", `finding_id`, three group lists, `phase6_basis_ids`, `reason` (string, required), `limitations`, need/gap ID lists and typed `input_needs`/`research_gaps`, `counterfactual` | judge.py:49-64 |
| `assessment_id`, context, snapshot, `target_id` present and typed | models.py:24-32 (`Phase7Scoped`, `TargetScoped`) |
| `proposed_gate_c` one of DIRECT_ESTABLISHED, SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA, NO_DIRECT_IN_REVIEWED_SCOPE, DISPUTED, UNASSESSABLE or null | roles.py:39 |
| `proposed_gate_d` one of SUBSTANTIVE, NON_SUBSTANTIVE, UNRESOLVED, NOT_APPLICABLE_TO_DIRECT or null | roles.py:46 |
| Input need: fields, `material_gate` "A"; validator "Input clarification must name missing input or structure" (N) | needs.py:20-35 |
| Research gap: `requesting_stage`, `gap_type`, `material_gate` B/C/D, `priority`, `evidence_families` enums; validator "Gate D research needs a missing prior-art reference" (N) | needs.py:62-94 |
| Gate D external basis: literal `question`, `significance_effect`, `missing_external_fact_type` | needs.py:39-61 |
| Counterfactual: `nearest_comparison_id` key required (nullable), `removed_element` and `reason` strings, `substantial_equivalence_after_removal` bool or null | counterfactual.py:11-21 |

## 3. Judge retry guard (`judge_guard`, reask_guard.py:324-389; reference profile only)

Applies to attempt 2 only. Refusal (`StepVerdictChanged`, message "step re-ask changed a verdict or finding") → today run ends; ADR-099 recorded, GUARD. An unreadable fact in attempt 1 → no retry at all → today run ends; ADR-099 recorded, UNREADABLE (one attempt).

| Guard rule | Where |
| --- | --- |
| Each supplied argument keeps its accepted/rejected/uncertain group | reask_guard.py:377-378 |
| An argument attempt 1 listed in two groups may settle only as uncertain | reask_guard.py:374-376 |
| Same `proposed_gate_c`, `proposed_gate_d`, same packet-held `phase6_basis_ids`, same needs (need target and gate; gap target, gap_type, requesting_stage) | reask_guard.py:379-380 |
| Counterfactual present in both or neither | reask_guard.py:381-382 |
| Same `removed_element`, `substantial_equivalence_after_removal` and (if packet-held) `nearest_comparison_id` | reask_guard.py:383-387 |
| Facts unreadable: a group, basis or needs value that is not a list of strings/objects | reask_guard.py:70, 77, 84 |
| Facts unreadable: counterfactual not an object, equivalence not a bool | reask_guard.py:348, 351 |
| Facts unreadable: gate C/D, `removed_element`, need/gap text fields not strings | runtime/semantic/reask.py:221 (`json_text`) |
| patch-items-v1 only: the patch cannot be read or applied ("Phase 7 list patch could not be applied") | phase7_model_adapter.py:616, 627 (ADR-099: PATCH) |

## 4. Judge checks outside the step (no retry; ADR-099 does not change them)

| Check | Where | What happens |
| --- | --- | --- |
| Judge cannot declare direct applicability without a Phase 6 direct chain (judge-gates rule) | gates.py:768, in the final gate pass (phase7.py:561) | Run ends, today and under ADR-099 (ADR-078 would make it unresolved; not merged here). |
| Provider failure, an unreadable provider answer (ADR-060), a ValueError from the provider | structured.py:111-122; phase7_model_adapter.py `validating` flag | Run ends, today and under ADR-099. |
| Configuration changed / audit missing / stored first answer differs from its audit | phase7_model_adapter.py `_INTEGRITY_MESSAGES`, `_run_patch` | Run ends, today and under ADR-099. |
| Budget, spend and deadline stops (`before_dispatch`, `BudgetExhausted`) | phase7_roles.py, application/phase7_budget.py | Run ends, today and under ADR-099. |
| Store authority checks of a judge run (obsolete dispute, ID, rubric, configuration) | phase7_store.py:1146, 1171 | Run ends, today and under ADR-099. |
| Judge order/rubric/arguments differ (application input) | phase7_model_adapter.py:869, 871 | Raised before any call; run ends. |

## 5. Rebuttal rules (ADR-099 does not cover rebuttals: every row still ends the run after its retry)

Validators (`validate` in `RebuttalModelAdapter.propose`, phase7_model_adapter.py:798): `clarify_unproved_gate_d`, `validate_rebuttal_case` (roles.py:426), then the ADR-091 link check. **L** rows get entries under named-items-v1 and a patch under patch-items-v1 (`rebuttal_items` step_recovery.py:380).

| Rule | Where | Named? |
| --- | --- | --- |
| Gap references differ from typed proposed content | needs.py:376 | N |
| Role proposal scope differs from the case packet | roles.py:259 | N |
| Need/gap rules of section 1 (needs.py:118-237, 540-561) | needs.py | N |
| Rebuttal must name a dispute and an argument | roles.py:431 | N |
| Rebuttal links must be unique | roles.py:435 | N, **L** |
| Role citation IDs must be unique | roles.py:282 | N, **L** |
| Role comparison ID is absent from the packet target | roles.py:289 | N, **L** |
| Role citation requires a packet comparison ID | roles.py:298 | N |
| Role source ID / source version ID / passage ID is absent from its packet comparison | roles.py:319, 321, 323 | N, **L** |
| Role graph relation ID is absent from authorized packet relations | roles.py:325 | N, **L** |
| Rebuttal links differ from validated dispute arguments (ADR-091; the retry note adds the gap-links sentence only for p7-rebuttal-v6) | phase7_model_adapter.py:808 | N |
| Schema: `RebuttalCase` fields, `role` PROSECUTOR/DEFENDER, nested needs and gaps as in section 2 | roles.py:182-198 | S |
| Guard: same `role`, `target_id` and needs (links may change); role not PROSECUTOR/DEFENDER is unreadable | reask_guard.py:290-305 | — |

## Not determined

- Which roles can reach each message is by reading (as `output_rules.py` says); no test proves reachability. In particular whether gates.py:502 and gates.py:535 can ever fire inside the judge step was not proved, only argued.
- The exact text of the ADR-084 items for every argument shape was not enumerated; see `judge_items` and `items_note`.
- The batch first-pass rules (prosecution and defence) are out of scope here.
