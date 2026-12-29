# ADR-139: One retry of an unreadable decomposition answer; identical repeated top-level keys read once

- Status: **Proposed**. Opt-in, reference profile only; with no rule named every request, answer and file is byte-identical. Touches the decomposition path (every verdict depends on it) and the provider's parsing (every model answer): both reviews (cloud adversarial and the Mac) and the owner's card.
- Branch: `claude/v11-decompose-retry` (rebased on the merge ref `claude/v11-merge-card` once that exists).
- Asked by the build thread, 29 Dec 2026 21:2x UTC, after split sample 3 (live-smoke-04) stopped after 5 calls.
- Date: 29 December 2026.

## Context

Sample 3: decompose_a's first answer failed native grounding (GroundingError, SUPPORT_NOT_IN_ORIGINAL); the native recovery loop re-asked; the re-asked answer finished with "stop" but the provider marked it UNPARSABLE, so the call was a PROVIDER_FAILURE, which the loop re-raises at once, leaving its third attempt unused. The saved text (model-unreadable.jsonl, 12,062 characters) is ONE complete JSON object whose only fault is two top-level keys written twice, each copy identical: strategy and prompt_version. The adapter's duplicate-key guard refuses any repeat.

ADR-060 gives one retry of an unreadable answer, but only the research plan and the search critic opted in. Tanatswa's standing rule is that every model step gets one retry with the error named.

## Decision

Two rules, named by the approval record under `answer_recovery` (kit `--answer-recovery`, setting `NOVCHECK_ALPHA_ANSWER_RECOVERY`, run-settings key `answer_recovery`; the reference profile only; unknown names are refused by the kit and the settings).

### `decomposition-unreadable-retry-v1` (A)

In `AlphaSemanticRunner`'s native recovery loop, for `decompose_a` and `decompose_b` only: a provider failure whose kept answer (ADR-060's adapter journal) is OUTPUT_LIMIT or UNPARSABLE becomes a rejected attempt, recorded in recovery-attempts.jsonl (category STEP_ANSWER_UNREADABLE, the unreadable kind, hashes only), and the step is asked again:

- inside the loop's existing three attempts (worst case 3 calls, as before); never on the last attempt;
- at most once per step; a second unreadable answer, or any other provider failure (OTHER, timeout, budget), still ends the step;
- the unreadable answer is never shown to the model; the earlier rejection's feedback and rejected proposal (if any) stay, so ADR-114's part-scope retention still holds against earlier named answers, and ADR-060's fixed note is added.

### `duplicate-keys-identical-v1` (narrow B)

The DeepSeek adapter reads an answer once when its only fault is a key repeated AT THE TOP LEVEL with every copy the same JSON value (compared as canonical JSON: key order inside a value does not matter, 1 and 1.0 differ). A repeat with any differing copy, and any repeat inside a nested object (at any depth), still makes the answer UNPARSABLE. The read is journalled in model-repeated-keys.jsonl (request hash and key names only, never text). It applies to every model step, so a judge answer with a differing duplicate field still fails (tested).

## Consequences

- Sample 3 would have been read at attempt 2 by B alone (no extra call); A alone would have cost one more call (about 0.03 to 0.04 USD on Pro).
- Nothing else changes: no prompt, schema or validator text; the step's verdict-free answer is checked by the same native grounding and retention after a retry.
- Limits: A covers the two decomposition steps only; other steps keep their present behaviour (ADR-060 where opted in). B never repairs anything else (fences, prose, cut answers, nested repeats).

## Tests

tests/unit/web/test_decomposition_unreadable_retry.py (8), tests/contract/test_deepseek_repeated_keys.py (9), tests/unit/web/test_answer_recovery_settings.py (5).
