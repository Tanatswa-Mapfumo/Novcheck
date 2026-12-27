# ADR-105: a live smoke run can stop at the Phase 7 freeze; the report follows at no cost

Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec: 2fc5a528 CONFORMING WITH FINDINGS; corrected v9-stop-at-freeze f21f7bff CONFORMING (117 passed): request_sha256 printed and required by the report step; JobStore ends at freeze only for a stop-after-freeze job. Earlier status: Status: Proposed (27 Dec 2026, cloud). Rides on the card of the run that uses it. The Mac's review of 27 Dec found it CONFORMING with two minors, both fixed on `claude/v9-stop-at-freeze` (see "Mac review of 27 Dec" at the end).

## Context

A live smoke run writes its report inside the paid job. Two measurements from run 15 make that a problem:
- the report alone took 68 minutes, with a peak of 5.6 GB;
- the paid part of a full run is expected to take 45 to 60 minutes.

On an 8 GB Mac, the report step can therefore push a run past its 90-minute deadline (5400 s) or run it out of memory. Either way the frozen findings, which were already paid for, end with no report.

ADR-094 already solved this for job continuation: --stop-after-freeze, then a separate --report-only step at zero calls. live_smoke had no such option.

## Decision

**The setting**
- New AlphaSettings field stop_after_freeze, default false.
- It is an overlay field, so live smoke can set it through NOVCHECK_ALPHA_STOP_AFTER_FREEZE.
- Only a marked reference-profile live smoke run may set it. A new validator, bound_stop_after_freeze, refuses it anywhere else.

**What the run does (web/assessment.py)**
- The job runs as usual up to the Phase 7 freeze, with phase8=None.
- It then writes frozen.json, containing:
  - contract private-alpha-frozen-stop-v1;
  - assessment_id;
  - adjudication_id;
  - the Phase 7 run ID;
  - the store's path;
  - frozen_store_sha256;
  - report_step_owed: true.
- run-settings.json records stop_after_freeze.
- The budget-denial check still runs first, so a run with a denied call claims nothing.

**How the job ends (web/jobs.py and macos_supervision.py)**
- A job may succeed with the single output "frozen", but only with a p7frozen_ ID. Its stage reads "Frozen; report step owed".
- Mixing the frozen output with report outputs is refused.
- The frozen record is not served as a report download.

**The live_smoke kit (scripts/live_smoke.py)**
- New flag --stop-after-freeze, also shown as a preflight check.
- The approval record must name stop_after_freeze: true exactly. A record without it is refused, and the reverse also fails.
- The effective settings are checked against the flag.
- summary.json prints adjudication_id, frozen_store_sha256 and report_step {owed: true, model_calls: 0}.

**The report step (scripts/job_continuation.py)**
- New option: `--report-only --report-from-live-smoke <evidence folder> --out DIR --expect-adjudication-id ID --expect-frozen-store-sha256 SHA --expect-request-sha256 SHA` (all three printed by live_smoke.py). It takes no --job or --expect-packet-digest. Every other mode still requires those two, now checked in main.
- The step checks all of the following:
  - the summary, the approval record and frozen.json each say the run stopped at the freeze;
  - both printed values match all three files;
  - the store is the job's single graph;
  - the store's hash matches.
- It then copies the store with SQLite's online backup and compiles the same zero-call report as ADR-094. This is network-blocked and reads no credential.

## Limits

- The web page of a frozen job offers no report download. The report comes from the separate step.
- The reader report carries no reuse notice, because nothing was reused.

## Tests

- tests/unit/web/test_stop_after_freeze.py: the setting's bounds, the overlay, the approval record, the job store, the supervisor's output check, the summary, and the report step's arguments and refusals.
- tests/integration/test_stop_after_freeze_live_smoke.py: the zero-call proof. It runs the recorded reference workflow through run_live_assessment with stop_after_freeze, then the report step on the resulting evidence folder, and checks:
  - the job freezes with no Phase 8 request and no report;
  - the report step produces a full report with 0 requests;
  - the report's reader summary equals what was rendered;
  - the evidence store is unchanged;
  - other printed values, and a record that does not name the stop, are refused.

## Independent review (27 Dec, cloud)

CONFORMING WITH FINDINGS. Fixed:
1. The evidence folder's parts are now bound together. The report step requires:
   - the job store's status.json: succeeded, with the frozen output alone, report_id equal to the adjudication, and the frozen artifact's sha256 equal to frozen.json's;
   - job_id equal in the summary, status.json and submission-reservation.json;
   - the reservation's approval_sha256 equal to the approval record's sha256;
   - no spend stop and no timed-out watch in the summary.
2. SQLite side files are refused:
   - a -wal, -shm or -journal file next to the store is refused before anything opens it;
   - the store is copied byte for byte, and the copy is hashed and then opened, so the bytes compiled from are the bytes hashed;
   - the job also refuses to write frozen.json if a side file exists.
3. No part of a path below the evidence folder may be a link, and every path must resolve inside the folder.
4. The job hashes the store in streaming mode, not by loading it whole.
5. frozen.json is written with O_EXCL and O_NOFOLLOW and fsynced.
6. The web page of a frozen job says "Findings frozen; report not written yet" and shows no downloads.
7. summarize_job prints the report-step values only when frozen.json matches the digest the job store recorded.
8. The live smoke report step is a --report-only mode and refuses --job, --expect-packet-digest, --report-from and reuse. --batch-recovery has no effect there.
9. The integration proof now completes the job through JobStore.complete and adds refusal tests for:
   - an edited frozen record;
   - another approval record;
   - -wal and -journal side files;
   - a job folder reached through a link;
   - a spend stop.

The same side-file pattern in ADR-094's report_only (paid continuation) is not changed here. It is listed for a later fix.

Re-review of the fixes: CONFORMING WITH FINDINGS. Fixed:
- every file Job.load reads (the runs folder, run folders, request.json and run-settings.json) is checked for links before it is read;
- frozen.json records request_sha256, and the report step refuses a request.json that differs, so the report's idea text is the frozen run's own;
- the store is opened with O_NOFOLLOW and checked to be a regular file, then copied from that same descriptor;
- frozen.json is written atomically (temp file, fsync, replace);
- summarize_job hashes and parses the same bytes;
- added tests: a linked run folder, an edited request, store bytes changed behind consistent records, a side file at freeze time, and the frozen record's bindings.

## Mac review of 27 Dec (minors, fixed)

- The request.json binding reached only status.json, so editing request.json, frozen.json and status.json together passed. live_smoke.py now prints `request_sha256` next to the adjudication ID and the store hash. The report step requires `--expect-request-sha256` and refuses when the paid summary, frozen.json or request.json differ from it. Test: `test_a_request_edited_together_with_its_records_is_refused`.
- JobStore.complete accepted a frozen output with any `p7frozen_` report ID. It now also requires the job's own run-settings.json, a regular file reached through no link, to say `"stop_after_freeze": true`. Tests: `test_only_a_job_run_with_stop_after_freeze_may_end_at_the_freeze` and `test_run_settings_through_a_link_do_not_count`.
