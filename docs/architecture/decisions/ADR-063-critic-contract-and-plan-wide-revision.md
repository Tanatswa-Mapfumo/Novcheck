# ADR-063: The critic is told what the search services accept; plan-wide issues are revised once

- Status: DRAFT (owner answer pending; unmerged). Needs owner acceptance and an independent review before any paid run uses it.
- Date: 14 December 2026
- Input: live run 10 (`.novelty-harness/alpha-evidence/20261214/live-smoke-01/job/model-results.jsonl`). Round 1 critic (`search-critic-v4`) raised plan-wide MATERIAL issues citing every query: BOOLEAN_OR_PROXIMITY (add AND/OR/NEAR), LIMIT_OR_FILTER (add date/language/type filters), FAMILY_OMISSION (add PATENT/PRODUCT/STANDARDS/grey literature, naming no family). Round 2: BOOLEAN precedence, SPELLING_OR_SYNTAX quotes, OVERCONSTRAINT 'indoor'. Each round revised all 8 units (15 and 12 revise calls); the 45-call budget ran out.
- Builds on ADR-061 (provider query contract), ADR-058 (critic v3, unsearchable-scope set-aside), ADR-060 (critic v4 bounds and `_keep_v4`), ADR-055/057 (per-MCU revise, two calls, must-act re-ask). ADR-062 is used by another branch.
- Scope: execution profile `private-alpha-reference-batch-v1` only. Legacy and the v2/v3/v4 critic prompts, notes, guards and request bytes are unchanged (tests; a one-off comparison of every prompt and note constant against `c5ddcda` showed only additions). No limit changes (max_revisions 2, 45-call cap, 12 documents, 24 provider calls, 32,768 tokens).

## Fix 2: search-critic-v5 (owner card: "the critic is told what the search services accept")

`search-critic-v5` / `search-critic-changed-mcus-v5` = v4 + the ADR-061 contract statement (imported from `research/provider_queries.py`, one source of truth) + a `search_scope` context block (`query_contract`, `searchable_families` from the plan). The prompt says demands for Boolean/proximity operators, for filters or date/language/type limits, and for families absent from the applicability block are not MATERIAL; it narrows BOOLEAN_OR_PROXIMITY and LIMIT_OR_FILTER to those meanings (a restricting word in query text is OVERCONSTRAINT) and asks FAMILY_OMISSION about a searchable family to name it. `contract_` is a reserved issue-ID prefix (v5 note `CRITIC_RESERVED_ID`). v5 requires a research-plan-v2.

### Enforced in code: policy `provider-contract-demand-set-aside-v1` (`research/contract_demands.py`)

Narrowed after the independent review (findings 1-4). Runs after the ADR-058 set-aside, on the model's MATERIAL issues only. A set-aside issue keeps its text, category, scope and citations; it is recorded as `contract_<id>` with severity WARNING, and one row (`ContractDemandSetAside`: round, prompt version, contract version, issue ID, recorded ID, category, reason, mcu_id, query_ids, review ID) goes to `phase3/critic_set_asides.jsonl`. "Scope queries" = cited queries, else the issue's MCU's queries, else all queries; an empty scope never sets aside.

In plain words, exactly two kinds of model issue stop being MATERIAL:

1. **BOOLEAN_OR_PROXIMITY** when every scope query is plain keyword text: words of letters and digits (an internal hyphen or apostrophe allowed), separated by spaces, and no word `and`, `or`, `not` or `near` in any case. Any quote, parenthesis, `*`, `?`, `:` (field tag), `/`, `~`, `|`, `+`, leading `-` or other symbol keeps the issue MATERIAL. Reason `operators_or_proximity`.
2. **FAMILY_OMISSION** that names no evidence family and cites no query, when inside its own scope (its MCU, or every MCU if it names none) all of these hold: at least one plausible branch has no provider; no searchable family's branch is NOT_APPLICABLE (that may be the planner's mistake); every searchable branch has a query; and no query family is omitted (so it cannot be about a query-family omission). Reason `unsearchable_family`.

Everything else stays as filed:

| Category | Condition | Result | Why |
|---|---|---|---|
| BOOLEAN_OR_PROXIMITY | any scope query has a symbol or operator word above (e.g. `autonom* robot`, `title:robot gripper`, `robot \|\| gripper`, `robot -toy gripper`, `"fixed timer" relay`, `a or b`) | stays MATERIAL | It may name a defect the plan can fix (remove the syntax, split the query). |
| LIMIT_OR_FILTER | any | stays MATERIAL | Under ADR-061 filters are always empty, so the only structural test left is vacuous; "add a filter" cannot be told from "this query text restricts" without reading prose. Conservative: never set aside (prompt-only guidance remains). |
| FAMILY_OMISSION | names a family, cites a query, its scope has no unsearchable branch, a searchable family in scope is NOT_APPLICABLE or unqueried, or any query-family omission in scope | stays MATERIAL | Could be a real, fixable defect. |
| FAMILY_OMISSION | names an unsearchable family, cites nothing | ADR-058 `unsearchable_` set-aside, unchanged | — |
| every other category (incl. SPELLING_OR_SYNTAX quoting, OVERCONSTRAINT) | any | stays MATERIAL | Fixable under the contract. |
| any | WARNING/INFO; `guard_`, `carried_`, `unsearchable_`; research-plan-v1 | untouched | — |
| unlisted MATERIAL count (ADR-060) | > 0 | stays blocking | No content. |

**Contract check unchanged (review finding 1).** The wired compilers do not refuse `*`, field tags such as `title:`, `||` or `-term` (OpenAlex refuses only filters; Crossref refuses filters and the ADR-061 operator pattern). `ProviderQueryContract.violation()` must refuse exactly what the compilers refuse (ADR-061 test), so it is not widened and ADR-061 and the planner/reviser check are unchanged; the contract statement only advises against grouping, field tags and wildcards. The demotion does not rely on `violation()` for these: it requires their absence.

**Budget (review finding 4).** Before the fix a scopeless `contract_` WARNING was a non-INFO plan-wide issue: `affected_mcus` returned every plausible MCU (per unit: 8 to 16 revise calls in a run-10-sized plan) and `scoped_recritique` forced a full critique. Now `revision.routes_revision` ignores `contract_` WARNINGs of v5 reviews in both, so such an issue costs no call; an issue named `contract_*` in a v4 review routes as before. No verdict changes: the issue is not MATERIAL and WARNINGs never block. A scoped re-critique does not carry a scopeless `contract_` WARNING forward (as for any scopeless issue); it stays in that review and in `critic_set_asides.jsonl`.

**Retry guard (`_keep_v5`).** `_keep_v4` unchanged, plus a pin on the decision itself: each issue's `stands` (MATERIAL after both set-asides) is computed with the plan; a first non-INFO issue that stands is matched only by a retry issue with the same key that also stands and (as in v3/v4) cites if it cited; otherwise it must be absorbed by the unlisted count of its severity. If the first answer's facts cannot be read, the retry may not derive PASS through either set-aside. Order: raw answer → guard → `_check_proposal` → ADR-058 set-aside → contract set-aside → `+ carried + guard_` → status rule.

## Fix 3: a plan-wide issue is revised once

**Plan-wide** (`revision.plan_wide_mcus`): a MATERIAL issue (model, `guard_` or `carried_`) with no `mcu_id` that either cites no plan query (covers every plausible MCU) or cites queries of at least 2 plausible MCUs and at least half of them (covers those MCUs); an unlisted MATERIAL count covers every plausible MCU. The covered set is the union; if it has fewer than 2 MCUs nothing changes.

`SearchPlanReviser(plan_wide=True)` (reference profile only; requires the contract) makes one `revise_search` call, prompt `search-reviser-plan-wide-v1` (`PlanWideRevisionProposal{slices: [{mcu_id, intents, omissions}]}`), over the covered slices, with every review issue whose scope is empty or touches them. A returned slice is checked by the unchanged `check_unit` with its own index, applicability and combinations (so it keeps its mcu_id, re-keys `qry_m<i>_`, obeys the contract); an omitted slice is kept. Unknown or duplicate slices: new exact message with note `RESEARCH_PLAN_WIDE_SLICES`. Other affected MCUs are then revised one by one as before.

- **Budget.** The call uses ADR-055's two attempts for every rejection kind (schema, plan check, `RESEARCH_PROVIDER_SYNTAX`, ADR-060 truncation, ADR-057 must-act), so at most 2 calls replace at least k ≥ 2 per-unit calls (at most 2k). Its worst case is never above the per-unit best case (test).
- **Must-act (ADR-057), once per call.** If any covered slice with an open MATERIAL issue is unchanged, one re-ask with `unaddressed_note_plan_wide` (categories of all covered slices, plus `CONTRACT_PRECEDENCE`). Still unchanged: kept (`unchanged_after_reask`). Re-ask rejected: the valid first answer is kept (it may have changed other slices). `KeptRecovery` rows are per stuck MCU; noted rejections are recorded under unit `plan_wide`.
- **Contract (ADR-061).** A last answer that still breaks the contract keeps every slice under review (`ContractKeptRecovery` per MCU).

**Run 10 replay** (`test_run10_shapes_calls_before_and_after`, synthetic 8-unit plan, run 10's issue shapes and per-unit re-ask pattern): before 3 critiques + 27 revise calls (15 + 12); after 3 critiques + 4 revise calls (worst case: each plan-wide call re-asked). After the narrowing nothing in run 10's shapes is set aside: BOOLEAN stands (three cited queries contain lowercase "or"), LIMIT_OR_FILTER is never set aside, and the family-less FAMILY_OMISSION stands because the slices omit query families. The saving comes from fix 3 alone; the loop still ends BLOCKED.

## Known limits / for review

- One plan-wide answer holds several slices: larger output than one slice (8 run-10 slices were roughly 12-15k tokens); the ADR-060 truncation retry applies once.
- `unsearchable_` WARNINGs (ADR-058) still route revision as before; only `contract_` ones do not.
- The rules trust the critic's category; the prompt narrows the categories, the code cannot check meaning.
- The transport grounding text ("do not lower its severity") and the v5 rule coexist; v5 says such demands are not plan defects.

## Versions

New: `search-critic-v5`, `search-critic-changed-mcus-v5`, `search-reviser-plan-wide-v1`, policy `provider-contract-demand-set-aside-v1`, recovery category `RESEARCH_PLAN_WIDE_SLICES`. The offline reference transport answers critic v5 (no recorded hashes changed); `tests/integration/test_reference_batch_alpha.py` was not run. To revert: drop the commits.
