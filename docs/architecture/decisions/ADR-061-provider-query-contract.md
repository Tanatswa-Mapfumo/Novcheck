# ADR-061: The planner and reviser obey the provider query contract

- Status: DRAFT. Needs owner acceptance and an independent review before any paid run uses it.
- Date: 14 December 2026
- Input: live run 10 (`docs/development/private-alpha-status.yaml`, `live_smoke_run_10_20261214`). The 45-call budget ran out in the search-plan review loop. The critic (`search-critic-v4`) raised MATERIAL issues asking for Boolean/proximity operators, date/language/type filters and quoting. The revisers followed them (a revised query was `(timer OR fixed AND timer)`), but the wired providers refuse that syntax.
- Scope: execution profile `private-alpha-reference-batch-v1` only. Every other path keeps byte-identical prompts, notes and behaviour (pinned by SHA-256 in `tests/unit/research/test_provider_query_contract.py`). No limit changes (documents 12, provider calls 24, 45-call cap, 32,768 output tokens). The critic's prompt, rules, severities and what it may flag are unchanged.

## 1. The contract: one source of truth

`research/provider_queries.py` holds `PROVIDER_QUERY_CONTRACT` (`provider-query-contract-v1`) and `BOOLEAN_OR_PROXIMITY`. This module is neutral: the provider compilers already import it, and research code (planner, reviser, and later the critic) can import it without importing `novelty_harness.providers`, so the Phase 3 architecture guard still passes. `CrossrefCompiler` now uses the shared pattern; the regex is the same, so its behaviour is unchanged.

The rules come from the compilers the reference profile wires (`web/assessment.py`: OpenAlex and Crossref retrieval providers, which inherit these compilers):

| Rule | Compiler source |
|---|---|
| No `AND`/`OR`/`NOT` in capitals, no `NEAR/`, no `"…"~n` | Crossref refuses these with CAPABILITY_MISMATCH (`providers/crossref.py`). Semantic Scholar, which is not wired, refuses a subset. |
| `filters` empty | OpenAlex and Crossref both refuse any filters. |
| Date cutoff applied by the system | OpenAlex `to_publication_date:<as_of>`, Crossref `until-pub-date:<as_of>`. |
| Quotes allowed | Both compilers pass the text through unchanged. OpenAlex `search` matches a quoted phrase exactly; Crossref `query.bibliographic` ignores quote marks. Only the `~n` proximity suffix is refused. |
| Lowercase `or`/`and`/`not`, parentheses | Accepted by both compilers (ordinary words). The statement advises against grouping parentheses, field tags and wildcards because no provider gives them a meaning, but the code check does not refuse them: it refuses exactly what a compiler refuses. |

`ProviderQueryContract.violation(intent)` returns a reason exactly when the OpenAlex or Crossref compiler would refuse a scholarly intent. A test checks this against the real compilers on a corpus of texts and filters, and checks that the contract is at least as strict as the Semantic Scholar compiler. `statement` is the plain text given to the model.

## 2. Prompts

- `search-strategist-mcu-batch-v3` = `search-strategist-mcu-batch-v2` + the contract statement (`BatchPlanProposalV3`).
- `search-reviser-mcu-slice-v3` = `search-reviser-mcu-slice-v2` + the contract statement (`SliceRevisionProposalV3`). It says the contract overrides the older "filters only if they equal a CIR constraint" sentence.

Selection: `SearchStrategist(query_contract=...)` and `SearchPlanReviser(query_contract=...)`. `web/assessment.provider_query_contract(profile)` returns the contract only for the reference profile. The contract requires per-MCU, searchable-branch planning (research-plan-v2); otherwise construction or planning fails with a clear error. Without it, v1/v2 are chosen as before.

## 3. The code check and its retry note

`planning.require_provider_contract` runs in `check_unit` **last**, after the single-MCU, ResearchPlan and `validate_strategy` checks, and only when a contract is set. So the contract error appears only when every other check passes. It never hides another error in the same answer: a noted error keeps its own category and note, and an unnoted or terminal error (`PLAN_CHECK_TERMINAL`) stays terminal and gets no re-ask. A non-constraint filter therefore meets the existing `RESEARCH_FILTERS` rule first; only a CIR-constraint filter, or operators in otherwise valid text, reaches the contract check (review finding A). It raises the exact message `query text or filters break the provider query contract`. `PLAN_CHECK_NOTES` maps that message to category **`RESEARCH_PROVIDER_SYNTAX`**, with a fixed note: no capitalised AND/OR/NOT, no NEAR/n or ~n, empty filters, the system applies the cutoff, write alternatives as separate queries, and do not evade the rule by dropping the query. The check refuses a CIR-constraint filter that `validate_strategy` would accept, because no wired provider accepts any filter.

**Budget.** The rejection is one more noted message in ADR-055's `run_with_reask`. It uses the same two attempts per MCU call (`MAX_ATTEMPTS`) as every other plan-check, schema, truncation (ADR-060) or must-act (ADR-057) rejection. It never adds a call. On the planner, a second break is terminal, as for any ADR-055 rejection.

On the reviser, a final answer that still breaks the contract does not fail the run. The slice under review is kept: it passed the contract, which is checked before it is kept. A `RESEARCH_PROVIDER_SYNTAX_KEPT` row (`ContractKeptRecovery`, reason `last_answer_broke_contract`) goes to `phase3/plan_recoveries.jsonl`. The open issue stays open, and the critic judges it as before. This keep path applies only to a pure contract break. Because the contract check runs last, a final answer that breaks the contract and also another check fails on the other check and stays terminal, as under ADR-055.

This changes liveness only. Before ADR-061 the contract was not checked at all. Now a reviser's second contract break keeps the earlier valid slice instead of ending the run, and the kept slice has passed every check, the contract included. No answer that fails a check is ever used.

## 4. Interaction with critic issues that demand Boolean operators or filters

The critic is unchanged and may still raise MATERIAL `BOOLEAN_OR_PROXIMITY` or `LIMIT_OR_FILTER` issues that ask for operators or filters. Under the contract the reviser cannot meet such an issue. What happens:

1. **First answer unchanged** (the reviser obeys the contract). ADR-057 part A re-asks once (`RESEARCH_MATERIAL_UNADDRESSED`). Under the contract the must-act note ends with the fixed `CONTRACT_PRECEDENCE` text: the contract takes precedence over every issue; never add operators or filters; leave such an issue unaddressed, and it stays open. The note without a contract is byte-identical to before.
2. **Re-ask answer breaks the contract.** The plan check refuses it (`RESEARCH_PROVIDER_SYNTAX`, attempt 2, terminal for that answer). The existing ADR-057 fallback keeps the valid first slice (`RESEARCH_MATERIAL_UNADDRESSED_KEPT`, `reask_rejected`). Re-ask answer unchanged: kept (`unchanged_after_reask`).
3. Either way, at most two calls go to that MCU, and the plan stays within the contract. The issue stays open, so the critic carries it. If it is still MATERIAL at the revision limit, the review loop ends BLOCKED as before. The contract prevents provider-refused queries. It does not stop the critic from repeating such demands.

Not done (owner decision): skipping the must-act re-ask when the only open MATERIAL categories are ones a contract-clean, unchanged slice could meet only by breaking the contract (`BOOLEAN_OR_PROXIMITY`) would save one call per MCU per round. That would narrow ADR-057's check, so it is left to the owner. Telling the critic the same contract is a separate change. The contract lives in the shared module so the critic can import it.

## Consequences

- New prompt versions: `search-strategist-mcu-batch-v3`, `search-reviser-mcu-slice-v3`. The offline reference transport fixture answers with batch v3; its recordings and hashes are unchanged.
- New recovery categories: `RESEARCH_PROVIDER_SYNTAX`, `RESEARCH_PROVIDER_SYNTAX_KEPT`.
- Tests: `tests/unit/research/test_provider_query_contract.py`. The message-coverage test in `test_plan_reask.py` now also scans `require_provider_contract`.
