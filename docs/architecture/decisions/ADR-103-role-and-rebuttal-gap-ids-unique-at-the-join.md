# ADR-103: Role and rebuttal gap and need IDs kept apart at the join

Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec (v7-role-label-clash 60cd8ae9): CONFORMING WITH FINDINGS (22 passed). Nothing dropped; researched role gaps keep their IDs. Minor: output_rules.py:67-69 'is rejected' now stale; no store round-trip test. Earlier status: Status: Proposed (27 Dec 2026, cloud). Owner decision: this widens what the join accepts.

## Context

ADR-102 made `artifact_proposed_needs` keep a clash between two JUDGE_RUN answers: each distinct entry gets its ID plus "-" and the first 12 hex characters of its content hash, ordered by that new ID. A clash that involves a prosecution case, a defence case or a rebuttal still ends the join with "Proposed research gap ID conflicts" or "Proposed input need ID conflicts", and with that the run.

ADR-102's Limits say why that is still a risk. The roles and the rebuttals choose their own gap and need IDs. Run 15's patterns happened to differ, but nothing in the requests makes them differ. Two roles, or a role and its own rebuttal, can give one ID to different content. The same is true of a role and a judge that copies the role's ID. No retry can catch this: each answer is valid on its own, and the clash shows only when the answers are joined after the judges.

## Decision

Apply ADR-102's rule to every clash, whatever kind of answer the entries come from.

- Equal entries still join as one and keep their ID.
- Distinct entries under one ID are each kept under the ID plus a 12-character content hash, ordered by that new ID.
- Except: when exactly one of the distinct entries comes from a prosecution or defence case, that entry keeps the bare ID and only the others are suffixed. The research loop before the judges joins the role cases alone, and may already have dispatched and recorded that role's gap under its bare ID. Keeping it means a later rebuttal or judge that reuses the ID cannot detach the recorded research from its gap, or send the same gap a second time under a new ID (independent review, 27 Dec). When two role cases clash, both are suffixed, in the early join and the later one alike, so their IDs also stay the same.
- A suffixed ID that is itself already taken still ends the join, with the same message as before.

No request byte, validator, guard, limit or store schema changes. The model's own ID stays in its answer's `research_gap_ids` and `input_need_ids` lists, as with ADR-102.

## Effect on caution

Nothing can come out less cautious. Before this change, such a clash ended the run with no report. Now both entries are kept, so the run has at least as many input needs and research gaps as either answer gave. More input needs keep Gate A and Gate D more cautious, never less. No verdict, gate state or retry is decided by a gap's or need's ID.

## Alternatives

- A per-answer ID rule with a retry. Rejected: the clash is between answers, so no single answer breaks a rule. It would also refuse answers that are valid today.
- App-derived IDs for every proposed gap and need. This changes stored identities and request wording, and is larger. Left for later.

## Tests

`tests/unit/adjudication/test_join_unique_judge_ids.py`: a role or a rebuttal clashing with a judge keeps both entries (gap and need), for each kind. Two roles, or a role and a rebuttal, clashing keep both, with the same result in either artifact order. A judge equal to a role entry, plus a different judge, keeps two entries. The ADR-102 tests are unchanged: equal entries join, no clash is unchanged, and a taken suffixed ID ends the join.

## Limits

- `evaluate_gate_a_with_needs` still refuses a proposed need that reuses an app-derived `p7need_` ID with other content.
- Each distinct entry is a separate research request within the existing research budget, so a clash can use one more slot of that budget than its answers' bare IDs would suggest. The budget itself is unchanged, and a request past it is refused as before.
- A rebuttal or judge entry that clashes with a role's gap gets a new ID after the role's gap was already researched, so it is researched after the judges, if the budget allows, like any new gap.

## Independent review (27 Dec, cloud)

The first version suffixed every clashing entry. The review found that a role's gap researched before the judges under its bare ID would later be renamed by a clash, detaching its research record and dispatching it a second time. Fixed by the exception above, with tests (a single role entry keeps the ID the earlier join gave it; two clashing roles get the same IDs before and after a rebuttal). The "Effect on caution" claim was confirmed.
