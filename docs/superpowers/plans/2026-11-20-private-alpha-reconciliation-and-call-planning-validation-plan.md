# Design-stage validation plan: reconciliation and call planning

Status: PROPOSED test/verification specification for the authorized design review.
This is not an approved task-by-task implementation plan or execution authority.
Design: ../specs/2026-11-20-private-alpha-reconciliation-and-call-planning-design.md.
ADR048 is proposed only. No tests, model calls, migration or code are started here.

## 1. Evidence and immutable baseline

Bind development to the eventual approved commit/tree and actual source byte/mode
manifest, uv.lock, explicit pytest plugins/offline/socket policy and finite selected
node inventory. Preserve job26 and all earlier evidence. Source design baseline is
f9ba794; application89b4fd1;136actual calls/169overall,33unused, no new paid authority.

Copy only credential-checked structured original input/decompositions/proposals into
new test fixtures with hashes/provenance. Keep the original live proposals untouched
as negative controls. A hand-authored reference plan and scripted structural review
are new test inputs under their new contracts, never “repaired live responses.”
No raw reasoning, keys, passwords or job recovery tokens in fixtures/artifacts.

## 2. Requirement-to-proof matrix

Planned test names below identify future behavior, not existing or passing tests.
Every new deterministic rule gets observed RED then minimal GREEN. Baseline controls
that already pass remain reported as controls. No timing-only success assertions.

| Group | Required behavior / representative planned selectors | Requirement |
| --- | --- | --- |
| G1 Granularity | `test_scope_and_validation_limitations_remain_qualifiers`; `test_independent_contributions_not_merged_for_budget`; `test_relationship_bearing_configuration_is_retained` | FR-MCU001–006, INV03–05/09 |
| G2 Reference scope | `test_inventory_binds_actual_cir_and_both_versions`; `test_equal_ids_in_a_and_b_remain_distinct`; `test_foreign_missing_duplicate_or_unused_binding_rejected` | AGENTS7/8, master12 |
| G3 Construction | `test_single_group_copies_all_features_and_edges`; `test_reverse_edge_and_qualifier_cannot_disappear`; `test_split_routes_and_shared_qualifiers_are_exhaustive`; `test_disjoint_text_cannot_be_joined_into_a_material_scalar` | FR-MCU002–005 |
| G3b Context handoff | `test_context_only_cannot_erase_sole_limitation`; `test_context_feature_requires_real_output_feature`; `test_verified_context_binding_survives_research_and_sealed_case`; `test_unclear_context_scope_stays_represented_or_unresolved` | INV05/12, FR-MCU002/006 |
| G4 Combinations | `test_remap_preserves_exact_members_statement_and_links`; `test_single_member_collapse_rejected`; `test_incompatible_combination_graphs_remain_unresolved` | FR-MCU005/006 |
| G5 Structural review | `test_model_cannot_replace_constructed_graph`; `test_all_six_tests_and_support_required`; `test_material_failure_or_unknown_caps_findings`; `test_legacy_proposals_keep_exact_native_rejections` | master12/INV12 |
| G6 Budget | `test_known_infeasible_floor_stops_before_research_dispatch`; `test_actual_wire_reservations_include_lost_and_rejected_replies`; `test_new_required_judging_work_recomputes_tail_reserve`; `test_floor_fit_is_not_completion_guarantee` | INV01/06/12, G09 |
| G7 Batch contract | `test_exact_target_set_once_per_role`; `test_no_cross_role_or_cross_group_output_in_context`; `test_complete_packet_is_not_clipped`; `test_foreign_target_context_or_evidence_rejected` | master31–35 |
| G8 Truthful execution | `test_one_parent_call_many_item_refs_not_many_calls`; `test_parent_response_and_item_selector_join_exactly`; `test_same_hash_different_attempts_both_count`; `test_model_cannot_supply_execution_authority` | master44/54, AGENTS6–8 |
| G8b Dispatch identity | `test_death_before_reservation_is_not_dispatch`; `test_death_after_fsync_keeps_unknown_charged_attempt`; `test_missing_predispatch_mirror_cannot_be_backfilled_by_response`; `test_identical_authorized_later_attempt_has_new_identity`; `test_corrupt_tail_blocks_dispatch_without_repair` | real wire accounting/native closure |
| G9 Atomicity | `test_half_group_never_publishes`; `test_parent_child_or_pair_write_failure_rolls_back`; `test_cancellation_retains_attempts_without_partial_semantic_completion`; `test_exact_all_target_coverage_required_for_firstpassescomplete` | native Phase7 authority |
| G10 Freeze/load | `test_missing_extra_swapped_or_coherently_rehashed_parent_fails`; `test_revoked_phase6_authority_fails_batch_freeze_and_reload`; `test_failed_attempt_dependencies_cannot_be_erased`; `test_old_method_qualification_cannot_implicitly_authorize_batch_method` | native gates/closure |
| G11 Compatibility | `test_schema10_to11_additive_reopen_and_failure_rollback`; `test_old_artifact_execution_frozen_and_reports_unchanged`; `test_v3_bundle_rejects_missing_batch_parent`; `test_inline_chunked_export_parity_all_questions` | ADR040/041/043 |
| G12 Full path | `test_recorded_reference_batch_workflow_freezes_accepts_reloads_exports`; `test_full_saved_case_scale_call_and_deadline_accounting`; `test_budget_infeasibility_has_no_success_downloads` | approved alpha native workflow |

## 3. New planned owners and existing complete affected owners

Proposed new deterministic owners:

- tests/unit/mcu/test_source_inventory.py
- tests/unit/mcu/test_reference_reconciliation.py
- tests/unit/web/test_assessment_budget_preflight.py
- tests/unit/web/test_wire_dispatch_identity.py
- tests/unit/adjudication/test_role_batch_execution.py
- tests/unit/adjudication/test_batch_roles.py
- tests/unit/evidence/graph/test_phase7_batches.py
- tests/contract/test_phase7_role_batch_model_adapter.py
- tests/unit/reporting/test_batch_bundle_policy.py
- tests/integration/test_reference_batch_alpha.py

Complete affected owners selected after final implementation file mapping include:

- MCU: tests/unit/mcu/test_decomposition.py, test_alignment.py, test_critic.py,
  test_reconciliation.py, test_overrides.py; tests/adversarial/test_phase2_mcu_attacks.py;
  tests/unit/test_phase2_architecture_guards.py; tests/integration/test_phase2_understanding_pipeline.py.
- Native role execution: tests/unit/adjudication/test_execution_provenance.py,
  test_roles.py, test_contracts.py, test_frozen.py and test_judge.py. Existing model
  adapter consumers are in the execution-provenance owner and Phase7 slice; the
  separately listed batch model-adapter contract owner is new, not an existing file.
- Persistence/authority: tests/unit/evidence/graph/test_phase7_store.py;
  tests/adversarial/test_phase7_authority_semantics.py; tests/integration/test_phase7_slice.py;
  tests/unit/test_phase7_architecture_guards.py.
- Consumed Phase8 contracts: tests/unit/reporting/test_bundle.py,
  test_bundle_identity.py, test_bundle_policy.py, test_record_projection_policy.py,
  test_execution.py; tests/unit/evidence/graph/test_report_artifact_loading.py and
  test_report_store.py. Include tests/integration/test_phase8_slice.py and affected
  tests/adversarial/test_phase8_authority_semantics.py cases for accepted/frozen
  reopen, native corruption/rollback and v3 closure. Schema/inline/chunk native
  owners test_report_segments_schema.py and test_report_segment_authority.py cover
  the preserved additive migration/storage contract where consumed. Bind exact
  whole affected owners and expensive consumers in the implementation plan after
  final dependency mapping; no guessed aggregate count or omitted native gate.
- Web/wire boundary: tests/unit/web/test_semantic_recovery.py,
  test_normalization_attribution_guidance.py, test_assessment_wiring.py,
  test_config.py, test_worker.py and test_jobs.py;
  tests/contract/test_deepseek_provider.py and test_deepseek_streaming.py;
  tests/integration/test_private_alpha_assessment.py for actual composition/HTTP
  counters. These are current files; exact impacted node inventory is frozen in
  the subsequent implementation plan.

All named existing files were located in the current checkout; new files are marked
as proposed. This mapping is not permission to run every historical phase campaign
or a claim that any future test has been collected or passed. Independently
required native gates/reviews remain distinct. Full configured Ruff/format/Pyright
remain required after the final relevant change. Formal full verification and clean
detached acceptance remain separately OPEN.

## 4. Saved-case and differential proof

1. Replay each unchanged job26 critic response with actual persisted context;
   require its original native combination/material/feature rejection.
2. Build a new positive reference-plan fixture over the saved validated A/B data.
   Start with an explicitly unresolved preservation-complete plan if necessary;
   never assert an arbitrary expected reduced MCU count or positive novelty.
   Qualifiers, `comparative improvement`, all directions and14input combinations
   must survive. Unsupported merges/splits must still fail rather than be repaired.
3. Include a source eligible for the legacy context-only early return whose sole
   limitation/structured feature would disappear. Reject an inventory/reason-only
   destination. A positive reference fixture must bind the literal fact to an actual
   typed CIR/output field and feature object, then verify them in the finalized
   research handoff and native sealed case. Legacy context-only behavior is unchanged.
4. A new structural-review response must independently supply all six tests and
   retain justified MATERIAL/unknown outcomes. Confirm ceiling propagation through
   native understanding, research and frozen findings.
5. Differential legacy checks compare canonical objects, hashes, failure classes
   and actual quoted support. New result versions do not reinterpret old records.
6. For target sets27/36/64 and max8, demonstrate the conditional first-pass floors
   8/10/16. Also test smaller protocol-sized partitions, overlarge complete packets,
   uncertain capability, exact-budget equality and a newly expanded dispute/judge
   requirement. Never count item responses instead of wire requests.

## 5. Native batch authority proof

Use the real repository and real model adapters over deterministic recorded HTTP
transport. No fixture adjudicator, patched validator, fake acceptance or report.
Production code receives no test imports. Start with a small multi-target native
case for exact transaction/closure attacks; then a representative saved-case-scale
run for call count, request/output size and deadline behavior. Every target and
combination remains covered; both roles exist independently. Include at least one
material dispute with original rebuttal/neutral scope and mandatory high-impact
reversed-order judging to prove batching did not bypass those paths.

Exercise the new pre-dispatch identity with deterministic failpoints before journal
append, after full fsync/before SQLite mirror, after mirror/before transport, after
transport/before response commit, and after response/before role-pair publication.
Reopen both stores; consumed reservations never disappear, undispatched intents do
not become model calls, and unknown responses never become cases. A later explicitly
authorized identical attempt has a new identity and does not overwrite/deduplicate
the old reservation. Also test two concurrent role contexts, mirror/journal scope
mismatch, incomplete journal tail, unexpected extra reservation and missing mirror.
No crash recovery backfills execution authority or automatically repeats a call.
A complete immutable wire-prefix checkpoint must join its actual batch reservations;
reopen from the database alone, then prove appended report-stage journal entries
cannot change that frozen prefix. Missing, changed or foreign checkpoint data fails.

Inject failures at configuration, attempt, item-binding, role-case, frozen manifest
and dependency publication. Require actual intended native rejection/rollback,
not unrelated FK or immutable-conflict errors. Reopen/reload and then corrupt
parent/item/config/packet/scope rows, including coherently recomputed hashes;
required native semantic/dependency checks must reject. Validate sealed-context
restart invalidates all old groups; no stale response reuse across contexts.

Native report consumers must load repository-frozen v2, build actual bundle-v3,
compile/accept/reload and export allQ1–Q9with complete limitations and parity.
Run old inline/chunked report replay without rewriting original DB/archives. Original
v1/v2 bytes and accepted identities stay unchanged; no golden updates merely to
make altered behavior green. Native legacy-to11 migration must preserve every old
row's logical bytes, FK enforcement, old-method read behavior and atomic rollback.

## 6. Resource discipline and evidence

All unit/contract/integration checks are offline with explicit plugins/socket
policy. Heavy native jobs are finite, sequential, globally admitted and supervised
with owned exit/reap/cleanup and source before/after receipts under ADR042/044.
Use the qualified Mac runner; do not reuse the unresolved historical Phase3A runner
or restart its old campaign. No memory/headroom/swap veto or cap. Record actual
setup/call/teardown, exact nodes/owners, locked dependencies, output hashes, request
sizes, wire-attempt counts and actual exit/deadline. Preserve partial/failed runs;
never relabel them as full passes.

Start with cheap deterministic RED/GREEN; run necessary native owner/compatibility
proofs once after the final relevant change. Broaden only for a changed dependency,
failure or unresolved native correctness issue. A representative full-scale native
export may be costly; it remains required, and failure to complete under the reviewed
alpha deadline blocks paid readiness. This plan does not promise a cheap full-scale
report or authorize removing report content.

## 7. Review and paid-readiness exit

Implementation-plan review must bind exact owner selectors and readiness gaps before
execution. Implementation review must confirm source/schema/version compatibility,
all required positive/negative native proofs, real call accounting, legacy source
applicability and the full recorded workflow. Formal acceptance is separate.

A future paid proposal may be made only after native scope is ready, capability/
payload limits and known mandatory work are measured, and a source-bound plan fits
the then-current allowance. List contingencies honestly: local recordings cannot
prove model reliability, scientific evidence coverage or end-to-end live success.
Only a new exact owner submission decision authorizes another paid operation.
Current136/169usage,33unused and stopped AWS remain unchanged by this design work.
