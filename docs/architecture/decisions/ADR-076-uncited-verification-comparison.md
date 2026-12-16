# ADR-076: A comparison cites only the verifier's passages, also when there are none

- Status: **Proposed**. Independent review CONFORMING (wording fixes applied). Branch `claude/p6-no-citation-fix` on Mac main 2de53ec. Not merged.
- Date: 16 December 2026
- Fixes: live run 13 (job 665d0b6d, 16 Dec 2026), which ended in Phase 6 with "Verified comparison identities differ from its chain".

## Context

`build_verified_evidence_edge` (verification/gates.py) gives an edge the verifier's cited passages. For a state that is not support-bearing and has no citation (every commitment NOT_SUPPORTED or INSUFFICIENT), it falls back to the mapper's passages, which is allowed since F05. `verified_comparison()` (verification/integrity.py) copied `edge.passage_ids` into the comparison. But `VerifiedComparison.authoritative_chain` requires the comparison's `passage_ids` to equal the verifier's own citations. Separately, the Phase 6 assessment view (`assessment_view.py:70-82`) requires its cited passages to be exactly the verifier's citations, which agrees with the new value. So every uncited verification raised a ValidationError that no code caught, and the run ended. Run 11 never hit this: in its saved answers (run11-evidence-20261215.tgz), each verification cited at least one passage.

## Decision

`verified_comparison()` takes `passage_ids` from `canonical_verifier_citations(verification)`, which is the value its own validator already demands. The edge is unchanged: it still records the passages that were examined. No validator, guard, schema, prompt, limit or stored identity changes. Only uncited verifications are affected, and those always failed before.

## Consequences

- An uncited NOT_SUPPORTED verification is classified NO_DIRECT_PRECEDENT_IDENTIFIED. An uncited INSUFFICIENT_CONTEXT verification is classified UNRESOLVED.
- No verifier-cited passage reaches Phase 7 from such a source (FR-EVID-004). The edge still lists the mapper passages it examined, and they appear in the graph attributes, the patent locators and the compact Phase 7 display. A role that cites one of them is rejected by `roles.py:322`. That rule is older than this change, but runs only reach it now that Phase 6 no longer stops (see the sweep notes).
- Rejected alternatives:
  - Accept `edge.passage_ids` in the validator. This would loosen an integrity check, and the view would still reject the comparison.
  - Drop the mapper fallback and record the source as UNASSESSABLE. This tightens eligibility and loses a real finding.
  - Catch every integrity error. This hides real faults.
- Test: `tests/integration/test_phase6_uncited_verification.py` (NOT_SUPPORTED and INSUFFICIENT, both uncited). Without the fix, both cases fail with run 13's error.
