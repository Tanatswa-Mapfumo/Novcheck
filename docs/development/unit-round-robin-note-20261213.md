# unit-round-robin-v1: section text for ADR-058 (2026-12-13)

Section text for ADR-058; the ADR file itself is written on the Phase 3 branch. Source: design note `plan-only-searchable-design-20261213.md` §1 and §3(b) on `claude/plan-searchable-design`. Branch `claude/unit-round-robin`.

## Section: unit-round-robin-v1 initial screening (reference profile only)

**Problem.** `run_adaptive_research` executed initial screening actions in plan order: every query of unit 1, then unit 2, and so on. The binding limit is documents (`max_documents=12`), not requests (`max_provider_calls=24`), and the providers clip their page size to the *whole* remaining document budget (`providers/_retrieval.py`, `native_request`). A live index that returns ≥12 hits therefore spends all 12 documents on the first request, unit 1 query 1 on OpenAlex. Units 2-5 got no search and ended BUDGET_STOPPED. Nothing in the spec orders work across units (§19 offers only a priority heuristic), so plan order was an implementation accident.

**Decision.** A new, versioned, opt-in initial screening schedule `unit-round-robin-v1` (`research/adaptive/scheduling.py`):

1. *Round-robin order.* Within each unit (MCU), queries that have a provider are ranked by (repeat index within their evidence family and query family, plan index). So the first query of each query family comes before any repeat, and the floor's two families come early. Round *r* holds the *r*-th ranked query of every unit that has one. Units follow the plan's `mcu_ids` order, and each query keeps its provider order (OpenAlex, then Crossref). The sort key (round, unit index, plan index, provider index) is total, so the order is deterministic. The order is unit 1 q1 (OpenAlex, Crossref), unit 2 q1, …, unit 5 q1, then q2 of each unit.
2. *Fair document share.* While initial screening runs, the page-size callback returns `max(1, D // A)` instead of `D`. D is the number of documents left; A is the number of initial actions not yet run, this one included. After initial screening the callback returns the plain remainder again.

**Why this rule.** It is the simplest rule that needs no knowledge of which units have succeeded. It gives a guarantee: at least `min(D, A)` initial requests always run, even if every request fills its page. While D ≥ A each request takes at most D/A documents, so D/A never falls and all A requests can run. While D < A each request takes at most one document, so at least D more run. A request can take the whole budget only when it is the last initial action. The reference run has 5 units × 2 providers = 10 first-round requests and D = 12 ≥ 10. So every unit gets at least one query on both providers, and the two remaining documents go to round 2 (unit 1 q2). The alternative `D // remaining units without success` needs success bookkeeping and gives no simple bound when a provider fails. It was not chosen.

**Scope and versioning.**
- Only the reference profile (`private-alpha-reference-batch-v1`) enables it, through `Phase4ResearchComponents(..., initial_scheduling="unit-round-robin-v1")` in `web/assessment.py`. The keyword defaults to `None`.
- With `None`, the pipeline is unchanged: the same page-size callback, the same plan order and the same limitations. Tests pin a process-stable fingerprint of the wire requests, batches, usage, coverage and stops, taken on the code from before this change. One fingerprint is for the shared Phase 4 fixture and one for the 5-unit plan.
- No limit changes: `max_documents=12`, `max_provider_calls=24` and `max_deep_rounds=1` are untouched. No Phase 3 file, prompt, plan hash, critic or reviser changes.
- A run is distinguishable in two places:
  - `ResearchResult.limitations` (and so `phase4/research_result.json`) gains the entry "Initial screening scheduling unit-round-robin-v1: …".
  - One `RESEARCH_SCHEDULING` trace event carries an `initial-screening-schedule-v1` artifact (tag, page rule, unit order, action count).
- `contract_kind` stays `adaptive-research-v1`; no field is added.
- The order of `batches` and `request_events` in reference-profile results changes. The recorded reference e2e expectations will change when that run is next made.

**Budget semantics are unchanged.** `guard()` still raises `BudgetExhausted` at the document or request cap. The pipeline still catches it and marks the branch `budget_stopped`, and the stop assessment is BUDGET_STOPPED, never SATURATED (§55; tested under round-robin with a 3-request cap).

**Arithmetic limit (not fixed here).** Under the standard coverage policy a unit is SCREENED only when it has successes on ≥2 query families with every planned (query, provider) pair. That is at least 2 × 2 = 4 successful requests per unit, 20 for 5 units, and each non-empty request costs ≥1 document. With 12 documents at most 3 units can reach the floor, and with plans of 4-16 queries per unit, in practice none does. Round-robin guarantees *reach* (every unit gets ≥1 query on both providers), not *coverage*. The other units stay DEGRADED/BUDGET_STOPPED, and the report says so. Reaching the floor for every unit needs an owner decision to raise `max_documents` (≥20; `le=12` is enforced in code). That is a limit change and is outside this ADR.

**Remaining caveats.**
- Every physical attempt, retries included, counts against `max_provider_calls`, and the reference runtime uses the default `RetryPolicy` (`max_attempts=3`). With no failures round 1 takes 10 calls. If many first-round requests fail and are retried (10 × 3 = 30 > 24), the request cap can bind before every unit is reached. The guarantee above is about documents, not failed attempts.
- A provider that ignores `per_page`/`rows` could still return more than its share. That would be a pre-existing overshoot, not new here.

**Tests.**
- `tests/unit/research/adaptive/test_unit_round_robin.py`: order, family-first ranking, permutation and determinism, page-rule table, and an exhaustive worst-case check (D 0-30, A 1-40) of the `min(D, A)` guarantee and of the rule that no non-final request takes the whole budget.
- `tests/integration/test_phase4_unit_round_robin.py`: real OpenAlex/Crossref providers against a fixture that returns up to 20 works per page; 5 units, 12 documents, 24 requests. With round-robin on:
  - every unit is screened on both providers;
  - no request asks for or receives 12 documents;
  - exactly 12 documents are used;
  - the tag is in the artifacts and the trace.

  With it off: one request takes all 12 documents and only unit 1 is reached. The file also holds the legacy byte-identity fingerprints and the BudgetExhausted → BUDGET_STOPPED check.
- `tests/unit/web/test_reference_composition.py`: the reference profile wires the tag and the legacy profile wires `None`; the limits stay 12/24.
