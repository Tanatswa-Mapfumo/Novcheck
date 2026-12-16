# ADR-076: A comparison cites only the verifier's passages, also when there are none

- Status: **Proposed**. Branch `claude/p6-no-citation-fix` on Mac main 2de53ec. Not merged.
- Date: 16 December 2026
- Fixes: live run 13 (job 665d0b6d, 16 Dec 2026), which ended in Phase 6 with "Verified comparison identities differ from its chain".

## Context

`build_verified_evidence_edge` (verification/gates.py) gives an edge the verifier's cited passages. For a state that is not support-bearing and has no citation (every commitment NOT_SUPPORTED or INSUFFICIENT), it falls back to the mapper's passages, which is allowed since F05. `verified_comparison()` (verification/integrity.py) copied `edge.passage_ids` into the comparison. But `VerifiedComparison.authoritative_chain` requires the comparison's `passage_ids` to equal the verifier's own citations, and so does the Phase 6 assessment view (`assessment_view.py:70-82`). So every uncited verification raised a ValidationError that no code caught, and the run ended. Run 11 never hit this, because each of its verifications cited a passage.

## Decision

`verified_comparison()` takes `passage_ids` from `canonical_verifier_citations(verification)`, which is the value its own validator already demands. The edge is unchanged: it still records the passages that were examined. No validator, guard, schema, prompt, limit or stored identity changes. Only uncited verifications are affected, and those always failed before.

## Consequences

- An uncited NOT_SUPPORTED verification is classified NO_DIRECT_PRECEDENT_IDENTIFIED. An uncited INSUFFICIENT_CONTEXT verification is classified UNRESOLVED.
- The comparison and the Phase 7 view cite no passage, so nothing citable reaches Phase 7 from such a source (FR-EVID-004).
- Rejected alternatives:
  - Accept `edge.passage_ids` in the validator. This would loosen an integrity check, and the view would still reject the comparison.
  - Drop the mapper fallback and record the source as UNASSESSABLE. This tightens eligibility and loses a real finding.
  - Catch every integrity error. This hides real faults.
- Test: `tests/integration/test_phase6_uncited_verification.py` (NOT_SUPPORTED and INSUFFICIENT, both uncited). Without the fix, both cases fail with run 13's error.
