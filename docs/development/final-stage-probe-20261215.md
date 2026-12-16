# Final-stage probe (run 12 candidate)

- Status: DRAFT, built and tested with a mock transport only. Never run against the API. Needs the owner's explicit probe permission (a decision card) before any paid use.
- Date: 15 December 2026
- Script: `scripts/final_stage_probe.py`. Tests: `tests/unit/web/test_final_stage_probe.py`.
- No limit changes: the kit's 60-call per-run cap, overall ledger, 32,768 output tokens and off-peak rule are unchanged. The probe has its own, smaller hard limits.

## Purpose

Send run 11's final-stage (Phase 7) first passes, rebuilt from the saved state, under the ADR-065 method set (compact display, p7-batch-*-v3, p7-validators-v2), to check the new prosecution and defence prompts against the live model without a whole run. The answers are judged by the production validators and the ADR-056 guard.

## Modes

1. `--render --out DIR` (free): restores run 11's saved state (`tests/fixtures/run11`), drives the production batch composition with an in-process transport that answers each role's first request with run 11's saved answer restated as v4 and refuses any other request, and writes the exact request bodies and the packet digest. No credential is read; there is no network client. On 15 Dec: packet digest `4b5e4a26…9c01`, prosecution request 246,579 bytes, defence 245,808 bytes, 13 min on the cloud machine.
2. `--i-approve-paid-probe` (paid): every gate below must pass before the credential file is read.

## Gates (all must pass; any failure refuses, nothing sent, no credential read)

- `--probe-permission ID` (same pattern as ADR-062/064) equal to the record's `probe_permission`.
- An approval record with: `status` EXPLICITLY_APPROVED, `kind` final-stage-probe-v1, `owner_card_id` (the owner's decision card, `cmsg_…`), `probe_call_cap` 1..6, `probe_max_spend_usd` positive and at most 0.60, finite positive `price_input_per_mtok` and `price_output_per_mtok`, `model` deepseek-v4-pro, `maximum_output_tokens_per_call` 32768, `method_set` compact-role-display-v1, `packet_digest` equal to the rebuilt packet, `prior_actual_calls` equal to the kit's ledger total, `overall_cap` with prior + cap within it, `automatic_resubmission` false.
- One use: refused if `<jobs>/probe-<ID>/` exists, or any `*/probe-*/probe-approval.json` under the evidence root names the same permission or is the same record (an unreadable one counts as a use).
- `overall_cap` equal to `--overall-cap` (default the kit's 169; the owner-approved ledger ceiling, as for the kit), with prior + cap within it.
- `--deadline-seconds` within the kit's 1800..5400; `--assumed-input-tokens-per-call` at least 180,000 (the spend stop can only be made stricter from the command line).
- The kit's admission check (no fence, lock free, no queued or running job), and the off-peak check with no peak permission over the deadline plus the kit's 600 s grace: a probe never runs in peak hours.
- All gates run once before the lock and again, authoritatively, while holding it; the validated record bytes are the ones copied as the use marker.

## While sending

- The kit's execution lock is held exclusively for the whole probe.
- The whole probe ends at its deadline; each call has a 600 s timeout, and no call starts if it could run past the deadline or into peak hours.
- Before each call: the probe's ledger rows (`<jobs>/probe-<ID>/model-attempts.jsonl`, summed by `live_smoke.ledger_total`) are checked against the call cap and the overall cap, and `live_smoke.running_spend` against the dollar cap with one more worst-case call (assumed 180,000 input tokens, priced as cache misses, plus 32,768 output tokens). A stop writes `spend-stop.json` and sends nothing more. Then a ledger row is written and fsynced before the production wire hook reserves the call.
- Per-call usage goes to `<jobs>/probe-<ID>/model-usage-live.jsonl` as each call finishes.
- Key handling is the kit's: `config_presence` (private regular file) and `read_private_settings(...).api_key`. The key is never printed or written.

## Output

`<evidence>/<day>/probe-NN/`: the approval copy, pre-flight, the exact bodies sent, and `summary.json` (outcomes with status, failure code and guard difference, tokens, spend, ledger before and after, the run's own stop if any).

## If rejected

Delete the script, its tests and this note. Nothing else depends on them.
