# ADR-145: A time limit on a whole model call (call-time-limit-v1)

- Status: **Proposed**. Built at 0 paid calls on the build thread's go of 1 January 2027 (05:47 UTC), from the design note `next-card/later/WHOLE-CALL-TIME-LIMIT-NOTE.md`. It adds a stop and loosens nothing. It needs the cloud's review, the Mac's read and Tanatswa's card before use.
- Ref: its own branch on `claude/v11-typed-on-main` d6d6f61c.
- Rule name `call-time-limit-v1`, an answer-recovery rule beside ADR-139's (reference profile only, named by the approval record under `answer_recovery`).
- Date: 1 January 2027.

## Context

Each request is streamed and posted with `httpx.Timeout(180.0, connect=15.0)`. That limits each read, not the whole call, so a stream that keeps sending a little runs as long as the server keeps it open. One call in the 29 December samples took 2,105 s and then failed as `DEEPSEEK_TIMEOUT`. Only the run's deadline (5,400 s) bounded it. The slowest recorded success took 395 s (run 18's reconciliation plan).

## Decision

Under `call-time-limit-v1` (`DeepSeekProvider(call_time_limit_seconds=...)`; without the rule the request path is unchanged):

1. **Every dispatch is streamed and timed.** The request bytes are the same. The answer's bytes are read in full, decoded, before anything reads them, and the response is rebuilt without its content-encoding, length and transfer headers; from there the answer is read exactly as today.
2. **Phases 1 to 6 are limited.** A dispatch of a task whose name does not start with `phase7_` that has not finished within `CALL_TIME_LIMIT_SECONDS` = 600 s (1.5 times the slowest recorded success) is closed. It ends with the new failure code `DEEPSEEK_CALL_TIME_LIMIT`. Nothing streamed is parsed, used or kept (it is not an ADR-060 unreadable answer), so no later request can carry it.
3. **Phase 7 is timed, not limited.** Its figure comes later, from the times this rule records.
4. **The journal.** Each observation gains two optional fields, `first_token_seconds` (from sending the request to the first bytes of the answer on the wire, before any decoding) and `whole_call_seconds` (the dispatch's own time, without the resend wait). They are written for every dispatch the rule times (including one that ends in a read timeout or transport error, which keeps its own code), never for a call the cap refuses before sending, and only when measured, so rows without the rule keep their exact bytes. A `TimeoutError` that is not the limit's own (the run's deadline, a lock wait) propagates as before.
5. **Resend.** The code is a transport failure under ADR-085: one resend of the identical payload after the fixed wait, only when the call is not bound to a batch dispatch intent, and only if the call cap allows it (the cap is checked before every dispatch). A second trip ends the step as a timeout does today. A tripped and resent call counts as two calls against the cap, the wire journal and the ledger.
6. **Spend.** A tripped call returns no usage; the kit's spend stop already prices an observation without usage at the worst case (the assumed input plus a full answer).
7. **The record.** The approval record names the rule, not the figure; the figure can change only by a new ADR.

## How it meets "a retry never changes a verdict"

A tripped call has no read answer, so there is nothing a resend could move. The resend sends the identical payload; the first answer read in full is the only answer the step sees, as with an ADR-085 transport resend. A call bound to a batch dispatch intent (Phase 7's batched first passes) is never resent. The re-ask guard is unchanged.

## Limits

- The limit counts from the request being sent; a slow connection setup counts toward it.
- A trip in a Phase 1 to 6 step fails the run as a timeout does; the run's deadline is unchanged.
- The server may bill what it generated before the close; the spend stop's worst-case price covers it.
- "First token" is the first streamed bytes of the answer (a keep-alive comment counts), not the first content token.

## Tests

`tests/contract/test_deepseek_call_time_limit.py`: the figure and which tasks are limited; a slow stream trips, nothing of it is kept, the row has no usage and carries the times; an unbound trip is resent once with the identical payload and counts twice in the ledger and the wire journal; the cap is checked before the resend; a second trip is final; a bound call is never resent; Phase 7 is timed, not limited; a call in time reads as before and is timed; a compressed answer is read once decoded; a call the cap refuses carries no times; a timed read timeout keeps its code and its times; another timeout error is not a trip; without the rule the request bytes and the journal row's keys are as before; the spend stop prices a tripped call at its worst case. `tests/unit/web/test_answer_recovery_settings.py` covers the rule name in the settings and the kit.
