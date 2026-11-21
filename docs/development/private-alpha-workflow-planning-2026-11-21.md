# Local workflow correction: implementation planning

The owner approved the reviewed correction design and ADR048 on 21 November 2026.
The exact answer was “approved” to the request to approve them **for implementation
planning**. This authorizes the task-by-task plan and its independent review. It
does not authorize implementation, migration, service/configuration changes, paid
submissions or AWS actions.

The approval is recorded in
.novelty-harness/alpha-evidence/20261115/workflow-implementation-planning-20261121/owner-design-approval.json.
The approved design SHA256 remains
f81f727e616e926b5631f49e8c9895306c96269c40b1cd1d9bbbcb5a3a86c2fe;
the validation specification remains
2d093cd97d8c4a048fbb86c628697fa07da9f2fa4f157c1495b000063d46f286.
ADR048's approved preimage was
be916240aac78769cbfea50371deb32875135176971ba09e7f47b56efd21a31d.
Only its current approval status and provenance were added; the technical decision
is unchanged. The design's preserved historical header does not override this
explicit owner decision.

## Deliverables

- [Implementation plan](../superpowers/plans/2026-11-21-private-alpha-workflow-correction-implementation-plan.md):
  T0–T10 cover fixtures/dependency readiness, reference construction, independent
  review/guidance, exact remaining-work budget admission, native batch/schema/wire
  authority, separate role transport, frozen closure, explicit report bundle-v3,
  opt-in composition and final source-bound implementation review.
- [Accepted ADR048](../architecture/decisions/ADR-048-private-alpha-reconciliation-and-batch-provenance.md):
  accepted for implementation planning, not implemented or execution authority.
- Maintained docs/development/private-alpha-status.yaml and status.yaml record the
  active planning stage. Historical work, failed trials and original receipts remain.

No application/test/provider/runner/lock/private-configuration files were changed.
Tests added: none. All test names and new paths in the plan describe future work,
not collected, executed or passing tests. The plan maps master §§11–12/31–38/44/55,
FR-MCU001–007, INV01–15 and all design validation groups G1–G12; no implementation
of those new behaviors is claimed.

## Independent review

A fresh reviewer distinct from the plan author reviewed the actual plan and source.
The initial hash0161e6236e36804efeba7bc0a88d61bd09ccba4919db46e18e9672d778588389
received REVISION_REQUIRED, with six Important findings and zero Critical findings:

1. Feature/edge references need their owning MCU, including equal local IDs within
   one decomposition.
2. Context review needs exhaustive binding-level scope judgments and a check against
   the actual final CIR and realized graph.
3. Replanning needs native receipts and exact outstanding role/group/attempt/tail
   obligations; completed work must not be charged again as pending work.
4. Required test owners have actual descendant and OS requirements incompatible
   with the currently qualified Darwin no-descendants recipe.
5. The typed budget failure needs a safe allowlisted worker-to-launch relay and
   real production-platform proof, with lifecycle failures taking precedence.
6. A whole-owner timeout cannot measure the saved-scale assessment's own deadline.

The revised plan supplies these interfaces and controls. It separates one full-scale
owner's 2,100-second outer supervision from the unchanged 1,800-second assessment
through exports and accounts setup/assertion/teardown independently.

Independent focused recheck: READY_FOR_OWNER_PLAN_REVIEW. All six Important
findings closed at plan level; zero open Critical/Important/Minor findings.
Plan SHA256: 10309a0f3466a2dc76fcf7ecb98b83577f13d838a0caef0a2d0262b474e959f2.
Review artifact: .novelty-harness/alpha-evidence/20261115/workflow-implementation-planning-20261121/independent-plan-review.md.
Final review SHA256: d4fdad51be6814921de5ff521d4f572b78d90a4198ae401aa85099cf62aadba3.
Its initial findings and subsequent dispositions remain append-only.

## Actual readiness and open prerequisites

The plan does not invent a compatible test runner. Existing reporting cross-process
owners require a qualified route or reviewed unchanged-source legacy applicability.
The Linux run_job owner needs its own platform applicability. Actual Darwin worker/
supervision/launch tests need their qualified outer-control route. New v3 cross-process
and typed failure behavior require fresh proof, not inherited old passes. T8/T9
remain blocked on their respective prerequisites until resolved; T1–T3 may consume
only their own verified dependency scope. A runner/kernel redesign is separately
gated; no existing native proof or complete affected owner is waived.

Provider capacity/output density and full saved-scale native runtime/budget fit
remain unproven. Neither a fitted first-pass floor nor 33 unused calls establishes
whole-workflow feasibility. A new method/profile does not inherit old qualification.

Dependency readiness: OPEN with explicit platform/runner prerequisites.
Implementation review: NOT STARTED; plan review is a distinct result.
Formal Phase8/9/system acceptance: OPEN. Original prerequisite169/274 remains
incomplete; its old campaign is not restarted. Any future paid trial needs separate
exact submission authority after readiness, not a generic continuation.

## Document verification and preservation

Planning baseline358e962191ee8bb8c259f349012bdad752f4ada2;
application89b4fd144483c372e5b703ecb399c984c633df90. Document verification commands:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-implementation-planning-20261121/verify_planning_package.py
git diff --check
~~~

Verification result is recorded in the adjacent ignored verification.json produced
by the exact checker command; that record binds the final plan/review and outcomes.
The final static map contains82existing complete-owner files and8existing named
selector functions. Proposed new tests are explicitly distinct.
The checker validates approval/preimage/current ADR scope, unchanged reviewed design/
validation hashes, plan/review identity, existing whole-owner paths and existing
named selector functions by syntax only, local links, YAML, 533 application/test/
runner/lock/config byte/mode entries, all26preserved failed jobs and actual136calls.
It does not collect/run tests, contact providers or query AWS. Protected settings
remain33calls/32768output tokens/1800seconds. No service action occurred.

Paid usage remains136/169,33unused, zero new submission authority. No report or
novelty verdict has completed. A local clean documentation commit and restorable
bundle/bare HEAD/tree proof preserve delivery; these are not detached formal tests.
The next decision is owner plan approval and explicit inline executing-plans
permission under AGENTS§2/ADR044, retaining every recorded prerequisite and limit.
