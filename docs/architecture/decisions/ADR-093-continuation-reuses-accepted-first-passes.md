# ADR-093: A continuation may reuse an earlier continuation's accepted first passes

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmBxQ8DBqG58pSHFxZcKJQNf answered 2026-12-19T10:29:20Z ("Done, try a third time": after the Mac's review, paid work only from the rebuttals on, up to 20 calls, at most 2 dollars, normal price, up to 90 minutes; then the report is written at no cost; Mac open and plugged in). Merged into main at f664983 (claude/v4-card-but-090; ADR-085, 086, 090 not merged). Independent Mac review 19 Dec of 1c69b13b: CONFORMING WITH FINDINGS (minor: the paid-guard first-pass retry refusal has no test; the ADR says 14 fast tests where the file runs 18; Reuse.load does not check one first-pass request per role, fail-safe). Render with reuse: 0 calls, pins unchanged. 18 tests passed; the slow reproduces test was not completed on the Mac. Earlier history: Needs the owner's card. Independent review 19 Dec: CONFORMING WITH FINDINGS (sent-list marking, notice after a retry, proxy handling, ADR wording; all fixed). Branch `claude/job-continuation-reuse-first` on the card set 38da431a.
- Date: 19 December 2026
- Follows: the continuation tool (`scripts/job_continuation.py`), ADR-091, ADR-092.

## Context

The second paid continuation of run 15 (19 Dec 02:00 UTC) had both first passes accepted at attempt 1, then stopped at the rebuttals (fixed by ADR-091). A zero-call replay on those accepted first passes then ran through rebuttals, judges, gates and freeze to the report (fixed by ADR-092). That replay is proven only on those answers. New first passes would be a fresh generation (temperature 0 has drifted before), so paying for them again makes a third try less predictable, not more.

## Decision

`--reuse-first-passes <evidence dir>` names an earlier paid continuation (its `probe-NN` folder). The tool:

1. Loads it only if its summary is a paid continuation of the same kind, job and packet digest, with a start time, that did not itself reuse first passes, with exactly two first-pass outcomes, both ACCEPTED (so each role's first saved answer is the accepted one). It needs each role's first sent request and first saved answer.
2. Render: each role's first request is answered in process from the saved answer, but only if this run built a request byte for byte equal to the earlier sent one (else `RequestNotRendered`, and the render is not complete). `render.json` records `first_passes` (source, start time, request and answer SHA-256, calls 0). The render is complete only if the pins equal the reused requests.
3. Paid: refused unless the render reused the same session (`first_passes` equal), or neither did. Each role's first request is checked against the pins and answered in process: it never reaches the network, takes no ledger row (so no call of the cap or spend stop), and its usage observation is kept out of the live usage journal (the lesson of 18 Dec: offline answers must never be priced as live). A second first-pass request (the reused answer refused under this code) is refused before it is sent (`RequestNotRendered`), so the run never pays for a first pass and the report's statement stays true; the render would already have stopped there. The summary records `first_passes`, and the two reused requests are marked `reused_not_sent` in its `requests` list and saved as `NN-<task>.reused-not-sent.json` in `sent/`. Paid reuse is refused when any proxy variable (HTTPS_PROXY, HTTP_PROXY, ALL_PROXY, either case) is set, before the permission is used.
4. Reader report: a new optional `ReusedFirstPassNotice` (`reporting/reused_first_pass_notice.py`). With it, the summary's first statement (after any search-plan review failure) says the first passes were not asked again, were copied from the named earlier session whose requests were identical, and that no call was made for them; the evidence appendix gains section G with the request and answer hashes. Without it no reader-report byte changes. Only the continuation tool passes it.

The store records the reused answers through the production path as any answer (the wire hook's reservation, the batch closure, the audited model results); no product store, validator or guard changes. In the tool, the internal wire-budget and provider call limits are raised by the two in-process answers; the ledger cap (network calls only) stays the binding limit, and the paid guard gains the reuse skip and the retry refusal described above.

## Limits

- Under the reuse wrapper the network transport is a direct `httpx.AsyncHTTPTransport` (TLS, timeouts and limits as the default client); a proxied environment is refused rather than half-supported.
- The full report (`report.md/json/yaml`) does not carry the notice; the reader report (`summary.md`, `evidence.md`) and the summary do.
- The reused answers were produced under the earlier session's code; the requests are identical, so the answers are the ones a model saw for exactly these requests.

## Tests

`tests/unit/web/test_job_continuation_reuse.py` (19 fast; this said 14 when the file ran 18, corrected below): loading and every refusal; only an identical request gets the saved answer; the transport answers each first pass once and sends the rest, including a retry; the live usage journal skips the in-process rows and the hash is the provider's request hash; the paid gate needs a render of the same reuse; the paid guard refuses a first-pass retry after a reused first pass; the reader notice. Slow (`test_job_continuation.py`, the equivalence test): a second continuation reusing the first one's first passes sends every later request of the recorded workflow byte for byte and none of the first passes, its ledger and live usage rows count only those, and its reader report has the statement and section G.

## Review fixes (19 Dec, Mac)

- The test count above was wrong: the file ran 18 fast tests, not 14 (parametrised cases counted as pytest collects them, `-m "not slow and not network"`). With the test below it runs 19.
- The paid guard's retry branch (a second request of a first-pass task after the reused first pass, which `paid` refuses with `RequestNotRendered: <task>: a reused first pass was not accepted`) had no test. `test_the_paid_guard_refuses_a_first_pass_retry_after_a_reused_first_pass` runs `paid` on the run 11 fixture job with a reused session and a stand-in for `continue_job` that calls the real guard: both pinned first passes pass with no ledger row, the retry is refused before any transport or ledger row, and the paid summary records the stop, no adjudication and no report owed. Removing the branch makes the test fail. No code change.
