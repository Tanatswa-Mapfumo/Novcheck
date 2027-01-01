# ADR-140 batch: correction to the caps line of the marks file

This file corrects one line of `docs/evaluation/ADR-140-marks.md`, the "Caps" line under the run settings. The marks file and the scorer stay as frozen at bd4fefee. No pass mark changes.

## The kit's spend stop: 1.00 USD a sample, not 0.60

`--max-spend` is not the expected cost of a sample. `scripts/live_smoke.py` (`running_spend`) computes a committed bound: the measured cost of finished calls, plus a worst-case price for every call with no usage yet. It stops the job when that bound plus one more worst-case call would pass `--max-spend`.

With `--assumed-input-tokens-per-call 270000` at 0.66 USD and 32,768 output tokens at 1.98 USD per million, a worst-case call costs 0.243 USD. Under `--max-spend 0.60`, the stop comes once the bound passes about 0.36 USD. Two calls in flight already make a bound of 0.49, so a normal sample would be stopped during decomposition. That stop would read as an early end, for a reason that has nothing to do with the answer.

Run 18 reached a bound of about 0.70 USD under a 1.00 stop, while its real spend was 0.285. The spend stop is therefore **1.00 USD a sample**, as in the sampling batch of 29 Dec. The assumed input tokens stay at 270,000, because the finish check uses the same figure.

## The batch ceiling

- **Calls:** 15 a sample and 90 for the batch, unchanged.
- **Dollars:** the batch ceiling is the one on the owner's card, 5.00 USD of real spend unless the card names another figure. About 3 USD is expected.
- **Rule before each sample:** before writing the next sample's record, the Mac checks that the batch's real spend so far plus 1.00 (the spend stop) is at most the ceiling. If it is not:
  - the batch ends there;
  - the samples not yet run are reported as NOT RUN, not as failed;
  - nothing starts again without the owner's own yes.
- **Ledger:** 546 of 640 calls used before the batch. The marks file says 543; a search test since then used 3. After the batch, at most 636 are used.
- **Unchanged:** the deadline of 3600 s a sample, normal price only, and one submission per sample record.
