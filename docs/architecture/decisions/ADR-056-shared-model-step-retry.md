# ADR-056: One guarded, fixed-note retry for every reference-path model step

- Status: DRAFT. Needs an independent review before any paid run uses it.
- Date: 13 December 2026
- Owner approval (card terms, 2026-12-13T04:35Z): "Each model step on this path gets one retry with the error named, counted against the call limit and logged. The checks stay unchanged, and a retry can never change a verdict or finding."
- Inputs: `docs/development/shared-model-step-retry-design-20261213.md` (design), `docs/development/reference-path-model-steps-audit-20261213.md` (audit), ADR-053, ADR-055.
- Scope: execution profile `private-alpha-reference-batch-v1` only. Every legacy profile keeps byte-identical requests and its old behaviour (tested per step).

## Decision

### Mechanism

- `run_with_reask` moved unchanged to `runtime/semantic/reask.py`. `mcu/reference_reask.run_with_reask` keeps ADR-053's defaults and delegates, so ADR-053 and ADR-055 request bytes are identical. New opt-in parameters: an exact error-type set (`type(error) in error_types`, never `isinstance`), plain-runner schema re-ask, an always-on guard, and a message-bearing observer.
- `run_step_reask` (policy `alpha-step-reask-v1`, rejected label `step_rejected_proposal`) is the shared entry point. Per call: at most 2 attempts; the original instruction is unchanged and the fixed note is appended in ADR-053's feedback form; the rejected proposal is only an untrusted context block; raw exception text never enters the instruction.
- A rejection is re-asked only if its exact message is a key of the step's notes table. Unknown, runtime-built and subclassed errors, provider failures, budget denials, deadlines and cancellation are terminal. A pydantic error qualifies only through `native_value_error` (one `value_error` whose cause is exactly `ValueError`).
- **Schema rejection** (`SemanticOutputValidationError`, `INVALID`) on a plain runner is now re-asked inside the same 2 calls: the note of the unwrapped exact validator message, or `STEP_SCHEMA_REJECTED` with sanitized schema paths (schema-owned field names and indices only). No rejected block is sent (no parsed proposal exists). A runner that implements `NativeRejectionJournal` (`AlphaSemanticRunner`) owns its own schema loop and is never nested.
- **Guards read plain JSON (review B1).** A validator-rejected answer still states verdicts (e.g. a `PARTIALLY_SUPPORTED` judgment missing its fields, a duplicated dimension, a stray exclusion reason). `SemanticOutputValidationError` therefore carries the rejected answer as plain JSON (`.data`, `INVALID` only), and each step guard is a `StepGuard(facts, keep)`: `facts` reads only the guarded identifiers and verdicts from plain JSON with no model validation (commitment ID → state for `verify_support`; (MCU, family) → applicability for `assess_families`; dimension → matching/missing/conflicting counts for `map_evidence`; status and non-INFO issue keys for `criticize_search`). The same reader is applied to a parsed first answer and to every retry, so validator-rejected and check-rejected answers are guarded identically. If the facts cannot be read reliably (a guarded field that is not a string, a verdict value outside its enum, an ID that is not exactly a supplied commitment or MCU ID — IDs are never trimmed or case-folded —, one commitment or (MCU, family) judged twice with different verdicts, one dimension stated twice with different counts), the rejection is **terminal** with no retry. `criticize_search` reads status and issues independently (second review): a readable status is always guarded (never toward PASS) even when the issues are missing or not a list, readable issues are guarded even when the status is missing, and if either cannot be read the retry may not be PASS. **Only a first answer with a wrong top-level shape** (not an object, or the guarded list missing or not a list) **may be re-asked unguarded**; there is no verdict in it to keep. Invalid JSON never reaches the step (the provider rejects it first). An empty dimension states no finding and may be omitted by the retry.
- **Counting.** Every re-ask is an ordinary `runner.run` call, reserved by the run's `WireBudget` before dispatch. `BudgetExhausted` on a re-ask is terminal and no assessment is claimed. `HARD_CALL_CAP` and `LIVE_SMOKE_MAX_MODEL_CALLS` are unchanged (45).
- **Logging.** One `StepReask` per reference run appends each noted rejection immediately to `<data_dir>/step-recoveries.jsonl` (`policy`, `task`, `scope` = an application identifier, `attempt`, `category`, `message` = the exact constant, `will_retry`). It never holds model or idea text. `AlphaSemanticRunner` rows stay in `recovery-attempts.jsonl`; ADR-055 rows stay in `phase3/plan_recoveries.jsonl`.

### Steps covered (reference profile)

| Step | Change | Guard (a difference is terminal, `STEP_VERDICT_CHANGED`) |
|---|---|---|
| `assess_families` | new retry; `FAMILY_NOTES` | every first (MCU, family) row keeps its applicability; only missing rows may be added (a missing row is not a finding, it is the rejection itself); a foreign or variant MCU ID or a conflicting duplicate row is unreadable |
| `criticize_search` (full and scoped) | new retry; `CRITIC_NOTES` | status never moves toward PASS; every WARNING/MATERIAL issue reappears with the same category, severity, `mcu_id`, `evidence_family` |
| `plan_research`, `revise_search` (per MCU) | schema rejection now shares ADR-055's 2 calls | none (no verdict) |
| `verify_support` | new retry; 3 runtime-built messages made constant (detail on `.detail`); `VERIFY_NOTES` | every judged commitment keeps its state; only missing commitments may be added |
| `verify_support` prompt | `support-verifier-v2` (reference only): states each-commitment-once, PARTIALLY_SUPPORTED and its two fields, the citation rule | — |
| `map_evidence` | new retry; 2 runtime-built messages made constant; `MAP_NOTES` | same dimension set and per-dimension matching/missing/conflicting counts (an empty first answer may add dimensions) |
| `map_evidence` prompt | `evidence-mapper-v2` (reference only, second-half audit 2026-12-13): states at least one dimension, each dimension at most once, each listed dimension non-empty, passage IDs only from the passages block, a relationship on RELATIONSHIPS/CONTROL_FLOW statements; clarifies v1's unchanged "omit it rather than guessing" sentence (it is kept, not removed) by asking for a missing-only answer when the passages barely address the proposition | — |
| `assess_sufficiency` | existing `AlphaSemanticRunner` loop gains a guard (`step_guards=True`) | proposed state, all signal booleans, `critical_unknowns` set |
| Phase 7 batch roles, rebuttal, judge | existing retry now guarded and journaled | see below |
| `align_mcus` | exactly one retry for `ALIGNMENT_REFERENCES` inside `AlphaSemanticRunner` (see below) | no mapping for a pair the first answer left out; the feature pairs of every kept pair unchanged |

What each check rejects is unchanged; the message and coverage tables are enforced by AST scans in the step tests (every constant message classified exactly once; no runtime-built message left in the scanned validators).

### Phase 7: a retried answer with a different verdict was accepted until now

**Before this ADR the existing Phase 7 retries accepted a second answer whose verdict or findings differed from the rejected first answer** (batch roles: attempt 2; rebuttal and judge: `Phase7ModelAdapter._run`). This ADR closes that on the reference profile. The guard reads the first answer's verdict-bearing facts from plain JSON (`error.data`, or the stored attempt-1 `outcome.response` for batches), so nested validator messages that surface as schema errors ("Challenge IDs must be unique", "Defense IDs must be unique", the dispute and need validators) are guarded like check rejections (second review). Guarded exactly:

- first-pass and batch roles: per target, the target, the count of findings per kind (challenge `effect` / point `disposition`), **per kind the set of packet-held comparison IDs cited** (third review: a finding may not move from prior art X to Y), and the input needs and research gaps (kind, target, gate / gap type / stage). No finding may be added, removed, change its kind or change its held prior art. Direct challenges are checked per row: a row is stitched only if it cites at least two distinct packet-held comparisons; it may become at most that many direct challenges, each citing a non-empty subset of its held IDs, disjoint and together exactly those IDs (an ID leaves the row only by a split, none is added). Every other direct row keeps exactly its held set, and no uncited direct challenge may be added (the validator would accept one). The split check runs a cheap precheck first (each held ID cited by exactly as many pieces as stitched rows hold it; every piece within some stitched row; no more pieces than held IDs) and then a memoized search; if a target has more than 8 stitched direct rows the split exception is refused and those rows must match exactly, so a model answer cannot stall the run. Thesis text and element wording may change;
- batches: every selected target the first answer gave keeps exactly those facts; like `assess_families`, a retry may add a case for a selected target the first answer omitted or gave under a target ID matching no selected target ("Batch must cover each exact selected target once" is repairable);
- rebuttal (unchanged by the third review): role, target, needs and gaps; links may change;
- judge: each supplied argument's accepted/rejected/uncertain group (an argument the first answer listed in two groups may settle **only as uncertain**: accepted or rejected would be a fresh verdict; one it left unclassified stays unclassified; IDs that are not exactly a supplied argument are dropped), proposed Gate C and Gate D, **exactly the same packet-held Phase 6 basis IDs** (only IDs the packet does not hold may change), the counterfactual's presence, removed element and conclusion (`substantial_equivalence_after_removal`), its nearest comparison when the packet holds it, and needs/gaps.

**What may change (second and third reviews).** Argument/point IDs are labels; passage/source citations, comparison IDs the packet does not hold, rebuttal links, judge citations of absent arguments and basis IDs the packet does not hold may change; the unchanged deterministic checks validate them. Repairable while a flip is still caught (tests in `test_step_reask_phase7.py` and the batch contract test): "One direct challenge cannot stitch multiple comparisons" (split or drop), "Judge proposal cites an absent argument", a contradictory judge argument settled as uncertain, "Judge counterfactual lacks its decisive nearest comparison" when the nearest comparison is not packet-held, "Rebuttal must name a dispute and an argument", "Batch must cover each exact selected target once", and duplicate challenge IDs. **Consequence of the third review:** "Role comparison ID is absent from the packet target" and "Role citation requires a packet comparison ID" are no longer repairable when the repair would cite a packet-held comparison the first answer did not cite (that would be new prior art on retry), and a judge whose counterfactual names a held nearest comparison missing from its basis cannot repair either way; these end the step. "Rebuttal links differ from validated dispute arguments" is raised by `material_disputes` after the adapter returns, so it has no Phase 7 retry; the guard does not stand in its way. Unreadable facts (an unknown effect/disposition/role, a non-list `challenges`/`points`/`items`, a non-string guarded field) end the step with no retry ("Phase 7 rejected answer has unreadable verdict facts"; for batches attempt 1 is recorded as REJECTED with a `FactsUnreadable` cause, which the orchestrator treats as terminal). Only a non-object answer retries unguarded.

**First-pass single-role ports (review M3).** On the reference profile `batch_roles_factory` is always bound, so `_run_phase7_attempt` takes the batch branch and never calls `Phase7Ports.prosecutor`/`defender`. Those ports are `_BatchOnlyRolePort` sentinels that raise if called, and `test_reference_composition.py` asserts it. The batch adapters carry the guard.

A change is terminal (`Phase7ModelOutputError` "Phase 7 re-ask changed a verdict or finding", or `StepVerdictChanged` from the batch orchestrator) and journaled. Each Phase 7 rejection is journaled with its exact constant message, or a fixed placeholder for anything not in `PHASE7_MESSAGES`.

**Not changed, and why:** the Phase 7 retry *requests* still carry the generic `RECOVERY_INSTRUCTION` without a per-message note or rejected block, and still retry any validation `ValueError`. Their bytes are bound by persisted hashes that the frozen Phase 7 authority checks re-verify (`adjudication/execution.py` approved instruction/recovery hashes; `phase7_batch_store` recomputes `role_batch_request` digests). Fixed notes there need a versioned Phase 7 request protocol, which touches the frozen legacy path; this is left to the owner.

### Accepted limitations (second review)

- `align_mcus`: the retry may drop valid mappings. That is the conservative side: more pairs stay `UNRESOLVED`.
- `map_evidence`: a first answer that states one dimension twice with different counts is unreadable, so the candidate ends as `FAILED_MAPPING` — a visible drop (ledger, trace and report limitation row), not a silent one.
- `align_mcus`: a schema error on the retry after an alignment-reference rejection stops the run (the retry is the last attempt).
- Intake steps inside `AlphaSemanticRunner` (normalization, decomposition, criticize_mcus, sufficiency) keep the 3-attempt loop they had before this branch (two retries); that is unchanged and was approved earlier.

### `map_evidence` drop after the retry

Unchanged and not fatal: a mapping still rejected after its re-ask (or whose re-ask changed a finding) is recorded as `FAILED_MAPPING` in the candidate ledger, `phase6.failures` and an `EVIDENCE_MAPPING_FAILED` trace event, and reaches the report through the existing `CANDIDATE_LIMITATION` row (`reporting/uncertainty.py`; `tests/unit/reporting/test_uncertainty.py::test_failed_mapping_candidate_is_a_report_limitation_row`). The report wording is unchanged; the only new artifact is the journal row.

### Error identifiers moved to `.detail`

`VerificationValidationError` and `MappingValidationError` used to put runtime identifiers (missing/unknown commitment IDs, passage IDs, the directed relationship) into `str(error)`. They now raise a constant message and carry those identifiers on `.detail`. Anything that parsed `str(error)` for IDs must read `.detail` instead; the Phase 6 failure strings record only the exception type, so no persisted artifact changes. `tests/unit/evidence/mapping/test_mapper.py` was updated accordingly.

### Report-visible changes (reference profile)

- Phase 6 records carry `verifier_prompt_version = support-verifier-v2`.
- Verification identities include that version, so verification IDs differ from v1 runs.
- Phase 6 mapping records carry `prompt_version = evidence-mapper-v2`, and the mapping identity hash includes it, so mapping IDs differ from v1 runs.
- Under v2 a candidate whose passages barely address the proposition yields a missing-only mapping instead of possibly ending as `FAILED_MAPPING`; such candidates now go on to `verify_support`, which can add verification calls and changes ledger outcomes (fewer `FAILED_MAPPING`, more assessed-but-unsupported rows).
No legacy golden file or reviewed recording references the reference verifier: `tests/golden/phase8/*` are legacy (v1) and `tests/fixtures/alpha_harness_reference_recording.json` contains no `verify_support` call. The offline reference transport fixture (`tests/fixtures/reference_alpha_transport.py`) now answers `support-verifier-v2`; `tests/integration/test_reference_batch_alpha.py` was not run here.

## Call counts (run-5 shape: 5 MCUs incl. 1 combination, 9 families, about 5 Phase 7 targets)

| Case | Before | After |
|---|---|---|
| Normal, critique passes first time | 37-38 | 37-38 |
| Normal, 1 revision round | 43-44 | 43-44 |
| Normal, 2 revision rounds (run 5) | 49-50 | 49-50 |
| Expected, 1-3 slips re-asked | — | normal + 1-3 (38-41 when the critique passes first time) |
| Code worst case | about 224 | about 363 |

Worst-case additions: `assess_families` +1, `criticize_search` +3 (3 rounds), `map_evidence` +45, `verify_support` +90; planning schema, sufficiency, Phase 7 and `align_mcus` +0 (shared budgets). The Phase 6 code maximum uses `max_versions_per_source=3`: 5 targets × 3 sources × 3 versions = 45 candidates, each 1 map + up to 2 verify calls (135 before, 270 after). ADR-054's "5 × 3 × (1 + 3) = 60" is likely wrong on both counts (see the design note). With the metadata-only resolver probably 1 version per source: 15 + 30 = 45 before, 90 after.

Both worst cases are far above 45, and two revision rounds already exceed 45 with no retry. The 45-call `WireBudget` stays the hard stop. The design's per-run re-ask pool (at most 4, counted in the execution-budget plan) is **not** built here: it changes `require_budget_feasible` planning and was not part of the approval card. Without it, a re-ask can consume a call that mandatory later work needs; the run then ends with `BudgetExhausted` and claims nothing.

## `align_mcus`

`align_mcus` runs inside `AlphaSemanticRunner`, whose loop did not see the alignment check (`alignment.py` raised after the runner returned; run 6). On the reference profile (`step_guards=True`) the unchanged check (`check_alignment_references(proposal, candidate_pairs(left, right))`, shared with `align_decompositions`) runs inside the loop. An `ALIGNMENT_REFERENCES` rejection gets **exactly one** retry: the next attempt is the last, whatever it fails on (review M1; the runner's 3-attempt schema/grounding behaviour is otherwise unchanged). The retry is guarded: it may drop mappings (a foreign pair must go, and a dropped pair stays `UNRESOLVED`), but may not map a pair the first answer left out or change the feature pairs it gave for a pair. A violation writes a `STEP_VERDICT_CHANGED` row to `recovery-attempts.jsonl` and is terminal. Rebased onto alignment-v2: v2's instruction and `unresolved_pairs` block are kept.

## Amendment: `review_mcu_structure` in the native schema loop (13 Dec 2026)

Owner approvals: 22:44 on 12 Dec ("a retry on the structure review may not change a PASS or FAIL verdict") and 04:35 on 13 Dec (card terms above).

**Gap.** `review_mcu_structure` (ADR-053, `mcu/reference_critic.py`) runs on the understanding runner, `AlphaSemanticRunner`. Its 3-attempt native loop re-asked a schema-rejected review and accepted any later valid answer. ADR-053's `preserve_structural_verdicts` applies only after the runner returns, and only for its approved category, so it never saw the schema-rejected answer.

**Decision.** This applies on the reference profile only (`step_guards=True`) and to task `review_mcu_structure` only. `_run_serial` reads the structural verdicts from the plain JSON of **every** schema-rejected answer (`self.capture.result.data`) with `structural_verdict_facts`. That reader compares exactly what `preserve_structural_verdicts` compares: per structural test, `(test_name, passed, severity)`, keyed by `test_name`. Both now share `structural_verdicts_kept`, and `preserve_structural_verdicts` behaves as before.
- **Merged pin (review F1).** The verdicts of every readable rejected answer are merged per test name (`merge_structural_verdicts`). An empty or absent `structural_tests` list adds nothing. A rejected answer that judges a pinned test differently stops the step at that attempt: its schema row is written with `will_retry: false`, then a `STEP_VERDICT_CHANGED` row, and `StepVerdictChanged` is raised. The accepted answer (read with `model_dump(mode="json")`, the same reader) must contain every pinned test exactly once with the same `passed` and `severity`; otherwise the same row is written and the same error raised. The first version of this amendment (1cda808) pinned only one answer. So `[]` or a partial set pinned too little, and a rejected attempt 2 that flipped a verdict was not checked. The independent review found this.
- **Unreadable facts are terminal, at any attempt.** This covers a row that is not an object, an unknown test name or severity, `passed` missing or not a boolean/null, or one test judged two different ways in one answer. The row is journaled with `will_retry: false`, the schema error is raised, and nothing is re-asked. Names and severities are never normalized. **Accepted consequence (review, low):** a lowercase or unknown severity or test name in a rejected answer (for example `"removal"` or `"HIGH"`) now ends the run where the legacy loop would have re-asked it. This is safe for verdicts and is kept on purpose.
- **Wrong top-level shape** (not an object, or `structural_tests` missing or not a list): there is no verdict to keep, so the loop continues as ADR-056 allows. Any later readable rejected answer is still merged into the pin.
- Only schema rejections are read. `_check_native_grounding` has no branch for this task, so a schema rejection is the only native rejection it can get.
- Request bytes are unchanged: the instruction, feedback, context and journal rows are identical to legacy whenever the guard does not fire (tested). With `step_guards=False`, or for any other task, behaviour is byte-identical. Sufficiency and alignment are unchanged.

**Chain with ADR-053's re-ask (no carried facts needed).** After the native loop accepts A2 (which keeps the merged facts F1), ADR-053's check may re-ask. Its retry is a fresh `runner.run`, so it runs a fresh native loop that guards its own schema rejections.
- ADR-053 guards every review re-ask category (review F2, below). So `preserve_structural_verdicts(A2, A3)` holds and so does keep(F1, A2). Both are "same name, exactly one equal entry", so every F1 test reappears unchanged in A3. The relation is transitive.

So the native facts are not carried across the step. Tests: `tests/unit/web/test_structure_review_native_guard.py` and `tests/unit/mcu/test_reference_reask.py`.

**Every ADR-053 review re-ask keeps every verdict (review F2; reference profile only).** `reconcile_reference_decompositions` now passes every `REVIEW_NOTES` category as `guard_categories` (only a noted message is re-asked, so every re-ask is guarded), including digest binding, binding inventory, test inventory/reference and missing support. On the reference profile this **replaces ADR-053's option (a) scope**, which guarded only the missing-evidence re-ask and let, for example, a `REVIEW_DIGEST_BINDING` re-ask turn a FAIL into a PASS.
- Why no new decision is needed: the card approved at 22:44 on 12 Dec said that for the structure review a retry may not change a PASS or FAIL verdict, with no category exception. The approval at 04:35 on 13 Dec repeated it for every step: "a retry can never change a verdict or finding". The narrower ADR-053 scope was what did not match the approvals; this change tightens it to match.
- Only the reference reconciliation (`mcu-reference-plan-v1`, reference profile) calls this, so legacy is unchanged. Request bytes are unchanged (tested).
- Consequence: a digest or inventory re-ask that also changes a verdict now ends the step with `REVIEW_VERDICT_CHANGED`, where it was accepted before. `test_verdict_guard_applies_only_after_a_missing_evidence_rejection` was replaced by `test_verdict_guard_applies_to_every_reask_category`.

**Warning for future work.** Chaining a native-loop guard with a step retry is **not** sound for every guard:
- `verify_support`: the guard lets a retry drop a commitment, so attempt 2 can drop it and attempt 3 can re-add it with another state.
- `criticize_search`: an unreadable first answer forbids PASS, but a later REVISE with no MATERIAL issue counts as PASS for the next comparison, so the following answer may pass.

Any design that runs those steps on a native loop must keep the native first facts for the whole step and check each later answer against both those facts and the accepted answer's facts. On the reference profile those steps run on plain `SemanticRunner`s today, where ADR-056's plain schema path already guards them.

## Amendment: the Phase 7 batch retry names the rule (13 Dec 2026, draft)

Owner card terms: "one retry ... with the error named". The batch-role attempt 2 (reference profile) now names the rule that attempt 1 broke. Rebuttal and judge retries are unchanged (still the generic `RECOVERY_INSTRUCTION`).

- **Selector.** Batch configurations carry `LLMCallConfig.metadata["batch_recovery_note"]`. Absent or `generic-v1` keeps the legacy bytes exactly. `named-rule-v1` is set only by the reference composition (`web/assessment.py`, `runner(batch=True)`, next to `batch_packet_projection`). An unknown value is refused when the configuration is made. The selector is configuration identity only; it never reaches the wire.
- **Bytes.** Attempt 1 is unchanged: the same instruction, context and schema. Under `named-rule-v1`, attempt 2 is the legacy instruction + `RECOVERY_INSTRUCTION` + `"\nRejected rule: <rule>. A retry may not add, remove or change any finding."`.
- **Where `<rule>` comes from.** It is derived **once**, when attempt 2 is created (`begin_role_batch_attempt`). The stored attempt-1 `REJECTED` outcome is re-checked by the unchanged validators (`batch_prompts.rejected_rule`):
  - for a schema rejection, the exact nested `ValueError` constant (`native_value_error`), otherwise "the response did not match the output schema";
  - for a native rejection, the exact `ValueError` constant of `validate_role_batch_response`;
  - in both cases only if the constant is in `PHASE7_MESSAGES` (now in `adjudication/rejection_messages.py`), otherwise "an unnamed validation check".
  - Model or runtime text never enters the instruction.
- **Known coarseness.**
  - A schema rejection with more than one pydantic error (or any error other than a single exact `value_error`, `reask.py:122`) is named only as "the response did not match the output schema".
  - Only the first native violation is named, because validation stops at the first `ValueError`.
- **Persistence (review M1).** The chosen rule is stored in the attempt record as `RoleBatchAttemptV1.recovery_rule`.
  - **Why it is stored, not re-derived:** re-deriving it on every reload would tie each stored attempt-2 digest to the validators' current messages and check order. A later validator edit would then break every sealed closure.
  - **What a reload checks:** the store accepts a stored rule only under `named-rule-v1` on attempt 2, and only if it is in `ALLOWED_RULES` (`PHASE7_MESSAGES` plus the two fixed phrases). It then rebuilds the attempt-2 bytes from that rule and compares the digest. Every other attempt must carry no rule.
  - **Legacy records:** the field is omitted from serialization when it is absent (`exclude_if`). So legacy, attempt-1 and pre-change records keep byte-identical documents and digests, and load as before. The selector is the version, and `contract_kind` stays `phase7-role-batch-attempt-v1`.
- **Binding.** `role_batch_request(..., rule)` stays the single source of the attempt-2 digest. The digest is checked when the attempt is created, when the store reloads it, by the adapter before dispatch (which uses `attempt.recovery_rule`), and against `audit.request_hash`.
- **Guard unchanged.** The ADR-056 batch guard still applies to attempt 2. A retry that changes a finding is still terminal (`StepVerdictChanged`).
- Tests: `tests/contract/test_phase7_batch_named_retry.py`, and `tests/unit/web/test_reference_composition.py` (the selector is set on the reference profile).

## Amendment: unreadable answers and critic v4 (13 Dec 2026, draft, ADR-060)

Run 9's first critic answer was cut off at the output limit; this ADR's rule "provider failures ... are terminal" ended the run. ADR-060 changes that rule narrowly on the reference profile:

- **Exception to "provider failures are terminal".** A provider failure whose answer the provider kept as cut off or unparsable (`UnreadableAnswer` kind `OUTPUT_LIMIT` / `UNPARSABLE`) shares the same two attempts on steps that opt in (`truncation=`): `criticize_search` (guarded) and the ADR-055 `plan_research` / `revise_search` units (plain). Every other step listed above keeps such a failure terminal (ADR-060 section 3 lists why per step). Transport failures, kind `OTHER`, budget denials and deadlines stay terminal.
- **Reconciled with "a verdict that may exist but cannot be read is a reason not to re-ask".** The retry is allowed only because (a) whatever the cut-off prefix shows completely is read and pinned by the step guard (`StepGuard.prefix`, `read_json_prefix`), and (b) when the step's verdict cannot be read, the retry may not return the favourable outcome (critic: a PASS review after the status rule and set-aside), which is terminal (`STEP_VERDICT_CHANGED`). Review F1 extends the critic guards: after any unread first verdict (schema rejection included), a retry that could derive PASS through the status rule or the set-aside is refused, not only a raw model PASS. A schema- or check-rejected answer whose facts cannot be read stays terminal as before.
- **Journal.** `STEP_ANSWER_UNREADABLE` / `model answer was cut off or unreadable` rows (`will_retry=true`); a refused favourable retry adds the usual `STEP_VERDICT_CHANGED` row.
- **`criticize_search` table row.** On the reference profile the critic is now `search-critic-v4` with `CRITIC_NOTES_V4` (three new answer-bound messages) and `_keep_findings_v4`, which also pins `unlisted_material_count` / `unlisted_warning_count` (never lowered; a removed listed issue must be counted in its severity's count).

## Amendment: a guard-rejected batch retry is stored as `GUARD_REJECTED` (15 Dec 2026, draft)

Found by the offline replay of live run 11 (`docs/development/run11-replay.md`). Attempt 2 of the prosecution batch passed every native validator but changed findings, so the batch guard refused it. The adapter labelled that outcome `NATIVE_REJECTED`, and the batch store, which re-checks every native rejection, refused it ("Native rejection contains a valid exact batch response"). The run stopped on a `Phase7AuthorityError`, and the graph kept no attempt-2 outcome.

- **New outcome.** `RoleBatchAttemptOutcomeV1.failure_code = "GUARD_REJECTED"` (status `REJECTED`, audit `VALIDATED`, schema-valid response, whole-response digest as for every outcome). It carries `guard_difference` (`RoleBatchGuardDifferenceV1`: target, fact, before, after as plain JSON). The model refuses a difference on any other outcome and `GUARD_REJECTED` without one.
- **Store-derived, not an application label.** The store accepts `GUARD_REJECTED` only if all of these hold: (a) the attempt is attempt 2; (b) attempt 1 of the same configuration has a stored `REJECTED` outcome (re-validated); (c) the store re-runs the batch guard itself (`batch_guard` over the stored attempt-1 response and this response, with the packet's own held comparisons) and the guard finds a difference; (d) that first difference equals the stored one exactly. The check runs on record and on every reload. Every other combination is refused as before. A natively valid answer can still never be stored as `NATIVE_REJECTED`. `GUARD_REJECTED` can never buy a retry, because attempt 2 is the last.
- **First difference.** The guard raises `VerdictDifference` (a `StepVerdictChanged` with the same message). The difference names the first changed fact in a fixed order: target case, needs, then finding kinds in sorted order (count, then held comparisons), then direct-challenge rows. Sorting the kinds changes no accept/reject decision. The guard module moved from `application/phase7_reask_guard.py` to `adjudication/reask_guard.py` so the evidence store can run it without importing the application layer.
- **Stop.** After recording the outcome, the orchestrator re-raises the guard's `StepVerdictChanged`. Recovery is exhausted, nothing is published and no verdict is derived from attempt 2. The job error code is unchanged (`ASSESSMENT_OPERATION_FAILED`).
- **Version.** This is additive, following the `recovery_rule` precedent. `guard_difference` is omitted from serialization when absent (`exclude_if`), so every earlier outcome keeps its byte-identical document and content-derived `outcome_id`, and it reloads as before. `contract_kind` stays `phase7-role-batch-attempt-outcome-v1`. Older code refuses a `GUARD_REJECTED` record (unknown literal) instead of misreading it.
- Tests: `tests/contract/test_phase7_batch_step_reask.py`, `tests/unit/adjudication/test_step_reask_phase7.py`, `tests/integration/test_run11_phase7_replay.py`.

## Amendment: a patch attempt under the passage rule (18 Dec 2026, Proposed, ADR-087)

Under the selector value `patch-v1` only, attempt 2 of a v4 batch method rejected by the role passage rule (with ADR-080 items) asks for the patch schema and shows the named findings in an extra untrusted context block, so its request no longer carries only the rule. The outcome's `response` is the observed patch; the applied answer is stored beside it as `applied_response` and re-derived by the store. The guard runs on the applied answer. See ADR-087.

## Consequences

- One named slip per step call no longer ends the run; a repeat, an unknown message, a changed or added verdict, or an answer whose verdicts cannot be read does.
- Each retry is a paid call within the same 45-call cap.
- To revert: drop the commits; the legacy profile is unaffected either way.
