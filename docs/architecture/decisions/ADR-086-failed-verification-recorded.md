# ADR-086: A verifier answer rejected after its re-ask is recorded, not fatal

- Status: **Proposed**. Needs the owner's card, because it changes what a run covers. Branch `claude/p6-failed-verification` on 376b1e7. This is option A of `OPTIONS-ASYMMETRIES.md` §1 (17 Dec).
- Date: 18 December 2026

## Context

In `phase6_pipeline._assess_candidate`, a mapper answer still rejected after its one ADR-056 re-ask, or one whose re-ask changed a finding, is recorded and the run goes on:
- FAILED_MAPPING in the candidate ledger;
- an EVIDENCE_MAPPING_FAILED trace event;
- a failure line in the report's limitations.

A verifier (`verify_support`) answer in the same position is not caught, so one bad answer about one source ends the whole run. The ledger has had a `FAILED_VERIFICATION` decision since Phase 6 began, but nothing writes it.

## Decision

`_assess_candidate` catches the verifier step's final rejection and records it the same way:
- **Candidate result:** `CandidateAssessmentResult(status="FAILED_VERIFICATION", failure_stage="VERIFICATION")`. It has an UNASSESSABLE classification built from the mapping, with the selection failure "Verification could not be validated", and no chain.
- **Ledger:** the ledger decision is `FAILED_VERIFICATION`.
- **Trace and failure line:** an `EVIDENCE_VERIFICATION_FAILED` failure trace at stage EVIDENCE_VERIFIED, and a failure line `<source>-><target>: verification failed: <exception type>`. It holds IDs and a type name only, no model text.
- **Effect on the run:** the source gives the target no comparison and the run continues. If it was the target's only source, the existing rules apply: Phase 7 sees no comparison, so the target is UNRESOLVED with research gaps and nothing citable (ADR-065).

**Only model-output rejections are recorded** (`verifier.verifier_answer_rejected`):
- a schema rejection of the answer (`SemanticOutputValidationError` with `INVALID`);
- a re-ask that changed a finding (`StepVerdictChanged`);
- a `VerificationValidationError` about the answer;
- a plain `ValueError` whose text is one of the verifier's fixed rule messages (`VERIFY_NOTES`).

**Everything else stays fatal, as now:**
- passage integrity (`PassageIntegrityError`);
- the input check "Blinded input does not match the support claim";
- provider and transport failures (`PROVIDER_FAILURE`, including an unreadable answer after its retry);
- the re-ask audit binding (`RuntimeError`);
- store and authority errors;
- any other `ValueError`.

This applies on every profile, as the mapping catch does. Nothing changes for a verifier answer that is accepted, first time or after its re-ask.

## What it changes for the owner

A run can now finish with a source that was retrieved and mapped but never verified. The report states this: the failure line, and the target's comparison count drops by one. Before, such a run ended with no report. No verdict can rise from it, because the source contributes no comparison.

## What does not change

- No validator, guard, prompt, limit or re-ask change.
- The verifier still gets exactly one re-ask under ADR-056.
- The ledger schema is unchanged: `FAILED_VERIFICATION` already exists.
- The candidate result gains one status value.

## Tests

`tests/integration/test_phase6_failed_verification.py` covers:
- a passage-reference slip repeated after the re-ask, and a re-ask that flips the verdict: each is recorded with the ledger decision, trace and failure line, the step journal is right, and the run goes on to assess the other candidates;
- a slip fixed by the re-ask being assessed as before;
- a passage integrity error still ending the run;
- the predicate refusing input, integrity, unknown and runtime errors.
