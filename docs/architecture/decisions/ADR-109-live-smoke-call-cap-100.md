# ADR-109: live smoke call cap 100 for a 3-sources-per-part run

Status: Proposed (27 Dec 2026, cloud). NEEDS TANATSWA'S CARD: it raises a limit, and it is merged only if the run card picks 3 sources per part. Built on claude/v9-run-cap-plus a01fd261 (ADR-106).

Context: `next-card/later/FRESH-RUN-COST.md` sizes a 36-document run with 3 sources per part at 70 calls expected, 88 with retries and 98 at worst, because Phase 6 makes two calls per comparison. ADR-106's 75 would stop such a run before Phase 7 ends.

Decision: `HARD_CALL_CAP` (scripts/live_smoke.py) and `LIVE_SMOKE_MAX_MODEL_CALLS` (web/config.py) go from 75 to 100, and the deadline check's message says "capped at 100 model calls". Everything else is as in ADR-106:
- above 60 calls only on a marked reference-profile live smoke run;
- ordinary runs keep 60;
- `--cap` still defaults to 60, so a larger cap must be named and covered by the approval record.

The spend stop, the 5400 s deadline, the overall ledger cap and the ADR-068 assumed-input check (400,000 at 3 sources) are unchanged.

Tests (`tests/unit/web/test_live_smoke_kit.py`):
- 100 is accepted and 101 refused;
- overlays at 75 and 100 reach the settings;
- above 60 only on a marked reference run;
- the default `--cap` stays 60;
- the kit cap and the settings cap are equal.
