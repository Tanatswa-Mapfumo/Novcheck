# Live smoke run plan: reference idea, capped (2026-12-12)

Kit: `scripts/live_smoke.py`. Test: `tests/unit/web/test_live_smoke_kit.py`. Deadline change: ADR-052 (DRAFT).

## What it proves and what it does not

Proves, if it succeeds:

- One paid `deepseek-v4-pro` run of the recorded reference idea completes through the real production submission path. That path is `JobStore.submit`, then the `web.launch` supervisor, then the native-guarded `web.worker`, then `run_live_assessment`.
- The run uses profile `private-alpha-reference-batch-v1`, `p8-fallback-v2` and `max_report_calls=0`, and stays within 33 actual wire calls and 90 minutes.
- It produces an accepted, reloadable report and all three exports. This can be compared with `tests/integration/test_reference_batch_alpha.py`, which uses the same idea text, SHA-256 `0057e35a…3e28`, and the same as-of date, 2026-11-29.

Does not prove:

- Novelty of anything. The verdict is not claimed.
- Formal acceptance, or provider capacity for larger ideas. Job 26 needed 54 to 72 first-pass calls.
- The browser/HTTP layer. That was already proven with recorded data.
- Linux, or any model-written report prose. The report uses the deterministic fallback.

A failure is evidence about the run. It is not a defect verdict.

## Commands

Run these from a checkout whose venv imports `novelty_harness` from that same checkout. The supervisor uses `python -I`, which ignores `PYTHONPATH`. Pre-flight check `supervisor_imports_this_checkout` enforces this. The tree must be clean.

```sh
# Pre-flight only: no credential read, no job, no network
.venv/bin/python scripts/live_smoke.py --dry-run \
  [--price-input-per-mtok P_IN --price-output-per-mtok P_OUT --max-spend CEILING]

# Paid run: exactly one submission, never retried
.venv/bin/python scripts/live_smoke.py --i-approve-paid-run \
  --approval-record .novelty-harness/alpha-evidence/20261212/live-smoke-approval.json \
  [--cap 33] [--deadline-seconds 5400] [price/ceiling flags as above]
```

Defaults: `--config .novelty-harness/alpha-private/alpha.env`, cap 33 (can be lowered, never raised), deadline 5400 s (allowed range 1800 to 5400).

## Pre-flight

Every check below must pass, or the paid run is refused with exit code 2:

- **`cap_and_deadline`**: cap is within 1 to 33 and the deadline is within 1800 to 5400.
- **`execution_profile`**: the reference profile is forced by the overlay.
- **`credential_file_present`**: checked with `lstat` only. The file must be a 0600 regular file. Presence of the `DEEPSEEK_API_KEY` environment variable is reported for information only. Production reads only the file, and the launcher strips that variable.
- **`reference_idea`**: the idea text matches its SHA-256.
- **`overall_ledger`**: the remaining count is at least the cap. Remaining is 169 minus the sum of `model-attempts.jsonl` rows across `alpha-private/data/jobs/*`. That sum is currently 136, so 33 remain.
- **`admission_free`**: there is no `execution.blocked` fence, `execution.lock` can be taken, and no job is queued or running.
- **`disk_free`**: at least 3 GiB is free.
- **`clean_tree`**: the tree is clean. HEAD is printed.
- **`supervisor_imports_this_checkout`**
- **`platform_darwin`**
- **`spend_ceiling`**: checked only if a ceiling is given.
- **`approval_record`**: checked only if a record is given. It must exactly match this run and not have been consumed already.

## Configuration and where the limits are enforced

`read_private_settings` reads only the dotenv file. Environment variables are ignored, and the launcher strips `NOVCHECK_ALPHA_*`. So the profile, cap and deadline can only come from a config file.

The kit never edits, reads or copies `alpha.env`. It writes a 0600 overlay file, `alpha-private/alpha-live-smoke-<date>-live-smoke-NN.env`, holding only `NOVCHECK_ALPHA_BASE_CONFIG=<absolute path to alpha.env>` and the bounded non-secret settings below. `read_private_settings` loads the key and password from the base file and applies only allowed overlay fields; overlays cannot set secrets or `data_dir`, cannot chain, and must be marked `live_smoke_run=true`. A plain config marked as a smoke run is refused, and validation errors never include input values.

The kit reloads the overlay and refuses unless the effective settings match. The web service refuses any file marked as a smoke run.

### Call cap

All of these use the existing machinery:

- `web/assessment.py:321`: `WireBudget.before_request` writes and fsyncs a reservation row before every wire dispatch. It raises `BudgetExhausted` once there are 33 rows.
- `providers/deepseek.py:379`: the provider's own call counter.
- `web/assessment.py:677` and `application/phase7_batches.py:247`: `require_budget_feasible` refuses work the remaining budget cannot cover, before dispatch.
- `providers/deepseek.py:325`: `max_tokens` is set to 32768 for every call.

### Deadline

- `web/launch.py:82` passes the deadline to the native supervisor (`macos_supervision.py:158,191`).
- `web/assessment.py:561` applies `asyncio.timeout`.
- `web/assessment.py:689` sets the research elapsed limit.

The kit stops observing at deadline + 600 s. It does not kill the job; the supervisor owns that.

### Stop at first failure

There is one submission and no resubmission. Provider failures, budget exhaustion, the deadline and cancellation are all terminal in the worker. The only retries are the existing web recovery policy: up to 3 attempts per understanding task on validation rejections. Every retry counts against the 33-call cap.

## Estimates (assumptions labelled)

**Calls**

- The recorded reference run used 25 calls:
  - normalize, sufficiency, 2 decompositions, MCU plan and review: 6
  - family assessment, research plan and search critique: 3
  - evidence mapping: 3 (and verification: 3)
  - batch prosecution and batch defense: 1 each
  - rebuttals: 2
  - judges: 6
- **Assumption:** a live run needs 25 to 33 calls. Live evidence can change the number of targets and judges, and recovery retries add calls. If the budget planner predicts more than 33, it refuses before research.

**Time.** Calls are sequential, except the one rebuttal pair, which runs concurrently through `asyncio.gather` at `phase7_roles.py:281`.

- Phase 7 batch first passes run sequentially in a loop (`phase7_batches.py:252`). The research, Phase 6 and judge loops are also sequential.
- **Assumption:** each call takes about 92 s on average, as job 26 did (7 calls in 645.7 s). Reference-profile calls with 32768 output tokens and large inputs could be slower.
- **Measured:** local non-model work took about 750 s in the recorded run (`e2e-02`, 753 s).
- Estimates:
  - 25 calls (24 sequential slots): about 2,960 s, or 49 minutes.
  - 33 calls: about 3,700 s, or 62 minutes.
  - At 120 s per call: about 4,600 s, or 76 minutes.

  All three fit inside 5400 s. The 1800 s limit does not fit.

**Report stage and disk (scaled from e2e-02).** This is analysis only. No code changed for it.

Measured in e2e-02:

- Findings were frozen at 98 s, and the report stage started at 137 s.
- Compilation ran until 686 s. Validation and export then ran until 753 s.
- So the report stage took about 616 s.
- Exports were 48 MB (JSON), 47 MB (YAML) and 8.9 MB (Markdown). The evidence DB was 77 MB, and the job directory was 181 MB.

About 4.7 MB of the 8.9 MB `report.md` comes from two raw records, each repeated about 18 times by `reporting/uncertainty.py:196-205`:

- `research_plan`, about 89 KB, repeated about 18 times: about 1.6 MB
- `research_result`, about 163 KB, repeated about 18 times: about 2.9 MB

**Why the recorded `research_result` is small:** the fixture returns 1 OpenAlex work with a 21-word abstract for every query, and empty Crossref results. Its 163 KB is almost all structure; 23 of the 24 allowed research calls were used.

**Caps in code:**

- `max_provider_calls` 24
- `max_documents` 12, adaptive phase only
- `max_deep_rounds` 1
- OpenAlex `per_page` of 25, 50 or 100 per request

**Assumption:** a live `research_result` is 3× to 6× the recorded size, about 0.5 to 1.0 MB, because real abstracts and many screened candidates replace the single stub.

Assuming report time and size scale linearly with Markdown size, which may understate the effect if the 8 GB Mac pages:

| Item | e2e-02 | Live, 3× | Live, 6× |
| --- | --- | --- | --- |
| `report.md` | 8.9 MB | about 14.6 MB (1.6×) | about 23 MB (2.6×) |
| Report stage | 616 s | about 1,000 s | about 1,600 s |
| JSON and YAML exports, each | 47 to 48 MB | about 80 MB | about 125 MB |
| Evidence DB | 77 MB | about 130 MB | about 200 MB |
| Job directory | 181 MB | about 300 MB | about 470 MB |

The evidence copy doubles the job-directory figure, so a run needs up to about 1 GB. The existing ≥ 3 GiB pre-flight check (`disk_free`) covers that with margin, so no new threshold was added.

The report stage alone stays well under 90 minutes unless `research_result` is about 30× the recorded size. Combined totals:

| Calls and time per call | Report scaling | Total |
| --- | --- | --- |
| 33 calls × 92 s, plus about 137 s before the report | 3× to 6× | about 4,100 to 4,700 s (68 to 78 min) |
| 33 calls × 120 s | 6× | about 5,600 s |

The second case is over the 5,400 s limit. The report runs after every model call has been spent, so a timeout there wastes the whole paid budget. If the owner wants more margin, the lever is a lower `--cap` or a smaller report. The deadline cannot go above 90 minutes.

**Tokens and cost.** There is no cost or spend guard in the code. The bound is derived from tokens:

- Output is capped in code at 33 × 32768 = 1,081,344 tokens. Historically the average was about 4.7k output tokens per call, which suggests about 155k in practice.
- Input has no code cap. The recorded run sent 5.76 MB of input, with a 540 KB maximum per call. **Assumption:** about 3.5 bytes per token. That gives about 1.6M input tokens typical and about 5.3M worst case (33 × 160k, the kit default).
- Spend ceiling = input bound × input price + output bound × output price. You supply the prices; the kit does not know DeepSeek pricing. If the computed bound exceeds `--max-spend`, the kit refuses.

## Stop conditions

The run, or the kit, stops at any of these:

- any failed pre-flight check
- a mismatch in the effective settings
- an infeasible budget plan
- the 33rd call reservation
- any provider, validation, deadline or cancellation failure in the job
- the job reaching a terminal state
- the kit's observation limit (deadline + 600 s)

There is no automatic resubmission. Whatever the outcome, the approval record is consumed.

## Evidence to inspect

Location: `.novelty-harness/alpha-evidence/<YYYYMMDD>/live-smoke-NN/`

- `preflight.json`
- `live-submission-approval.json` (a copy of the approval record)
- `submission-reservation.json`, which holds the approval SHA, HEAD, the ledger count before the run and the effective settings
- `job/`, a full copy of the job directory:
  - `model-attempts.jsonl`: reservations, written before each dispatch
  - `model-results.jsonl`, `model-observations.jsonl` (tokens), `model-diagnostics.jsonl`, `semantic-calls.jsonl`
  - `research-attempts.jsonl` and `research-http-attempts.jsonl`
  - `execution-budget-plans/`
  - `supervision.json`, `status.json` and the worker and supervisor logs
  - `runs/`: the report database and exports
- `summary.json`, which holds:
  - state and error
  - call count
  - tasks
  - observed tokens
  - ledger after the run
  - elapsed time

Compare `summary.tasks` with the recorded run's 25-task sequence and with `reference-workflow-measurements.json` in `fallback-v2/e2e-02`.

## Ledger and authorisation

The cumulative ledger is not a single file. It is the sum of `model-attempts.jsonl` rows across `alpha-private/data/jobs/*`, which is 136 across 26 jobs. The overall cap of 169 is recorded only in evidence and status, in `task4_live_trial_and_service` and in `terminal-reconciliation.json`. Code does not enforce it. The kit enforces it in pre-flight.

The approval in `novcheck-harness-retrial-20261120/live-submission-approval.json` was consumed by job 26. The status file records `new_submissions_authorised: 0`.

A paid run needs a new record that the owner approves. It should be modelled on the 20 November record and contain:

- `status` set to `"EXPLICITLY_APPROVED"`
- `question` and `answer`
- `input_sha256` set to the reference SHA
- `execution_profile` set to the reference profile
- `model` set to `deepseek-v4-pro`
- `maximum_new_calls` set to 33
- `prior_actual_calls` set to 136
- `overall_cap` set to 169
- `maximum_output_tokens_per_call` set to 32768
- `deadline_seconds` set to 5400
- `authorized_submissions` set to 1
- `automatic_resubmission` set to false
- `recorded_at`

After the run, update `private-alpha-status.yaml` with the actual call count and the outcome.


## Spend ceiling and pricing window (added 2026-12-12)

- Prices (owner-supplied, DeepSeek pricing retrieved 2026-12-11 23:00 UTC, deepseek-v4-pro, USD per 1M tokens, off-peak): input cache miss 0.66, output 1.98. Every input token is priced as a cache miss.
- Running stop: every second the kit prices logged usage (`model-observations.jsonl`), prices every reserved-but-unobserved call at worst case (160k input + 32,768 output = about 0.17 USD), and adds one more worst-case call. If that projection passes `--max-spend` (3.00), it records `spend-stop.json` and terminates only this job's processes. A race in which two calls reserve between two 1 s checks is the only way to exceed the ceiling, by at most one worst-case call.
- Pre-flight refuses to start if any minute of the run window (deadline plus 600 s grace) falls in peak pricing: Monday-Friday 01:00-04:00 and 06:00-10:00 UTC.
