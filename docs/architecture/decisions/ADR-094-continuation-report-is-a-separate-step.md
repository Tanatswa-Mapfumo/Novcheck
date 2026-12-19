# ADR-094: The paid continuation ends at freeze; the report is a separate zero-call step

- Status: **Proposed**. Needs the owner's card. Branch `claude/job-continuation-split` on ADR-093 (`claude/job-continuation-reuse-first`), card set 38da431a. Decision by the build thread, 19 Dec 04:40 UTC: split, keep the 3600 s paid deadline. Independent review 19 Dec: CONFORMING WITH FINDINGS (store not hash-bound, network block wording, refusals; fixed).
- Date: 19 December 2026
- Follows: ADR-093.

## Context

A zero-call replay of run 15 (19 Dec, cloud) passed rebuttals, judges, gates and freeze in about 25 minutes, then spent more than 85 minutes compiling the zero-call report on run 15's real packet (single thread, peak memory about 1.4 GB, store 14 MB to 136 MB). The paid continuation's deadline is 3600 s for the whole run, and the Mac ran the slow tests slower than the cloud. A third try could pass every model step and then be cut off by the deadline inside the report, which makes no model call.

A py-spy profile of the compile: about 69% of the time is `revalidate_report_bundle_in_session` (each recorded report artifact reloads and revalidates the whole report input bundle), and about 60% is rebuilding the batch first-pass requests inside it (`role_batch_request` → `render_compact_display` → Gate A and Gate D checks per research gap). A speed fix is a separate question; this ADR removes the deadline risk.

## Decision

`scripts/job_continuation.py` (tooling only):

1. The paid step (and the render) ends after freeze: first passes, rebuttals, judges, gates, freeze, the frozen export and `assessment.json`. The denied-call check still runs. Calls, spend and ledger are final there. The summary has `adjudication_id`, `report_id` null, `report_step` (`separate`, `owed` true only when the step froze without a stop, `model_calls` 0, how to run it) and `frozen_store_sha256`, the SHA-256 of the closed paid store. The 3600 s deadline is unchanged and now covers only paid work.
2. `--report-only --report-from <paid evidence dir> --out <new dir>` compiles the report and its exports (`report.md/json/yaml`, the reader report `summary.md` and `evidence.md`, with ADR-093's notice from the paid summary's `first_passes`) from that frozen store:
   - It refuses unless the paid summary is of the same job, packet and kind, with an adjudication ID, no stop, no report and the report owed; unless the store exists and its SHA-256 equals the summary's `frozen_store_sha256`; and unless `--out` is new or empty. An unreadable store or reuse record is a refusal, not a traceback. `--reuse-first-passes` is refused with it (the reuse is read from the paid summary).
   - It copies the paid store with SQLite's online backup into `--out` each time and works on the copy: the paid store is never written, so the step can be repeated after a crash or a code fix without paying again.
   - No credential is read, no client or provider is built, `REPORT_CALLS` must be 0, and socket connects, sends to an address and the socket module's name lookups raise in the process while it runs (`no_network`).
   - No approval record, ledger row, lock or deadline. It writes `report-summary.json` (paid step, the paid summary's SHA-256, adjudication and report IDs, outputs, `model_calls` 0, stop, times).
   - On the command line it needs `--expect-adjudication-id` and `--expect-frozen-store-sha256`, the values the paid step printed, passed by hand, so a packed summary and store from another paid step cannot stand in for this one. The step may run on another machine from a packed copy of the paid evidence directory.
3. The render's and paid summary's `report_step` say plainly that the report is separate, and whether it is owed: in the paid summary `owed` is true only when the step reached freeze with no stop; in the render it is true when the render reached freeze with no stop or is complete (the paid step it approves runs on to freeze), and false for an incomplete render (review fixes, 19 Dec: the render said true even when incomplete).

No product code changes.

## Tests

Fast (`tests/unit/web/test_job_continuation_report_step.py`): refusals (another job, packet or mode; no adjudication; a stop; no store; a used directory; an adjudication ID or store hash other than the expected one; the command line without both expected values), the network block and its restore, the `report_step` statement. Slow (the equivalence test): the paid step ends at freeze with no outputs; the report step produces every export; a second report step from the same store gives the same `summary.md`, `evidence.md` and `report.md` apart from the report ID, the report invocation IDs and times, which every compile draws fresh (`phase8_execution`, `phase8_sections`), so the report ID differs from run to run; the adjudication is the same and the paid store unchanged; the ADR-093 reuse run's report step carries section G.

## Limits

- A repeated report step gives a new report ID: the report's invocation IDs and observation times are fresh for each compile (existing Phase 8 behaviour). The verdict, the reader text and every other byte are the same.

- The report step's time is not bounded; on the Mac it may take well over an hour on run 15's packet (measure before the card).
- `no_network` patches the socket module in-process; a subprocess or a C extension with its own sockets would not be covered (the step uses neither).
- A render is complete only with an adjudication and no stop, or a render stop at a later request (the review's L6).

## Review fixes (19 Dec, Mac)

1. **The paid summary's store hash and the expected values, tested fast.** `test_the_paid_summary_binds_the_frozen_store_by_its_sha256` runs `paid` on the run 11 fixture job with a stand-in for `continue_job` that leaves a small SQLite store where the frozen store lives: the summary's `frozen_store_sha256` equals the SHA-256 of that file, `report_step.owed` is true, and the written `summary.json` equals the returned summary. A paid step that stopped binds no store (`frozen_store_sha256` null, nothing owed). `test_the_report_step_accepts_the_values_the_paid_step_printed` feeds that paid summary to the command line `--report-only` (the compile and repository are stood in for): a wrong `--expect-adjudication-id` or `--expect-frozen-store-sha256` is refused with exit 2 before the output directory exists or the compile runs; the printed values run the step (exit 0), and `report-summary.json` carries the same adjudication ID and store hash, 0 model calls, and the paid store is unchanged.
2. **Why the repeat check compares only the Markdown exports.** The slow test compares `report.md`, `summary.md` and `evidence.md` between two report steps from the same frozen store, with the report ID, report invocation IDs and times masked. `report.json` and `report.yaml` are not compared, because they legitimately differ further: they are the whole canonical serialization of the compiled report (`reporting/rendering.py`, `canonical_json(report)` and its YAML), which carries the compilation and invocation IDs, the observation times, digests computed over those, and IDs derived from them; and its lists are in canonical order, which is ordered by those fresh IDs, so the same entries can come in another order. An ID-invariant comparison (every hex identity, digest and time replaced by a placeholder, lists compared as multisets) was considered and not added: it could not be verified in this session (the slow test takes over 50 minutes and was not run; a fast compile on the frozen batch fixture did not finish within 500 s), and an unverified change to the slow test could turn the Mac's run red for a reason unrelated to the step. What stays checked: the adjudication ID is the same, the paid store's bytes are unchanged (so the frozen findings are those the paid step froze), and every reader-facing Markdown export is the same apart from the masked fresh values. Adding the JSON/YAML comparison is left for a session that can run the slow test.
3. **`owed` reflects the run.** The render wrote `report_step.owed` true unconditionally, even for an incomplete render. It is now true when the render reached freeze with no stop, or is complete (the usual render stops at the rebuttals: complete, owed true, as REPORT.md's render check expects), and false for an incomplete render. The paid summary's rule is unchanged (owed only when the paid step froze with no stop); it is what `--report-only` reads. `render.json`'s `report_step` is informational: no gate reads it. Tests: `test_the_render_says_the_report_is_owed_only_when_it_reached_freeze` (incomplete renders and froze-then-stopped) and `test_a_complete_render_that_stops_at_the_rebuttals_owes_the_report`.
