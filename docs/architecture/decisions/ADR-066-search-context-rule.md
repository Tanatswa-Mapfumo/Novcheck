# ADR-066: Search context rule — queries keep the idea's context

- Status: Accepted (owner card answer 2026-12-15T21:56:14Z, "Yes, the whole package", whose card text begins "Queries keep the idea's context"; recorded in `docs/development/private-alpha-status.yaml` `search_changes_decision_20261215`). Code **Proposed**, not on main: it travels in the search part (`claude/v9-search`). The Mac's independent review of 27 Dec found no material issue; it is merged only with the owner's card for the search part, and used in a paid run only with that run's own card.
- Date: 15 December 2026
- Number: ADR-065 is used on another branch (`claude/p7-compact-display-proposal`).
- Scope: execution profile `private-alpha-reference-batch-v1` only (the reference composition live smoke runs use). Product defaults, the legacy path and every earlier prompt, note, guard and request byte are unchanged. No limit changes. No Phase 7, adjudication or `web/config.py` change.
- Input: `docs/development/search-changes-sizing-20261215.md` (branch `claude/search-experiment`), item (d) and "Why critic and reviser need the same sentence". In run 11 only 16 of 51 strategist queries (31%) and 14 of 56 final queries (25%) named a context term beyond the unit's own words; the critic (v5, "a restricting word in a query text is OVERCONSTRAINT") raised MATERIAL OVERCONSTRAINT issues asking to remove "indoor" and to split queries carrying "lighting", and the slice reviser rewrites wholesale.
- Builds on ADR-061 (provider query contract), ADR-063 (critic v5, contract-demand set-aside, plan-wide revision), ADR-054/055/057.

## Decision

One rule text, `prompts.CONTEXT_RULE`, is appended to the planner, both revisers and the critic, so a revision or critique cannot strip what the planner was told to add:

| Role | Old (reference) | New (reference) | Text |
|---|---|---|---|
| Planner | `search-strategist-mcu-batch-v3` | `search-strategist-mcu-batch-v4` | v3 + `CONTEXT_RULE` |
| Slice reviser | `search-reviser-mcu-slice-v3` | `search-reviser-mcu-slice-v4` | v3 + `REVISER_CONTEXT_RULE` |
| Plan-wide reviser | `search-reviser-plan-wide-v1` | `search-reviser-plan-wide-v2` | v1 + `REVISER_CONTEXT_RULE` |
| Critic | `search-critic-v5` / `search-critic-changed-mcus-v5` | `search-critic-v6` / `search-critic-changed-mcus-v6` | v5 with its OVERCONSTRAINT sentence qualified in place, + preface + `CONTEXT_RULE` + v6 guidance |

The rule (verbatim): "Idea context rule. Every query must carry the idea's context: besides the terms of its own MCU, each query text includes at least one term that ties it to the idea as a whole, taken from the idea block, such as the idea's domain or setting, or the relationship to another MCU of the idea (for example, for a bicycle chain cleaned by a rotating brush, a query about the brush also names the chain or cycling, and a query about the chain also names the brush). A context term is plain keyword text like every other word of the query and obeys the provider query contract: no Boolean or proximity operators, no quotes or grouping, and filters stay empty."

Revisers add: "Keep the context terms when you revise a query, and give every new or rewritten query one; a correction that asks to remove a context term the rule requires does not override this rule, but a context term may be replaced by another context term from the idea."

The example is deliberately from an unrelated field: an example from the reference idea's vocabulary would bias the planner proof and pull every idea toward lighting terms. A test (`test_new_prompt_text_has_no_reference_idea_words`) checks that the text added for these versions shares no content word with the reference/smoke idea (the live smoke kit's idea text and the recorded reference decomposition) or with: occupancy, lamp, lighting, light, relay, timer, sensor, indoor, indoors, energy, PIR, motion, switch, controller.

Critic v6 qualifies v5's sentence in place, so the carve-out sits next to it: "a restricting word in a query text is OVERCONSTRAINT, except a context term the idea context rule below requires." It then adds (before the rule) "The planner and reviser received the rule below; it is part of the plan's design." and (after it) "A context term this rule requires is not OVERCONSTRAINT and not a defect: do not raise an issue asking to remove it or count it as a restricting word. When you ask for a query to be split into separate queries, ask to keep the context term in each of them. OVERCONSTRAINT still applies to restricting words the rule does not require, such as a term that is not in the idea, or several context terms that narrow one query further than the idea does. A query that lacks any term tying it to the idea is a recall and terminology problem: you may raise it as TERMINOLOGY_GAP, cite the query and ask for a context term from the idea."

### Selection (config metadata, as ADR-063)

`web/assessment.py`: `search_context_rule(execution_profile)` is true only for the reference profile; it sets `SearchStrategist(context_rule=...)` and `SearchPlanReviser(context_rule=...)`, and the reference critic version becomes `search-critic-v6`. `context_rule=True` requires the provider query contract (constructor error otherwise). With `context_rule=False` (default) every request is byte-identical to before; earlier prompt texts are pinned by SHA-256 in tests.

### Code mechanisms unchanged for v6

- `contract_demands.py` does not pin a critic version by name; the critic applies it when `v5` is true, which now means v5 or v6. The policy is not loosened: OVERCONSTRAINT and LIMIT_OR_FILTER are never set aside; a context-term OVERCONSTRAINT issue is discouraged by prompt only (deciding it in code would need the issue's prose).
- `_keep_v5` retry guard, `CRITIC_NOTES_V5` (reserved `contract_` prefix), the `search_scope` block, the research-plan-v2 requirement and the DeepSeek cap addendum apply to v6 unchanged.
- `revision.routes_revision` pinned v5 by name; it now also lists the two v6 versions, so a v6 `contract_` WARNING routes nothing (as v5).
- ADR-061's contract check (`check_unit` → `require_provider_contract`) runs on v4 planner and v4/v2 reviser output unchanged.

### Diagnostic only (not a check, gate, finding or limitation): `idea-context-terms-v1`

`research/context_terms.py`. Per MCU, the idea vocabulary (title, problem, target users/context, domains, application setting, other MCUs' labels and statements, statements of the MCU's combinations) minus the MCU's own words (label, feature concepts); a query carries context if its text shares a word with it. `Phase3ResearchComponents.prepare` writes `phase3/query_context_diagnostics.jsonl` only when the strategist has the rule: rows for stage `strategist` and `final`, each `record_kind: "diagnostic"` with the label "Diagnostic only: a lexical count recorded for review. It is not a check, gate, finding or limitation, and nothing reads it as pass or fail." and plan hash, query count, `queries_sharing_an_idea_word`, `queries_sharing_no_idea_word`. It has no pass/fail field and sits outside every check, gate, finding and limitation structure; no code reads it back (test). It never aborts a run: an error computing it is recorded as a `record_kind: "diagnostic_error"` row (error type only), and an error writing the file is logged and ignored (tests). It is not a rejection: no existing mechanism makes rejection clean (a new ADR-055 plan-check note would spend re-ask calls and could stop a unit on lexical noise; generic idea words make the check permissive, synonyms make it strict). It measures the sizing doc's pass mark offline.

## Consequences

- Every reference Phase 3 request hash, plan hash and review ID changes; the offline reference transport answers batch v4 and critic v6.
- The rule trusts the model; the critic's category is still trusted (ADR-063 known limit). A model may still file a context term as OVERCONSTRAINT; it stays MATERIAL.
- Revert: drop the commit; the reference profile returns to v3/v5/v3/v1.

## Tests

`tests/unit/research/test_search_context_rule.py` (versions, exact compositions, the shared sentence in all five texts, earlier prompts pinned, v4 planner and v4/v2 reviser requests and contract re-ask, v3 answer refused by v4 schema, critic v6 request, set-aside identical to v5 incl. OVERCONSTRAINT standing, reserved prefix, retry guard, scoped v6, plan-v2 requirement, transport cap, v6 `contract_` routing, run 10/11 review-loop shapes under v6/v2, the diagnostic and its artifact); `tests/unit/web/test_reference_composition.py` (selection).
