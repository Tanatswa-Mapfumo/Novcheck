# ADR-053: One bounded re-ask for the reference plan and structural review

- Status: DRAFT. Needs owner acceptance and an independent review (touches `web/semantic.py` and `mcu/reference_critic.py`). The option (a) amendment below needs its own review.
- Date: 12 December 2026
- Scope: `mcu/reference_reask.py` (new), `mcu/reference_critic.py`, `web/semantic.py`. Prompts, schemas, the constructor and the validator are unchanged.
- Proposal: `docs/development/reference-plan-recovery-proposal-20261212.md`.

## Context

Live smoke run 01 ended when `construct_reconciliation` rejected a schema-valid `plan_mcu_reconciliation` output. The existing recovery in `AlphaSemanticRunner` cannot see that rejection, because the constructor and `_validate_review` run in `reference_critic.py` after `runner.run` returns.

## Decision

- `reconcile_reference_decompositions` runs each of the plan and review steps through `run_with_reask`. A step gets at most 2 model calls (`MAX_ATTEMPTS = 2`).
- The deterministic `construct_reconciliation` (plan) or `_validate_review` (review) is the check. Only a proposal that passes it is used. Nothing is repaired.
- A rejection is re-asked only if all of these hold:
  - the error's type is exactly `ValueError`,
  - its message is a key in `PLAN_NOTES` or `REVIEW_NOTES`.
- Everything else is terminal: subclasses, unknown or dynamic messages, `KeyError`, pydantic errors, provider failures, budget denials, deadlines and cancellation.
- The re-ask instruction adds fixed text only: policy `alpha-reference-reask-v1`, the category, and the application-authored note. The rejected proposal goes in as an untrusted `reference_rejected_proposal` context block. Raw exception text never enters the instruction or the journal.
- Every re-ask is an ordinary `runner.run` call. It therefore goes through the same provider, `WireBudget` and audit list, and counts against the call cap. Existing schema recovery inside `AlphaSemanticRunner` still applies per call.
- If the runner implements `NativeRejectionJournal` (`AlphaSemanticRunner.record_native_rejection`), each rejection appends one row to `recovery-attempts.jsonl` in the existing row shape, with `max_attempts=2`. The plain `SemanticRunner` re-asks the same way but writes no journal.
- These messages are deliberately terminal and listed in `PLAN_TERMINAL` / `REVIEW_TERMINAL`. A unit test forces every constant `ValueError` message in the constructor, context retention and critic to be classified.
  - **Review:** the context-scope outcome "unresolved". Re-asking it would pressure the model toward VALID.
  - **Review:** a re-ask that changes a structural verdict (see option (a) below).
  - **Review:** conservation failures, which a review cannot change.
  - **Plan:** internal consistency proofs and unreachable guards.
- A rejected first proposal is emitted as `*.rejected-1.json`. The last proposal keeps the canonical artifact name.

## Consequences

- Worst case per step: 2 re-ask attempts, each of which may itself use the existing 3-attempt schema recovery. All of these are real, budgeted calls.
- If this ADR is rejected, revert the three files. The flow returns to a single attempt.

## Independent review (2026-12-12)

Verdict: CONFORMING WITH FINDINGS, no blocking findings.
- MEDIUM-1 fixed: "meaning-level structural judgment requires input support" is now
  review-terminal. Any feedback for it could invite the model to replace a negative
  structural finding with null instead of supporting it.
- LOW findings are left open: the review-side coverage subset check, AST coverage of
  literal raises only (it fails safe), RuntimeError chaining when no audit exists, and
  missing tests for provider-failure/deadline on retry and review rejected-1 naming.

## Amendment: option (a), quotes-only re-ask for unsupported structural judgments (2026-12-12)

Live smoke run 3 (saved as `tests/fixtures/live_smoke_04`) failed on "meaning-level
structural judgment requires input support": all six structural tests had a non-null
`passed` (REMOVAL false/MATERIAL, five true/INFO) and empty `source_support`. Under
MEDIUM-1 that was terminal, which loses a whole run to a missing quote.

- The message is now in `REVIEW_NOTES` as `REVIEW_STRUCTURAL_SUPPORT`, for the review
  step only (it stays in `PLAN_TERMINAL`). The fixed note asks only for exact quotes:
  every test with `passed` true or false carries `source_support` excerpts copied
  character-for-character from `original_input`, and every `passed` and `severity` stays
  as in the rejected proposal. It does not mention null, unknown or changing verdicts.
- Verdict-preservation guard. `run_with_reask` takes an optional
  `guard(first, retry)`. The review step passes `preserve_structural_verdicts`. On the
  re-ask, before the validator runs, every structural test of the rejected first proposal must
  appear exactly once in the re-ask with identical `passed` and `severity`. This covers
  `passed=None` too, which must stay None. Any difference raises the terminal
  `ValueError("structural review re-ask changed a verdict")`. Examples: a FAIL turned
  into None, a flip, a changed severity, or a dropped or duplicated test.
  - The re-ask is not accepted. It is still emitted under the canonical artifact name,
    and the rejected first proposal is emitted as `*.rejected-1.json`.
  - One journal row is written with `native_category=REVIEW_VERDICT_CHANGED` and
    `will_retry=false`.
- The guard applies to every review re-ask, whatever the first rejection category. No
  review re-ask has a reason to change a verdict.
- This replaces the MEDIUM-1 fix. MEDIUM-1 was concerned that feedback could turn a
  negative finding into null. The guard now enforces that structurally rather than
  relying on the note's wording.
- A re-ask that is still unsupported is terminal after 2 calls, as for every other note.

## Independent review of option (a) (2026-12-12)

Verdict: CONFORMING WITH FINDINGS, no blocking findings.
- MEDIUM fixed: the verdict guard now applies only when the first rejection was the
  missing-evidence category (REVIEW_STRUCTURAL_SUPPORT), which is what the owner approved.
  Digest, inventory and reference re-asks may change a verdict, and the validator still
  judges the result. A test covers this.
- LOW findings are left open: note wording ("true or false must carry" implies null needs
  none, which the guard neutralises); any non-blank literal substring counts as support;
  test gaps for severity-only changes and dropped or duplicated tests.

Owner approval: 2026-12-12T22:44:43Z decision card "Yes to both" (retry step approved).
