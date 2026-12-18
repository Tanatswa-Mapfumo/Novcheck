# ADR-085: One resend of the identical request after a transport failure

- Status: **Proposed**. Needs the owner's card. It amends ADR-056, whose card allowed "one retry with the error named" per model step: this adds a separate, transport-level resend. Branch `claude/deepseek-transport-retry` on 376b1e7.
- Date: 18 December 2026

## Context

A model call that fails in transport ends the step. That covers a read timeout, a connection error, HTTP 429 and HTTP 5xx. No answer was read, so the ADR-056 re-ask cannot help: it needs a rejected answer. Run 14 was lost to a lid close, and a provider blip ends a run the same way. One cheap resend turns a momentary failure into a short delay.

## Decision

`DeepSeekProvider` gains `transport_retry_wait_seconds`. It is `None` by default, which keeps today's behaviour. Otherwise it must be in (0, 120]. The reference profile (`web/assessment.py`) and `scripts/job_continuation.py` set it to `TRANSPORT_RETRY_WAIT_SECONDS` = 20 s.

**When it resends:**
- When a dispatch fails with `DEEPSEEK_TIMEOUT`, `DEEPSEEK_TRANSPORT_FAILURE`, `DEEPSEEK_HTTP_429` or any `DEEPSEEK_HTTP_5xx`, the provider waits the fixed time and sends the identical payload once more.
- There is never a third send.

**When it never resends:**
- After a 200, even if the answer is unreadable. ADR-060 and ADR-056 own that case.
- After a 4xx other than 429.
- After a credential reflection.
- For a call bound to a native batch dispatch intent (`current_dispatch_intent()`), that is, the Phase 7 batch first passes. Each native invocation may hold exactly one wire reservation: `phase7_dispatch_journal.verify_intent` refuses a second with "already reserved/dispatched". A resend there would end in an authority error, so batch transport failures stay as they are. Covering them would need a second reservation per invocation, which is a store change, and is not part of this ADR.

**Counted, reserved and journaled as now:**
- Each send counts against the provider's `max_calls`. A resend beyond it returns `DEEPSEEK_CALL_BUDGET`.
- Each send passes the client's request hooks. The `WireBudget` reservation is durable and fsynced, and a full journal raises `BudgetExhausted` unchanged. In the probe and continuation, the spend stop, call cap and ledger row run before every call.
- The failed send is published as a `DeepSeekObservation` and diagnostic with its failure code, as any failed call is. The live usage journal therefore shows both sends under the same request hash.

## Cost

- **Billing.** A 429, 5xx or connection error before the response normally returns no completion. A read timeout mid-stream may already have produced tokens that are billed. So at worst one extra billed call per blip.
- **Run 15 prices.** The mean was about 0.03 dollars a call (1.03 dollars over 34 calls at peak). The largest Phase 7 batch call (about 89,600 input and 12,400 output tokens) is about 0.17 dollars at peak list prices before cache discounts, and that call is never resent anyway because it is a batch call. So a blip costs a few cents for most calls, plus one call of the run's call ceiling and one spend-stop reservation.
- **Spend stop.** The continuation's spend stop prices an in-flight call at about 0.18 dollars, so each resend reduces its headroom by that much until usage is measured.
- **Time.** A failed run costs a full re-run, about 34 calls and 1 dollar for run 15. A resend costs one call and 20 s.

## What the 180 s timeout means

`httpx.Timeout(180.0, connect=15.0)` is a per-read timeout: it limits the silence between received bytes, not the whole call. Calls stream (`stream: true`, thinking disabled), so a long answer keeps sending bytes and cannot hit it. It fires only if the server goes quiet for 180 s, for example a stall before the first token. That is exactly the case this resend covers.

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
