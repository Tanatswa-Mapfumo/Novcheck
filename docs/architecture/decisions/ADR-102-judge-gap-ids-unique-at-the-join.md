# ADR-102: Two order-judges' clashing gap and need IDs are kept apart at the join

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm8UPkDeJ67Sn3nayJzkWrnf answered 2026-12-27T01:10:35Z (answer message cmsg_013vPvbKqECnSwXDG4Wp1FhmD8vR1q7CURYoaxCsEMcqho; "Done, finish it from saved answers": after the Mac's review, when two judges give different follow-up searches the same label, both are kept; the 12 saved answers are reused, no call is made, and the spend limit is one cent). Merged into main at 98288ff (claude/v6-card 6939cb52). Independent Mac review 27 Dec of 70da2b4e..6939cb52: CONFORMING WITH FINDINGS (minor: groups are output in the order their original keys were first seen, so order across different keys still follows artifact order and phase7.py:283 may dispatch a different first gap when the dispatch limit is 1; this predates the change, but the claim that the first dispatched gap does not depend on which judge was loaded first holds only within a clashing group. Open as the ADR says: no end-to-end store test with suffixed IDs). 61 passed.
- Date: 26 December 2026
- Follows: ADR-092 (the same class of clash: an identity the model writes, joined across answers).

## Context

The fourth try of run 15 (26 Dec 2026, 20:32:32 to 20:36:53 UTC, Mac main 9e26015, code equal to 70da2b4e) sent 8 judge requests. All 8 answers were accepted at attempt 1. The run then stopped before gates and freeze: `ValueError("Proposed research gap ID conflicts")` in `adjudication/needs.py` `artifact_proposed_needs`, the join of every role case, rebuttal and judge answer's proposed needs and gaps for one target.

Each dispute has two judges, one per argument order. They answer independently and are shown the same ID pattern. On 3 of 4 targets both judges named their first gap `judge-<target>-gap-1`, with different content. The fourth target's second judge happened to write `judge-defense-<target>-1-gap-…`. No per-answer rule can catch this: each answer is valid alone, and neither judge sees the other.

A zero-call replay on 70da2b4e confirms it. Every request is answered with the live answer whose request had the same bytes; all 8 judge requests were byte-equal to the live ones. The replay stops with the same error.

## Decision

In `artifact_proposed_needs`, entries are grouped by ID:

- one distinct content: joined as before, keeping its ID;
- several distinct contents, all from `JUDGE_RUN` artifacts: each distinct entry is kept, with its ID plus `-` plus the first 12 characters of the canonical hash of its own content, and these entries are listed in order of their new IDs. Neither the IDs nor their order depend on artifact order, so the Phase 7 step, the store's re-derivations and the report all agree, and which gap is dispatched first does not depend on which judge was loaded first;
- several distinct contents where any is from a role case or a rebuttal: the join still ends with the same error as before;
- a new ID that equals any proposed ID ends the join.

The same rule applies to input needs (`Proposed input need ID conflicts`).

No prompt, request byte, validator, guard, limit or stored answer changes. A carry-on of the fourth try therefore reuses all 8 judge answers at 0 calls. A run without such a clash gets the same IDs and the same frozen store as before.

## Why not the alternatives

- A per-answer check plus retry cannot see the other judge's answer, and it would refuse 7 saved answers.
- App-assigned gap IDs in the request would change request bytes, which loses the saved answers.
- Merging the two gaps into one would drop one judge's content or invent a combined text.

## Effect on tonight's answers

The zero-call replay on this branch passes the join, gates A to D and freeze. The whole report step result is recorded in `/mnt/project-files/run15-report/replay/`.

## Tests

`tests/unit/adjudication/test_join_unique_judge_ids.py` (11 tests) covers:
- two judges clashing on a gap ID and on a need ID;
- order independence;
- equal entries joining as one;
- no clash staying unchanged;
- a clash with a prosecution case, defence case or rebuttal still ending the join;
- one judge repeating an ID;
- a suffixed ID that collides;
- equal judge and role entries joining as one;
- a judge entry equal to a role entry plus a different second judge entry still ending the join.

## Limits

- A clash between a role case and its own rebuttal, or between the two roles, still ends the run. Tonight's IDs did not clash: the prosecution, defence and defender-rebuttal patterns differ. Nothing in the requests makes them differ, though, so this stays a risk for a fresh run.
- The model's own gap ID stays in the judge run's `research_gap_ids` list. The joined ID differs only for clashing entries.
- `evaluate_gate_a_with_needs` still refuses a proposed need that reuses a deterministic `p7need_` ID with other content. That only happens if a model copies an app-derived ID.
- Both judges of a pair also write the same `finding_id`. Nothing keys on it, as the freeze and report replay confirm.

## Independent review (26 Dec, cloud)

CONFORMING WITH FINDINGS. All 9 call sites (`application/phase7.py` 3, `evidence/graph/phase7_store.py` 6) recompute the join from the same stored judge documents, so they get the same IDs. Stored RESEARCH_GAP, INPUT_NEED and disposition artifacts carry the suffixed IDs, and the frozen and report checks read those artifacts. Nothing compares them with a judge run's own `research_gap_ids`, which are checked against the judge's own content before the join.

Findings, fixed on `claude/v6-card`:
- Under a clash, the entries' order followed artifact order. With a research dispatch limit of 1, that order decided which judge's gap was accepted first. The entries are now sorted by their new IDs.
- Missing tests for equal judge and role entries, and for a judge equal to a role entry beside a different judge. Both added.

Open: no end-to-end store test with suffixed IDs. The zero-call replay of the fourth try's real answers covers this path through the freeze and the report.
