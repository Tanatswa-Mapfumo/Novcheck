# ADR-048: Reference reconciliation and truthful batched-role provenance

- Status: ACCEPTED for implementation planning — owner approved 21 November 2026; not implemented or authorized for execution
- Date: 20 November 2026
- Scope: private-alpha correction design; does not expand hosting/providers/spend

## Context

The saved Novcheck harness trial failed three full-graph critic proposals on native
preservation. Its unaccepted27/36/36target graphs also imply54/72/72first-pass calls
at the current2Ncomposition, exceeding33unused calls. No novelty verdict exists.
Copying source values by code can remove transcription burden. Same-role batching
can reduce transport calls while preserving target-specific cases, but existing
Phase7 and Phase8 execution contracts describe single-call proposals. Mislabeling
one batch as many independent calls would violate audit and native authority.

## Proposed decision

Adopt the source-bound design and validation specification:

- [Correction design](../../superpowers/specs/2026-11-20-private-alpha-reconciliation-and-call-planning-design.md).
- [Design-stage validation plan](../../superpowers/plans/2026-11-20-private-alpha-reconciliation-and-call-planning-validation-plan.md).

Use versioned reference plans, mechanical graph construction, independent structural
criticism and mandatory existing conservation/support checks. Context-only facts
also require checked actual CIR/output destinations and structured-feature handoff. Keep rejected legacy
proposals rejected. Granularity is semantic; never cap targets to fit a budget.

Add same-role batch configurations/actual attempt receipts and per-target item
bindings. Commit a native invocation identity before its fsynced HTTP reservation,
mirror that reservation into scoped SQLite provenance before transport, and treat a
reserved missing response as consumed/unknown rather than inferred success or refund. Opposing roles remain separate and isolated. Every target's case, dispute,
rebuttal, judging/counterbalance and verdict gate remains required. Introduce
explicit new artifact/frozen contracts, additive SQLite schema11 and a separate
Phase8bundle-v3 policy for truthful closed batch dependency provenance. Preserve
legacy schema10 data/logical bytes and old contract/version behavior without backfill.

Preflight actual remaining wire-call allowance and mandatory pending work before
research and at later boundaries. A feasible lower bound is not a completion
promise. Known infeasibility is an operational failure; never a novelty conclusion,
search saturation, target deletion or scientific gate waiver.

## Consequences and reserved decisions

This is larger than a provider-only patch. Native migration/rollback/corruption,
source closure, frozen/accepted replay, scope isolation and report compatibility
must pass before enabling the batch profile. The initial max8transport grouping
is a proposed policy, not a scientific or process-memory limit or proven optimum.
No provider capacity, latency or live-quality claim follows from this ADR.

Acceptance requires the owner's explicit design decision, independently reviewed
implementation plan and separately authorized execution under AGENTS/ADR044.
Paid submissions, expanded call allowances, new providers, arbitrary MCU caps,
combined opposing roles and relaxed legacy validators are not authorized here.

## Owner approval provenance

On 21 November 2026 the owner answered “approved” to the explicit request to
approve this reviewed design and proposed ADR048 for implementation planning. The
approved ADR bytes had SHA256 `be916240aac78769cbfea50371deb32875135176971ba09e7f47b56efd21a31d`.
The exact decision and reviewed design/validation hashes are preserved in
`.novelty-harness/alpha-evidence/20261115/workflow-implementation-planning-20261121/owner-design-approval.json`.
This accepts the decision for planning; plan approval, execution, migration and paid
submission remain separate. The technical decision above is unchanged.
