# ADR-053: One bounded re-ask for the reference plan and structural review

- Status: DRAFT. Needs owner acceptance and an independent review (touches `web/semantic.py` and `mcu/reference_critic.py`).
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
