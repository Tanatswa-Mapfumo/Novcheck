# ADR-063: The critic is told what the search services accept; plan-wide issues are revised once

- Status: DRAFT (owner answer pending; unmerged). Needs owner acceptance and an independent review before any paid run uses it.
- Date: 14 December 2026
- Input: live run 10 (`.novelty-harness/alpha-evidence/20261214/live-smoke-01/job/model-results.jsonl`). Round 1 critic (`search-critic-v4`) raised plan-wide MATERIAL issues citing every query: BOOLEAN_OR_PROXIMITY (add AND/OR/NEAR), LIMIT_OR_FILTER (add date/language/type filters), FAMILY_OMISSION (add PATENT/PRODUCT/STANDARDS/grey literature, naming no family). Round 2: BOOLEAN precedence, SPELLING_OR_SYNTAX quotes, OVERCONSTRAINT 'indoor'. Each round revised all 8 units (15 and 12 revise calls); the 45-call budget ran out.
- Builds on ADR-061 (provider query contract), ADR-058 (critic v3, unsearchable-scope set-aside), ADR-060 (critic v4 bounds and `_keep_v4`), ADR-055/057 (per-MCU revise, two calls, must-act re-ask). ADR-062 is used by another branch.
- Scope: execution profile `private-alpha-reference-batch-v1` only. Legacy and the v2/v3/v4 critic prompts, notes, guards and request bytes are unchanged (tests; a one-off comparison of every prompt and note constant against `c5ddcda` showed only additions). No limit changes (max_revisions 2, 45-call cap, 12 documents, 24 provider calls, 32,768 tokens).

## Fix 2: search-critic-v5 (owner card: "the critic is told what the search services accept")

`search-critic-v5` / `search-critic-changed-mcus-v5` = v4 + the ADR-061 contract statement (imported from `research/provider_queries.py`, one source of truth) + a `search_scope` context block (`query_contract`, `searchable_families` from the plan). The prompt says demands for Boolean/proximity operators, for filters or date/language/type limits, and for families absent from the applicability block are not MATERIAL; it narrows BOOLEAN_OR_PROXIMITY and LIMIT_OR_FILTER to those meanings (a restricting word in query text is OVERCONSTRAINT) and asks FAMILY_OMISSION about a searchable family to name it. `contract_` is a reserved issue-ID prefix (v5 note `CRITIC_RESERVED_ID`). v5 requires a research-plan-v2.

### Enforced in code: policy `provider-contract-demand-set-aside-v1` (`research/contract_demands.py`)

Runs after the ADR-058 set-aside, on the model's MATERIAL issues only. A set-aside issue keeps its text, category, scope and citations; it is recorded as `contract_<id>` with severity WARNING, and one row (`ContractDemandSetAside`: round, prompt version, contract version, issue ID, recorded ID, category, reason, mcu_id, query_ids, review ID) goes to `phase3/critic_set_asides.jsonl`. "Scope queries" = cited queries, else the issue's MCU's queries, else all queries; an empty scope never sets aside.

| Category | Condition | Result | Why |
|---|---|---|---|
| BOOLEAN_OR_PROXIMITY | every scope query passes the contract and has no `(`, `)`, `~`, `near/`, or word `or`/`not` (any case) | no longer MATERIAL (`operators_or_proximity`) | Nothing Boolean-looking is left to correct: it can only ask to add operators the providers refuse. |
| BOOLEAN_OR_PROXIMITY | any scope query has such a token (e.g. run 10's `relay controller or contactor ...`) | stays MATERIAL | Names a defect the contract allows fixing (split into separate queries). |
| LIMIT_OR_FILTER | every scope query has empty filters | no longer MATERIAL (`filters_or_limits`) | Nothing is filtered; it can only ask to add filters/limits; the cutoff is applied by the system. |
| LIMIT_OR_FILTER | some scope query has a filter (unreachable under ADR-061) | stays MATERIAL | A real filter can be removed. |
| FAMILY_OMISSION | no `evidence_family`, no query cited, plan has unsearchable branches, every searchable plausible branch in scope (MCU's or plan's) has a query | no longer MATERIAL (`unsearchable_family`) | The only families it can mean have no provider. |
| FAMILY_OMISSION | names a searchable family, cites a query, a searchable branch in scope lacks queries, or no branch is unsearchable | stays MATERIAL | Fixable or about the plan as written. |
| FAMILY_OMISSION | names an unsearchable family, cites nothing | ADR-058 set-aside (`unsearchable_`), unchanged | — |
| SPELLING_OR_SYNTAX (incl. quoting), OVERCONSTRAINT, all other categories | any | stays MATERIAL | Fixable under the contract (quotes are allowed). |
| any | WARNING/INFO; `guard_`, `carried_`, `unsearchable_` issues; research-plan-v1 | untouched | — |
| unlisted MATERIAL count (ADR-060) | > 0 | stays blocking | No content to judge. |

Prose is never read; the decision reads category, severity, mcu_id, evidence_family, query_ids and the plan.

**Retry guard (`_keep_v5`).** `_keep_v4` unchanged, plus a pin on the decision itself: each issue's `stands` (MATERIAL after both set-asides) is computed with the plan; a first non-INFO issue that stands is matched only by a retry issue with the same key that also stands and (as in v3/v4) cites if it cited; otherwise it must be absorbed by the unlisted count of its severity. If the first answer's facts cannot be read, the retry may not derive PASS through either set-aside. Order: raw answer → guard → `_check_proposal` → ADR-058 set-aside → contract set-aside → `+ carried + guard_` → status rule.

## Fix 3: a plan-wide issue is revised once

**Plan-wide** (`revision.plan_wide_mcus`): a MATERIAL issue (model, `guard_` or `carried_`) with no `mcu_id` that either cites no plan query (covers every plausible MCU) or cites queries of at least 2 plausible MCUs and at least half of them (covers those MCUs); an unlisted MATERIAL count covers every plausible MCU. The covered set is the union; if it has fewer than 2 MCUs nothing changes.

`SearchPlanReviser(plan_wide=True)` (reference profile only; requires the contract) makes one `revise_search` call, prompt `search-reviser-plan-wide-v1` (`PlanWideRevisionProposal{slices: [{mcu_id, intents, omissions}]}`), over the covered slices, with every review issue whose scope is empty or touches them. A returned slice is checked by the unchanged `check_unit` with its own index, applicability and combinations (so it keeps its mcu_id, re-keys `qry_m<i>_`, obeys the contract); an omitted slice is kept. Unknown or duplicate slices: new exact message with note `RESEARCH_PLAN_WIDE_SLICES`. Other affected MCUs are then revised one by one as before.

- **Budget.** The call uses ADR-055's two attempts for every rejection kind (schema, plan check, `RESEARCH_PROVIDER_SYNTAX`, ADR-060 truncation, ADR-057 must-act), so at most 2 calls replace at least k ≥ 2 per-unit calls (at most 2k). Its worst case is never above the per-unit best case (test).
- **Must-act (ADR-057), once per call.** If any covered slice with an open MATERIAL issue is unchanged, one re-ask with `unaddressed_note_plan_wide` (categories of all covered slices, plus `CONTRACT_PRECEDENCE`). Still unchanged: kept (`unchanged_after_reask`). Re-ask rejected: the valid first answer is kept (it may have changed other slices). `KeptRecovery` rows are per stuck MCU; noted rejections are recorded under unit `plan_wide`.
- **Contract (ADR-061).** A last answer that still breaks the contract keeps every slice under review (`ContractKeptRecovery` per MCU).

**Run 10 replay** (`test_run10_shapes_calls_before_and_after`, synthetic 8-unit plan, run 10's issue shapes and per-unit re-ask pattern): before 3 critiques + 27 revise calls (15 + 12); after 3 critiques + 4 revise calls (worst case: each plan-wide call re-asked). In round 1, LIMIT_OR_FILTER and FAMILY_OMISSION are set aside; BOOLEAN stands because three cited queries join alternatives with lowercase "or". The loop still ends BLOCKED on round-2 quoting/'indoor' issues, which the contract allows fixing.

## Known limits / for review

- One plan-wide answer holds several slices: larger output than one slice (8 run-10 slices were roughly 12-15k tokens); the ADR-060 truncation retry applies once.
- Demoted issues remain WARNING with their scope, so a family-less WARNING still widens `affected_mcus` and forces a full re-critique (as `unsearchable_` ones do).
- The BOOLEAN rule trusts the critic's category; the prompt narrows the categories, the code cannot check meaning.
- The transport grounding text ("do not lower its severity") and the v5 rule coexist; v5 says such demands are not plan defects.

## Versions

New: `search-critic-v5`, `search-critic-changed-mcus-v5`, `search-reviser-plan-wide-v1`, policy `provider-contract-demand-set-aside-v1`, recovery category `RESEARCH_PLAN_WIDE_SLICES`. The offline reference transport answers critic v5 (no recorded hashes changed); `tests/integration/test_reference_batch_alpha.py` was not run. To revert: drop the commits.
