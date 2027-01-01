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
2. **Phases 1 to 6 are limited.** A dispatch of a Phase 1 to 6 task, named in `CALL_TIME_LIMITED_TASKS` (normalize_idea, assess_sufficiency, decompose_a and decompose_b, align_mcus, criticize_mcus, review_mcu_structure, plan_mcu_reconciliation, assess_families, plan_research, criticize_search, revise_search, map_evidence, verify_support), that has not finished within `CALL_TIME_LIMIT_SECONDS` = 600 s (1.5 times the slowest recorded success) is closed. It ends with the new failure code `DEEPSEEK_CALL_TIME_LIMIT`. Nothing streamed is parsed, used or kept (it is not an ADR-060 unreadable answer), so no later request can carry it.
3. **Phases 7 and 8 are timed, not limited.** Phase 7 tasks (`phase7_...`) and the Phase 8 report roles (`phase8-<role>...`) are timed only: a trip there would end the report at the very end of a paid run, and the 395 s basis covers neither. Their figures come later, from the times this rule records. Any task not named in the list is timed only, the side that never ends a run; a test lists every task name the code sends and places each on one side, so a new task forces a decision.
4. **The decoder is checked first.** The timed path decodes with httpx's own content decoder, a private method (`Response._get_content_decoder`). The provider refuses to be built under the rule without it, and the kit's pre-flight (the dry run included) adds a `call_time_limit_decoder` check, so a missing method fails before any paid call, not in the middle of a run.
5. **The journal.** Each observation gains two optional fields, `first_token_seconds` (from sending the request to the first bytes of the answer on the wire, before any decoding) and `whole_call_seconds` (the dispatch's own time, without the resend wait). They are written for every dispatch the rule times (including one that ends in a read timeout or transport error, which keeps its own code), never for a call the cap refuses before sending, and only when measured, so rows without the rule keep their exact bytes. A `TimeoutError` that is not the limit's own (the run's deadline, a lock wait) propagates as before.
6. **Resend.** The code is a transport failure under ADR-085: one resend of the identical payload after the fixed wait, only when the call is not bound to a batch dispatch intent, and only if the call cap allows it (the cap is checked before every dispatch). A second trip ends the step as a timeout does today. A tripped and resent call counts as two calls against the cap, the wire journal and the ledger.
7. **Spend.** A tripped call returns no usage; the kit's spend stop already prices an observation without usage at the worst case (the assumed input plus a full answer).
8. **The record.** The approval record names the rule, not the figure; the figure can change only by a new ADR.

## How it meets "a retry never changes a verdict"

A tripped call has no read answer, so there is nothing a resend could move. The resend sends the identical payload; the first answer read in full is the only answer the step sees, as with an ADR-085 transport resend. A call bound to a batch dispatch intent (Phase 7's batched first passes) is never resent. The re-ask guard is unchanged.

## Limits

- The limit counts from the request being sent; a slow connection setup counts toward it.
- A trip in a Phase 1 to 6 step fails the run as a timeout does; the run's deadline is unchanged.
- The server may bill what it generated before the close; the spend stop's worst-case price covers it.
- The limit counts awake time only: it is read from the monotonic clock, which does not advance while the Mac sleeps, so a call that spans a sleep is measured without it.
- A call that would have finished after 600 s is now cut off and resent, which costs a second call (both count against the cap and the ledger).
- "First token" is the first streamed bytes of the answer (a keep-alive comment counts), not the first content token.

## Tests

`tests/contract/test_deepseek_call_time_limit.py`: the figure and which tasks are limited; a slow stream trips, nothing of it is kept, the row has no usage and carries the times; an unbound trip is resent once with the identical payload and counts twice in the ledger and the wire journal; the cap is checked before the resend; a second trip is final; a bound call is never resent; Phases 7 and 8 are timed, not limited; every task name the code sends is placed on one side (found by reading the source: each SemanticTaskSpec name, task_name= and generate_structured(task=...), with constants, local variables and parameters traced, and a test that the scan finds a new name however it is built); the decoder is checked when the provider is built; a call in time reads as before and is timed; a compressed answer is read once decoded; a call the cap refuses carries no times; a timed read timeout keeps its code and its times; another timeout error is not a trip; without the rule the request bytes and the journal row's keys are as before; the spend stop prices a tripped call at its worst case. `tests/unit/web/test_answer_recovery_settings.py` covers the rule name in the settings and the kit, and the kit's pre-flight decoder check (only under this rule; it fails without the method).

## Fixes after the Mac's read of cbfe952c

- F1 (ruling): the Phase 8 report roles were limited, against this ADR. The limit now applies only to the Phase 1 to 6 tasks named in `CALL_TIME_LIMITED_TASKS`; Phases 7 and 8, and any unnamed task, are timed only. A test places every task the code sends.
- F3: the private httpx decoder is checked when the provider is built under the rule and in the kit's pre-flight.
- F2 and F4: stated under Limits (awake time only; a slow call that would have finished costs a second call).

## Fixes after the separate review of 9a70c509

- The task scan also reads `generate_structured(task=...)`, resolves module constants by their value, and traces a local variable to its assignments in the same function (a parameter is read at the caller's call), so a new Phase 1 to 6 task cannot go unlimited unseen; a test shows the scan finds a new name built in each of those ways, and refuses one it cannot read.
- The kit's `call_time_limit_decoder` pre-flight line is tested: absent by default and under other rules, passing under this rule, failing without the method.
- Wording: the limit is described as read on the monotonic clock (awake time), and the decision's list is numbered 1 to 8.

## Join nit from the Mac's read of 3600e4a6 (1 January 2027)

- A positional name in `generate_structured('name', ...)` is now read by the task scan, with a test.
- The scan's bounds: it reads each `SemanticTaskSpec` name, each `task_name=` and each `generate_structured` task (keyword or first positional); a module constant by its value; a local variable by its assignments in the same function; a function parameter as a name chosen by the caller, whose own call is read only if it is one of those forms. It does not follow a helper that takes the name as a parameter and is called with a literal, nor a name set through `model_copy(update={"task_name": ...})`. None exists today. A name the scan misses is timed, never limited, as every call is without the rule.
