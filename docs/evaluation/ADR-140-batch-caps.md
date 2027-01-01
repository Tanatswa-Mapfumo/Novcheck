# ADR-140 batch: correction to the caps line of the marks file

This file corrects one line of `docs/evaluation/ADR-140-marks.md`, the "Caps" line under the run settings. The marks file and the scorer stay as frozen at bd4fefee. No pass mark changes.

This version replaces every figure in the first version of this file: the 1.00 USD spend stop, the 5.00 USD ceiling, 90 calls and the 640 ceiling. It also replaces the 3600 s deadline of the marks file. Those figures were replaced for two reasons:

- 9 samples at a 15-call stop can use 135 calls, more than 90 and more than the 94 left under 640. The last samples might then not be able to start.
- A stop of 1.00 can halt a sample that has re-asks, and those samples are exactly the ones the marks measure.

## Calls

- **Per sample: 15.** This is the kit's hard stop (`--cap`; the provider refuses the 16th dispatch). A sample that reaches it is a failed sample, and is reported as such.
- **Why 15 is not a bound the code guarantees.** Before the stop after decomposition, each step runs up to 3 attempts: normalize, sufficiency, the two decompositions and align. ADR-139's retry and the scope and typed re-asks all fall inside those 3 attempts. The plan and the review run up to 2 × 3. That makes 27 calls in all, and 54 if every call is also resent once on a transport failure (ADR-085). For comparison:
  - no re-ask: 7 calls;
  - one re-ask at every step: 14 calls;
  - the 29 Dec batch: 8.75 calls a finished sample on average.
- **Batch: up to 135 calls.** `overall_cap` is **681** in both the flag and the record (546 used before the batch, plus 9 × 15), so the ceiling allows exactly what the card approves.
- **Rule before each sample's record:** the calls used so far plus 15 must be at most 681. If not, the batch ends there, and the samples not yet run are NOT RUN. The kit also refuses a start when fewer than `--cap` calls remain under `--overall-cap`.

## The spend stop: 2.00 USD a sample

How the kit's stop works (`scripts/live_smoke.py`, `running_spend`):

- It adds up the measured cost of finished calls, plus 0.243 USD for every call with no usage yet. 0.243 is the worst-case price of one call: 270,000 input tokens at 0.66 and 32,768 output tokens at 1.98 per million.
- It stops the job when that sum plus one more worst-case call would pass `--max-spend`.
- Calls run one at a time: the readings are sequential and the runner holds an invocation lock. So the stop bites once the measured cost passes `--max-spend` minus 0.486 while a call is running.
- A call with no usage row, such as a transport failure or an answer with no token counts, stays priced at 0.243 until the end. Each one adds 0.243 to what a sample needs.

The highest measured cost of one call by step on the 29 Dec samples (v4 answers, every input token priced as a cache miss), in USD:

| step | normalize | sufficiency | decomposition | align | plan | review |
|---|---|---|---|---|---|---|
| USD | 0.034 | 0.015 | 0.039 | 0.019 | 0.072 | 0.084 |

What `--max-spend` must exceed so that a sample is never stopped:

| sample | at v4 cost | at v4 +50% | at twice v4 |
|---|---|---|---|
| both readings at 3 attempts (11 calls) | 0.86 | 1.04 | 1.23 |
| 15 calls, with the extra calls in plan and review re-asks | 1.17 to 1.20 | 1.51 to 1.55 | 1.86 to 1.90 |

The stop is **2.00 USD a sample**. It covers a 15-call sample at twice v4's cost, or at v4 +50% with one unmeasured call. Real spend stays far lower: about 0.3 to 0.45 is expected, and about 1.2 for the 15-call case at +50%. `--assumed-input-tokens-per-call` stays at 270,000, because the finish check uses the same figure.

## The batch ceiling: 6.00 USD of real spend

The ceiling is 6.00 USD, as on the owner's card. About 3 USD is expected.

**Rule before each sample's record:** the batch's real spend so far plus 2.00 must be at most 6.00. If it is not:
- the batch ends there;
- the samples not yet run are reported as NOT RUN, not as failed;
- nothing starts again without the owner's own yes.

## The deadline: 5400 s a sample

The deadline is **5400 s** in both the flag (`--deadline-seconds`) and the record (`deadline_seconds`). That is the kit's default and its maximum (`MAX_DEADLINE_SECONDS`).

3600 s can cut a sample for a reason that has nothing to do with its answer. Times from start to stop:

| run | seconds |
|---|---|
| 29 Dec samples | 834, 3066, 2004, 781 and 901 |
| run 17 | 1853 |
| run 18 | 1325 |

- The sample that took 3066 s used 85% of 3600 s with 10 calls. One DEEPSEEK_TIMEOUT attempt alone took 2105 s, because the 180 s timeout limits each read, not the whole call.
- Another sample's first attempt took 1646 s.
- A normal call takes 20 to 230 s.

So one timeout plus about 13 calls, or two timeouts, would pass 3600 s.

### When a sample may start

The kit refuses a start unless the whole window is off-peak. The window is the deadline plus the supervisor's 600 s grace, 6000 s in all. Peak hours are Monday to Friday, 01:00-04:00 and 06:00-10:00 UTC.

- The batch starts at or after **10:00 UTC on Friday 1 January 2027**. After that there is no peak until Monday 01:00 UTC.
- The last start the kit accepts before Monday is Sunday at 23:18 UTC.

## Unchanged

- Normal price only.
- One submission for each sample record.
- The marks file (b92cef00…) and the scorer (a61b9462…).
