# ADR-109: live smoke call cap 100 for runs sized above 75 calls

Status: Proposed (27 Dec 2026, cloud; rebuilt 28 Dec 2026 on main bdb56f8 as `claude/v10-call-cap-100-main` aeed1494; brought onto d6d6f61c on 1 Jan 2027 as `claude/v11-call-cap-100`, the same change by `cherry-pick -x` plus this refreshed text). NEEDS TANATSWA'S CARD: it raises a limit. It is merged only after a run card approves a run sized above 75 calls. ADR-106 (75) is Accepted on main.

Context (refreshed 1 Jan 2027, from `next-card/later/RULE-TEST-RUN-SIZING.md`, measured call times of runs 13, 15 and 18 and the five samples of 29 Dec). The run that needs more than 75 calls is the first real test of the element rule (ADR-144): one typed run with 3 sources a part, because only 3 sources can meet the rule's floor and test "not found in the compared sources". At 36 documents and 6 parts it is sized at 70 calls expected, 88 with retries, 98 at worst and 123 at worst with retries (Phase 6 makes two calls a comparison). At 75 the cap ends a run with retries before the judges. With 1 source a part the same run is 46, 58, 66 and 83 calls and fits 75 up to the worst case; ADR-109 is not needed for it. The earlier sizing of the owner's own longer idea is superseded by the typed decomposition (ADR-140), which keeps at most 8 top-level parts.

Decision: `HARD_CALL_CAP` (scripts/live_smoke.py) and `LIVE_SMOKE_MAX_MODEL_CALLS` (web/config.py) go from 75 to 100, and the deadline check's message says "capped at 100 model calls" (ADR-106's wording "capped at 75" describes the limit before this ADR). Everything else is as in ADR-106:
- above 60 calls only on a marked reference-profile live smoke run;
- ordinary runs keep 60;
- `--cap` still defaults to 60, so a larger cap must be named and covered by the approval record;
- a probe's full-run cap (`--probe-full-run-cap`) is checked by the same bound, so it may now also name up to 100, matching `LIVE_SMOKE_MAX_PROBE_FULL_RUN_CALLS` (100) in web/config.py, which was already 100.

The spend stop, the 5400 s deadline, the overall ledger cap, the ADR-068 assumed-input check and the ADR-113 finish check (which refuses right after decomposition when the cap cannot reach the freeze) are unchanged. The cap a run may use is still the one its approval record names.

What a run card at a cap above 75 must also name (none of these is changed here). The approval record itself is checked by the kit for the cap (`maximum_new_calls`), the overall cap and the deadline. The spend ceiling and the assumed input are flags on the command line only, never compared with the record, so the card's figures reach the run only as typed in the command:
- the spend ceiling (`--max-spend`): the kit's stop trips at about the ceiling minus two worst-case calls (0.66 USD at an assumed input of 400,000 tokens), so about 4.00 USD covers the expected run with retries (2.52) and about 6.60 covers the worst case (6.08). These are off-peak figures; at peak prices every dollar figure doubles;
- `--assumed-input-tokens-per-call` 400,000 for 3 sources (the ADR-068 check);
- `--overall-cap` at least the ledger's used calls plus the run's cap (the kit refuses a start when fewer remain);
- the deadline: 5400 s is already the kit's maximum. The expected run with retries takes about 52 minutes; a run near the worst case (about 104 minutes) is ended by the deadline, not by the cap. That ends the run in Phase 7 with Phases 1 to 6 committed.

Tests (`tests/unit/web/test_live_smoke_kit.py`):
- 100 is accepted and 101 refused;
- overlays at 75 and 100 reach the settings;
- above 60 only on a marked reference run;
- the default `--cap` stays 60;
- the kit cap and the settings cap are equal;
- a probe's full-run cap (ADR-113 amendment) at 100 is accepted and 101 refused (`tests/unit/web/test_finish_check_kit.py`).
