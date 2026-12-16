# ADR-073: Name the tests at fault in the structural-support re-ask

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmX2Rioo5GmuPXoTf3JG5jsK answered 2026-12-16T21:56:06Z (answer cmsg_013vPvbKqECnSwXDG4Wp1FhmDjLmdYVu11aWNKE19K3K9F): "Fixes downloaded, use them in run 13" (the Mac reviews the retry fixes and adopts each part that passes, then run 13 starts). Independent review on the Mac: CONFORMING; run 12 replay names only RELATIONSHIP_PRESERVATION (JOINED), the re-ask holds no 12-character run of the input, the repaired answer is accepted. Merged into main as a9d37ab.
- Follow-ups (low, wording only): spacing plus case faults are reported as CASE only (reference_critic.py:252-255); the note's 'add one where a test has no excerpt' does not say 'definite test' (reference_reask.py:265).
- Date: 16 December 2026
- Amends: ADR-053 (fixed-note re-ask for the reference plan and review) and ADR-056 (shared step retry), for the `REVIEW_STRUCTURAL_SUPPORT` category only.
- Scope: `runtime/semantic/reask.py` (optional `detail` hook), `mcu/reference_reask.py` (note text, hook pass-through), `mcu/reference_critic.py` (fault classifier and the hook on the review step). No prompt, schema, validator, verdict guard, call cap or time-limit change. First-attempt request bytes are unchanged.

## Context

Live run 12 (16 Dec 2026, job `13532b3f…`) ended at `review_mcu_structure`. In the first answer five of six structural tests quoted the whole input; RELATIONSHIP_PRESERVATION (passed=true) quoted a span that skipped one sentence from the middle of the input. `validate_criticism` (`mcu/critic.py:83-87`) rejected it: `meaning-level structural judgment requires input support`. The re-ask note (ADR-053, `reference_reask.py`) was fixed text that named no test and said "only add the literal excerpts", which cannot repair an excerpt that is already present but not literal. The model returned a byte-identical second answer and the run ended. Run 11 passed the same step with the same prompt; the failure is a near-miss quote, not a prompt gap (the review prompt states the excerpt rule, `reference_prompts.py:54-79`).

ADR-053 kept model text out of every re-ask. That principle stays: the re-ask may name only schema enum values and application-authored phrases.

## Decision

1. `run_with_reask` gains an optional `detail(rejected, message) -> str`. When given, its text is appended to the fixed note of a noted check rejection, on the re-ask request only. It must be built only from fixed phrases and schema enum values. The journal row and the category are unchanged.
2. The review step passes `structural_support_detail(original_input)`. For the support message only, it lists every definite (passed true or false) structural test the check rejects, by its `test_name` enum, each with one reason from a fixed list: `NO_EXCERPT`, `ELLIPSIS`, `JOINED` (the excerpt's sentences each occur in the input but not as one span), `CASE`, `SPACING`, `NOT_COPIED`. It ends with the rule: each excerpt is one unbroken span copied character for character; the whole input, or any one sentence of it copied exactly, is always valid. For every other message, and when no test is at fault, it adds nothing.
3. The `REVIEW_STRUCTURAL_SUPPORT` note now says to keep every passed value and severity, change only `source_support`, remove or replace every excerpt that is not one unbroken span, and add one where a test has none. It still never mentions a null verdict.
4. `preserve_structural_verdicts` and the guard categories are unchanged: a retry that changes any passed value or severity is still terminal.

## Evidence (offline, no paid calls)

From run 12's private saved answers (job folder only, not in the repository; checked with a script outside the repository): the classifier reports RELATIONSHIP_PRESERVATION as JOINED and the other five as valid; the re-ask names only that test. Replacing only that test's excerpt, either with the whole input or with each sentence it touched as separate excerpts, passes `_validate_review` and `preserve_structural_verdicts`; a two-call `run_with_reask` with that repair is accepted. The re-ask text holds no run of 12 or more characters of the input. The repository tests (`tests/unit/mcu/test_review_support_detail.py`) reproduce the same splice on the public live_smoke_04 and reference fixtures, plus the spacing, case, ellipsis and multi-excerpt cases and a failing `detail` hook. The classifier tests spacing and case before ellipsis and joining, so an unbroken span is never called joined. If `detail` raises, the fixed note is sent alone.

## Consequences

- Only the second request of a review step rejected for support changes. Recordings and request digests of first attempts are unchanged. A stored re-ask request of this category from before this ADR would not reproduce byte for byte; none is used by a test or a replay.
- The note now asks to remove or replace a bad excerpt, which the check requires; the old text contradicted it.
- If rejected: drop the `detail` argument at the review call and restore the old note; nothing stored depends on them.

## Not decided here

- Other fixed-text re-asks (plan, decomposition, alignment and the rest) still name no item. They are ranked in `docs/development/review-named-support-20261216.md`.
- Context-binding format rules stay terminal (`REVIEW_TERMINAL`).
