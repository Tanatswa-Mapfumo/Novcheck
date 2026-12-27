# ADR-109: live smoke call cap 100 for runs sized above 75 calls

Status: Proposed (27 Dec 2026, cloud; rebuilt 28 Dec 2026 as one commit on main bdb56f8, branch `claude/v10-call-cap-100-main`, replacing `claude/v9-call-cap-100` and `claude/v10-call-cap-100` 1480c82d). NEEDS TANATSWA'S CARD: it raises a limit. It is merged only after a run card approves a run sized above 75 calls. ADR-106 (75) is Accepted on main.

Context: two planned runs need more than ADR-106's 75 calls. `next-card/later/FRESH-RUN-COST.md` sizes a 36-document run with 3 sources per part at 70 calls expected, 88 with retries and 98 at worst, because Phase 6 makes two calls per comparison. The cloud's sizing of the owner's own longer idea (in `next-card/later/`), at one source per part and about 12 targets, is 78 calls expected and 98 with retries, because above 8 targets Phase 7 runs in groups. ADR-106's 75 would stop either run before Phase 7 ends. Both sizings predate ADR-114 (fewer parts) and are to be re-sized from the paid decomposition test's counts.

Decision: `HARD_CALL_CAP` (scripts/live_smoke.py) and `LIVE_SMOKE_MAX_MODEL_CALLS` (web/config.py) go from 75 to 100, and the deadline check's message says "capped at 100 model calls" (ADR-106's wording "capped at 75" describes the limit before this ADR). Everything else is as in ADR-106:
- above 60 calls only on a marked reference-profile live smoke run;
- ordinary runs keep 60;
- `--cap` still defaults to 60, so a larger cap must be named and covered by the approval record.

The spend stop, the 5400 s deadline, the overall ledger cap, the ADR-068 assumed-input check and the ADR-113 finish check (which refuses right after decomposition when the cap cannot reach the freeze) are unchanged. The cap a run may use is still the one its approval record names.

Tests (`tests/unit/web/test_live_smoke_kit.py`):
- 100 is accepted and 101 refused;
- overlays at 75 and 100 reach the settings;
- above 60 only on a marked reference run;
- the default `--cap` stays 60;
- the kit cap and the settings cap are equal.
