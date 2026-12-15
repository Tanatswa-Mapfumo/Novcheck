# ADR-064: One live smoke run in DeepSeek peak hours on the owner's recorded permission

- Status: DRAFT, build only, unmerged. Needs owner acceptance and an independent review before any run uses it.
- Date: 15 December 2026
- Scope: `scripts/live_smoke.py` (`off_peak_window` check), `AlphaSettings`, the job's `run-settings.json`. No limit changes (60-call cap, overall cap, 32,768 output tokens, deadline bounds unchanged).

## Context

The kit refuses any run whose window (now + deadline + `SUPERVISOR_GRACE_SECONDS`) touches DeepSeek peak pricing: Monday to Friday 01:00-04:00 and 06:00-10:00 UTC, excluding Chinese public holidays (the kit treats every weekday as peak in those hours, the safe side). Confirmed deepseek-v4-pro prices (official DeepSeek pricing page, stored copy retrieved 2026-12-14T23:00Z), USD per million tokens, input priced as cache miss: off-peak 0.66 input / 1.98 output; peak 1.32 input / 3.96 output.

## Decision

1. **Flag.** `--peak-hours-permission ID` (same pattern as ADR-062: `^[a-z0-9][a-z0-9._-]{2,63}$`). Absent (the default): the off-peak check is unchanged, same message.
2. **Approval record.** Must carry `peak_hours_permission` equal to the flag (both absent or both equal; any mismatch is a problem), and with it finite positive `peak_price_input_per_mtok` and `peak_price_output_per_mtok` (NaN and Infinity are refused by `math.isfinite` in the kit and `allow_inf_nan=False` in `AlphaSettings`). Optional free-text `peak_price_source`.
3. **Off-peak check** (`off_peak_check`, pure, `now` injectable into `preflight`). No peak conflict: PASS as before. Conflict, no permission: FAIL as before. Conflict with a recorded permission: PASS ("peak hours permitted for this one run by ID; peak prices apply") only if `--price-input-per-mtok`/`--price-output-per-mtok` equal the recorded peak prices, else FAIL "peak run must be priced at the recorded peak prices". So the running spend stop (`--max-spend`) is computed at peak prices.
4. **One run only.** Check `peak_permission_unused` fails if the same `peak_hours_permission` is named by any job's `run-settings.json` under the ledger's jobs directory, or by any kit evidence directory's `summary.json`, `submission-reservation.json` (under `effective_settings`) or `live-submission-approval.json`. The last two are written before submission, so a kit stopped before the worker writes `run-settings.json` still uses the id up. An unreadable file counts as a use.
5. **Recording.** The overlay carries `NOVCHECK_ALPHA_PEAK_HOURS_PERMISSION` and `NOVCHECK_ALPHA_PEAK_PRICE_{INPUT,OUTPUT}_PER_MTOK` (the run's price flags); `AlphaSettings` accepts them only all together, only on a marked reference-profile live smoke run. The worker writes them to `run-settings.json` (plus `peak_hours_permission_source`); the kit copies them into `effective_settings` and `summary.json`.
6. **Permission given, window off-peak.** PASS normally; the permission is still recorded and so consumed (the simpler choice: no extra branch).

## Consequences

- A run that starts under the permission before 10:00 UTC and is still running at 10:00 becomes cheaper from then on. Pricing the whole run at peak rates for the spend stop is therefore the safe side: the stop can only fire early, never late.
- If rejected: remove the flag, the three settings fields, the run-settings keys and the check; no other run's artifacts depend on them.
