# Replacement local test-execution design receipt

24 November 2026. The owner requested the focused replacement design and independent
review. This design task is complete. Design approval, detailed planning and all
execution remain separate under AGENTS §2 and ADR-044 §2.

The independently reviewed [revision 2 proposal](../superpowers/specs/2026-11-24-private-alpha-process-cohort-verification-design.md)
has SHA256 `2596ceda1350c9737c8a16d2071557b57bd94ecc39a0c0e776490a7623260a0b`.
Its proposal-stage review-pending header is preserved with the exact reviewed bytes;
this receipt records the later independent disposition. The application checkpoint
remains `e46dbfb80dbda3f4d5e9a86f129a4b2b8f895a52`.

## Proposal and independent result

The proposed host route uses an actual test-only native CPython entry. It validates
the run/role, retains a native lifetime descriptor, starts native deadline handling
and explicitly initializes its helper before allowing `Py_RunMain`. Original
Python `-B` seed and `-I` isolation semantics remain distinct. Actual interpreter,
library and import origins must be recorded and qualified. Production guard,
bootstrap allowlist, scientific gates and protected live environment stay unchanged.

The Linux alternative is a single directly owned, helper-free QEMU software-emulation
process with a host no-fork policy. Actual process exit/reap is its proposed guest
execution boundary. All four Linux worker tests still require source-applicable
evidence; historical applicability is not granted. No VZ lifetime API is assumed.

Revision 1 was independently **NO_GO**: an optional `.pth` cannot enforce the proposed
startup authorization. Its first constructor deadline, terminal-evidence distinction
and native-fault isolation also needed correction. Original revision and review remain
preserved. One correction produced revision 2. Independent review found
**GO_FOR_OWNER_DESIGN_DECISION_AND_LATER_PLANNING**, with no remaining Critical or
Important architectural blocker and no important builder question beyond the two
explicit owner decisions below. This is architectural plannability, not runtime
qualification or an implementation grant.

Independent review SHA256:
`4abe4f516eee5254b694e5d66228c0738d59fee14f2bd15f15adf184099443ef`.
All evidence is preserved under
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-design-20261124/`,
including `independent-review-r1.md`, `independent-review-r2.md`, both exact design
revisions, authorization, source inventory and static embedding-platform facts.

## Explicit owner decisions

**A — Exact intentional orphan case.** Permit the intentional supervisor-death test
to use qualified aggregate evidence that covered test work has stopped while the
orphan worker's individual exit status and reaper remain unknown. Preserve actual
supervisor kill/wait, lock/fence assertions and the **absent** worker terminal receipt.
Do not invent a worker status or cleanup receipt. This exception does not apply to
required statuses in normal reports, workers or the new typed-failure proof.

**B — Uncertain crash recovery.** If the coordinator/observer dies or an unresolved
birth prevents proof of cleanup, keep demanding work fenced. Recovery may require
an attended Mac restart with source/evidence preservation and verified changed boot
identity on the same machine. Design approval permits neither a restart now nor
promotion of the interrupted run to PASS. Each actual restart remains separately
authorized.

Approval also needs to cover the actual new test interpreter identity, trusted
instrumentation, explicitly prebuilt guard fixtures and local Linux emulation.
The next approval can authorize the exact design and detailed implementation
planning/independent plan review only. Installation, compilation, native experiments,
VM execution, service/config changes, paid calls and AWS activity require their
appropriate later authority.

## Requirements, checks and retained boundaries

This documents the route prerequisite in approved workflow plan §5/T8/T9 and master
§§49/61–62, preserving §§31–38, ADR-041 native identity, ADR-042 unrestricted memory,
ADR-043 saved logical bytes and ADR-044 stage separation. It implements no runner
or application behavior and adds no tests or accepted ADR.

Subsequent planning must retain the review's concrete constraints: the coordinator
holds zero lifetime writers while observing EOF; native startup and blocking
construction are independently bounded; original fault-injected operations remain
actual; the outer guardian cannot mask a nominal native parent-death control; initial
native-entry construction has its own finite trusted-tool accounting; prebuilt guard,
real executable/flags/origins, descriptor behavior and QEMU no-helper containment all
need actual qualification before dependent feature code.

Validation for this documentation task checks exact submitted/review hashes, relative
links, YAML, current authority/stage, required decisions, preservation and whitespace.
Static inspection located the installed 3.12.13 library/headers and confirmed exported
initialization symbols; it did not execute the C APIs. All 567 application/test/runner/
locked-configuration entries still match the T7 source reconciliation. Its existing
444-case result is retained at its original source, not rerun or relabeled as a new
design test. No tests, collection, build, installation, VM run or native experiment
was performed for this task. Read-only host metadata and primary documentation
inspection are not runtime qualification.

Named T8/T9 dependency readiness remains **BLOCKED**; the later design approval is recorded below;
implementation review and formal acceptance remain **OPEN**. The new profile stays
disabled. AWS remains stopped/untouched, paid usage remains 136/169 with 33 unused
and no new submission authority, and all existing work, failed jobs and evidence
remain preserved.

## Later owner approval and planning transition

The owner answered **Approved** to exact revision 2, decisions A/B and detailed
implementation planning with independent plan review. The answer and exact design/
review hashes are preserved in
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-planning-20261124/owner-design-approval-and-planning-authorization.json`.
The design and original reviews remain byte-preserved. This supersedes the pending
decision above without changing the historical proposal.

The [25 November implementation plan](../superpowers/plans/2026-11-25-private-alpha-process-cohort-verification-plan.md)
has completed independent plan review: READY_FOR_OWNER_PLAN_APPROVAL. See the
[planning receipt](private-alpha-process-cohort-planning-2026-11-25.md) for exact
plan/review identities and retained findings. Plan approval and explicit execution remain
separate. No implementation, compilation, executable download/install, VM execution,
native qualification, restart, paid submission or AWS activity is authorized by this
transition. Actual named-route readiness, implementation review and formal acceptance
remain open.
