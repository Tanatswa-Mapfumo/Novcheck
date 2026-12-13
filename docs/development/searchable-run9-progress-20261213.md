# Run 9 preparation: progress and handoff (13 December 2026)

Branch `claude/searchable-run9` (worktree `novcheck-wt-run9`), from `0aa89de` (main `35ced06` + ADR-057 part A). Everything here applies to the reference profile only, is off by default and is versioned. Decision record: ADR-058 (`docs/architecture/decisions/ADR-058-searchable-planning-and-critic-v3.md`). Local commits only.

## Part 1: critic v3 and the unsearchable-scope set-aside (done)

- New prompt versions `search-critic-v3` and `search-critic-changed-mcus-v3` (`research/critique.py`) add two design rules: (i) DIRECT_CANONICAL keeps the user's wording, and (ii) a declared ambiguity whose readings are all searched is an input limitation. They also say families absent from the applicability block have no provider, and reserve the ID prefixes `guard_`, `carried_` and `unsearchable_`. v3 answers the v2 proposal schema.
- `research/scope_set_aside.py`: a model MATERIAL issue that names `evidence_family`, whose scope (`(mcu, family)`, or every plausible `(m, family)` without an MCU) is non-empty and wholly unsearchable, is recorded unchanged as `unsearchable_<id>` with severity WARNING and logged to `phase3/critic_set_asides.jsonl`. Everything else stands. `guard_` and `carried_` issues are never touched.
- Retry safety: the rule reads only `severity`, `mcu_id` and `evidence_family`, which the unchanged ADR-056 guard `_keep_findings` already pins. The review ID is computed exactly as in v2.
- Wiring: `web/assessment.py` uses v3 only when `reference_profile`. The fixture `tests/fixtures/reference_alpha_transport.py` answers v3.
- Tests: `tests/unit/research/test_critic_set_aside.py`, plus the critic and `prepare` tests in `test_searchable_scope.py`.

### History: the general claim check (removed)

Part 1 and review round 1 built a structured `absence_claim` check (EVIDENCE_FAMILY, BRANCH, UNIT, QUERY_FAMILY, READING). The re-review found READING ignored query syntax (excluded phrases, `NOT`, split quotes, hyphenated words) and QUERY_FAMILY trusted the strategist's unverified `query_family` label. The owner then left the whole general check out of run 9. It is kept unmerged on `claude/critic-claim-check-later` (`5793f1f`), with its tests and the offline replay of runs 7 and 8 (`scripts/replay_critic_claim_checks.py`). Run 8's false round-2 claim is therefore not rejected by code; only v3 rules (i) and (ii) address it. Review findings 3-4 survive in part 2 (`search_scope.json`, the coverage-floor derivation).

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
