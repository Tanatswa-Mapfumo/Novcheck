# ADR-049: Versioned batch packet projection

- Status: Accepted scoped correction within approved ADR-048/T9 execution; implementation verification ongoing.
- Date: 29 November 2026
- Scope: Native batch request serialization; no scientific policy or hosting change.

## Context

The actual recorded reference workflow exposed a request-identity mismatch before
the first batch dispatch. The sealed packet and case digests matched, but dumping
the packet in JSON mode converted native research frozensets into arrays before
canonicalization. Copying or reconstructing the same packet could therefore change
the serialized request and correctly fail native intent validation.

## Decision

Pin the projection in existing batch LLM configuration metadata under
`batch_packet_projection`. Absence or explicit `legacy-json-v1` retains the original
JSON-mode algorithm. Explicit `canonical-typed-v2` canonicalizes the complete typed
packet and added Gate D fact bases before converting their unordered sets to JSON.
Ordered sequences, values, instructions, schemas, targets and scientific predicates
remain unchanged. Unknown or malformed explicit selectors fail registration and
native reload. Native request reconstruction and actual adapter dispatch use the
same selector-aware projection.

Only the new opt-in profile's batch runners select v2. Their new configuration,
model and request identities include the selector naturally. No historical
configuration, attempt, receipt or hash is rewritten; old failed requests remain
failed. Legacy individual-role/report defaults and the global canonical encoder
retain their existing behavior. No schema migration is needed.

## Verification and limits

Independent scope review is recorded at
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T9/versioned-batch-packet-projection-scope-review-20261129.md`,
SHA256 `49d21a88a2d62a9643c3e7472e4f7446d933b5b3d82538fb6019a6a6edb6d9cf`.
Native multi-set packet copy/JSON-reconstruction tests, exact legacy projection,
selector rejection, actual adapter/wire/native reopening and complete affected
owners are required. Focused checks alone do not establish full workflow,
qualification, paid readiness, whole-phase review or formal acceptance.
