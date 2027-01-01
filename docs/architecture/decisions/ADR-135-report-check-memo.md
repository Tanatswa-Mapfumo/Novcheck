# ADR-135: Inside one report step, a pure check is not repeated on identical input

- Status: **Proposed**. Built at 0 paid calls on the January plan (item C, fixes 1 and 2 of the report-step profile of 29 Dec 2026). NOT approved: it amends a rule of ADR-041 and needs the Mac's independent review and its own owner card.
- Branch: `claude/v11-report-speed`, on main e49170a.
- Amends: ADR-041's "Revalidate every dependency in the original transaction boundaries. No cache or digest-only authority." (see Decision 1).
- Selector: `scripts/job_continuation.py --report-only --report-check-memo`. Off by default; without the flag every byte and every call is as before.
- Date: 29 December 2026.

## Context

The zero-call report step on frozen run 15 took 79.4 minutes and peaked at 5.95 GB (profile of 29 Dec, a sampler on the main thread once a second). Most of the time is the same check run again on the same input:

- each recorded section rereads every earlier artifact and checks each again (quadratic); the largest part is rebuilding the expected fallback section to compare it (about 10 minutes in all) and the coverage plan (about 2 minutes);
- the compiled report is checked again on acceptance and on each of the later loads (after compiling, for the full export, for the reader export): the IR check (about 8 minutes in all) and a full JSON, YAML and Markdown render to prove parity (about 8 minutes).

Every one of these is a pure function of the bundle, the compilation record, the artifact closure and the report. Their inputs are reread from the store and proved by content digest in every transaction already.

## Decision

1. **What may be reused.** While `report_check_memo()` is open (`reporting/check_memo.py`, rule name `report-check-memo-v1`), exactly these pure results are computed once per identical input:
   - the expected fallback section (`render_fallback_section`) inside `validate_fallback_section`;
   - the expected coverage plan (`build_coverage_plan`) inside the plan artifact's binding check;
   - the IR check (`validate_report_ir`) and the render-parity proof inside `validate_compiled_report_in_session`.
   The stored value is compared exactly as before; only the recomputation of the expected value is skipped.
2. **What is never reused.** Every store read, the upstream bundle's rebuild from the Phase 6 and 7 records and its digest comparison with the compilation record (`revalidate_report_bundle_in_session`), every artifact's binding check, the artifact ids' content-hash check, the attempt-state check, the accepted header's column, identity and digest checks, and the dependency-row check. They run in their own transactions as ADR-041 requires. Authority still comes from the store on every call; the memo only saves deriving the same expected value twice from inputs that were just proved identical.
3. **The key is full content.** A result is reused only when every input it reads is identified by a full content digest computed in this process:
   - the bundle by `report_bundle_digest`, recomputed from the bundle object (once per object; the two most recent objects are held so their ids cannot be reused); a bundle whose digest field differs from its content is never reused;
   - the compilation record by the canonical hash of its whole JSON form;
   - the compiled report by the canonical hash of its whole JSON form (not `report_id`, which leaves out observation times);
   - the artifact closure by its artifact ids in order, each proved equal to its content hash by the binding check before the key is built;
   - the fallback section by its question id, and the render parity by the renderer version.
   If any part is unknown, nothing is reused.
4. **Failures are not stored.** A check that raises stores nothing, so it fails again on every later call.
5. **Scope.** The memo lives in a context variable opened by the report step and closed at its end. It does not cross processes, steps or jobs, and is not written anywhere.

## Consequences

- Same output: the report id and the exported bytes are the same with and without the flag (apart from the run's own times, which differ between any two runs).
- Measured on frozen run 15 (cloud, 29 Dec, 0 calls, same sampler as the profile): **42.4 minutes** instead of 79.4, peak RSS **5.40 GB** instead of 5.95; 264 checks reused, 14 computed; stop null. The run used the code before the review's minor fixes (bundles released before rendering), which can only lower memory.
- Same report: against the profile's run, the JSON report's claim basis links (13,292), material claims (4,137) and sections (9) are the same multisets once the attempt's own ids and times are removed, and report.md, summary.md and evidence.md differ in no line after the same removal. (Two attempts always differ in their compilation id, which every claim id and the report id hash, so whole files cannot be compared byte for byte.)
- Memory: the memo holds at most two bundle objects and small markers; it does not hold renditions. It releases the bundles before the render-parity step, so the `del bundle` before rendering still frees the bundle.

## Review

Cloud review round 1: CONFORMING WITH FINDINGS, nothing material. No path found where a check passes wrongly; every input each reused check reads is in its key; off by default nothing changes. Minors fixed: the held bundles are released before rendering; the script's flag is reset on each run; the off-by-default test skips under `--report-check-memo`. Minors stated: an artifact id leaves out execution observations and status event times, which the reused checks do not read; nested contract models are not all frozen, but nothing changes them.

## Risks

- **A check that is not pure.** If one of the reused checks read anything other than its arguments (a clock, a file, a global setting changed mid-step), reuse would hide a change. The four checks were read for this; none does. A test runs the phase 8 adversarial and revalidation suites with the memo open (`pytest --report-check-memo`) and every attack still fails.
- **A bundle changed in place.** Report contracts are frozen models; a bundle object is not changed after it is built.
- **Hash collision** of canonical SHA-256 digests: not a practical risk.
- **The key's digest (1 Jan 2027).** `model_key` hashes the model's JSON-mode dump with the standard library (sha256 of `json.dumps` with sorted keys, compact separators, ASCII, no NaN), because the Phase 1 guard lets reporting import only domain code and the standard library; the earlier import of the runtime's `canonical_hash` broke that guard unseen, since it already fails on known files. For a JSON-mode dump the two are the same digest (tested on real report data). The key lives only in the open memo and is never written.

## Tests

- `tests/unit/reporting/test_check_memo.py` (about 45 seconds): a real fallback section checked twice is computed once and reused, through `validate_fallback_section` and through the store's record and load path; a forged section and a forged stored artifact still fail every time with the memo open. Also: off by default; one computation per key; a failure is never stored; a bundle whose digest field differs from its content is never reused; a different compilation, closure or report is a different key.
- `pytest --report-check-memo` (opens the memo around every test): `tests/unit/reporting/test_compiled_revalidation.py` 8 passed, but its fixtures never reach a memoized check (0 reused, 0 computed). The phase 8 adversarial suite (about 5 hours) and the phase 8 slice (over 11 GB) were not completed in the cloud: the first 8 adversarial tests passed; the slice file had one failure and one error in its first tests that were not checked against main (a symlinked virtual environment is known to break phase 8 tests in a second checkout). OWED: both files with and without the flag on the Mac.
- The report step on frozen run 15 with `--report-check-memo`: see Consequences.
