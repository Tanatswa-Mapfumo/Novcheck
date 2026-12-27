# ADR-108: a whole-answer named retry shows the previous answer (show-v1)

Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec (v7-previous-answer 4d73cd91): CONFORMING WITH FINDINGS (108 passed). Only the whole-answer retry request changes; guard and validators unchanged. Minor: recovery store accepts retry text with or without the note under show-v1; unknown selector ignored under generic-v1. Earlier status: Status: Proposed (27 Dec 2026, cloud). Written after the Mac's review of 27 Dec found that this part, `claude/v7-previous-answer` 4d73cd91, had no ADR. The code is unchanged by this record. It rides on the owner's card for the part.

## Context

A rebuttal or judge answer that fails a check gets one named retry (ADR-056, ADR-089). For a whole-answer retry, the note tells the model to keep the values of "your previous answer". But the request never showed that answer, so the model had to rebuild it from memory. In run 15's third try, the retried judge changed its verdict, and the guard refused the retry (StepVerdictChanged). Patch retries are not affected, because there the app keeps every value itself.

## Decision

- Selector `phase7_step_previous_answer = "show-v1"` (`adjudication/step_recovery.py`). The reference profile (`web/assessment.py`) and the continuation tool (`scripts/job_continuation.py`) set it. When it is absent, the bytes are today's.
- With the selector, a whole-answer named retry adds one note to the instruction: "Your previous answer is in the previous_answer block. Copy every value named above from it unchanged, and change only what the rejected rule needs." It also adds a `previous_answer` block, which holds attempt 1's answer as canonical JSON (`phase7_model_adapter.py`).
- If attempt 1 had no readable answer, nothing can be shown, so the retry is sent without the note and without the block.
- Any value other than `show-v1` is refused (StepRecoveryItemsRejected).
- The guard, the validators and the store checks are unchanged. A retry is still judged on its own, and a changed verdict is still refused.

## Consequences and known limits (Mac review, 27 Dec, minors, not changed)

- The store's approved-text check accepts a show-v1 retry with or without the note. It cannot tell from the store alone whether attempt 1 was readable. So a retry recorded without the note when the note was owed is not refused. Making the check strict is a store-check change, which needs its own ADR and the owner's card.
- When the generic-v1 note is selected, the selector is not checked: an unknown previous-answer value is silently ignored there instead of refused. This is harmless, because generic-v1 shows no previous answer, but it is inconsistent. Fixing it is a check change, so it is listed for a later file.
- Request bytes change only for a whole-answer named retry of a rebuttal or judge. First attempts and patch retries are byte-identical (`next-card/later/PREVIOUS-ANSWER-BYTES.md`).

## Tests

`tests/unit/adjudication/test_step_previous_answer.py`.
