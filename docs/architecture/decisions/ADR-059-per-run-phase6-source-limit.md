# ADR-059: Per-run Phase 6 source limit (tightening only)

- Status: DRAFT. Needs owner acceptance and an independent review before anyone relies on it beyond the single approved run (run 9).
- Date: 13 December 2026
- Scope: server-only `AlphaSettings`, the live smoke kit (`scripts/live_smoke.py`), the reference-profile composition in `web/assessment.py`, and an optional reader-report sentence. No contract, schema, prompt, golden file or legacy-path change.

## Context

Phase 6 compares at most `max_sources_per_mcu` candidate sources per unit (default 3, `phase6_pipeline.py`). Run 9 is to compare one source per unit to bound verification work. The reference profile's default must stay 3 for every other run.

## Decision

- New optional setting `AlphaSettings.phase6_max_sources_per_mcu` (`NOVCHECK_ALPHA_PHASE6_MAX_SOURCES_PER_MCU`). Absent means the unchanged default of 3.
- It may only **tighten**: allowed values are 1..3. Values above 3 or below 1 are rejected by the settings validator and by the kit.
- It is accepted only when `live_smoke_run=true` and `execution_profile=private-alpha-reference-batch-v1`. The legacy profile and the browser service can never set it.
- The kit carries it: `--phase6-max-sources-per-mcu N` writes it into the derived overlay (an overlay-permitted field). The approval record must name the same value as `"phase6_max_sources_per_mcu": N`; a record without the key cannot run with a limit, and a record with the key cannot run without the same flag.
- Recorded: the job writes `run-settings.json` (only when set), the kit's reservation `effective_settings` and `summary.json` carry `phase6_max_sources_per_mcu`, and the Phase 6 ledger snapshot already records `max_sources_per_mcu`.
- Stated: the reader report (`summary.md`, reference profile only) adds under "What was not checked": "One source per unit was compared (a per-run limit; the default is 3)." When the setting is absent the reader bytes are unchanged; the full report (`report.md/json/yaml`) is untouched.
- No other limit changes (documents 12, provider calls 24, model-call caps).

## Consequences

- With the setting absent, behaviour and artifacts are byte-identical to before.
- A one-source run classifies each unit against fewer sources; remaining eligible sources are recorded as unassessed (F04), so coverage is never implied.
- If rejected, remove the field, the kit flag and the reader sentence; no stored artifact depends on them.
