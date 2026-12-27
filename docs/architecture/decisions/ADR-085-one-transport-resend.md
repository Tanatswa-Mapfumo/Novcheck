# ADR-085: One resend of the identical request after a transport failure

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec (v7-adr085-transport a26344e6): CONFORMING WITH FINDINGS (174 passed). At most one resend, never after a whole 200, never for batch first passes; every send reserved, counted and observed. Minor: a resend at the cap reports DEEPSEEK_CALL_BUDGET; batch-exclusion test patches the intent. Earlier status: Status: **Proposed**. Needs the owner's card. It amends ADR-056, whose card allowed "one retry with the error named" per model step: this adds a separate, transport-level resend. Branch `claude/v7-adr085-transport` (on claude/v7-adr102-test-fix 0a362378; first built as `claude/deepseek-transport-retry` on 376b1e7). The Mac's review of 27 Dec: CONFORMING WITH FINDINGS (at most one resend).
- Date: 18 December 2026

## Context

A model call that fails in transport ends the step. That covers a read timeout, a connection error, HTTP 429 and HTTP 5xx. No answer was read, so the ADR-056 re-ask cannot help: it needs a rejected answer. Run 14 was lost to a lid close, and a provider blip ends a run the same way. One cheap resend turns a momentary failure into a short delay.

## Decision

`DeepSeekProvider` gains `transport_retry_wait_seconds`. It is `None` by default, which keeps today's behaviour. Otherwise it must be in (0, 120]. The reference profile (`web/assessment.py`) and `scripts/job_continuation.py` set it to `TRANSPORT_RETRY_WAIT_SECONDS` = 20 s.

**When it resends:**
- When a dispatch fails with `DEEPSEEK_TIMEOUT`, `DEEPSEEK_TRANSPORT_FAILURE`, `DEEPSEEK_HTTP_429` or any `DEEPSEEK_HTTP_5xx`, the provider waits the fixed time and sends the identical payload once more.
- There is never a third send.

**When it never resends:**
- After a 200 whose body was read in full, even if the answer is unreadable. ADR-060 and ADR-056 own that case. (A 200 whose stream breaks or goes silent for 180 s partway raises a read timeout or transport error while the body is read, and is resent once: that send may already have been billed.)
- After a 4xx other than 429.
- After a credential reflection.
- For a call bound to a native batch dispatch intent (`current_dispatch_intent()`), that is, the Phase 7 batch first passes. Each native invocation may hold exactly one wire reservation: `phase7_dispatch_journal.verify_intent` refuses a second with "already reserved/dispatched". A resend there would end in an authority error, so batch transport failures stay as they are. Covering them would need a second reservation per invocation, which is a store change, and is not part of this ADR.

**Callers:** `web/assessment.py` sets it on the reference profile only. `scripts/job_continuation.py` sets it always, because it continues reference-profile jobs only and mirrors that composition. `scripts/final_stage_probe.py` (and the job-folder probe) does not set it: the probe sends only batch first passes, which are never resent, and it counts its sends exactly.

**Counted, reserved and journaled as now:**
- Each send counts against the provider's `max_calls`. A resend beyond it returns `DEEPSEEK_CALL_BUDGET`, which is recorded as an observation with no wire reservation, as any budget denial is today.
- Each send passes the client's request hooks. The `WireBudget` reservation is durable and fsynced, and a full journal raises `BudgetExhausted` unchanged. In the probe and continuation, the spend stop, call cap and ledger row run before every call.
- The failed send is published as a `DeepSeekObservation` and diagnostic with its failure code, as any failed call is. The live usage journal therefore shows both sends under the same request hash.

## Cost

- **Billing.** A 429, 5xx or connection error before the response normally returns no completion. A read timeout mid-stream may already have produced tokens that are billed. So at worst one extra billed call per blip.
- **Run 15 prices.** The mean was about 0.03 dollars a call (1.03 dollars over 34 calls at peak). The largest Phase 7 batch call (about 89,600 input and 12,400 output tokens) is about 0.17 dollars at peak list prices before cache discounts, and that call is never resent anyway because it is a batch call. So a blip costs a few cents for most calls, plus one call of the run's call ceiling and one spend-stop reservation.
- **Spend stop.** A failed send reports no token usage, so the live kit's `running_spend` prices it as one worst-case call for good. Each failed send therefore permanently costs about 0.18 dollars of spend-stop headroom in the probe and continuation.
- **Time.** A failed run costs a full re-run, about 34 calls and 1 dollar for run 15. A resend costs one call and 20 s.

## What the 180 s timeout means

`httpx.Timeout(180.0, connect=15.0)` is a per-read timeout: it limits the silence between received bytes, not the whole call. Calls stream (`stream: true`, thinking disabled), so a long answer keeps sending bytes and cannot hit it. It fires only if the wire goes silent for 180 s. DeepSeek's streaming API sends keep-alive comments while a request waits, so a slow start may never trip it, and only the job deadline bounds such a call. The resend covers silence on the wire and connection-level failures, not slowness.

Run 15's slowest calls, all 34 completed:

| Call | Duration | Output tokens | Rate |
|---|---|---|---|
| batch prosecution | 99.1 s | 10,115 | 102/s |
| plan_mcu_reconciliation | 94.9 s | 14,438 | 152/s |
| batch prosecution | 83.7 s | 12,444 | 149/s |
| batch defence | 66.8 s | 8,788 | 132/s |
| decompose_b | 58.4 s | 8,218 | 141/s |
| median of all 34 | 13.2 s | | |

Output ran at 100 to 150 tokens/s. A full 32,768-token answer would take about 220 to 330 s in total, which the read timeout allows as long as bytes keep arriving. There is no total-call deadline apart from the job deadline (3600 s in the continuation).

## Tests

`tests/contract/test_deepseek_transport_retry.py` covers:
- a resend after 503, 500, 429, a read timeout and a connect error, with an identical payload, one fixed wait, and both sends observed under one request hash;
- a second failure being final, with no third send;
- 4xx never resent, and a 200 never resent even when unreadable;
- no resend without the option, and none under a bound batch dispatch intent;
- the call budget counting the resend;
- the wire journal reserving each send;
- a wire-budget refusal of the resend propagating;
- the wait bounds.

`test_reference_composition` checks the option is set on the reference profile only.

## Review

Independent review 18 Dec: CONFORMING WITH FINDINGS, no correctness bug. Fixed:
- the "never after a 200" wording (a 200 whose stream breaks is resent);
- the spend-stop cost is permanent;
- the 180 s section now covers keep-alives;
- the probe exclusion is recorded;
- a budget-denied resend's observation is mentioned;
- tests added: a 200 stream breaking midway, the observer and diagnostics receiving both sends, `started_at` after the wait, and 502, 504 and 600.

The batch exclusion test still patches `current_dispatch_intent` rather than binding a real intent. `bind_dispatch_intent` is used only by the batch adapter, around the batch call alone.
