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

The recorded v2 issues carry no claims, so the code rejects nothing in runs 7 and 8. Run 8's false round-2 claim becomes rejectable only if the v3 critic files it as a RELATIONSHIP_GAP with a READING claim; filed as CONCEPT_COVERAGE, the claim does not fit and the issue stands.

### Review fixes (independent review: conforming with findings)

1. (high) Each claim kind is now bound to its category: BRANCH, EVIDENCE_FAMILY and UNIT on FAMILY_OMISSION; QUERY_FAMILY on QUERY_FAMILY_GAP; READING on RELATIONSHIP_GAP only. READING terms need at least 2 words, and a reading is judged over every searchable branch of the unit. A claim that does not fit is not checked and its issue stands, with no retry.
2. (medium) The fallback from a FAMILY_OMISSION scope is gone: without an explicit claim, the issue stands.
3. (low) The v3 review ID hashes the claim-check rows, and each row carries the stated claim and the review ID. `prepare` writes `phase3/search_scope.json` with policy `searchable-branches-v1`.
4. (low) The searchable set is derived from coverage's `min_configured_providers` floor (`coverage.searchable_families`). A test pins the floors at 1 and checks that a raised floor moves both together.
5. New tests: wrong-kind claims, a one-word term, a partial reading, no fallback, and a mixed scope (unsearchable branches set aside plus one unmet searchable branch, so the claim stands).

## Part 2: plan only searchable branches (done)

- `research-plan-v2` (`research/models.py`) adds `searchable_families` and `unsearchable_branches`. Both are derived by `searchable_scope()` from the applicability matrix and the registry's searchable families, validated (not chosen) and bound into the plan hash. A v1 plan serializes exactly as before (test).
- `Phase3ResearchComponents(search_scope="searchable-branches-v1")` takes the set from `coverage.searchable_families(executor.registry, executor.policy)`: providers that meet the coverage floor, in the registry Phase 4 also uses (`application/research.py`). `web/assessment.py` selects it only for the reference profile; the default is `all-families-v1`.
- New prompt versions `search-strategist-mcu-batch-v2` and `search-reviser-mcu-slice-v2` see only searchable rows. The critic (v2 plan) sees only searchable rows; the guards and `validate_strategy` skip unsearchable branches; queries or omissions there are rejected (`RESEARCH_UNSEARCHABLE_BRANCH` note).
- Existing reporting path verified end to end in `test_unsearchable_branches_reach_coverage_gates_and_the_reader`. `evaluate_coverage` gives BLOCKED_NO_PROVIDER (`research/coverage.py:117`). Gate B adds `provider_or_access_blocked` (`adjudication/gates.py:302-309`). The reader shows "No search provider for 8 kinds of source" (`reporting/reader.py:641-650`).
- Tests: `tests/unit/research/test_searchable_scope.py`.
- Owner decision needed: narrowing the branch guard and diversity rule to searchable branches (ADR-058).

## Part 4: does anything after Phase 5 read non-scholarly queries or assume nine families?

Answer: nothing on the reference worker path breaks. There is one latent hard failure on a path the reference worker does not wire.

- **Latent:** `application/phase7_research.py:119-129` (`Phase7ReviewedResearchAdapter.execute`) filters `plan.intents` by the gap request's `evidence_families`. It raises `Phase7AuthorityError("Reviewed Phase 3 plan lacks a query for the requested gap")` when none match. With a v2 plan, a gap request that names only non-scholarly families (e.g. PATENT) would fail the Phase 7 run (`dispatch_research_gap`, l.354-379, called from `application/phase7.py:339,508`). The reference worker builds `Phase7Ports` without `research_escalation` (`web/assessment.py`, `Phase7Ports(...)`), so `dispatch_research_gap` is never reached there today. Fixing it would touch the Phase 7 authority path, so it is left to the owner. Options: reject or defer such a gap as "no provider", or return a no-op limitation outcome.
- Safe, from plan family assessments rather than intents: `adjudication/gates.py:325-385` requires all nine families per MCU in `plan.family_assessments`, which v2 keeps. Its per-branch `planned_query_families` match only matters for STRONG_POSITIVE_COVERAGE, which a BLOCKED_NO_PROVIDER cell already rules out (l.302-309).
- Safe: `research/coverage.py:114-125` checks providers before diversity; `research/adaptive/pipeline.py:175-177,508,552` builds actions only from intents; `reporting/reader.py:641-657` counts blocked families and cells, not queries; `reporting/uncertainty.py:197-225` treats query history and cells generically; `application/research.py` legacy `SearchPlan` copies intents as they are; `application/vertical_slice.py:1110-1115` only checks that query IDs are known. The Phase 5/6 evidence modules never read `plan.intents` or query families. No `len(EvidenceFamily)`, hard-coded 9 or division by a query count was found.
- Existing wording quirk (unchanged): `reader.py:652-657` calls DEGRADED/PROVIDER_FAILURE/BLOCKED_PLAN_DEFECT cells "searches".

## Part 3

Built by someone else on `claude/unit-round-robin`. Not touched here.
