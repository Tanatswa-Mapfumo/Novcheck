# ADR-102: Two order-judges' clashing gap and need IDs are kept apart at the join

- Status: **Proposed**. Needs the owner's card. Branch `claude/p7-join-unique-gap-ids` on 70da2b4e (claude/v5-card).
- Date: 26 December 2026
- Follows: ADR-092 (the same class of clash: an identity the model writes, joined across answers).

## Context

The fourth try of run 15 (26 Dec 2026, 20:32:32 to 20:36:53 UTC, Mac main 9e26015, code equal to 70da2b4e) sent 8 judge requests. All 8 answers were accepted at attempt 1. The run then stopped before gates and freeze: `ValueError("Proposed research gap ID conflicts")` in `adjudication/needs.py` `artifact_proposed_needs`, the join of every role case, rebuttal and judge answer's proposed needs and gaps for one target.

Each dispute has two judges, one per argument order. They answer independently and are shown the same ID pattern. On 3 of 4 targets both judges named their first gap `judge-<target>-gap-1`, with different content. The fourth target's second judge happened to write `judge-defense-<target>-1-gap-…`. No per-answer rule can catch this: each answer is valid alone, and neither judge sees the other.

A zero-call replay on 70da2b4e confirms it. Every request is answered with the live answer whose request had the same bytes; all 8 judge requests were byte-equal to the live ones. The replay stops with the same error.

## Decision

In `artifact_proposed_needs`, entries are grouped by ID:

- one distinct content: joined as before, keeping its ID;
- several distinct contents, all from `JUDGE_RUN` artifacts: each distinct entry is kept, with its ID plus `-` plus the first 12 characters of the canonical hash of its own content. The new ID depends on content alone, never on artifact order, so the Phase 7 step, the store's re-derivations and the report all agree;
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

`tests/unit/adjudication/test_join_unique_judge_ids.py` (9 tests) covers:
- two judges clashing on a gap ID and on a need ID;
- order independence;
- equal entries joining as one;
- no clash staying unchanged;
- a clash with a prosecution case, defence case or rebuttal still ending the join;
- one judge repeating an ID;
- a suffixed ID that collides.

## Limits

- A clash between a role case and its own rebuttal, or between the two roles, still ends the run. Tonight's IDs did not clash: the prosecution, defence and defender-rebuttal patterns differ. Nothing in the requests makes them differ, though, so this stays a risk for a fresh run.
- The model's own gap ID stays in the judge run's `research_gap_ids` list. The joined ID differs only for clashing entries.
- `evaluate_gate_a_with_needs` still refuses a proposed need that reuses a deterministic `p7need_` ID with other content. That only happens if a model copies an app-derived ID.
- Both judges of a pair also write the same `finding_id`. Nothing keys on it, as the freeze and report replay confirm.
