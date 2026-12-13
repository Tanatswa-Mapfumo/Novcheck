# ADR-058: Critic v3 with a deterministic claim check, and plan only searchable branches

- Status: DRAFT (independent review: conforming with findings; findings 1-5 addressed 13 Dec 2026). Needs owner acceptance and an independent review before a paid run uses it. Part 2 narrows two existing checks to searchable branches; the owner must confirm that (see "Owner decisions").
- Date: 13 December 2026
- Scope: execution profile `private-alpha-reference-batch-v1` only. Every other profile keeps byte-identical requests, plans and reviews (tests). No limit changes (`max_documents`, `max_provider_calls`, `max_model_calls`, call caps).
- Inputs: `docs/development/plan-only-searchable-design-20261213.md` (branch `claude/plan-searchable-design`), `docs/development/searchable-relationship-units-20261213.md` (branch `claude/searchable-relationship-units`), live runs 7 (`c484fb98`) and 8 (`2510f4fe`). Amends ADR-054, ADR-055, ADR-056 (critic guard) and builds on ADR-057 part A.

## Part 1: critic v3 and the absence-claim check (built)

### Prompts

`search-critic-v3` and `search-critic-changed-mcus-v3` are the v2 prompts plus one fixed block:

- DIRECT_CANONICAL queries keep the user's own wording by design; using the user's terms there is not MATERIAL.
- An ambiguity the idea's unknowns declare is an input limitation, not a plan defect; if every stated reading is searched it is not MATERIAL.
- Evidence families absent from the applicability block have no provider (part 2) and are not plan defects.
- A MATERIAL issue that claims something is absent states it in a structured `absence_claim`. Each kind belongs to one category: EVIDENCE_FAMILY, BRANCH and UNIT go on FAMILY_OMISSION; QUERY_FAMILY goes on QUERY_FAMILY_GAP; READING goes on RELATIONSHIP_GAP, with terms of at least two words. IDs may not start with `guard_`, `carried_` or `rejected_claim_`.

The v3 issue schema is `CriticIssueV3` = `SearchPlanIssue` + optional `absence_claim {kind, query_family, reading_terms}`. Its scope is the issue's own `mcu_id` and `evidence_family`. Kinds: EVIDENCE_FAMILY, BRANCH, UNIT, QUERY_FAMILY, READING. The review record keeps plain `SearchPlanIssue`s; the claim goes to the log.

### Claim check (`research/claim_check.py`, policy `critic-claim-check-v1`)

- Applies to model MATERIAL issues only. `guard_` and `carried_` issues, and WARNING/INFO issues, are never touched.
- **Identification: only an explicit, fitting `absence_claim`, never prose and never a fallback** (review findings 1 and 2). An issue without a claim stands, including a FAMILY_OMISSION issue with a scope; there is no inference from category or scope. A claim is checked only if it fits:

  | Kind | Issue category | Scope (the issue's own fields) |
  |---|---|---|
  | EVIDENCE_FAMILY | FAMILY_OMISSION | `evidence_family` (`mcu_id` optional) |
  | BRANCH | FAMILY_OMISSION | `mcu_id` + `evidence_family` |
  | UNIT | FAMILY_OMISSION | `mcu_id`, no `evidence_family` |
  | QUERY_FAMILY | QUERY_FAMILY_GAP | `mcu_id` + `query_family` (`evidence_family` optional) |
  | READING | RELATIONSHIP_GAP | `mcu_id`, no `evidence_family`; every term ≥ 2 words |

  A claim that does not fit is recorded as stated in the log row (NOT_CHECKABLE, "does not fit"), and its issue stands as MATERIAL. It does not trigger a retry.
- **Why READING is RELATIONSHIP_GAP only.** A reading claim says that a reading of the MCU's relationship is searched by no query. That is the declared-ambiguity case. CONCEPT_COVERAGE, TERMINOLOGY_GAP and OVERRELIANCE issues also cover "a term is missing from *some* queries" (run 8's "fixed timer" issue). A phrase-presence check cannot judge that, so those categories are left to the critic. One-word terms ("temperature") are too generic to stand for a reading.
- **Verification semantics, against the critiqued plan.** Scope is the named branch, or every plausible branch of the family or unit.
  - BRANCH, EVIDENCE_FAMILY and UNIT are disproved when every branch in scope has at least one intent.
  - QUERY_FAMILY is disproved when every branch in scope has an intent of that query family. An omission does not count, because the critic may dispute it.
  - READING is disproved only when **every searchable plausible branch of the unit** has, for **each** term, at least one query whose words contain the term's words contiguously and in order (case-folded, punctuation ignored, no stemming). A reading present in only some branches stands. The check errs toward letting the claim stand.
  - A NOT_APPLICABLE branch in scope leaves the claim standing.
- **Outcome.** If the plan disproves the claim, the issue is kept with its text unchanged as `rejected_claim_<id>` with severity WARNING. Otherwise it stands as MATERIAL.
- **Binding** (review finding 3). In v3 the review ID hashes the plan hash, the issues, the status and the claim-check rows, each row carrying the claim exactly as stated. So the reviewed plan's `review_id` covers every stated claim and its outcome. Rows record that `review_id` after the review is built; the hash takes them without it. The v2 review ID is unchanged.
- **Log.** Every checked MATERIAL issue (REJECTED, STANDS or NOT_CHECKABLE) is logged to `phase3/critic_claim_checks.jsonl` with review round, prompt version, issue ID, recorded ID, claim kind and source, branches checked, unmet branches and evidence query IDs. `Phase3ResearchComponents.prepare` writes the file in its `finally`, so it is also written when the review blocks (test).
- **Order.** Raw answer → ADR-056 guard (`run_step_reask`, on plain JSON) → `_check_proposal` → claim check → `+ carried + guard_` issues → status rule (option 1: MATERIAL decides PASS/REVISE, model BLOCKED kept). A REVISE whose only MATERIAL issues are rejected becomes PASS.
- **A retry cannot exploit the check.** The decision reads only `category`, `severity`, `mcu_id`, `evidence_family` and `absence_claim`, plus the plan, which is the same for every attempt. It never reads `query_ids` or prose, which a retry may change. The v3 ADR-056 guard (`_keep_findings_v3`) pins `absence_claim` as a fifth key of every non-INFO finding, next to the four already pinned. A retry therefore cannot add, drop or change a claim on any first-answer finding, and every first-answer finding gets the same decision in the retry. A claim that does not fit reads as "no claim" to the guard. A retry may therefore drop it, which still leaves the issue standing, but may never complete or change it. Fit is decided from the pinned category and scope plus the claim. The B design was rejected because its decision depended on facts the guard did not pin; this design does not. New note: `CRITIC_RESERVED_ID`, checked by the existing AST classification test.

### Replay of runs 7 and 8 (offline: `scripts/replay_critic_claim_checks.py`)

The script rebuilds each critiqued plan from the saved `plan_research` and `revise_search` answers. The rebuilt final plan equals the persisted `search_plan.json` for both runs.

| Run | Round | Issue | Category | As recorded (v2 fields) | Why |
|---|---|---|---|---|---|
| 7 | 0 | crit_001 | QUESTION_TRANSLATION | NOT_CHECKABLE, stands | content claim (system context missing from comparison queries) |
| 7 | 0 | crit_002 | CONCEPT_COVERAGE | NOT_CHECKABLE, stands | content claim ("fixed timer" dropped from some queries) |
| 8 | 0 | crit_001 | QUESTION_TRANSLATION | NOT_CHECKABLE, stands | content claim (indoor not combined with functional MCUs) |
| 8 | 0 | crit_002 | CONCEPT_COVERAGE | NOT_CHECKABLE, stands | full-system combination; not a family/branch/query-family absence |
| 8 | 1 | crit_001 | QUESTION_TRANSLATION | NOT_CHECKABLE, stands | content claim (system context) |
| 8 | 1 | crit_002 | CONCEPT_COVERAGE | NOT_CHECKABLE, stands | term co-occurrence ("fixed timer" alternatives with "relay controller") |
| 8 | 2 | iss_m2_001 | QUESTION_TRANSLATION | NOT_CHECKABLE, stands | asks to replace the user's wording in DIRECT_CANONICAL: covered by v3 rule (i), not by code |
| 8 | 2 | iss_m2_002 | CONCEPT_COVERAGE | NOT_CHECKABLE, stands | v2 had no structured claim |
| 8 | 2 | iss_m2_002 | hypothetical READING claim ("sensor powers timer", "sensor triggers timer"), filed as CONCEPT_COVERAGE | NOT_CHECKABLE, stands | READING fits only RELATIONSHIP_GAP |
| 8 | 2 | iss_m2_002 | same claim, filed as RELATIONSHIP_GAP | **REJECTED** | all 9 branches of the unit hold both phrases |

The recorded v2 answers carry no claims, so the code rejects nothing from them. With v3, run 8's false round-2 claim is rejectable only if the critic files it as the prompt asks: a RELATIONSHIP_GAP issue with a READING claim. The direct-canonical wording issue (iss_m2_001) and the declared ambiguity depend on the v3 prompt rules. This is a judgment call that the code does not make.

## Part 2: plan only searchable branches (built)

- **Plan contract.** `ResearchPlan.contract_kind = research-plan-v2` adds `searchable_families` and `unsearchable_branches` (`UnsearchableBranch{mcu_id, evidence_family}`). Both are bound into `content_hash`. A v1 plan serializes exactly as before: a wrap serializer omits both fields (test). Validators: v2 ⇔ both fields set (terminal); `unsearchable_branches` must equal `searchable_scope(family_assessments, searchable_families)`, the plausible branches of families not in the searchable set, in matrix order, so it cannot be chosen (terminal); no intent or omission may target an unsearchable branch (`RESEARCH_UNSEARCHABLE_BRANCH`, a fixed ADR-055 note).
- **Where the set comes from.** `Phase3ResearchComponents(search_scope=SEARCH_SCOPE_POLICY)` calls `coverage.searchable_families(executor.registry, executor.policy)`. A family counts as searchable when its distinct registered providers meet the coverage floor's `min_configured_providers`. That is exactly the test `evaluate_coverage` uses for BLOCKED_NO_PROVIDER, so a branch is planned exactly when coverage can search it (review finding 4). Every floor is 1 today; a test pins that and checks that a raised floor moves both together. The registry is the one Phase 4 uses (`web/assessment.py` registers OpenAlex and Crossref, both SCHOLARLY). `prepare` passes the set to `SearchStrategist.build_plan(searchable_families=...)`, checks that the final plan carries it, and writes `phase3/search_scope.json`: policy `searchable-branches-v1`, plan hash, searchable families, unsearchable branches. `web/assessment.py` selects `searchable-branches-v1` only for the reference profile; the default `all-families-v1` changes nothing. The reviser and critic read the scope from the plan itself.
- **Planner.** `search-strategist-mcu-batch-v2` (per-MCU path only; the single-call path refuses a scope). Each batch sees only the searchable families' applicability rows. An MCU with no searchable plausible branch gets no call. The unit check builds a v2 unit plan with the full matrix.
- **Slice reviser.** `search-reviser-mcu-slice-v2`, used when the plan is v2: the slice shows only searchable rows; the re-check keeps the scope. `plausible_mcus` (and so `affected_mcus` and `scoped_recritique`) counts only searchable plausible branches.
- **validate_strategy** applies the unchanged diversity rule to searchable plausible branches and skips unsearchable ones; the plan validator rejects queries for them.
- **Critic.** The `applicability` block and the plan block (and the scoped `plan`) show only searchable rows; `unsearchable_branches` is not shown. The deterministic guards (including "Search this plausible evidence branch") skip unsearchable branches. A v3 absence claim whose whole scope is unsearchable is REJECTED as a recorded limitation (logged with `unsearchable_branches`). Unsearchable branches in a mixed scope are set aside and the rest is checked: one unmet searchable branch keeps the claim standing (test).
- **Reporting is unchanged and verified end to end** (`test_unsearchable_branches_reach_coverage_gates_and_the_reader`). `evaluate_coverage` marks every unsearchable branch BLOCKED_NO_PROVIDER, because the provider floor is checked before query diversity (`coverage.py:117`). Gate B adds `provider_or_access_blocked` (`gates.py:302-309`). The reader prints "No search provider for 8 kinds of source" (`reader.py:641-650`). Phase 4 queues no action for a provider-less family whether or not it has intents (`adaptive/pipeline.py:552-565`).

### Owner decisions

- The guard "Search this plausible evidence branch" and `validate_strategy`'s diversity rule no longer apply to unsearchable branches, and a critic claim about an unsearchable branch is rejected. I hold this is not a loosening: those branches never produced a request, they stay BLOCKED_NO_PROVIDER in the matrix, gates and report, and the plan now must *not* query them. The owner must confirm.
- Rule (ii) (a declared ambiguity whose readings are all searched is not MATERIAL) narrows what the critic may call MATERIAL. It needs the owner's approval, as the option-1 status rule did.

## Part 3: unit round-robin (placeholder)

Being built on `claude/unit-round-robin` by someone else (`unit-round-robin-v1` in `research/adaptive/pipeline.py`); not touched here. It changes no Phase 3 hash, prompt, critic or reviser, so it is independent of parts 1 and 2. It will be described here when it is merged.

## Versions changed (reference profile only)

`search-critic-v2 → v3`, `search-critic-changed-mcus-v2 → v3`, `search-strategist-mcu-batch-v1 → v2`, `search-reviser-mcu-slice-v1 → v2`, `research-plan-v1 → v2`; new `critic-claim-check-v1`, `searchable-branches-v1`. The recorded e2e transport (`tests/fixtures/reference_alpha_transport.py`) answers the new versions; `tests/integration/test_reference_batch_alpha.py` was not run here.

## Call budget

- Part 1: no new call. A v3 critic answer that breaks the new claim or ID rules uses ADR-056's existing single retry, inside the same call budget.
- Part 2: no new call. An MCU with no searchable plausible branch now gets no planning or revision call (fewer calls). The design note estimates planning output falls about 9×.

## Consequences

- A false structural MATERIAL claim no longer blocks the loop. It stays visible as `rejected_claim_*` and in the log.
- Judgment issues (wording, co-occurrence, declared ambiguity) still stand unless the v3 prompt rules prevent them.
- One latent Phase 7 issue applies once the plan holds no non-scholarly intents. `Phase7ReviewedResearchAdapter.execute` (`application/phase7_research.py:119-129`) raises "Reviewed Phase 3 plan lacks a query for the requested gap" for a gap request naming only non-scholarly families. The reference worker wires no `research_escalation` port (`web/assessment.py`, `Phase7Ports`), so this path is unreachable there today. See the run-9 progress note.
- To revert: drop the commits. The legacy profile is unaffected.
