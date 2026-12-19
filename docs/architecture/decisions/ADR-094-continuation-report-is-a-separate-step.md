# ADR-094: The paid continuation ends at freeze; the report is a separate zero-call step

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmBxQ8DBqG58pSHFxZcKJQNf answered 2026-12-19T10:29:20Z ("Done, try a third time": after the Mac's review, paid work only from the rebuttals on, up to 20 calls, at most 2 dollars, normal price, up to 90 minutes; then the report is written at no cost; Mac open and plugged in). Merged into main at f664983 (claude/v4-card-but-090; ADR-085, 086, 090 not merged). Independent Mac review 19 Dec of a6d24983: CONFORMING WITH FINDINGS. F1: no test checks frozen_store_sha256 in the paid summary or report-only with the expected values; F2: the repeat test compares the md files only, not json or yaml; F3: the render always shows report_step.owed true, even when stopped. No paid gate changed. 27 tests passed. Earlier history: Needs the owner's card. Branch `claude/job-continuation-split` on ADR-093 (`claude/job-continuation-reuse-first`), card set 38da431a. Decision by the build thread, 19 Dec 04:40 UTC: split, keep the 3600 s paid deadline. Independent review 19 Dec: CONFORMING WITH FINDINGS (store not hash-bound, network block wording, refusals; fixed).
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
3. The render's and paid summary's `report_step` say plainly that the report is separate and still owed.

No product code changes.

## Tests

Fast (`tests/unit/web/test_job_continuation_report_step.py`): refusals (another job, packet or mode; no adjudication; a stop; no store; a used directory; an adjudication ID or store hash other than the expected one; the command line without both expected values), the network block and its restore, the `report_step` statement. Slow (the equivalence test): the paid step ends at freeze with no outputs; the report step produces every export; a second report step from the same store gives the same `summary.md`, `evidence.md` and `report.md` apart from the report ID, the report invocation IDs and times, which every compile draws fresh (`phase8_execution`, `phase8_sections`), so the report ID differs from run to run; the adjudication is the same and the paid store unchanged; the ADR-093 reuse run's report step carries section G.

## Limits

- A repeated report step gives a new report ID: the report's invocation IDs and observation times are fresh for each compile (existing Phase 8 behaviour). The verdict, the reader text and every other byte are the same.

- The report step's time is not bounded; on the Mac it may take well over an hour on run 15's packet (measure before the card).
- `no_network` patches the socket module in-process; a subprocess or a C extension with its own sockets would not be covered (the step uses neither).
- A render is complete only with an adjudication and no stop, or a render stop at a later request (the review's L6).
