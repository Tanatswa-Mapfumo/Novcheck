# ADR-044 — Implementation-first development and acceptance scheduling

- Revision: 2, 13 October 2026.
- Status: **ACCEPTED — Revision 2 independently reviewed and approved by the user for governance-only repository application on 13 October 2026.**
- Scope: prospective scheduling and milestone allocation; no product architecture, scientific semantics, technical acceptance criterion or test is changed.
- Historical decision context: AWS was designated the primary development environment, with provisional checkpoint `0bc5a758b82f30d3a13b96d3e638cf33d81920d6`, tree `33050d8d66f32d8f1735d258e7a5ed577bd78604`, parent `823fd2e336d244d39de560c91fdb23346a10950c`. This is decision context, not a permanent active-checkpoint assertion.

## 1. Decision and authority

Complete all planned Novcheck implementation phases before comprehensive final acceptance. This supersedes the earlier schedule requiring formal Phase 8 acceptance by 15 October 2026. Master §0.4 and AGENTS §1 establish explicit current user authority. The decision changes acceptance timing and progression gates, not architectural scope, scientific validity, correctness, security, provenance, robustness or required tests.

Work remains separately authorised, spec-driven and phase-specific. Historical source, approvals and execution receipts remain preserved. Unknown Mac-local changes require stable source/evidence reconciliation before final authoritative acceptance; they do not automatically block isolated, authorised AWS development. This decision grants no Mac access, credential transfer, confidential-evidence transfer or new optional distribution scope.

This ADR supplies the central prospective scheduling overlay. It supersedes conflicting timing/progression instructions in master §§0.2/61 and Appendix D, AGENTS verification/completion rules, Phase 8 design §§26–27, Task 24/final-gate/review sequencing and related historical plans. It does not supersede their technical obligations. Previously approved technical ADRs and historical recovery records need no edits for this overlay to operate.

## 2. Staged development and independent review

The required sequence is governance alignment → phase-specific architectural design → independent architectural review and approval → detailed implementation plan → independent implementation-plan review and approval → explicitly authorised `superpowers:executing-plans` with task-gated TDD → focused implementation verification and review.

An independent reviewer must be distinct from the artifact's author/implementer, receive the governing requirements and exact artifact identity, assess scope/correctness/dependencies, and record findings and their disposition. A separately tasked fresh reviewer may be an independent human or agent; author/implementer Codex self-review is preparation, **not a substitute for independent design or implementation-plan review**. User approval is distinct from the review evidence and is required at the design and plan gates. The user's independently recorded assessment may supply review evidence when it actually covers the relevant artifact.

Approval of one stage does not authorise a later stage. Written-design approval permits separately requested planning; approved-plan presence does not authorise execution. The deferred independent whole-phase acceptance review and final independent system review remain distinct from these development reviews. Historical limits against repeated broad acceptance reviews do not remove design/plan review requirements.

## 3. Three distinct outcomes

### 3.1 Dependency readiness — bounded, task-specific development decision

Dependency readiness establishes that a named set of existing contracts is safe for a specified dependent feature at an exact source identity. It neither declares the entire preceding phase implementation reviewed nor confers formal acceptance.

Before a Phase 9 feature consumes Phase 8 behavior, require the bounded procedure in §4 and the Phase 8 milestone allocation. Readiness may be granted only for the reviewed dependency scope; unresolved blocking defects prohibit dependent implementation. Separately authorised Phase 9 architectural design may proceed while this assessment is open and must expose unresolved dependencies. No comprehensive repository run, clean detached acceptance or final independent acceptance review is a prerequisite to this development decision.

### 3.2 Implementation reviewed — whole-phase development milestone

Required phase behavior, interfaces and contracts must be present; all **development-assigned** obligations in the approved requirement/milestone allocation must have passing source-bound evidence and a meaningful implementation review. The unqualified phrase “all phase exit criteria pass” MUST NOT be used as a development gate when the original criterion combines technical behavior with formal acceptance execution. Such mixed criteria must be decomposed explicitly without modifying their original technical text.

Require meaningful RED/GREEN for new deterministic behavior and reproduced defects; honest baseline results for already-correct behavior; affected owner unit/contract/native/integration/adversarial/golden tests; necessary cross-phase regressions; broader checks for shared architecture; applicable Ruff lint/format and configured strict Pyright. Tests must fail for the intended RED, preserve their assertions and run after the final relevant change. A required native correctness proof is not optional because it is costly.

A phase implementation review evaluates approved design/plan conformance, each development-assigned requirement, scientific/security/provenance invariants, dependencies, actual failures and limitations. Blocking defects must be resolved; safe limitations must be explicit and preserve the phase's approved behavior and permission restrictions. Record requirement-to-test/review coverage, exact commit/tree/source manifest, locked environment, commands/selectors, outcomes, review and reproducible backed-up checkpoint. Documentation-only work receives meaningful reference, scope, consistency, traceability and whitespace checks rather than application tests solely for prose.

Whole-phase implementation review requires all its development-assigned obligations, not merely a dependency-ready subset. Dependency readiness permits only separately authorised work on verified contracts; it does not excuse missing phase functionality or remove its implementation-review closure work. Remaining whole-phase development obligations stay open and must be completed before planned implementation is considered finished.

### 3.3 Formally accepted — comprehensive approved acceptance

After all planned implementation phases are complete, including the explicitly approved Phase 11 scope, require:

1. Fresh final inventory and explicit network exclusions, complete `uv run python scripts/verify.py` including Ruff lint/format, configured strict Pyright and the complete required repository pytest suite.
2. All specified functional/scientific/semantic/security/provenance/native-persistence/compatibility/adversarial/golden/cross-phase acceptance gates, including required private native recipes outside pytest.
3. New required clean detached-checkout verification at the agreed exact implementation SHA, independently source/environment/inventory/phase/exit/supervision/cleanup accounted.
4. Full source/evidence/provenance reconciliation: stable owner-supplied Mac handoff and source differences, original historical-tree limitations, regenerated-golden provenance and actual platform/source identities. Matching source never converts Mac execution into AWS evidence.
5. Retained independent Phase 8 whole-phase acceptance review/checklist, final independent whole-system review, required remediation confirmation and approved acceptance record/handoff.

Every original Phase 8 §27 criterion must be satisfied in full for formal acceptance. The mapping changes when sub-obligations are proved, not their technical meaning. Readiness, implementation review, historical passes or partial/interrupted execution confer no formal acceptance. Deferred formal obligations remain **OPEN / DEFERRED**, never PASS. No consolidation of independently required gates, executions or reviews is authorised; any proposal to consolidate requires separate explicit review and approval preserving scope and independence.

## 4. Bounded Phase 8 readiness procedure

Use the allocation in `docs/governance/phase8-milestone-allocation.md` ([maintained Phase 8 mapping](../../governance/phase8-milestone-allocation.md)). Before executing dependent feature tasks:

1. Define the feature's Phase 8 interfaces, data/authority/persistence paths and required sub-obligations. List exact test selectors and complete affected owners, relevant upstream Phase 6/7 regressions, necessary native/integration cases and known defects in a finite manifest. Resolve review gaps before running; static mapping is not evidence.
2. At the proposed development source, verify the corresponding positive behavior and negative controls. Any report consumer requires native upstream identity/revalidation, instruction/data authority isolation, provenance validation, scoped permissions and failure-safe behavior. Consuming report text/exports additionally requires Q1–Q9 completeness/limitations, scoped semantics, citation support and format parity. Persistence/replay consumers additionally require native transactions, replay/reopen/migration/corruption/rollback, and ADR-041/043 compatibility guarantees. The companion mapping specifies the exact requirement coverage.
3. Run focused correctness cases and **complete affected owners** where behavior is consumed/changed, plus necessary native real-pipeline and upstream regressions. New defects receive exact RED/GREEN. Broaden affected scope when shared architecture changes; never replace native recomputation or evidence with mocked/hash-only authority. No aggregate count substitutes for a required test or assertion.
4. Bind receipts to commit/tree and actual source-file/mode manifest, locked dependencies, explicit pytest plugins/offline restrictions, fresh selected node inventory, full setup/call/teardown events, exit and supervision/cleanup. Prior complete evidence is eligible only when a reviewed source/dependency comparison establishes applicability; document that comparison and retain original receipt identity. Incomplete supervision or partial selected coverage cannot pass readiness. An irrelevant historical failure remains disclosed rather than silently relabeled.
5. Run applicable Ruff/format and configured strict typing; review the readiness manifest, passing controls, known defects and dependency coverage. Record a bounded implementation/dependency review and approved decision: scope ready, blocked, or narrower explicitly verified scope. A defect affecting the selected contracts blocks dependent code until fixed and verified. Do not grant readiness by deferring that defect to final acceptance.

The procedure stops at its declared finite scope. It does not require all Phase 8/upstream owner groups wholesale, the entire repository, the Task 24 comprehensive acceptance sequence, clean detached verification or final acceptance review. A necessary native correctness test may be expensive; it remains required. If a readiness gap requires additional checks, update/review the finite manifest before execution, rather than silently launching comprehensive acceptance. This ADR starts no tests or feature task.

## 5. Requirement allocation and standards retained

Phase 8's mapping retains the original master exit criterion and all ten design §27 criteria verbatim. Criteria 1–9 supply development behavior to be proved for whole-phase implementation review and revalidated in formal acceptance. Criterion 10 is split into native persistence/authority behavior, affected frozen Phase 6/7 regressions during development, all stipulated upstream regression groups at formal closeout, and complete repository verification at formal closeout. Final whole-phase/detached/reconciliation obligations in the approved plan are separately retained. Readiness selects the applicable development sub-obligations; it does not shrink whole-phase implementation or final coverage.

Master §§49/60/72, Appendix C and every approved architectural/technical requirement remain intact. Phase 9 retains the full adversarial suite and all high-severity cases, including only the master-approved known-limitations treatment that lowers verdict permission. Phase 10 retains actual empirical reliability/calibration/qualification work; mocks do not prove live quality. Phase 11 retains approved scope and stable semantic correctness; this amendment neither removes approved functionality nor approves currently optional distribution features.

ADR-041 preserves deterministic cross-process v2 proof, original v1 compatibility and closed native dependency checks. ADR-043 preserves exact logical bytes, inline compatibility, segmentation, corruption rejection, atomic publication/rollback, migrations and intrinsic SQLite limits. Application transactional `ACCEPTED` status is unrelated to project formal acceptance. ADR-042 preserves unrestricted memory policy v3: no caps, headroom/pressure/swap/paging vetoes, memory-triggered termination or V8 heap limits; heavyweight jobs remain sequential/locked, finitely timed, functionally supervised and cleaned up with durable source-bound accounting. Existing offline/plugin/socket policy and opt-in network requirements remain unchanged.

A runner with unresolved supervision/cleanup/accounting failure must be investigated and validated before future heavyweight reuse. The historically stopped Phase 3A `ABORTED / CLEANUP_INCOMPLETE` receipt is not a successful acceptance or dependency-readiness gate. Preserve it without restart or relabeling. This runner prerequisite does not block governance or separately authorised architectural design.

## 6. Durable governance versus evolving status

Use [docs/development/status.yaml](../../development/status.yaml) as the maintained source of truth for evolving development state. AGENTS and README link to it; this ADR contains historical decision context only. The status record must contain its update timestamp, active checkpoint commit/tree and source-manifest reference, phase/workflow stage and actual stage authorisation reference, separate dependency-readiness records keyed by feature/contracts, separate whole-phase implementation-review status, formal-acceptance status/deferred obligations, blockers and evidence/review references.

Update the status record at each authorised stage transition/checkpoint; a field update reports a decision/evidence and does not itself create authorisation. Distinguish implementation checkpoint from a documentation-only handoff commit to avoid self-referential SHA assertions. Claims lacking evidence remain OPEN/UNKNOWN. Explicit current user instruction prevails over stale status; a discovered mismatch must be surfaced and corrected at the next authorised status update, never silently interpreted as permission.

Phase 8 traceability remains the source-bound requirements/evidence mapping, not a second editable active-stage register. Historical `source_checkpoint` retains its recorded meaning; its old workflow-authorisation field is identified as historical and points to the status record for current authority. Current readiness or active checkpoint must not be hardcoded into durable ADR or permanent README prose.

## 7. Application and historical preservation

Apply only approved changes needed to active instructions, milestone allocation and navigation. Do not add retrospective notices to ADR-041–043, old recovery reports, Phase 0–7 plans or the storage supplement: the central overlay and active master/AGENTS/Phase 8 references resolve their operating interpretation. Preserve approved technical wording, historical deadlines/holds, outcomes, checkouts, backups and evidence. If a future ambiguity cannot be resolved by those active references, any historical notice needs a specific separately reviewed necessity; none is proposed here.

Applying an approved revision requires deliberate reconciliation of preserved interrupted drafts. Unapproved historical/technical changes must not enter the governance commit; restore baseline content only with explicit authority after verifying external byte/mode snapshots and diff. No automatic reset/clean or destructive discard is authorised.

The approval record distinguishes strategy approval, corrected wording approval and repository-application authority. The user approved Revision 2 wording and a governance-only documentation commit on 13 October 2026. This approval grants no Phase 9 design, planning, execution or comprehensive verification authority; those stages retain their separate gates.

## Approval provenance

The user independently reviewed and approved the Revision 2 package for application on 13 October 2026. Approved package SHA-256 manifest: `c854b4ae266e3e85ffdb066824ff08ec2809886e7d03a8fc11155f09e369afbd`. Approval request SHA-256: `ac7289b86c6efee71598586c3a5f7f144a567b7a874b794ef8eca9a5e8ce84e8`. The preserved package and exact approval are recorded in the external governance-application evidence; evolving stage/source/results belong in the maintained status register.
