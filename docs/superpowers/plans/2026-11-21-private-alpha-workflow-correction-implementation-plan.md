# Private Alpha Workflow Correction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Repository AGENTS/ADR044 require inline execution after separate owner plan approval and explicit execution authorization. Steps use checkbox syntax; this document grants neither.

**Goal:** Make faithful reference reconciliation and independently batched first-pass roles usable through the real local assessment, native freeze/reload and accepted-report pipeline, with honest admission/accounting and legacy compatibility.

**Architecture:** Preserve existing domain graphs and verdict gates. Add an opt-in reference construction/review path, pure execution-budget planning, and versioned batch parent/item execution backed by an identified durable wire journal and additive schema11. Keep the new profile disabled until native Phase7 closure and explicit Phase8bundle-v3 consumers are complete.

**Tech Stack:** Python3.12+, existing uv.lock, Pydantic2, SQLAlchemy/SQLite, httpx, pytest with explicit asyncio/socket plugins, Ruff and configured strict Pyright. No dependency addition.

**Spec:** [Owner-approved design](../specs/2026-11-20-private-alpha-reconciliation-and-call-planning-design.md), SHA256 f81f727e616e926b5631f49e8c9895306c96269c40b1cd1d9bbbcb5a3a86c2fe; [design-stage validation specification](2026-11-20-private-alpha-reconciliation-and-call-planning-validation-plan.md), SHA256 2d093cd97d8c4a048fbb86c628697fa07da9f2fa4f157c1495b000063d46f286; [accepted ADR048](../../architecture/decisions/ADR-048-private-alpha-reconciliation-and-batch-provenance.md). Master §§7.3–7.5/11–12/31–38/44/55 and INV01–15 govern.

**Authorization:** Owner answered “approved” on21November2026 to design/ADR approval for implementation planning and independent plan review only. Planning baseline358e962191ee8bb8c259f349012bdad752f4ada2; application89b4fd144483c372e5b703ecb399c984c633df90. The reviewed design's PROPOSED header is its historical identity, not the current approval record. Design/validation bytes remain unchanged. All tasks below are future work, not completed or authorized execution.

## Global Constraints

- AWS stays stopped and untouched; local/private scope only. Preserve all26failed jobs, original responses, work, evidence and qualified receipts.
- Paid usage136/169,33unused; zero new paid-submission authority. No task below calls live DeepSeek, OpenAlex or Crossref. Do not change private settings, output32768 ceiling,1800second assessment deadline or allowance.
- No search results != no prior art. Similarity != equivalence. All components known != the meaningful configuration is known. Missing detail != novelty. Novelty != value. Budget exhausted != saturation. Conclusion strength never exceeds native evidence/qualification permissions.
- No target quota, dropped combinations, opposing-role merge, evidence clipping, hidden provider fallback, validator relaxation, output repair or fake independent generations.
- New contracts are immutable, extra-forbid and explicitly versioned. Canonical hashes bind actual values; invocation identities distinguish actual attempts, even for identical hashes. Preserve old canonical bytes and old schema/version interpretation.
- First-pass transport groups contain at most8targets initially; all targets/combinations remain assessed. Each role gets at most2semantic attempts/group,1physical dispatch/attempt. Only a known complete rejected response permits the bounded retry. Unknown wire outcome forbids automatic retry/resume.
- Domain/pure construction/planning code has no concrete provider imports, I/O or execution authority. Retrieved/model content is untrusted. No credentials, reasoning, recovery tokens or headers in fixtures/journals/reports.
- Existing MCUVersion/MCUGraph contracts and GateA–D, rebuttal, neutral review, mandatory high-impact reversed order, verdict/freeze/report semantics remain mandatory.
- New method/profile is unqualified until explicitly covered by the qualification mechanism. Existing model/domain qualification is insufficient; no new calibration campaign or Phase9 expansion.
- Unit/contract/integration checks are offline. Heavy checks use qualified Darwin supervision, exclusive global admission, finite deadlines, exact source/environment/node/phase/exit/cleanup accounting. No memory/headroom/swap/paging caps or vetoes.
- Original prerequisite169/274 remains incomplete. Do not restart its historical campaign or reuse the unresolved Phase3A runner. Formal complete verification/detached/acceptance reviews remain OPEN and distinct from development checks.

## Review Focus

1. Two decomposers reuse the same textual MCU/feature IDs: inventory identity must distinguish strategy, source digest and object kind. T1 pins this.
2. A contribution becomes context while its sole qualifier/structured feature disappears: actual typed destinations and real research/sealed handoff must retain it. T1/T2/T9 pin this.
3. Crash after fsync but before SQLite/response, or concurrent roles exchange invocation identity: count consumed reservations once, expose no cases, never auto-repeat. T5 pins these.
4. Restored database has a coherently rehashed parent/item or revoked Phase6 authority: native freeze/reload and report acceptance must recompute closure and reject. T7/T8 pin these.
5. A protocol-sized partition or newly mandatory judge increases calls after an earlier floor fitted: replan actual work; fitting is not completion, and unknown capability blocks paid readiness. T3/T6/T9 pin these.

---

## 1. File map and dependency gates

New paths below are proposed; existing paths were statically located at the planning baseline. Paths without a prefix in a Files block are relative to its stated root. This is not a collected/passing test inventory.

| Task | Independent deliverable | Depends on | Can expose new profile? |
| --- | --- | --- | --- |
| T0 | Credential-safe saved fixtures and scoped legacy dependency-readiness receipt | Owner plan/execution decisions | No |
| T1 | Pure inventory, reference construction and context-retention proof | T0 MCU fixture scope | No |
| T2 | Independent structural review, versioned guidance and real understanding handoff | T1 | Reference path only in offline tests |
| T3 | Pure budget plan and durable read-only counter snapshot | T0 wire baseline | No |
| T4 | Versioned batch contracts and additive schema11 repository primitives | T0 native dependency readiness | No |
| T5 | Identified before-dispatch journal/mirror and crash closure | T3,T4 | No |
| T6 | Same-role batch adapters and atomic independent role-pair execution | T4,T5 | No |
| T7 | Native batch freeze/reload, checkpoint and qualification enforcement | T6 | No |
| T8 | Explicit bundle-v3 compilation/acceptance/reload/export compatibility | T7 + T0 Phase8 readiness | No |
| T9 | Opt-in production composition and full recorded native workflow | T2,T3,T5–T8 | Local/offline opt-in; paid readiness separate |
| T10 | Final affected-owner/static verification and independent implementation disposition | Final relevant source | Never authorizes paid trial |

T4–T8 are internal checkpoints of one dependency-complete batch feature, not separately shippable batch support. A blocker at any consumer keeps batching disabled. A task review checks its own delivered behavior; it does not grant later native/paid/formal readiness. Use a preserved isolated execution checkout if needed; do not reset/clean existing work or create a worktree during this documentation stage.

## 2. Exact test execution recipe for later authorized work

Use the existing interpreter, qualified library and runner; no environment reinstall or live network. The current candidate library is .novelty-harness/alpha-evidence/20261115/native-guard/macos-guard-77923bb737a26d7b.dylib with its adjacent qualification receipt. Verify its binary/receipt using the existing guard before reuse. If qualification/source applicability fails, investigate that runner finitely; do not substitute the old Phase3A runner.

For each task's new owner and compatible group below, first collect the complete named owners after their files exist. All descendant/platform-specific owners identified in §5 are excluded from this no-descendants command recipe, not from required verification; T0 must resolve their qualified route before their dependent feature code:

~~~sh
.venv/bin/python -m scripts.recovery.macos_batches --output .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/TASK/inventory --library .novelty-harness/alpha-evidence/20261115/native-guard/macos-guard-77923bb737a26d7b.dylib --timeout 300 --collect tests/EXACT_OWNER.py
~~~

Execute one complete owner at a time against that same-source inventory:

~~~sh
.venv/bin/python -m scripts.recovery.macos_batches --output .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/TASK/green-OWNER --library .novelty-harness/alpha-evidence/20261115/native-guard/macos-guard-77923bb737a26d7b.dylib --timeout 1800 --inventory .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/TASK/inventory/batch.json --owner tests/EXACT_OWNER.py
~~~

TASK/EXACT_OWNER are substituted from the task/group, not executable placeholders. Runner's actual inventory file is batch.json; use its durable source/configuration identity. A fresh collection is necessary after any relevant edit; do not run a stale-source inventory. Complete required owners run once after their final relevant change; repeat only for another relevant change, actual failure or unresolved concern. Overlap is reconciled by exact source/owner coverage, not inflated aggregate test counts.

For a focused RED selector, use the existing runner's execute API with nodes=[exact_selector], collect_only=False, timeout_seconds=300, native_library=qualified_path, cwd=checkout, directory=fresh_evidence_path. Expected RED is a nonzero child exit and the named new assertion/missing interface, with cleanup complete. The execute API returns an INCOMPLETE batch record for a nonpass; inspect supervision.json and phase events rather than trusting the coordinator exit. Retain all artifacts. Controls remain separately identified. A missing fixture/import typo is not proof of the intended semantic RED.

The runner selects pytest_socket and pytest_asyncio.plugin explicitly with PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, --disable-socket, --allow-unix-socket, strict markers/config and -m 'not network'. Do not invoke plain ambient pytest for native proofs. The dedicated saved-scale owner has the separately accounted2100second outer budget in T9; this does not change any1800second assessment deadline. Actual execution records setup/call/teardown, subtests, exit and cleanup; no skipped/partial owner is PASS. Resource admission remains sequential. Deadline failure is an operational failure, not a reason to omit content or a native gate.

Final static commands after the last relevant code change:

~~~sh
uv run --locked --offline ruff check .
uv run --locked --offline ruff format --check .
uv run --locked --offline pyright
node --check src/novelty_harness/web/static/app.js
git diff --check
~~~

No commands in this section run during planning. Full uv run python scripts/verify.py and clean detached formal acceptance are deferred, not waived or labeled passing.

## T0: Pin fixtures and dependency readiness before dependent feature code

**Files:** Create tests/fixtures/alpha_harness_reference_recording.json and tests/fixtures/reference_batch.py. Add focused fixture assertions to tests/unit/mcu/test_source_inventory.py (new). Evidence manifest/receipts belong under ignored .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/. No production import of tests.

**Interfaces:** Fixture loader load_saved_harness_case() -> SavedHarnessCase, a frozen dataclass with input_text:str, cir:CanonicalIdeaRepresentation, left/right:MCUDecomposition, legacy_proposals:tuple[ReconciliationProposal,...], provenance_sha256:dict[str,str]. New hand-authored plans/reviews are separate fixture inputs after T1/T2, never edits to the three legacy responses. Native fixtures use actual repository/recorded HTTP transports, not a substitute adjudicator.

- [ ] Read the approved plan/design/master requirements, current source/status, all relevant nested AGENTS and ADR040–044. Record execution authority separately; stop without it.
- [ ] Credential-check only the structured job26 input/CIR/A/B/three proposals before copying. Verify exact343word input SHA f7aaf733e0f6bb1ba97debfe506853059df28737f862696086dab42271dad0fd, A29/8 and B21/6. Preserve every original file. Store source provenance and explicit new-fixture status; no hidden reasoning.
- [ ] Write test_saved_case_fixture_preserves_original_critic_failures: all3original proposals retain their exact native combination/material/feature errors with the actual saved context; all14input combinations and comparative improvement feature are present in source fixtures. Observe intended RED for missing fixture/provenance, then GREEN without altering model output.
- [ ] Build a finite readiness manifest for native Phase6/7 and Phase8 consumed interfaces: seal/context/roles, freeze/reload, bundle policy, accepted-report replay, inline/chunk storage, migration/rollback, Q1–Q9 and export parity. Compare current source bytes/modes/lock/config against the actual original receipts, including 19November native proof02 and 20November latency122scope; matching files alone are not acceptance.
- [ ] Obtain the bounded independent source/dependency applicability disposition under ADR044. Reuse prior complete evidence only for the named unchanged contracts, retaining original source/platform/results. If applicability is missing, run exactly the corresponding complete affected owner/native selectors from groups C/D/E below and review the finite gap before dependent code. No blanket old-pass inheritance. T1/T2 may consume only their verified MCU scope while Phase8 readiness is open; T4 and T8 remain blocked on their respective native contracts.
- [ ] Commit fixture/provenance changes with a source-bound readiness receipt. Expected result is READY_FOR_NAMED_DEPENDENCIES or BLOCKED, never formal acceptance or new-batch readiness.

## T1: Implement pure reference inventory, construction and retention bindings

**Files (src/novelty_harness/):** Create mcu/reference_models.py, mcu/source_inventory.py, mcu/reference_reconciliation.py, mcu/context_retention.py. Modify mcu/critic.py only to share unchanged deterministic conservation predicates when necessary. Tests: new tests/unit/mcu/test_source_inventory.py and test_reference_reconciliation.py; existing complete group A.

**Interfaces:**

- build_source_inventory(idea:CanonicalIdeaRepresentation,left:MCUDecomposition,right:MCUDecomposition) -> MCUSourceInventoryV1.
- construct_reconciliation(idea:CanonicalIdeaRepresentation,inventory:MCUSourceInventoryV1,plan:ReconciliationPlanV1) -> ReconciliationConstructionV1.
- validate_context_retention(idea:CanonicalIdeaRepresentation,graph:MCUGraph,construction:ReconciliationConstructionV1) -> None. Check actual finalized CIR and realized graph destinations, not only construction copies; rerun immediately before publication and real handoffs.
- Inventory binds actual input/CIR/A/B digests. SourceRefV1 identifies strategy, decomposition digest, owning candidate/combination ID, object kind and typed nested path/local ID. Feature F1 is local to its owning MCU; a directed edge is bound by owner plus exact subject/relation/object and an unambiguous source occurrence, and a scalar by owner plus field name. No nested identity uses a bare local ID. LiteralInputSpanV1 uses strict integer Unicode code-point start/end offsets. MaterialBindingV1 is a tagged source-field or literal-span reference; there is no supplied material-text/hash authority.
- ReconciliationPlanV1 carries inventory digest, group IDs, exhaustive source resolutions, material/label bindings, split feature/edge routing, context bindings and reasons/uncertainties. ContextRetentionBindingV1 resolves an actual typed CIR constraints[i], unknowns[i], claimed_advantages[i].statement or a represented target's material field; it binds source fact, destination, expected scope and exact value digest. A feature needs a real represented feature attachment, not only a CIR string. Unsupported destinations/paths are forbidden.
- Construction carries actual MCUCandidate/CombinationCandidate tuples, exact source/feature/edge/qualifier lineage, resolved context values/digests, plan/inventory hashes and all mechanical validation results. IDs derive canonically from actual scope/content. No I/O/model/provider access.

- [ ] Write test_inventory_binds_actual_cir_and_both_versions and test_equal_ids_in_a_and_b_remain_distinct: swapping either decomposition/CIR fails; same ID in A and B remains two source identities. Add test_same_strategy_feature_ids_are_scoped_to_their_owning_mcu: two MCUs in A each use F1 with different concepts/support; both copy correctly and a swapped owner/feature/support/edge binding rejects. Foreign/missing/duplicate/unused references fail.
- [ ] Write parameterized construction tests: exact single-group feature/edge copy; direction unchanged; split routes exhaustive; qualifiers copied to each affected split; literal span handles emoji/combining characters without byte-offset conversion; empty/out-of-range/bool offsets reject. Each material scalar still occurs in one actual support excerpt; joining disjoint snippets fails.
- [ ] Write tests for combination remap, exact statement/member/directed-link retention, exact dedup with all lineage refs, and rejection of a collapse below2distinct members. No automatically retired combination, inferred synonym/edge or dummy target.
- [ ] Write test_context_only_cannot_erase_sole_limitation, test_context_feature_requires_real_output_feature and test_unclear_context_scope_stays_represented_or_unresolved. Inventory/reason/raw-input-only destinations reject; positive typed carriers contain the literal value and real feature concept/support. Missing/ambiguous scope rejects context treatment. test_correct_construction_cannot_authorize_missing_realized_destination passes the intact construction but removes/swaps the actual final graph qualifier/feature; validation rejects. Legacy no-mechanism/no-edge context eligibility stays unchanged.
- [ ] Pin the constructor's pure/immutable behavior in the new owner, using the T0 saved case and a new hand-authored preservation-complete plan fixture:

~~~python
before = canonical_hash((case.cir, case.left, case.right))
inventory = build_source_inventory(case.cir, case.left, case.right)
construction = construct_reconciliation(case.cir, inventory, plan)
assert canonical_hash((case.cir, case.left, case.right)) == before
assert len(construction.combinations) >= 1
assert any(f.concept == 'comparative improvement' for c in construction.candidates for f in c.mcu.features)
~~~

- [ ] Run each new rule RED with exact assertions; implement the interfaces minimally. Run new complete owners and group A after the final relevant change. Differential legacy criticism preserves canonical objects and exact failure classes/messages; do not improve old behavior incidentally.
- [ ] Commit the pure constructor/retention checkpoint. No application profile is enabled.

## T2: Add independent review and versioned understanding integration

**Files (src/novelty_harness/):** Create mcu/reference_critic.py and mcu/reference_prompts.py; modify mcu/decomposition.py, mcu/reconciliation.py, intake/pipeline.py and web/semantic.py for explicit profile dispatch. Existing mcu/prompts.py v1 instructions stay registered/unchanged. Tests: tests/unit/mcu/test_reference_reconciliation.py, new tests/unit/mcu/test_reference_understanding.py, group A and affected group F understanding owners.

**Interfaces:**

- StructuralReviewV2 binds actual inventory/plan/construction digests, exactly6existing StructuralTestResult values, exhaustive context_binding_reviews:tuple[ContextScopeJudgmentV1,...] and unresolved findings; its schema has no replacement candidates/graph. ContextScopeJudgmentV1 contains binding_id, disposition VALID/INVALID/UNKNOWN, target/global scope, affected target IDs, explanation and literal source support. Exactly one judgment per actual construction context binding is required; duplicate/foreign/missing IDs or scope mismatches reject. Only a supported VALID judgment authorizes that handoff. INVALID/UNKNOWN must retain the fact as represented under a new valid plan or fail explicitly unresolved without publishing the context-only graph; a generic six-test pass cannot authorize it.
- review_constructed_reconciliation(idea,left,right,alignment,plan:ReconciliationPlanV1,construction:ReconciliationConstructionV1,*,runner:SemanticRunner) -> StructuralReviewV2. The actual plan is supplied, not merely its digest.
- reconcile_reference_decompositions(idea,left,right,alignment,*,runner:SemanticRunner) -> ReconciliationResultV2. V2 retains all common ReconciliationResult fields consumed by sufficiency/version creation and adds explicit contract_kind, inventory/plan/construction/review identity and context retention receipt. Parse old untagged ReconciliationResult with its original schema, new records only by their new tag; no default added to legacy records.
- UnderstandingComponents gains explicit reconciliation_profile:Literal['legacy-v1','mcu-reference-plan-v1']='legacy-v1'. New decomposition-a-v2/b-v2 guidance is selected only for this profile. cap_understanding_sufficiency consumes the shared fields without changing legacy outputs. MCUVersion/MCUGraph remain unchanged.

- [ ] Write test_scope_and_validation_limitations_remain_qualifiers, test_independent_contributions_not_merged_for_budget and test_relationship_bearing_configuration_is_retained using supported synthetic examples, not an arbitrary expected Novcheck target count. Model prompts remain guidance; deterministic construction/support/conservation and independent review govern acceptance.
- [ ] Write test_model_cannot_replace_constructed_graph and test_all_six_tests_and_support_required: replacement/extra fields, missing/duplicated tests and unsupported definite judgments reject. test_context_scope_review_is_exhaustive rejects missing/duplicate/foreign/UNKNOWN context binding judgments and changed target/global scope even with all six generic tests passing. A separate call receives A/B/plan/construction; decomposers receive only defensive CIR copies, never each other's output.
- [ ] Write test_material_failure_or_unknown_caps_findings and test_finalized_cir_rechecks_context_bindings. Failed/null tests, unresolved relations/global unknowns and incompatible combination interpretations preserve existing affected-target ceilings through real UnderstandingComponents, PreparedUnderstanding and MCUVersion provenance.
- [ ] Observe RED; implement opt-in task/prompt registries and drainable inventory/plan/construction/review artifacts, including failed attempts. New plan task and structural-review task have distinct versions/audits; no mechanical rejection is sent to the critic for waiver. Preserve original CIR independently and recheck retention against the actual final CIR and realized MCUGraph before publication. Structural scope judgments remain bound to that exact plan/construction; later mutation or a changed destination is not covered.
- [ ] Run new complete owners and group A plus group F's test_semantic_recovery.py, test_normalization_attribution_guidance.py and test_assessment_wiring.py after their last change. New saved-case positive fixture may remain explicitly unresolved; original3legacy proposals still fail. Commit; no paid compliance claim.

## T3: Add actual-call snapshots and budget admission

**Files (src/novelty_harness/):** Create ports/execution_budget.py and application/execution_budget.py; modify web/assessment.py for a lock-protected read-only WireBudget.snapshot() and the post-preparation/pre-research hook. Tests: new tests/unit/web/test_assessment_budget_preflight.py; group F's config/wiring/semantic owners and existing WireBudget integration tests.

**Interfaces:**

- WireCallSnapshotV1: journal identity/scope, complete-prefix digest/ordinal, limit, actual reserved count and remaining; malformed accounting cannot create a snapshot.
- ExecutionBudgetPort.snapshot() -> WireCallSnapshotV1; no domain hardcoding of169 or33.
- BatchPartitionPolicyV1 pins max_targets=8, exact sorted targets/partition version and protocol policy/measurements. ProtocolCapacityV1 records explicitly reviewed input/output limits and measurement method/source; no invented current vendor token capacity. Unknown policy stays unknown.
- ExecutionCallObligationV1 contains stable obligation ID, current workflow stage, graph/case/context/partition digest, exact role/group or tail-operation identity, target IDs, attempt number and status REQUIRED / SATISFIED_SEALED / COMPLETED / UNKNOWN_OUTCOME, plus actual native completion/attempt/audit receipt IDs and digests. PendingWorkV1 contains the exact obligation ledger, required report-call obligations and separately listed unknown contingencies. Producers derive states from repository-validated batch outcomes/items/checkpoint and actual stage audits, never model estimates. Before a repository case exists, all known future obligations are explicitly REQUIRED at the prepared-graph scope. Only REQUIRED entries contribute future calls; already reserved attempts remain charged exclusively in the wire snapshot, never charged again as future work. UNKNOWN_OUTCOME blocks continuation rather than inventing pending success. A sealed validated sibling may satisfy its role obligation without semantic half-group publication. Rejected first response creates exactly one REQUIRED attempt2 only for that role. Tail IDs are unique and mutually exclusive, so a known judge/rebuttal is not counted both as a generic reserve and a concrete operation. ExecutionBudgetPlanV1 binds graph/MCUVersion/case/partition, snapshot, known floor, unknowns and disposition KNOWN_INFEASIBLE / NOT_KNOWN_INFEASIBLE / CAPABILITY_UNCONFIRMED.
- plan_execution_budget(*,graph:MCUGraph,snapshot:WireCallSnapshotV1,partition:BatchPartitionPolicyV1,pending:PendingWorkV1) -> ExecutionBudgetPlanV1; require_budget_feasible(plan:ExecutionBudgetPlanV1) -> None raises AssessmentBudgetInfeasible with code ASSESSMENT_BUDGET_INFEASIBLE only for known infeasibility. A protocol-unconfirmed profile cannot dispatch paid work or claim readiness.

- [ ] Write RED tests asserting floors27/36/64targets with8pergroup are8/10/16first-pass calls. Empty/duplicate/foreign target partitions reject. Protocol splitting increases the actual group count; an overlarge full single-target packet rejects without clipping.
- [ ] Write test_known_infeasible_floor_stops_before_research_dispatch with33remaining and34known mandatory calls: zero research/model dispatch after preparation, plan retained, failed operational job and no success exports/verdict. Exact equality is not known-infeasible, not a guarantee. Include known family/planner/critic/report tail work; default native fallback profile reserves0report-model calls.
- [ ] Write tests that reservations with lost/invalid replies count, returned-response counts are irrelevant, malformed tails block, and no allowance refund occurs. Snapshot reads use existing file lock/O_NOFOLLOW policy without modifying the journal. Add test_replan_counts_only_outstanding_role_and_tail_work: after the last group is complete first-pass floor is0; accepted sibling plus one rejected role needs1retry; one newly mandatory judge with exactly1remaining call fits and dispatches exactly once. Test complete roles with no pending first-pass obligation, no double tail count, stale/foreign completion receipt rejection, and reseal invalidates the entire old case/partition ledger. T6/T9 own the real native receipt derivation and hook tests.
- [ ] Observe RED; implement pure planner and hook immediately after valid prepared understanding, before family planning/research. Persist versioned plan and unknowns. Do not activate batching before T9; legacy profile uses its real2Nfloor. Commit after complete new owner/group F wiring and counter controls pass.

## T4: Add versioned batch contracts and schema11 primitives

**Files (src/novelty_harness/):** Create adjudication/batch_models.py, ports/adjudication_batch.py, evidence/graph/phase7_batch_models.py and evidence/graph/phase7_batch_store.py. Modify adjudication/repository.py, evidence/graph/migrations.py and sqlalchemy_repository.py for explicit batch methods. Tests: new tests/unit/adjudication/test_role_batch_execution.py, tests/unit/evidence/graph/test_phase7_batches.py; groups B/C and schema owners in D.

**Interfaces and persisted contracts:**

- RoleBatchConfigurationV1: run/assessment/context/snapshot/case, role, ordered targets, partition/prompt/schema/model/configuration identities and complete packet digest. Scope is a set, never a fake single target.
- RoleBatchAttemptV1: native unique invocation ID, configuration ID and immutable INTENT metadata committed before provider access. Append-only RoleBatchAttemptOutcomeV1 records complete accepted/rejected response or credential-safe failure reference, semantic/wire request hashes, response/audit identity, actual usage or unknown and timing. No completion authority from model data.
- RoleBatchItemExecutionV1: configuration/actual parent attempt/reservation IDs, exact target/selector, item hash, whole response hash and packet binding. Phase7ArtifactV3 uses a tagged SemanticExecutionRecord-or-RoleBatchItemExecutionV1 execution union; original artifact-v2/execution-v1 classes/defaults/hashes stay untouched. AnyPhase7Artifact is the explicit old/new reader union.
- Repository methods: register_role_batch_configuration(run_id,config)->str; begin_role_batch_attempt(run_id,configuration_id)->RoleBatchAttemptV1; record_role_batch_outcome(run_id,outcome)->str; record_batch_role_pair(run_id,prosecution_attempt_id,defense_attempt_id)->tuple[str,...]; load_role_batch_closure(run_id)->RoleBatchClosureV1. Pair publication derives all item/case records from native stored outcomes in one transaction; caller/model-supplied child authority is rejected.
- WireReservationV2, WireLedgerCheckpointV1 and RoleBatchClosureV1 are provider-neutral models in adjudication/batch_models.py, consumed by T5/T7. The checkpoint includes all complete ordered journal-prefix metadata, including legacy/non-batch reservations, exact count/digest/last ordinal and scoped identity; no body/credential data.
- Schema11 tables: phase7_role_batch_configurations, phase7_role_batch_attempts, phase7_role_batch_attempt_outcomes, phase7_role_batch_items, phase7_wire_reservations, phase7_wire_checkpoints, phase7_wire_checkpoint_rows and phase7_frozen_batch_dependencies. Composite foreign keys bind run/context/assessment/snapshot/configuration/attempt as applicable. Unique invocation IDs and journal(scope,ordinal)/reservation IDs prevent conflicting mirrors. Immutable rows/outcome events preserve history; no parent packet duplication per item. A transaction helper may remain private to the store.

- [ ] Write test_schema10_to11_additive_reopen_and_failure_rollback: old rows/logical bytes remain equal, schema1–9 unsafe-data guards remain, old binary refuses11, failure during DDL/metadata rolls back, reopen enforces FKs. New databases create11; migration accepts prior10 explicitly rather than the current range(1,10) guard.
- [ ] Write RED tests for exact target/config/attempt scope; missing/foreign IDs; duplicate/extra items; model-supplied execution; same response hash across two actual invocation IDs; actual pair transaction rollback at parent/item/case/transition writes. Assert the intended native authority rejection, not an unrelated FK error.
- [ ] Implement and verify new contracts/schema/store without changing legacy model fields or enabling orchestration. Native checks reconstruct request/response selection against real context/packet, not hashes alone. Keep existing singular per-target case constraints.
- [ ] Run complete new owners, B/C and consumed D schema owners; retain exact source/version/reopen receipts and commit. This checkpoint is not batch freeze/report readiness.

## T5: Bind native invocation identity before actual HTTP dispatch

**Files (src/novelty_harness/):** Create runtime/dispatch_identity.py; modify web/assessment.py WireBudget and new phase7_batch_store.py; extend ports/execution_budget.py with reservation/checkpoint port. Tests: new tests/unit/web/test_wire_dispatch_identity.py, tests/unit/evidence/graph/test_phase7_batches.py; group F wire/provider owners. No DeepSeek payload/prompt/model configuration change is required for identity.

**Interfaces:** ModelDispatchIntentV1 carries application-owned invocation/configuration/run scope. bind_dispatch_intent(intent:ModelDispatchIntentV1) is a ContextVar-backed context manager isolated per async task; current_dispatch_intent() returns that intent or None. The identity stays outside model context/config text. BatchDispatchJournalPort verifies intent, commits exact mirror and binds observed actual wire request; checkpoint/read operations are explicit. bind_dispatch_intent takes a required keyword journal:BatchDispatchJournalPort and installs both intent and journal port in task-local context for the awaited call. The orchestrator supplies its native repository port after the assessment DB/run exist; no static repository is required when the model client is created before understanding. WireBudget reads that context in its hook; legacy calls with no batch intent retain their original counted row format/behavior.

- [ ] Write RED failpoint tests before append, after fsync/before mirror, after mirror/before transport, after transport/before response and before pair publication. Check actual transport calls and both reopened durable stores, not only mocks of authority.
- [ ] Pin order: committed native INTENT -> under WireBudget lock append/flush/fsync versioned reservation -> exact SQLite mirror commit -> transport. Native repository must not hold a SQL write transaction while waiting for journal lock; freeze uses the same journal-then-SQL lock order after quiescing calls. No mirror/append failure may dispatch.
- [ ] Write test_death_before_reservation_is_not_dispatch (clean complete journal,0reservations), test_death_after_fsync_keeps_unknown_charged_attempt (1consumed,no child/no auto-resume), test_missing_predispatch_mirror_cannot_be_backfilled_by_response, test_identical_authorized_later_attempt_has_new_identity and test_corrupt_tail_blocks_dispatch_without_repair. Later explicit attempts are represented only in offline fixtures, not live authority.
- [ ] Test concurrent prosecutor/defender contexts cannot overwrite IDs; repeated dispatch under the same invocation is denied before transport. v2 rows bind ordinal/journal/reservation/invocation/config/scope, endpoint category/host and actual nonsecret wire digest; no headers/body text/credentials stored. Semantic request hash and physical wire digest stay distinct.
- [ ] Implement strict mixed legacy/v2 reading and one-to-one mirror validation. Incomplete/corrupt/conflicting history yields accounting unknown and blocks further dispatch; never truncate, repair, refund or infer an unobserved result. Unknown outcome is retained and cannot freeze a successful run.
- [ ] Collect and run complete new owner/F wire/provider controls after final change. One physical dispatch per semantic attempt remains independently tested through recorded httpx, including streaming failure. Commit; no new inference.

## T6: Add same-role batch adapters and atomic first passes

**Files (src/novelty_harness/):** Create application/phase7_batch_model_adapter.py, application/phase7_batches.py and adjudication/batch_prompts.py; extend ports/adjudication.py with an optional batch composition, leaving default target_roles behavior intact. Modify application/phase7.py only for explicit branch/mandatory-work hooks. Tests: new tests/unit/adjudication/test_batch_roles.py and tests/contract/test_phase7_role_batch_model_adapter.py; groups B/C/F.

**Interfaces:**

- BatchProsecutionResponseV1(items:tuple[ProsecutionCase,...]) and BatchDefenseResponseV1(items:tuple[DefenseCase,...]) are the model output schemas; exact item counts/targets/role/scope are validated natively against the full packet. They contain no execution authority.
- BatchProsecutionPort.propose(packet:AdjudicationCasePacket,*,target_ids:tuple[str,...],attempt:RoleBatchAttemptV1)->CompletedProsecutionBatchV1; equivalent BatchDefensePort returns CompletedDefenseBatchV1. Completed results are application-owned wrappers for response plus actual SemanticCallAudit/attempt/reservation bindings, never the requested model schema. Rejected complete output becomes a durable outcome; transport/unknown outcome aborts operation.
- partition_role_targets(target_ids:tuple[str,...],policy:BatchPartitionPolicyV1)->tuple[tuple[str,...],...]. Actual measured protocol constraints may subdivide sorted groups before dispatch; never re-size indefinitely after failure.
- run_independent_batched_first_passes(run_id:str,packet:AdjudicationCasePacket,*,prosecutor:BatchProsecutionPort,defender:BatchDefensePort,repository:Phase7AdjudicationRepository,budget:ExecutionBudgetPort,partition:BatchPartitionPolicyV1)->tuple[Phase7ArtifactV3,...].
- Each adapter executes exactly one semantic attempt. Orchestrator registers a fresh INTENT and invokes it; one bounded retry is available only for a complete observed schema/native rejection. Each actual attempt has a unique ID and charged reservation. derive_role_work_obligations(run_id:str,packet:AdjudicationCasePacket,closure:RoleBatchClosureV1,partition:BatchPartitionPolicyV1)->tuple[ExecutionCallObligationV1,...] is implemented here from authoritative native receipts; completed roles cost0future calls and a failed observed role adds only its one eligible retry. Revalidate graph/case/context/partition and exact role/group states on each use; reseal invalidates all old work. Completed sibling stays sealed operationally, never enters opposing retry context. Pair publication uses T4 native transaction after both roles validate.

- [ ] Write test_exact_target_set_once_per_role and test_no_cross_role_or_cross_group_output_in_context: every group gets the same full immutable packet plus selected IDs; no opposing/sibling/prior-group response is present, even on retry. Input snapshots cannot mutate.
- [ ] Write test_complete_packet_is_not_clipped and test_foreign_target_context_or_evidence_rejected. Run existing validate_prosecution_case/validate_defense_case and GateD clarification for each item. One invalid/missing/extra/duplicate item rejects the response; no partial valid-item salvage.
- [ ] Write test_half_group_never_publishes, cancellation/write-failure cases and test_exact_all_target_coverage_required_for_firstpassescomplete. Valid sibling survives only as a sealed attempt receipt; cancellation has no half-group semantic completion. Parent/item selectors rederive exact output JSON; one parent generates many items but counts once. Identical actual requests made twice count twice.
- [ ] Observe RED, implement explicit phase7-role-batch-v1 ports/adapter/orchestration. Replan actual group count before first passes and before any new required rebuttal/judge/research work. All rebuttals, dispute detection, neutral adjudication and high-impact reversed-order paths keep original individual calls and gates.
- [ ] Run new complete owners plus B/C/F impacted owners. Existing legacy Phase7 integration remains default; new batching still cannot be selected by the live alpha before T7–T9. Commit.

## T7: Close native freeze/reload, checkpoints and method qualification

**Files (src/novelty_harness/):** Create adjudication/batch_frozen.py; modify adjudication/repository.py, application/phase7.py, evidence/graph/phase7_store.py, phase7_batch_store.py and sqlalchemy_repository.py. Old frozen.py/model definitions stay unchanged. Tests: tests/unit/adjudication/test_role_batch_execution.py, tests/unit/evidence/graph/test_phase7_batches.py and groups B/C.

**Interfaces:** FrozenAdjudicationV2 retains exact common findings/permissions and uses contract_kind phase7-frozen-adjudication-v2, method_version phase7-adjudication-v2, exact batch dependency IDs and wire_ledger_checkpoint_id. AnyFrozenAdjudication is a tagged old/new reader union. Native methods freeze_phase7_adjudication/load_frozen_adjudication dispatch by explicit version; old records/hashes are not upgraded. Quiesce registered attempts, derive complete checkpoint from the actual locked live journal, commit metadata-only prefix/mirrors and bind it before native freeze. A restored DB rederives frozen closure from its scoped rows/checkpoint; it does not fabricate an external journal or authorize fresh dispatch.

- [ ] Write RED for accepted/missing/extra/foreign/swapped/coherently rehashed parent/config/item/packet/schema dependencies; rejected/undispatched attempt history cannot disappear. Unknown charged outcomes block successful freeze. All accepted attempts require exact pre-dispatch reservation + response/audit joins.
- [ ] Write test_revoked_phase6_authority_fails_batch_freeze_and_reload and sealed-context restart invalidation. Rebuild repository case, per-item native semantics, all ordinary artifacts, all registered batch configurations/attempts/outcomes and exact prefix closure; hash equality alone never grants authority.
- [ ] Write checkpoint tests: database-only reopen succeeds with complete native closure; missing/foreign/rehashed prefix row fails; appended report-stage journal reservations cannot change the frozen prefix/count/digest. Prefix completeness includes legacy/non-batch rows through exact ordinal. Hashes are native provenance, not vendor attestation.
- [ ] Write test_old_method_qualification_cannot_implicitly_authorize_batch_method: a qualified old method/model does not qualify the new source-bound method/profile. Production remains NOT_YET_QUALIFIED/NOT_QUALIFIED absent an explicitly matching trusted registration; strong-positive permission stays blocked. No trusted issuer/calibration is invented by this correction.
- [ ] Observe RED; implement transactional frozen-dependency publication, authoritative reload and old/new dispatch, with intrinsic I/O/SQLite errors treated as rollback failures. Keep verdict policy and existing GateA–D semantics. Run complete B/C/new owners and commit; Phase8 readiness still required.

## T8: Add explicit bundle-v3 through native report acceptance

**Files (src/novelty_harness/):** Modify reporting/bundle.py, models.py, execution.py, repository.py; evidence/graph/report_input.py, report_store.py, report_validation.py, report_document.py, sqlalchemy_repository.py; application/phase8.py and phase8_sections.py. Add reporting/batch_bundle.py for batch-parent projection/validation. Propagate the explicit bundle-reader union to the consuming reporting modules listed in group E below, without unrelated refactoring. Tests: new tests/unit/reporting/test_batch_bundle_policy.py, tests/unit/evidence/graph/test_phase7_batches.py; complete groups D/E and native Phase8 integrations.

**Interfaces:** Add a sibling ReportInputBundleV3 and AdjudicationReportingClosureV3 with literal p8-bundle-v3/phase8-report-input-bundle-v3, FrozenAdjudicationV2, AnyPhase7Artifact, unique actual batch-parent/config/attempt/checkpoint dependencies and truthful shared-generation projections. Do not widen legacy ReportInputBundle fields/defaults or alter its v1/v2 digest algorithm. Define ReportBundle = ReportInputBundle | ReportInputBundleV3; keep original BundlePolicyVersion literal unchanged and add AnyBundlePolicyVersion for reader/compiler entrypoints. v3-specific validation/projection lives in batch_bundle.py; no recursive import or unsafe cast to the old model.

Native load_report_input_bundle(...,bundle_version:AnyBundlePolicyVersion='p8-bundle-v2')->ReportBundle chooses v3 only explicitly and rejects mismatched frozen/profile versions. Report compilation configuration records the selected deterministic policy exactly once, with explicit v3 support; old configurations/default registries/canonical bytes remain supported as before. New AuthorityKind values, if needed for parent/checkpoint refs, are only explicit new-version inputs; they do not alter old record serialization. Existing report acceptance/storage/segment formats remain unchanged.

- [ ] Write test_v3_bundle_rejects_missing_batch_parent and tests for swapped item refs, forged shared-generation claims, stale snapshot, revoked authority and rehashed checkpoint. Native load/compile/accept/reload/export rejoin actual parents once; child item hashes never masquerade as whole model responses or extra independent observations.
- [ ] Write legacy differential tests over original v1/v2 inline/chunk reports: canonical input/configuration/artifact/frozen/report/export logical bytes, digests, IDs and accepted replay remain exactly equal. Use copied DBs; never rewrite the original evidence or update goldens merely to pass. Unsupported v3-to-old policy combinations fail.
- [ ] Write test_inline_chunked_export_parity_all_questions for actual FrozenV2 -> bundle-v3 -> real compiler/fallback -> native ACCEPTED -> reopen -> JSON/YAML/Markdown. Assert Q1–Q9, scope/qualifiers/uncertainty/permissions/citation support and equal report identity/content; no test adjudicator or validator monkeypatch. Shared parent metadata does not re-decide findings.
- [ ] Observe RED; implement typed policy/reader/compiler/authority integration. Preserve ADR041 cross-process reproducibility and ADR043 inline/chunk corruption/migration/rollback behavior. Run new owner plus complete D/E, required native integrations and original-source-compatible report replays. Commit; batching remains disabled until T9 composition/proof.

## T9: Wire the opt-in alpha and prove the real full workflow

**Files (src/novelty_harness/):** Modify web/config.py, web/assessment.py, web/worker.py, web/launch.py, application/vertical_slice.py and application/models.py only where explicit composition/report policy/budget callbacks or safe typed-failure relay require it. Create web/job_failures.py for the closed failure envelope/reader and relay policy. Do not change the native guard kernel or no-descendants bootstrap policy. The Phase7VerticalSliceResult/Phase8VerticalSliceResult adjudication annotations also consume AnyFrozenAdjudication; keep original fixture-adjudication branches distinct. Add an optional execution-budget callback/port to Phase7Ports; no concrete web/provider import from domain. ReportCompilationRequest gains an explicit bundle policy selection defaulting to existing v2; the vertical slice passes v3 only for the new profile. New config execution_profile defaults legacy-v1 and accepts private-alpha-reference-batch-v1; no current protected config edit or automatic enablement. Tests: new tests/integration/test_reference_batch_alpha.py, a separate new tests/integration/test_reference_batch_scale.py containing only the one full-scale proof, new tests/integration/test_private_alpha_budget_failure.py for the actual Darwin failure transport, and new tests/unit/web/test_job_failures.py; group F and selected complete upstream A–E where touched.

**Interfaces:** The new profile explicitly selects reference understanding, batch ports, identified wire accounting, phase7-adjudication-v2 and bundle-v3. Budget callback runs post-preparation/pre-research, with the sealed packet before Phase7, and immediately before newly mandatory semantic work in the existing escalation/rebuttal/judge paths. It records a new immutable plan, reserves known tail work and fails before dispatch when infeasible. Worker/job error remains operational with safe code/trace/progress and no accepted/downloadable report. TypedWorkerFailureV1 is a closed extra-forbid envelope with contract tag, exact job_id and allowlisted code ASSESSMENT_BUDGET_INFEASIBLE; never exception prose. Darwin worker.main catches the actual typed application exception separately and atomically writes that envelope. Legacy generic exceptions remain generic. launch.main adopts its safe code only after a ready/dispatched, reaped native worker exits1 with cleanup complete, no timeout/interruption and the existing generic ASSESSMENT_OPERATION_FAILED outcome. Deadline/interruption/bootstrap/cleanup errors take precedence; malformed/missing/foreign/extra/unsupported failure data cannot override them. Require a fresh owned job output slot: preexisting worker-failure/result files block launch and remain preserved; do not adopt stale errors. Read strict regular non-symlink files. This relay is in job_failures/launch, not a guard-policy redesign. Linux run_job remains behaviorally unchanged and its platform proof is separately allocated in §5. No existing provider is silently substituted.

- [ ] Write test_verified_context_binding_survives_research_and_sealed_case using actual understanding -> research -> Phase6/7 manifest/case -> report input: the literal qualifier and comparative improvement feature object survive. The original unknowns and unresolved ceiling reach frozen findings.
- [ ] Write test_recorded_reference_batch_workflow_freezes_accepts_reloads_exports with recorded HTTP through actual DeepSeek/search adapters, real wire hooks/repository/compiler and complete packet. Cover at least1meaningful combination,1material dispute, normal rebuttals, neutral review and mandatory high-impact reversed order. Both role contexts remain independent; failed attempts/counts remain visible. No production test imports or fake acceptance.
- [ ] Write test_full_saved_case_scale_call_and_deadline_accounting using the actual saved A/B source scale or larger conservative reference-preserving graph, not a reduced quota. Include all14input combinations through exact dedup/remap, all qualifiers and comparative improvement. Report actual accepted target count/first-pass partition, all extra semantic work, request/output serialized sizes, actual reserved attempts, elapsed and native exit/cleanup; no expected positive novelty. Unknown qualifications keep strong-positive blocked.
- [ ] Write test_darwin_budget_failure_reaches_failed_job_without_downloads: exercise actual typed application failure -> fixed native worker entry -> owned supervision -> launch -> JobStore status, using offline recorded transport/test-only boundary injection and no production test hooks. Add pure envelope/relay tests for stale/foreign/extra/unexpected codes, arbitrary secret-bearing exception redaction, cleanup/deadline/interruption precedence, and zero downloadable formats. No synthetic adjudication/acceptance is involved in a failure-transport proof. Resolve the qualified Darwin supervisor-testing route before this changed production boundary.
- [ ] Write test_new_required_judging_work_recomputes_tail_reserve, protocol repartition and no-success-download negatives. A floor fitting earlier does not waive later mandatory work; one whole sealed target too large stops without clipping. Unknown provider capacity is an explicit paid-readiness blocker even if recorded transports pass.
- [ ] Observe RED; implement composition without changing current protected config/service/database. Use fresh copied fixture DB/journals for offline runs. Run small authority/transaction cases before the full-scale proof; the dedicated test_reference_batch_scale.py owner contains only the saved-scale assessment and runs in one isolated native invocation with finite2100second outer supervision. The unchanged operation deadline is1800seconds from real run_live_assessment start through required native accepted reload/export; use monotonic operation timing and account setup/assertion/teardown separately within the300second outer overhead allocation. Outer-owner timeout is INCOMPLETE and is not proof that the assessment itself exceeded1800seconds. Paid readiness requires affirmative native completion, all3exports and measured operation elapsed<=1800, not merely an outer test pass. Other complete owners retain their finite reviewed owner budgets. Preserve deadline/size failures honestly; they block paid readiness and do not authorize latency/content redesign.
- [ ] After passing final relevant owners, commit the opt-in path and record new-profile dependency readiness separately from paid readiness. Any local server refresh/config activation is separately described and zero-inference; this plan grants no paid submission or AWS authority.

## T10: Final source-bound verification and independent implementation disposition

**Files:** Documentation/evidence/status only after final relevant implementation commit. Do not add regression tests for prose. Use maintained docs/development/private-alpha-status.yaml and status.yaml to report actual stage.

- [ ] Freeze exact commit/tree, source byte/mode manifest, uv.lock/environment/plugins/offline policy, chosen task/readiness receipts and final finite collected inventory. Reconcile all complete affected owners below to their final applicable source; list overlap and separate native proof identities without inventing a single aggregate execution.
- [ ] Run remaining complete affected owners once against the final relevant source and all static commands in §2. Re-run only for source/dependency change, real failure or an unresolved issue. Keep mandatory native proof/review obligations distinct; do not consolidate independent gates without approval.
- [ ] Obtain independent whole-change implementation review against the approved design, this plan, actual diffs/RED/GREEN/native/static receipts, compatibility and limitations. Resolve Critical/Important defects and verify after final relevant changes. A task self-review never replaces this review.
- [ ] Record three distinct outcomes: named new-profile dependency readiness; scoped implementation review; formal acceptance OPEN. Separately record provider capability/context/output qualification and full-scale1800second/33call fit as measured, unknown or blocked. Passing recordings cannot establish live model reliability or scientific coverage.
- [ ] Save a clean local commit and restorable bundle/bare HEAD/tree proof; preserve all failures and append continuation/evidence/status. Report files, requirements, tests added, exact commands/results, source identity, ADR048 implementation status, limitations and deferred work. No push/merge/deploy/AWS/destructive cleanup.
- [ ] Only after actual readiness, propose a separately bounded paid operation for an explicit owner decision, with then-current actual allowance and exact input. Neither this plan nor its execution approval grants that submission.

## 3. Complete affected owners and allocation

These are finite file-owner selectors; execution collects their exact nodes at the final applicable source. Each listed existing file must be present. New files are marked new in tasks. Never replace a complete affected owner by only its newly added test. If implementation expands the consumed/change surface, update and review the finite manifest before additional execution; no automatic whole-repository campaign.

**A — Understanding/legacy conservation (T1/T2):**

~~~text
tests/unit/mcu/test_decomposition.py
tests/unit/mcu/test_alignment.py
tests/unit/mcu/test_critic.py
tests/unit/mcu/test_reconciliation.py
tests/unit/mcu/test_overrides.py
tests/adversarial/test_phase2_mcu_attacks.py
tests/unit/test_phase2_architecture_guards.py
tests/integration/test_phase2_understanding_pipeline.py
tests/integration/test_phase1_slice_with_phase2_components.py
~~~

**B — Native role/gate/frozen authority (T4/T6/T7):**

~~~text
tests/unit/adjudication/test_execution_provenance.py
tests/unit/adjudication/test_roles.py
tests/unit/adjudication/test_contracts.py
tests/unit/adjudication/test_frozen.py
tests/unit/adjudication/test_judge.py
tests/unit/adjudication/test_policy.py
tests/unit/adjudication/test_context.py
tests/unit/adjudication/test_packet.py
tests/unit/adjudication/test_gates.py
~~~

**C — Native repository and cross-phase consumers (T4/T6/T7):**

~~~text
tests/unit/evidence/graph/test_phase7_store.py
tests/unit/evidence/graph/test_sqlalchemy_repository.py
tests/unit/evidence/graph/test_assessment_view.py
tests/adversarial/test_phase7_authority_semantics.py
tests/unit/test_phase7_architecture_guards.py
tests/integration/test_phase6_assessment_parity.py
tests/integration/test_phase7_slice.py
~~~

**D — Native report persistence/accepted/replay (T4 schema; T8 consumers):**

~~~text
tests/unit/evidence/graph/test_report_artifact_loading.py
tests/unit/evidence/graph/test_report_store.py
tests/unit/evidence/graph/test_report_segments_schema.py
tests/unit/evidence/graph/test_report_segment_authority.py
tests/unit/evidence/graph/test_report_document.py
tests/unit/evidence/graph/test_report_validation_lifetime.py
tests/adversarial/test_phase8_authority_semantics.py
tests/integration/test_phase8_slice.py
tests/integration/test_phase8_compiler.py
~~~

**E — Shared bundle/authority/compiler projections (T8 union consumers):** All following complete owners are included because the new bundle union reaches their production inputs, even when a particular helper requires no code edit. Unrelated YAML/serialization/render implementation owners are included where exact logical-byte preservation is consumed; no refactor is authorized.

~~~text
tests/unit/reporting/test_attempts.py
tests/unit/reporting/test_bundle.py
tests/unit/reporting/test_bundle_identity.py
tests/unit/reporting/test_bundle_policy.py
tests/unit/reporting/test_citation_revalidation.py
tests/unit/reporting/test_citations.py
tests/unit/reporting/test_claims.py
tests/unit/reporting/test_compiled_revalidation.py
tests/unit/reporting/test_composition.py
tests/unit/reporting/test_contracts.py
tests/unit/reporting/test_drafts.py
tests/unit/reporting/test_execution.py
tests/unit/reporting/test_fallback.py
tests/unit/reporting/test_firewall.py
tests/unit/reporting/test_ir.py
tests/unit/reporting/test_ir_revalidation.py
tests/unit/reporting/test_obligations.py
tests/unit/reporting/test_plan.py
tests/unit/reporting/test_recommendations.py
tests/unit/reporting/test_record_projection_policy.py
tests/unit/reporting/test_rendering.py
tests/unit/reporting/test_rendering_digest.py
tests/unit/reporting/test_rendering_parity.py
tests/unit/reporting/test_rendering_payload.py
tests/unit/reporting/test_rendering_yaml.py
tests/unit/reporting/test_repair.py
tests/unit/reporting/test_serialization.py
tests/unit/reporting/test_uncertainty.py
tests/unit/reporting/test_value.py
tests/unit/reporting/test_verification.py
tests/unit/reporting/test_wording.py
tests/unit/reporting/test_yaml_io.py
~~~

Consuming production modules in E, if their type signatures require widening, are reporting/{artifacts,citations,claims,drafts,execution,fallback,firewall,ir,obligations,plan,recommendations,rendering,repair,uncertainty,value,verification,wording}.py and application/{phase8,phase8_execution,phase8_sections,phase8_tracing,phase8_exports}.py. Change only types/version dispatch and necessary v3 authority projections; old payload semantics/bytes remain pinned. Missing mapped source paths are a plan defect to resolve before execution.

**F — Alpha semantic/wire/composition boundary (T2/T3/T5/T9):**

~~~text
tests/unit/web/test_semantic_recovery.py
tests/unit/web/test_critic_recovery.py
tests/unit/web/test_normalization_attribution_guidance.py
tests/unit/web/test_assessment_wiring.py
tests/unit/web/test_config.py
tests/unit/web/test_worker.py
tests/unit/web/test_macos_live_worker.py
tests/unit/web/test_macos_supervision.py
tests/unit/web/test_launch.py
tests/unit/web/test_jobs.py
tests/unit/web/test_credentials.py
tests/contract/test_deepseek_provider.py
tests/contract/test_deepseek_streaming.py
tests/contract/test_report_ports.py
tests/integration/test_private_alpha_assessment.py
tests/integration/test_private_alpha_saved_report.py
~~~

Existing expensive native selectors specifically retained inside those complete owners include:

- tests/integration/test_private_alpha_assessment.py::test_recorded_production_workflow_freezes_accepts_reloads_and_exports
- tests/integration/test_phase7_slice.py::test_real_phase7_slice_freezes_repository_result
- tests/integration/test_phase7_slice.py::test_real_phase7_slice_supports_direct_partial_and_combination
- tests/integration/test_phase7_slice.py::test_agreed_substantive_partial_still_receives_neutral_adjudication
- tests/integration/test_phase8_slice.py::test_real_slice_compiles_loaded_report_and_preserves_summary_only_branch
- tests/integration/test_phase8_slice.py::test_corrupt_authority_prevents_any_report_export
- tests/unit/reporting/test_bundle_policy.py::test_native_v1_and_v2_preserve_full_projection_and_original_v1_algorithm
- tests/unit/evidence/graph/test_report_segments_schema.py::test_v9_additive_segments_migration_is_atomic_and_preserves_existing_bytes

These are not additional duplicate runs when their complete owner already covers them at the required source. Their parameterized exact node IDs come from fresh qualified collection. The new full saved-scale workflow remains a separate required proof from legacy replay and small corruption/atomicity cases.

## 4. Requirement and validation coverage

| Design / validation group | Task/proof owner |
| --- | --- |
| §4 / G1 granularity and independent inputs | T2; A/F |
| §5.1/5.3 / G2–G4 scoped inventory, copy, features, directed combinations | T1; new MCU owners + A |
| §5.2 / G3b actual context/feature retention | T1/T2/T9, real research/sealed/report handoff |
| §5.3 / G5 structural review, uncertainty, legacy negatives | T0/T2; A/B |
| §7 / G6 actual floor/unknowns/protocol admission | T3/T6/T9; new budget owner + F |
| §6.1 / G7 exact targets, separate contexts/full evidence | T6; new adapter contract + B/C |
| §6.2–6.3 / G8/G8b actual parents, wire identity, crash truth | T4/T5/T7; new batch/wire/native owners |
| §6.2–6.3 / G9 atomicity/exact complete coverage | T4/T6/T7; native transaction/reopen attacks |
| §6.3–6.4 / G10 closed freeze/load/qualification | T7/T8; B/C/D |
| §6.4 / G11 schema/legacy/bundle/reports | T4/T8; D/E |
| §8 / G12 full production/source/resource proof | T9/T10; new full-scale owner + F |

Plan self-review checks all design sections and G1–G12, interface names/types, strict legacy defaults, task dependency order, complete owner existence and command/runner agreement. Planned tests are not claimed collected or passing. Independent plan review must bind the final document hash and actual source baseline; Critical/Important gaps block owner execution approval until corrected/rechecked.

## 5. Completion boundaries and owner handoff

Known runner/platform prerequisites, required at T0 and rechecked before each dependent change:

| Whole owner / proof | Platform and route | Blocked dependent scope |
| --- | --- | --- |
| tests/unit/reporting/test_bundle_identity.py and test_record_projection_policy.py | Spawn children. Current qualified Darwin no-descendants recipe is incompatible. Require an already-qualified compatible route, or independently reviewed exact unchanged legacy-source/dependency applicability retaining original receipt identity. | T8 bundle/projection changes; no old proof can establish new v3 behavior. |
| New v3 cross-process native identity proof | Fresh complete native build/reload in separate interpreters/hash seeds, exact accepted IDs/read-only DB logical state, closed batch checkpoint/parent dependencies. Compatible route must be qualified first. | T8/T10 batch report readiness. A new in-process mock cannot substitute. |
| tests/unit/web/test_worker.py | Spawns children and exercises Linux-only run_job -> run_owned_operation. Require a qualified existing offline Linux route (no AWS connection), or independently reviewed applicability of unchanged run_job/WorkerReport/supervision/job dependencies at their original proved source. | Any changed Linux run_job dependency. Darwin worker.main changes do not establish Linux coverage; shared dependency edits invalidate reuse. |
| tests/unit/web/test_macos_live_worker.py, test_macos_supervision.py and new tests/integration/test_private_alpha_budget_failure.py::test_darwin_budget_failure_reaches_failed_job_without_downloads | Darwin control tests start/build/supervise real child processes; they cannot run inside the current no-descendants pytest child. Existing pure cases may run there only as a separately identified subset, never a full-owner pass. Require the actual qualified outer-control route before complete-owner execution. | T9 worker.main/launch/typed failure relay and its fresh Darwin native proof; unchanged guard controls require named dependency applicability, not a blanket old pass. |

tests/unit/web/test_launch.py remains a complete group F owner under the ordinary guarded recipe: its four existing tests use monkeypatch/configuration files and spawn no processes. The new pure test_job_failures.py owner also uses that recipe; the new actual Darwin failure transport owner above requires the qualified outer-control route.

Add tests/unit/web/test_macos_guard.py as a preserved guard dependency if bootstrap/native validation is consumed differently; changing guard/kernel/bootstrap behavior is outside this correction and requires separate design authority. No protected service/config/database changes follow from resolving a test route. Scan all owners and their fixture dependencies for descendant/OS requirements before dispatch, not only direct imports. Do not run an incompatible owner and label its unrelated platform error a semantic RED. Source-applicable legacy evidence never covers changed behavior or the new v3/typed-failure proof. If a qualified compatible route is unavailable, record the exact T8/T9 dependency block and present a bounded runner/platform correction separately; this plan does not authorize that redesign or weaken supervision. T1–T3 may proceed only on their own verified scope. Do not omit a required owner, replace/consolidate an independently required proof, reuse the historical Phase3A runner or grant whole-plan readiness.

Current deliverable is the detailed plan and independent plan review only. Owner design/ADR approval is complete; owner plan approval and explicit executing-plans authority remain pending. The repository already prescribes inline execution; no additional execution-mode choice is needed.

Development success requires the feature's affected native/compatibility proofs and implementation review. Paid readiness additionally requires reviewed actual provider protocol capacity, full-scale deadline/known-tail feasibility and a separately approved exact submission; current33unused calls do not prove fit. Formal acceptance remains separately OPEN, including full verify.py, all required native/adversarial/golden/cross-phase gates, clean detached verification, source/evidence reconciliation and distinct independent acceptance reviews. Do not call a partial development receipt formal acceptance.
