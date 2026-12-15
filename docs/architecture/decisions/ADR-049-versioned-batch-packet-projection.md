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

## Amendment 1 (15 December 2026): compact role display projection

- Approval: the owner approved the compact display and ADR-065 by decision card on
  2026-12-15T11:41:12Z ("Yes, the rule and the shorter display"), exactly as in
  `docs/development/p7-compact-display-proposal-20261215.md` (proposal commit
  `3387624`). This amendment covers the display half only; the rule half (method
  registry, ADR-065 validators, prompt versions) is recorded with ADR-065.
- Scope: a third projection of the same complete packet. No scientific policy changes
  here; what a role may argue is ADR-065's.

Decision:

- New projection value `compact-role-display-v1`
  (`novelty_harness.adjudication.compact_display.COMPACT_DISPLAY_VERSION`). It renders
  the canonical-typed-v2 view of the complete packet (native sets canonicalised before
  rendering, Gate D fact bases included) as compact text in the existing
  `case_packet` block. It follows the proposal's field table: every value is shown
  once, except the declared rows E9 (pipeline timestamps), S5 (OpenAlex author and
  institution IDs and institution lineage) and Q5 (request telemetry), and the
  integrity bindings and internal record IDs (E5, E7, E10, P5, M4, C8, A1, the
  constant start cursor `"*"`). Those stay bound by `case_id`, `manifest_digest`,
  `phase6_view_digest` and the request hash. Repeated copies are omitted only when
  equal to the copy that is shown; unknown fields are shown, not dropped.
- The TARGET INDEX is rendered from the shared `target_citation_index(packet)`; the
  display never decides citability. Outcomes it lists are marked NOT CITABLE.
- `render_compact_display(packet, *, role, target_ids)` is pure and deterministic.
  `role` and `target_ids` are recorded on the returned `CompactDisplay` (with
  `display_digest` and `index_digest` for audit and rebuild checks) and do not change
  the text in v1. The digests are not new persisted columns.
- Individual-role, rebuttal and judge requests (`phase7_model_adapter._packet_block`)
  get the selector under the new metadata key `role_packet_projection`. Absent keeps
  today's legacy JSON-mode bytes exactly; `compact-role-display-v1` selects the
  compact display; any other value is rejected before a request is built. The other
  blocks (`selected_target`, `selected_disputes`, `other_case`, `blinded_arguments`)
  are unchanged. The metadata is part of the configuration identity and the semantic
  request hash, so no binding field is added.
- The batch path's `batch_packet_projection` value, its wiring in `batch_context`, the
  pairing with the new prompt versions and registration-time rejection are the rule
  half's (interface note §2 and §4).

Verification:

- `tests/unit/adjudication/test_compact_display_fidelity.py` loads run 11's packet
  from `tests/fixtures/run11_packet` (asserting the fixture sha256, the recorded packet
  digest and `case_id`; the evidence directory is never read) and checks:
  - a leaf-by-leaf diff with a fixed list of allowed absences;
  - a token test: every non-null leaf is replaced by a string unique to its path and
    value, and every token outside the allowed absences must appear; a second pass
    adds an unknown field to every record, which must appear too;
  - the required presences (edge tier on all 4 comparisons, `target_profile_digest`
    on all 6 targets, page size and endpoint on all 12 queries, attempt counts and
    status codes, chronology and temporal assessments for all 12 candidates, graph
    `idea_id` and provenance, `provider_version`, `next_cursor`, both
    FAILED_PASSAGE_SELECTION rows NOT CITABLE, `comparisons=NONE` for the two
    no-comparison targets);
  - citable-ID completeness;
  - request size 199,415 chars ±5%, with a 2,200-char rule-text allowance until the
    rule half pins the instruction;
  - legacy-json-v1 and canonical-typed-v2 bytes unchanged, and the
    canonical-typed-v2 prosecution request still hashing to run 11's recorded
    `semantic_request_hash`;
  - determinism, including from a JSON round trip.
- `tests/unit/adjudication/test_compact_display.py` covers the selector, the adapters'
  request blocks, a second packet shape (several comparisons per target, no research
  result) and one case per ONCE check: a copy changed to differ from the shown copy
  must appear.
- Measured on run 11: display 189,284 chars (prototype 183,715), whole batch
  prosecution request 204,984 chars with the allowance.
- legacy-json-v1 bytes depend on in-process set iteration order (the reason for v2),
  so they are compared with today's construction in the same process, not with a
  pinned hash.
