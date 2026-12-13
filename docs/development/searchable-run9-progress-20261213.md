# Run 9 preparation: progress and handoff (13 December 2026)

Branch `claude/searchable-run9` (worktree `novcheck-wt-run9`), from `0aa89de` (main `35ced06` + ADR-057 part A). Everything here applies to the reference profile only, is off by default and is versioned. Decision record: ADR-058. Local commits only.

## Part 1: critic v3 and the absence-claim check (done)

- New prompt versions `search-critic-v3` and `search-critic-changed-mcus-v3` (`research/critique.py`) add two design rules: DIRECT_CANONICAL keeps the user's wording, and a declared ambiguity whose readings are all searched is an input limitation. They also add a structured optional `absence_claim` on each issue (`CriticIssueV3`).
- `research/claim_check.py` checks every model MATERIAL issue. A structural claim the plan disproves is kept as `rejected_claim_<id>` (WARNING, text unchanged); everything else stands. Every checked issue is logged to `phase3/critic_claim_checks.jsonl`. `guard_` and `carried_` issues are never touched.
- Retry safety: the decision reads only `category`, `severity`, `mcu_id`, `evidence_family` and `absence_claim`, and the v3 ADR-056 guard pins all five. `query_ids` and prose are never read.
- Wiring: `web/assessment.py` uses v3 only when `reference_profile`. The fixture `tests/fixtures/reference_alpha_transport.py` answers v3.
- Tests: `tests/unit/research/test_critic_claim_check.py` (28).
- Replay: `scripts/replay_critic_claim_checks.py <job_dir>...` rebuilds each critiqued plan from saved answers; the rebuilt final plan matches `search_plan.json` for runs 7 and 8.

| Run | Round | Issue | Category | Result |
|---|---|---|---|---|
| 7 | 0 | crit_001 | QUESTION_TRANSLATION | stands (not checkable: content) |
| 7 | 0 | crit_002 | CONCEPT_COVERAGE | stands (not checkable: content) |
| 8 | 0 | crit_001 | QUESTION_TRANSLATION | stands (not checkable: content) |
| 8 | 0 | crit_002 | CONCEPT_COVERAGE | stands (full-system combination; not structural) |
| 8 | 1 | crit_001 | QUESTION_TRANSLATION | stands (not checkable: content) |
| 8 | 1 | crit_002 | CONCEPT_COVERAGE | stands (term co-occurrence) |
| 8 | 2 | iss_m2_001 | QUESTION_TRANSLATION | stands (user's wording in DIRECT_CANONICAL: v3 rule (i), prompt only) |
| 8 | 2 | iss_m2_002 | CONCEPT_COVERAGE | stands as recorded; **rejected** if stated as v3 READING claim ("sensor powers timer", "sensor triggers timer": present in all 9 branches) |

None of the recorded v2 issues is a FAMILY_OMISSION, so the code alone rejects nothing in runs 7 and 8. Run 8's false round-2 claim becomes rejectable only if the v3 critic states it as asked.

## Part 2: plan only searchable branches

See ADR-058 part 2. Status and tests are added below when committed.

## Part 3

Built by someone else on `claude/unit-round-robin`. Not touched here.
