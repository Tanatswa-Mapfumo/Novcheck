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

## How to read the visibility columns ("Stated in request", "Valid choices visible")

Added 19 December 2026 on branch `claude/v5-cf-choices`, from the requests as built for rubric `p7-judge-rubric-v6` and `p7-rebuttal-v6` with `compact-role-display-v1`, and a judge request rendered on the `build_packet` fixture of `tests/unit/adjudication/test_roles.py` (target `mcu_control`).

- The judge request (`EvidenceJudgeModelAdapter.judge`) is: the system instruction `JUDGE_INSTRUCTION_V6`; the block `case_packet` (`render_compact_display`, role JUDGE; v1 records `target_ids` but renders the **complete** packet, every target included); `blinded_arguments`; `counterfactual_choices`. The rebuttal request (`RebuttalModelAdapter.propose`) is `REBUTTAL_INSTRUCTION_V6`, `case_packet`, `selected_disputes`, `selected_dispute_arguments` (when disputes are passed) and `other_case`. The JSON schema (`model_json_schema()` of the output model) goes with each call.
- **R*n*** is the numbered output rule *n* of that instruction. Judge: R1 scope, R2 need-gap-ids, R3 input-need, R4 gap-links, R5 gap-gate, R6 no-comparison-target, R7 judge-groups, R8 judge-basis, R9 judge-gates, R10 judge-counterfactual. Rebuttal: R1-R5 as the judge, R6 citations, R7 no-comparison-target, R8 rebuttal-links. Capitalised names (SCOPE, TARGET INDEX, COMPARISONS, PASSAGES, GATE D EXTERNAL FACT BASES) are sections of the `case_packet` block.
- "Stated": **yes** = the rule is said in the instruction, schema or a block; **partly** = only implied, or said in words that do not match any field the model sees. "Valid choices visible": **yes** = the exact strings or IDs to use are in the named place; **no** = they are not in the request; **n/a** = nothing to choose (a uniqueness or self-consistency rule).
- Guard rows are about attempt 2. `JUDGE_KEEP` and `REBUTTAL_KEEP` are sent only under the named selectors; the guard itself runs only in the reference profile (patch-items-v1), so the named text is always there when the guard runs.

## 1. Judge step validators (`validate=` of `EvidenceJudgeModelAdapter.judge`, `phase7_model_adapter.py:886`)

Order of checks: `clarify_unproved_gate_d` (needs.py:370), then `validate_judge_finding` (judge.py:273). Every row gets the same retry by selector: G = generic note; R/I/P = rule named as in the N/U column (I and P add entries or a patch only on **L** rows).

| Rule (exact message) | Where | Output rule | Named? | Today after retry | ADR-099 (record-v1) | Stated in request | Valid choices visible |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gap references differ from typed proposed content | needs.py:376 | need-gap-ids | N | run ends | recorded, VALIDATOR | yes, R2 | n/a (IDs the model writes) |
| Research gap scope differs from packet (gap origin check) | needs.py:343 | scope | N | run ends | recorded, VALIDATOR | yes, R1 | yes: SCOPE line of `case_packet`; target IDs on the TARGET INDEX |
| Judge proposal contains forbidden authority fields | judge.py:281 | judge-groups | N | run ends | recorded, VALIDATOR | yes, R7 ("only the finding fields"); schema `additionalProperties: false` | yes: schema property names (in practice the schema refuses extra keys first) |
| Judge proposal scope differs from packet arguments | judge.py:291 | scope | N | run ends | recorded, VALIDATOR | partly: R1 says "the target_id of the case it belongs to"; nothing says the finding's target_id must be the target_id of the blinded arguments | yes: `target_id` in each `blinded_arguments` entry and in `counterfactual_choices`; scope IDs on SCOPE |
| Judge proposal cites an absent or contradictory argument | judge.py:301 | judge-groups | N, **L** (ARGUMENT_RULE) | run ends | recorded, VALIDATOR, or PATCH if the patch fails | yes, R7 | yes: `argument_id` of both `blinded_arguments` entries |
| Judge proposal cites Phase 6 ID absent from target packet | judge.py:307 | judge-basis | N, **L** (BASIS_RULE) | run ends | recorded, VALIDATOR, or PATCH if the patch fails | partly: R8 allows "their cited passage IDs", but no field in the request is called that; a comparison's cited passages are its COMPARISONS row `edge.passage_ids` unless a `cited_passage_ids` key is shown (a convention stated only in a code comment, compact_display.py:552), and PASSAGES also shows passages cited only by other targets' comparisons | yes: comparison and relation IDs on this target's TARGET INDEX lines; passage IDs printed in full in its COMPARISONS rows |
| Counterfactual scope differs from case packet | counterfactual.py:41 | scope | **U** | run ends | recorded, VALIDATOR | yes, R1 (names the counterfactual) | yes: SCOPE; `counterfactual_choices.target_id` |
| Counterfactual target is absent from packet | counterfactual.py:51 | scope | **U** | run ends | recorded, VALIDATOR | yes, R1 | yes: `counterfactual_choices.target_id` |
| Counterfactual equivalence needs a nearest Phase 6 comparison | counterfactual.py:59 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR | yes, R10 (null nearest always rejected; no comparison → counterfactual null) | yes: `nearest_comparison_id` values in `counterfactual_choices` |
| Counterfactual nearest comparison is absent from target packet | counterfactual.py:63 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR | yes, R10 | yes: `counterfactual_choices` |
| Counterfactual removed element is not a localized Phase 6 difference | counterfactual.py:71 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR | yes, R10 (copy exactly from choices) | yes: `counterfactual_choices[].choices` |
| Counterfactual must completely account for remaining Phase 6 differences | counterfactual.py:73 | judge-counterfactual | **U** | run ends | recorded, VALIDATOR | yes, R10 | yes: `counterfactual_choices[].choices` |
| Judge counterfactual lacks its decisive nearest comparison | judge.py:318 | judge-counterfactual | N | run ends | recorded, VALIDATOR | yes, R10 ("also appears in phase6_basis_ids") | yes: `counterfactual_choices` IDs, to copy into `phase6_basis_ids` |
| Need/gap references must exactly match typed proposed content | needs.py:540 | need-gap-ids | N | run ends | recorded, VALIDATOR | yes, R2 | n/a |
| Proposed need/gap IDs must be unique | needs.py:544 | need-gap-ids | N | run ends | recorded, VALIDATOR | yes, R2 | n/a |
| Proposed need/gap has foreign target | needs.py:555 | scope | N | run ends | recorded, VALIDATOR | partly: R1 "the target_id of the case it belongs to" has no case for a judge; R4/R5 speak of a gap's "own target", and the display shows every target (compact display v1 is not restricted to the judged target) | yes: `target_id` in `blinded_arguments` and `counterfactual_choices` |
| Input clarification scope differs from packet | needs.py:118 | scope | N | run ends | recorded, VALIDATOR | yes, R1 | yes: SCOPE line of `case_packet`; target IDs on the TARGET INDEX |
| Research gap scope differs from packet | needs.py:132 | scope | N | run ends | recorded, VALIDATOR | yes, R1 | yes: SCOPE line of `case_packet`; target IDs on the TARGET INDEX |
| Research gap comparison link is absent from packet target | needs.py:141 | gap-links | N | run ends | recorded, VALIDATOR | yes, R4 | yes: the gap target's TARGET INDEX line |
| Research gap argument links must be unique | needs.py:143 | gap-links | N | run ends | recorded, VALIDATOR | yes, R4 | n/a |
| Gate D external basis cannot label another gate | needs.py:147 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 ("gate B or C has external_fact_basis null") | n/a |
| Gate A does not permit a comparable Gate D target | needs.py:166 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (Gate D only for a target with a listed basis) | yes: GATE D EXTERNAL FACT BASES line (lists only bases that pass) |
| Gate D research requires a typed external fact basis | needs.py:169 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 | yes: GATE D EXTERNAL FACT BASES line |
| Gate D external fact basis has foreign scope | needs.py:181 | scope | N | run ends | recorded, VALIDATOR | yes, R1 and R5 (copy exactly) | yes: GATE D EXTERNAL FACT BASES line |
| Gate D external fact basis does not bind a defined contribution | needs.py:187 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (copy exactly) | yes: GATE D line carries `target_profile_digest` and `contribution` |
| Gate D external fact basis differs from request references | needs.py:192 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (missing_prior_art_reference, linked_comparison_ids) | yes: GATE D line |
| Gate D external fact basis lacks an unassessed source in Phase 6 | needs.py:205 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (gap_type ACCESS) | yes: GATE D line |
| Gate D external fact basis lacks a verified source contradiction | needs.py:222 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (CONTRADICTORY_EVIDENCE) | yes: GATE D line |
| Gate D external fact basis lacks uncertain external chronology | needs.py:237 | gap-gate | N | run ends | recorded, VALIDATOR | yes, R5 (CHRONOLOGY) | yes: GATE D line |
| Proposed research gap links absent role argument | needs.py:561 | gap-links | N | run ends | recorded, VALIDATOR | yes, R4 ("for a judge: the displayed argument IDs") | yes: `blinded_arguments` |
| Gate C target is absent from the sealed packet | gates.py:502 | none (not reachable from an answer that passed the scope check) | U | run ends | recorded, VALIDATOR (not expected) | yes, R1 (not reachable) | n/a |
| Gate C judge finding has foreign scope | gates.py:519 | scope | **U** | run ends | recorded, VALIDATOR | yes, R1 | yes: SCOPE; `blinded_arguments` target_id |
| Gate C judge cites absent Phase 6 evidence | gates.py:535 | judge-basis | **U** (judge.py:307 fires first for the same IDs, so in practice it is not reached) | run ends | recorded, VALIDATOR | partly: as judge.py:307 (cited passages not labelled) | yes: as judge.py:307 |

**Gate D rows in this step (needs.py:166-237, and the links checks for a Gate D gap):** `clarify_unproved_gate_d` runs first and turns a Gate D gap that fails `validate_research_gap_request` into an input need (`classify_gap_origin`, needs.py:347), so these messages do not refuse a judge or rebuttal answer; only the scope check needs.py:343 raises. Checked on the fixture: a judge finding with a Gate D gap and no basis passed `validate_judge_finding` with the gap converted to a `p7need_…` input need. The "Today after retry" and ADR-099 cells of those rows were left as they were.

Since ADR-082 (in this branch) an unproved Gate C claim is no longer refused at gates.py; it is accepted and recorded as `judge_gate_c_claim_unproved`.

## 2. Judge schema constraints (attempt rejected by the runner, `structured.py:126`, strict JSON)

Retry: G generic; R/I/P name **S** "the response did not match the output schema", unless every error is one model-validator message in `PHASE7_MESSAGES` (then that message, `shared_value_error` batch_prompts.py:174). No items or patch for schema refusals. A schema refusal of attempt 2 → today run ends; ADR-099 recorded, SCHEMA.

| Constraint | Where | Stated in request | Valid choices visible |
| --- | --- | --- | --- |
| No extra keys anywhere; `schema_version` "0.1"; no NaN/inf | domain/base.py:8 (`ContractModel`) | yes: schema (`additionalProperties: false`, `const` 0.1) | yes: schema |
| `JudgeFinding` fields and types: `contract_kind` "phase7-judge-finding-v2", `finding_id`, three group lists, `phase6_basis_ids`, `reason` (string, required), `limitations`, need/gap ID lists and typed `input_needs`/`research_gaps`, `counterfactual` | judge.py:49-64 | yes: schema (`const` contract_kind, required `reason`) | yes: schema |
| `assessment_id`, context, snapshot, `target_id` present and typed | models.py:24-32 (`Phase7Scoped`, `TargetScoped`) | yes: schema (required); R1 | yes: SCOPE line |
| `proposed_gate_c` one of DIRECT_ESTABLISHED, SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA, NO_DIRECT_IN_REVIEWED_SCOPE, DISPUTED, UNASSESSABLE or null | roles.py:39 | yes: schema enum; R9 (v6 per-field lists) | yes: schema and R9 |
| `proposed_gate_d` one of SUBSTANTIVE, NON_SUBSTANTIVE, UNRESOLVED, NOT_APPLICABLE_TO_DIRECT or null | roles.py:46 | yes: schema enum; R9 | yes: schema and R9 |
| Input need: fields, `material_gate` "A"; validator "Input clarification must name missing input or structure" (N) | needs.py:20-35 | yes: schema (`const` A); R3 for the validator | yes: schema |
| Research gap: `requesting_stage`, `gap_type`, `material_gate` B/C/D, `priority`, `evidence_families` enums; validator "Gate D research needs a missing prior-art reference" (N) | needs.py:62-94 | yes: schema enums; R5 for gate/gap_type and the validator | yes: schema; GATE D line |
| Gate D external basis: literal `question`, `significance_effect`, `missing_external_fact_type` | needs.py:39-61 | yes: schema `const`/enum; R5 | yes: schema; GATE D line |
| Counterfactual: `nearest_comparison_id` key required (nullable), `removed_element` and `reason` strings, `substantial_equivalence_after_removal` bool or null | counterfactual.py:11-21 | yes: schema (required, nullable); R10 | yes: schema; `counterfactual_choices` |

## 3. Judge retry guard (`judge_guard`, reask_guard.py:324-389; reference profile only)

Applies to attempt 2 only. Refusal (`StepVerdictChanged`, message "step re-ask changed a verdict or finding") → today run ends; ADR-099 recorded, GUARD. An unreadable fact in attempt 1 → no retry at all → today run ends; ADR-099 recorded, UNREADABLE (one attempt).

| Guard rule | Where | Stated in request | Valid choices visible |
| --- | --- | --- | --- |
| Each supplied argument keeps its accepted/rejected/uncertain group | reask_guard.py:377-378 | yes: `JUDGE_KEEP` (attempt-2 instruction, named selectors) | no on a whole-answer retry: attempt 2's request repeats attempt 1's blocks and adds only instruction text; attempt 1's answer is not shown (`_run`, phase7_model_adapter.py:371-415). Patch retries: kept by the application |
| An argument attempt 1 listed in two groups may settle only as uncertain | reask_guard.py:374-376 | yes: `JUDGE_KEEP`; ADR-084 item line "list that argument only in uncertain_challenge_ids" | yes: always an ARGUMENT_RULE (L) refusal, so under patch-items-v1 the lists are in `rejected_lists` (no under named-rule/named-items whole retries) |
| Same `proposed_gate_c`, `proposed_gate_d`, same packet-held `phase6_basis_ids`, same needs (need target and gate; gap target, gap_type, requesting_stage) | reask_guard.py:379-380 | yes: `JUDGE_KEEP` | no on a whole-answer retry: attempt 2's request repeats attempt 1's blocks and adds only instruction text; attempt 1's answer is not shown (`_run`, phase7_model_adapter.py:371-415). Patch retries: kept by the application |
| Counterfactual present in both or neither | reask_guard.py:381-382 | yes: `JUDGE_KEEP` | no on a whole-answer retry: attempt 2's request repeats attempt 1's blocks and adds only instruction text; attempt 1's answer is not shown (`_run`, phase7_model_adapter.py:371-415). Patch retries: kept by the application |
| Same `removed_element`, `substantial_equivalence_after_removal` and (if packet-held) `nearest_comparison_id` | reask_guard.py:383-387 | yes: `JUDGE_KEEP` | no on a whole-answer retry: attempt 2's request repeats attempt 1's blocks and adds only instruction text; attempt 1's answer is not shown (`_run`, phase7_model_adapter.py:371-415). Patch retries: kept by the application |
| Facts unreadable: a group, basis or needs value that is not a list of strings/objects | reask_guard.py:70, 77, 84 | yes: schema types (an unreadable attempt 1 gets no retry, so only attempt 1's request matters) | n/a |
| Facts unreadable: counterfactual not an object, equivalence not a bool | reask_guard.py:348, 351 | yes: schema types | n/a |
| Facts unreadable: gate C/D, `removed_element`, need/gap text fields not strings | runtime/semantic/reask.py:221 (`json_text`) | yes: schema types | n/a |
| patch-items-v1 only: the patch cannot be read or applied ("Phase 7 list patch could not be applied") | phase7_model_adapter.py:616, 627 (ADR-099: PATCH) | yes: `patch_instruction` (field names, order) and the `StepListPatchV1` schema | yes: field names in the instruction; current lists in `rejected_lists` |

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

| Rule | Where | Named? | Stated in request | Valid choices visible |
| --- | --- | --- | --- | --- |
| Gap references differ from typed proposed content | needs.py:376 | N | yes, R2 | n/a |
| Role proposal scope differs from the case packet | roles.py:259 | N | yes, R1 | yes: SCOPE; `other_case.target_id` |
| Need/gap rules of section 1 (needs.py:118-237, 540-561) | needs.py | N | yes, R1-R5 ("the case it belongs to" is the rebuttal; links: "argument IDs of this answer") | yes: as section 1 (TARGET INDEX, GATE D line, own `argument_ids`) |
| Rebuttal must name a dispute and an argument | roles.py:431 | N | yes, R8 | yes: `selected_disputes`, `selected_dispute_arguments` |
| Rebuttal links must be unique | roles.py:435 | N, **L** | yes, R8 | n/a |
| Role citation IDs must be unique | roles.py:282 | N, **L** | yes, R6 | n/a |
| Role comparison ID is absent from the packet target | roles.py:289 | N, **L** | yes, R6 | yes: TARGET INDEX |
| Role citation requires a packet comparison ID | roles.py:298 | N | yes, R6 | n/a |
| Role source ID / source version ID / passage ID is absent from its packet comparison | roles.py:319, 321, 323 | N, **L** | partly: R6 says "the cited passages" of a comparison; as judge.py:307, no field is labelled as the cited passages | yes: COMPARISONS row `classification.source_id`/`source_version_id`, `edge.passage_ids` or `cited_passage_ids` |
| Role graph relation ID is absent from authorized packet relations | roles.py:325 | N, **L** | yes, R6 ("the listed relations") | yes: TARGET INDEX `relations=` (exactly the allowed set) |
| Rebuttal links differ from validated dispute arguments (ADR-091; the retry note adds the gap-links sentence only for p7-rebuttal-v6) | phase7_model_adapter.py:808 | N | yes, R8 | yes: `selected_dispute_arguments` (sent only when disputes are passed; the check is off otherwise) |
| Schema: `RebuttalCase` fields, `role` PROSECUTOR/DEFENDER, nested needs and gaps as in section 2 | roles.py:182-198 | S | yes: schema | yes: schema enum (which of the two roles is this request's is only implied; see gap 5) |
| Guard: same `role`, `target_id` and needs (links may change); role not PROSECUTOR/DEFENDER is unreadable | reask_guard.py:290-305 | — | yes: `REBUTTAL_KEEP` | no on a whole-answer retry: attempt 2's request repeats attempt 1's blocks and adds only instruction text; attempt 1's answer is not shown (`_run`, phase7_model_adapter.py:371-415). Patch retries: kept by the application |

## Gaps (rule or choices not visible)

Every row marked "no" or "partly" above, ranked by how likely a careful model is to break it. Each fix changes only instruction wording or display content; none changes a check, validator, guard, schema or stored data. A changed instruction or block is a new request shape, so it needs a new method or selector version (and, for attempt-2 text, new approved recovery hashes in `adjudication/execution.py`); that is versioning, not a check change.

Counts over the 64 rows of sections 1, 2, 3 and 5. Stated in request: 59 yes, 5 partly, 0 no. Valid choices visible: 46 yes, 5 no, 13 n/a.

1. **The guard's kept values are not in a whole-answer retry** (section 3: each argument keeps its group; same gates, basis and needs; counterfactual presence; same `removed_element`, equivalence, nearest. Section 5: rebuttal guard). Stated yes, choices **no**. `JUDGE_KEEP` asks the model to keep values from "your previous answer", but attempt 2 resends attempt 1's blocks and instruction only. The model must produce every list and value again from scratch, and one argument moved, one basis ID added, or one `gap_type` changed ends the step. This covers every non-list refusal in the reference profile: scope, needs and counterfactual rows. Fix (display): on a whole-answer attempt 2 under the named selectors, add a block `previous_answer` whose text is attempt 1's answer as canonical JSON (the `first_data` that `rejected_lists` is already cut from). Append to `JUDGE_KEEP` and `REBUTTAL_KEEP`: " Your previous answer is in the previous_answer block. Copy every value named above from it unchanged, and change only what the rejected rule needs."
2. **Cited passage IDs are not labelled** (section 1: judge.py:307, gates.py:535; section 5: role source/version/passage row). Stated **partly**, choices yes. R8 (judge) and R6 (rebuttal) allow a comparison's "cited passage" IDs. In the request these are the row's `edge.passage_ids`, or `cited_passage_ids` when that key is present, but the request never says so. PASSAGES and AUTHORIZED RELATIONS also show, in full, passages that only another target's comparisons cite. Fix (display + wording): in the TARGET INDEX, under each `comparison=` line, print `      passages=[...]` with exactly that comparison's `cited_passages` IDs, as `relations=` is printed now. Then change R8 to "phase6_basis_ids contain only this target's comparison classification_id values and the passages= and relations= IDs listed under them in the TARGET INDEX." In R6, change "the cited passages" to "the passages= IDs listed under it in the TARGET INDEX". If the shared display must stay byte-identical, the judge can instead get a block `basis_choices`: `{"target_id": ..., "comparisons": [{"classification_id": ..., "passage_ids": [...], "relation_ids": [...]}]}`, built from `judge_basis_ids` the way `counterfactual_choices` is built from the validator's set.
3. **The target of a judge's needs, gaps and finding is not said** (section 1: judge.py:291 and needs.py:555 "Proposed need/gap has foreign target"). Stated **partly**, choices yes. R1 says "the target_id of the case it belongs to", and a judge has no case. Meanwhile `case_packet` shows every target, combinations and members included. A judge on a combination target can file a gap against a member MCU. The retry cannot repair this, because the guard keeps each gap's target. Fix (wording, judge only, appended to `JUDGE_ROLE_V5`'s text in a new rubric version): "Your finding is about one target: the target_id of both blinded_arguments entries, which is also counterfactual_choices.target_id. Use that target_id in the finding and in every input need, research gap, Gate D basis and counterfactual. Record nothing about any other target, even a member or combination of this one."
4. **The rebuttal's own role is only implied** (outside the step: phase7_roles.py:316, `Phase7AuthorityError` "Rebuttal scope or links differ from selected disputes"; no retry, run ends; not a row above). Stated **partly**. Both roles get the same `REBUTTAL_INSTRUCTION_V6`, and the schema offers PROSECUTOR and DEFENDER. The right one can be inferred only from `other_case`'s `contract_kind`. Fix (wording): "Set role to DEFENDER when other_case is a prosecution case (it has challenges) and to PROSECUTOR when it is a defense case (it has points). Set target_id to other_case's target_id." Alternatively, add a block `rebuttal_scope` `{"role": ..., "target_id": ...}`.
5. Not a "no" or "partly" row, but worth stating: a comparison whose `counterfactual_choices` list is empty (every DIRECT_PRECEDENT and UNRESOLVED comparison of the fixture) has nothing to remove. Today only "If no choice fits" covers this. Fix (wording, R10): "A comparison whose choices list is empty cannot be nearest_comparison_id."

### Not fixable by wording or display (needs a check change)

- **The retry cannot repair these, because the guard keeps the refused value** (reference profile). For "Counterfactual removed element is not a localized Phase 6 difference", the guard keeps `removed_element` and the counterfactual's presence, so no valid attempt 2 exists. For "Judge counterfactual lacks its decisive nearest comparison" with a packet-held nearest, the repair is to add it to `phase6_basis_ids` (the guard keeps the held basis set) or to drop the counterfactual (the guard keeps its presence). The same holds for a counterfactual on a target with no comparison ("Counterfactual equivalence needs a nearest Phase 6 comparison" with equivalence set, or judge.py:318 with a null nearest): the guard keeps its presence. For "Proposed need/gap has foreign target", and need/gap scope rows whose fault is a target not in the packet, the guard keeps the need or gap target. For these rows visibility on attempt 1 is the only lever: it is already yes for the counterfactual rows in v6, and gap 3 covers the target rows. Making the retry succeed would need a guard change.
- **Unreachable, so nothing to show:** "Judge proposal contains forbidden authority fields" (the strict schema refuses extra keys first) and gates.py:502.
- **Gate D rows needs.py:166-237:** these are not refusals in this step (see the note under section 1), so a visibility fix changes no outcome. Their rule and choices are visible anyway (R5, GATE D line).

## Not determined

- Which roles can reach each message is by reading (as `output_rules.py` says); no test proves reachability. In particular whether gates.py:502 and gates.py:535 can ever fire inside the judge step was not proved, only argued.
- The exact text of the ADR-084 items for every argument shape was not enumerated; see `judge_items` and `items_note`.
- The batch first-pass rules (prosecution and defence) are out of scope here.
- Visibility columns: the "careful model" ranking of the gaps is judgement, not measured. The rendered request was the fixture's (no comparison with missing elements, a non-empty `cited_passage_ids` key or a STRONG_PARTIAL comparison), so how those fields look was read from `compact_display.py`, not seen.
