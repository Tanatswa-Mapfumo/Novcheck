# ADR-058: Critic v3, and plan only searchable branches

- Status: DRAFT (independent review: conforming with findings; findings 1-5 addressed 13 Dec 2026; the general claim check was then removed, see "Removed: the general claim check"). Needs owner acceptance and an independent review before a paid run uses it. Part 2 narrows two existing checks to searchable branches; the owner must confirm that (see "Owner decisions").
- Date: 13 December 2026
- Scope: execution profile `private-alpha-reference-batch-v1` only. Every other profile keeps byte-identical requests, plans and reviews (tests). No limit changes (`max_documents`, `max_provider_calls`, `max_model_calls`, call caps).
- Inputs: `docs/development/plan-only-searchable-design-20261213.md` (branch `claude/plan-searchable-design`), `docs/development/searchable-relationship-units-20261213.md` (branch `claude/searchable-relationship-units`), live runs 7 (`c484fb98`) and 8 (`2510f4fe`). Amends ADR-054, ADR-055, ADR-056 (critic guard) and builds on ADR-057 part A.

## Part 1: critic v3 and the unsearchable-scope set-aside (built)

### Prompts

`search-critic-v3` and `search-critic-changed-mcus-v3` are the v2 prompts plus one fixed block:

- (i) DIRECT_CANONICAL queries keep the user's own wording by design; using the user's terms there is not MATERIAL.
- (ii) An ambiguity the idea's unknowns declare is an input limitation, not a plan defect; if every stated reading is searched it is not MATERIAL.
- Evidence families absent from the applicability block have no provider (part 2) and are not plan defects.
- Issue IDs may not start with `guard_`, `carried_` or `unsearchable_` (new fixed note `CRITIC_RESERVED_ID`, covered by the existing AST classification test).

v3 answers the v2 proposal schema (plain `SearchPlanIssue`); only the `prompt_version` literal differs. There is no `absence_claim`.

### Unsearchable-scope set-aside (`research/scope_set_aside.py`, policy `unsearchable-scope-set-aside-v1`)

The exact rule, applied in v3 to the model's own issues only:

1. It applies only to a model issue with severity MATERIAL that names `evidence_family` and cites no query (`query_ids` empty). Unsearchable branches hold no queries, so an issue citing any query complains about the plan as written and always stands (added after the final review's caveat 1).
2. Its scope is `(mcu_id, evidence_family)` when the issue names an MCU, otherwise every plausible (not NOT_APPLICABLE) `(m, evidence_family)` branch of the plan.
3. If the scope is not empty and every branch in it is in the plan's `unsearchable_branches`, the issue is recorded with its text and scope unchanged, `issue_id` `unsearchable_<id>` and severity WARNING. One log row is written to `phase3/critic_set_asides.jsonl` (review round, prompt version, issue ID, recorded ID, category, scope, the unsearchable branches, review ID). The branches stay BLOCKED_NO_PROVIDER in coverage, gates and the report (part 2).
4. Everything else stands as filed: no `evidence_family`, an empty scope (an excluded or unknown branch), any searchable branch in scope, WARNING or INFO. Under rule 2 a scope never mixes searchable and unsearchable branches (one family is searchable for every MCU or for none); a unit-scope issue (MCU, no family) over a mixed unit stands under rule 4 (test). An unknown MCU never reaches the rule: `_check_proposal` rejects it first ("critic issue has unknown references").
5. `guard_` and `carried_` issues are never touched; the rule runs on the model's issues before carried and guard issues are added.

With a research-plan-v1 plan `unsearchable_branches` is empty, so nothing is set aside. v2 critics never run the rule.

- **Retry safety.** The decision reads only `severity`, `mcu_id`, `evidence_family` and whether `query_ids` is empty, plus the plan, which is the same for every attempt. v3 uses its own guard `_keep_findings_v3`: the unchanged ADR-056 guard (pinning `(category, severity, mcu_id, evidence_family)` of every non-INFO finding and the status rule), plus a citation pin: a first-answer non-INFO finding that cites a query is matched only by a retry finding that still cites one. A retry may add a citation or change which query is cited, but cannot shed one to have its issue set aside. If the first answer's citations cannot be read, the retry may not be PASS. v2 keeps `_keep_findings` byte-identically. Prose is never read. Tests: `test_a_v3_retry_cannot_shed_a_citation_to_be_set_aside`, `test_a_v3_retry_may_add_a_citation_or_change_which_query_is_cited`, `test_unreadable_citations_on_a_rejected_v3_answer_forbid_a_retry_pass`.
- **Binding.** The review ID hashes the plan hash, the recorded issues (including `unsearchable_*` IDs and severities) and the status, exactly as in v2. The set-aside is a function of those, so no extra rows are hashed.
- **Order.** Raw answer → ADR-056 guard → `_check_proposal` → set-aside → `+ carried + guard_` issues → status rule (MATERIAL decides PASS/REVISE; model BLOCKED kept). A REVISE whose only MATERIAL issues are set aside becomes PASS. `prepare` writes the log in its `finally`.

### Removed: the general claim check

Review-fix round 1 had a structured `absence_claim` (EVIDENCE_FAMILY, BRANCH, UNIT, QUERY_FAMILY, READING) checked against the plan's intents. A re-review found it not tight:

- READING matched phrases in the raw query text and ignored query syntax, so a reading inside an excluded phrase (`-"..."`, `NOT "..."`), across split quotes, or a single hyphenated word could "disprove" a claim the plan does not disprove.
- QUERY_FAMILY trusted the strategist's own `query_family` label, which nothing verifies.

The owner then left the general check (disproved BRANCH, EVIDENCE_FAMILY or UNIT claims on searchable branches) out of run 9. The full work is kept unmerged on `claude/critic-claim-check-later` (`5793f1f`), including the offline replay of runs 7 and 8. Consequence: run 8's false round-2 claim (iss_m2_002) is not rejected by code; only the v3 prompt rules (i) and (ii) address it, and the direct-canonical issue (iss_m2_001) likewise.

### Accepted caveats (final review, 13 Dec 2026)

- **More full re-critiques.** `plausible_mcus` counts only searchable plausible branches, so an MCU whose branches are all unsearchable drops out, and `set(plausible_mcus(after)) <= set(changed)` (`revision.py:135`) holds more often. Each full re-critique drops earlier model issues that are not raised again: known property 6 below, triggered more often. No new path.
- **A third prompt-only line.** The v3 block also says evidence families absent from the applicability block are not plan defects. It restates the part 2 narrowing and is not enforced by code beyond the set-aside rule above.

### Known properties (predate this ADR)

These are unchanged by run 9 and recorded for the owner:

5. The model chooses severity, so a real problem can be filed as WARNING or INFO and not block the plan. Only the prompt addresses this.
6. A full re-critique never carries earlier model issues forward. A scoped re-critique drops earlier issues that touch a changed MCU and relies on the critic raising them again; carried issues keep their severity (`revision.py:436-441`, `critique.py:573`; on this branch `revision.py:417-438` and `critique.py:514-523`).
7. Corrected 13 Dec 2026 (an earlier wording said the native runner's schema loop serves the critic; it does not). `web/assessment.py` builds one `AlphaSemanticRunner` (a `NativeRejectionJournal`) as `understanding_runner` and passes it only to `UnderstandingComponents`: normalize, decompose, sufficiency, align, MCU reconciliation and `review_mcu_structure`. `criticize_search`, `assess_families`, `map_evidence` and `verify_support` each get `runner()`, a plain `SemanticRunner`, so their schema rejections take ADR-056's guarded plain path (`run_with_reask`, `plain=True`): the first answer's facts come from `error.data`, and unreadable facts are terminal. Among native steps, sufficiency and align apply their guards on native schema rejection; the only verdict-bearing step left unguarded there is `review_mcu_structure`, which branch `claude/structure-review-native-guard` closes separately. This predates ADR-058 and is unchanged by run 9. `test_explicit_profile_composes_native_inputs_without_claiming_a_report` asserts, for both profiles, that the critic, the applicability assessor and Phase 6 do not get a `NativeRejectionJournal` runner.

   **Warning for future work.** If these four steps were ever given a `NativeRejectionJournal` runner, chaining the native retries with the step re-ask would be unsound. For `verify_support`, the guard lets a retry drop a commitment, so attempt 2 could drop it and attempt 3 re-add it with a different state. For the critic, an unreadable first answer forbids PASS, but a later REVISE without a MATERIAL issue would let the next answer pass. A sound design must keep the native first answer's facts and check every later answer against both the first and the previous answer.

## Part 2: plan only searchable branches (built)

- **Plan contract.** `ResearchPlan.contract_kind = research-plan-v2` adds `searchable_families` and `unsearchable_branches` (`UnsearchableBranch{mcu_id, evidence_family}`). Both are bound into `content_hash`. A v1 plan serializes exactly as before: a wrap serializer omits both fields (test). Validators: v2 ⇔ both fields set (terminal); `unsearchable_branches` must equal `searchable_scope(family_assessments, searchable_families)`, the plausible branches of families not in the searchable set, in matrix order, so it cannot be chosen (terminal); no intent or omission may target an unsearchable branch (`RESEARCH_UNSEARCHABLE_BRANCH`, a fixed ADR-055 note).
- **Where the set comes from.** `Phase3ResearchComponents(search_scope=SEARCH_SCOPE_POLICY)` calls `coverage.searchable_families(executor.registry, executor.policy)`. A family counts as searchable when its distinct registered providers meet the coverage floor's `min_configured_providers`. That is exactly the test `evaluate_coverage` uses for BLOCKED_NO_PROVIDER, so a branch is planned exactly when coverage can search it (review finding 4). Every floor is 1 today; a test pins that and checks that a raised floor moves both together. The registry is the one Phase 4 uses (`web/assessment.py` registers OpenAlex and Crossref, both SCHOLARLY). `prepare` passes the set to `SearchStrategist.build_plan(searchable_families=...)`, checks that the final plan carries it, and writes `phase3/search_scope.json`: policy `searchable-branches-v1`, plan hash, searchable families, unsearchable branches. `web/assessment.py` selects `searchable-branches-v1` only for the reference profile; the default `all-families-v1` changes nothing. The reviser and critic read the scope from the plan itself.
- **Planner.** `search-strategist-mcu-batch-v2` (per-MCU path only; the single-call path refuses a scope). Each batch sees only the searchable families' applicability rows. An MCU with no searchable plausible branch gets no call. The unit check builds a v2 unit plan with the full matrix.
- **Slice reviser.** `search-reviser-mcu-slice-v2`, used when the plan is v2: the slice shows only searchable rows; the re-check keeps the scope. `plausible_mcus` (and so `affected_mcus` and `scoped_recritique`) counts only searchable plausible branches.
- **validate_strategy** applies the unchanged diversity rule to searchable plausible branches and skips unsearchable ones; the plan validator rejects queries for them.
- **Critic.** The `applicability` block and the plan block (and the scoped `plan`) show only searchable rows; `unsearchable_branches` is not shown. The deterministic guards (including "Search this plausible evidence branch") skip unsearchable branches. A model MATERIAL issue whose whole scope is unsearchable is set aside as a logged WARNING (part 1).
- **Reporting is unchanged and verified end to end** (`test_unsearchable_branches_reach_coverage_gates_and_the_reader`). `evaluate_coverage` marks every unsearchable branch BLOCKED_NO_PROVIDER, because the provider floor is checked before query diversity (`coverage.py:117`). Gate B adds `provider_or_access_blocked` (`gates.py:302-309`). The reader prints "No search provider for 8 kinds of source" (`reader.py:641-650`). Phase 4 queues no action for a provider-less family whether or not it has intents (`adaptive/pipeline.py:552-565`).

### Owner decisions

- The guard "Search this plausible evidence branch" and `validate_strategy`'s diversity rule no longer apply to unsearchable branches, and a model MATERIAL issue whose whole scope is unsearchable is set aside as a WARNING. I hold this is not a loosening: those branches never produced a request, they stay BLOCKED_NO_PROVIDER in the matrix, gates and report, and the plan now must *not* query them. The owner must confirm.
- Rule (ii) (a declared ambiguity whose readings are all searched is not MATERIAL) narrows what the critic may call MATERIAL. It needs the owner's approval, as the option-1 status rule did.

## Part 3: unit round-robin (placeholder)

Being built on `claude/unit-round-robin` by someone else (`unit-round-robin-v1` in `research/adaptive/pipeline.py`); not touched here. It changes no Phase 3 hash, prompt, critic or reviser, so it is independent of parts 1 and 2. It will be described here when it is merged.

## Versions changed (reference profile only)

`search-critic-v2 → v3`, `search-critic-changed-mcus-v2 → v3`, `search-strategist-mcu-batch-v1 → v2`, `search-reviser-mcu-slice-v1 → v2`, `research-plan-v1 → v2`; new `unsearchable-scope-set-aside-v1`, `searchable-branches-v1`. The recorded e2e transport (`tests/fixtures/reference_alpha_transport.py`) answers the new versions; `tests/integration/test_reference_batch_alpha.py` was not run here.

## Call budget

- Part 1: no new call. A v3 critic answer that breaks the new ID rule uses ADR-056's existing single retry, inside the same call budget.
- Part 2: no new call. An MCU with no searchable plausible branch now gets no planning or revision call (fewer calls). The design note estimates planning output falls about 9×.

## Consequences

- A MATERIAL issue about a branch that has no provider no longer blocks the loop. It stays visible as `unsearchable_*` and in the log; the branch stays BLOCKED_NO_PROVIDER.
- A false MATERIAL claim about a searchable branch still blocks the loop until the critic drops it (the general claim check was removed).
- Judgment issues (wording, co-occurrence, declared ambiguity) still stand unless the v3 prompt rules (i) and (ii) prevent them.
- One latent Phase 7 issue applies once the plan holds no non-scholarly intents. `Phase7ReviewedResearchAdapter.execute` (`application/phase7_research.py:119-129`) raises "Reviewed Phase 3 plan lacks a query for the requested gap" for a gap request naming only non-scholarly families. The reference worker wires no `research_escalation` port (`web/assessment.py`, `Phase7Ports`), so this path is unreachable there today. See the run-9 progress note.
- To revert: drop the commits. The legacy profile is unaffected.
