# ADR-086: A verifier answer rejected after its re-ask is recorded, not fatal

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec (v7-adr086-failed-verification 4f0cce04): CONFORMING WITH FINDINGS (14 passed). A failed verification is shown, never used for a verdict; a verify retry that changed a verdict is recorded, not accepted. Minor: no end-to-end Phase 7 test; one test accepts two exception types; known-loss path untested. Earlier status: Status: **Proposed**. Needs the owner's card, because it changes what a run covers. Branch `claude/v7-adr086-failed-verification` (on claude/v7-adr102-test-fix 0a362378; first built as `claude/p6-failed-verification` on 376b1e7). The Mac's review of 27 Dec: CONFORMING WITH FINDINGS (minor, left: no end-to-end test that a part whose only source failed verification ends UNRESOLVED). This is option A of `OPTIONS-ASYMMETRIES.md` §1 (17 Dec).
- Date: 18 December 2026

## Context

In `phase6_pipeline._assess_candidate`, a mapper answer still rejected after its one ADR-056 re-ask, or one whose re-ask changed a finding, is recorded and the run goes on:
- FAILED_MAPPING in the candidate ledger;
- an EVIDENCE_MAPPING_FAILED trace event;
- a failure line in the report's limitations.

A verifier (`verify_support`) answer in the same position is not caught, so one bad answer about one source ends the whole run. The ledger has had a `FAILED_VERIFICATION` decision since Phase 6 began, but nothing writes it.

## Decision

`_assess_candidate` catches the verifier step's final rejection and records it the same way. That rejection comes after the re-ask where ADR-056 gives one. On the default profile there is no re-ask, so the first rejection is final. A first answer whose facts cannot be read is also final without a re-ask.
- **Candidate result:** `CandidateAssessmentResult(status="FAILED_VERIFICATION", failure_stage="VERIFICATION")`. It has an UNASSESSABLE classification built from the mapping, with the selection failure "Verification could not be validated", and no chain.
- **Ledger:** the ledger decision is `FAILED_VERIFICATION`.
- **Trace and failure line:** an `EVIDENCE_VERIFICATION_FAILED` failure trace at stage EVIDENCE_VERIFIED, and a failure line `<source>-><target>: verification failed: <exception type>`. It holds IDs and a type name only, no model text.
- **Effect on the run:** the source gives the target no comparison and the run continues. If it was the target's only source, the existing rules apply: Phase 7 sees no comparison, so the target is UNRESOLVED with research gaps and nothing citable (ADR-065).

**Only model-output rejections are recorded** (`verifier.verifier_answer_rejected`):
- a schema rejection of the answer (`SemanticOutputValidationError` with `INVALID`);
- a re-ask that changed a finding (`StepVerdictChanged`);
- a `VerificationValidationError` whose message is one of the verifier's fixed answer-rule messages (`VERIFY_NOTES`). This is an allow-list, so a future input check is fatal by default. The rule messages raised inside the verifier's pydantic models arrive as schema rejections.

**Everything else stays fatal, as now:**
- passage integrity (`PassageIntegrityError`);
- the input check "Blinded input does not match the support claim";
- provider and transport failures (`PROVIDER_FAILURE`, including an unreadable answer: verify_support has no unreadable-answer retry);
- `FactsUnreadable` and any pydantic `ValidationError` raised by the app's own models;
- the re-ask audit binding (`RuntimeError`);
- store and authority errors;
- any other `ValueError`.

This applies on every profile, as the mapping catch does. Nothing changes for a verifier answer that is accepted, first time or after its re-ask.

## What it changes for the owner

A run can now finish with a source that was retrieved and mapped but never verified. The report states this: the failure line, and the target's comparison count drops by one. Before, such a run ended with no report. No verdict can rise from it, because the source contributes no comparison.

## Differs from the 13 Dec design note

`docs/development/second-half-design-notes-20261213.md` (iii) said a `StepVerdictChanged` from verify_support must stay terminal, and that any catch should apply to the reference profile only. This ADR does both differently, for these reasons:
- **Recording the guard refusal changes no verdict.** The changed answer is never used. The source gives no comparison, which is the most conservative outcome. The terminal rule protected against accepting a changed verdict, and this still holds.
- **The 17 Dec options note asks for it.** Option A of `OPTIONS-ASYMMETRIES.md` §1 lists a retry-guard refusal among the rejections to record.
- **It matches the mapping catch,** which records `StepVerdictChanged` on every profile.
- **The change is not hidden.** The note's worry was that it would be: but the step journal records `STEP_VERDICT_CHANGED`, and the failure line names `StepVerdictChanged`, so the report shows that a retry tried to change a support state.
- **For the owner's card:** if the owner prefers the note's stricter line, drop `StepVerdictChanged` from `verifier_answer_rejected` (one line plus one test). A guard refusal then still ends the run, and everything else here stands.

## Known loss

If the verifier first answers INSUFFICIENT_CONTEXT and the answer after a context expansion is then rejected, two things are dropped with the rejection:
- the accepted first verification;
- the expansions already made.

The ledger row shows no expansions, and the reference step journal's `scope` (a claim ID) has no stored claim. This is the same as a FAILED_PASSAGE_SELECTION, which also stores no claim.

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
- the default profile recording its first rejection;
- a provider exception still ending the run;
- the predicate on INVALID versus PROVIDER_FAILURE schema errors, an unknown `VerificationValidationError`, `FactsUnreadable`, a pydantic error, integrity and runtime errors.

## Review

Independent review 18 Dec: CONFORMING WITH FINDINGS. The code was correct. Fixed:
- the ADR did not address the 13 Dec note;
- the ADR wording was inaccurate in two places;
- the predicate used a deny-list (now an allow-list) and had a dead plain-ValueError branch;
- the except tuple was redundant;
- the expansion loss is now stated;
- test gaps.
