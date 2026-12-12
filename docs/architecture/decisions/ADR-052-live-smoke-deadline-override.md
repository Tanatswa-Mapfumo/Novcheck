# ADR-052: Bounded deadline override for one live smoke run

- Status: DRAFT. Needs owner acceptance and an independent review before anyone relies on it beyond the single approved run.
- Date: 12 December 2026
- Scope: Server-only `AlphaSettings` (`src/novelty_harness/web/config.py`) and the startup check in the web entry point. No scientific, verdict, evidence, schema, prompt or report change.

## Context

The owner approved one live run of the recorded reference idea. The run has at most 33 model calls and a 90-minute limit that applies to this run only. The `AlphaSettings.deadline_seconds` setting was capped at 1800 s. A previous live job averaged about 92 s per sequential model call. In the reference batch profile, all calls are sequential except the single rebuttal pair, so 25 to 33 calls plus about 750 s of measured local work need roughly 50 to 76 minutes. That cannot fit in 1800 s.

## Decision

- The default stays 1800 s, and ordinary configurations are still rejected above 1800 s.
- A deadline above 1800 s, up to 5400 s, is accepted only when all three of these hold:
  - `live_smoke_run=true`,
  - `execution_profile=private-alpha-reference-batch-v1`,
  - `max_model_calls <= 33`.

  A model validator in `AlphaSettings` enforces this.
- The browser service (`python -m novelty_harness.web`) refuses to start with any configuration marked `live_smoke_run`. Only `scripts/live_smoke.py` uses such a configuration. The kit writes it as a derived private file and leaves `alpha.env` unchanged.
- Three existing enforcement points pick up the same value. No new timer is added:
  - the supervisor timeout (`web/launch.py:82` into `macos_supervision.py:158,191`),
  - the in-process `asyncio.timeout` (`web/assessment.py:561`),
  - the research elapsed limit (`web/assessment.py:689`).

## Consequences

- One extra Boolean server setting. It is not persisted in any scientific artifact.
- If this ADR is rejected, revert `config.py` and `__main__.py`. Running with the 1800 s deadline would then most likely time out before Phase 8.
- If this ADR is accepted, the 90-minute ceiling still needs a fresh owner approval for each run, recorded in the approval record that `scripts/live_smoke.py` checks.


## Review (2026-12-12)

Independent review: CONFORMING WITH FINDINGS, no blockers. Addressed before use: validation errors no longer echo input values (secret prefixes), plain configs cannot be smoke runs, quote stripping requires a matching pair. Overlay design keeps credentials only in the owner file. Owner approval for one run: 2026-12-12T20:39:59Z decision card. Formal acceptance of this ADR beyond the single smoke run remains open.
