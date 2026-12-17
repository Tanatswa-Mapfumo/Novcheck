# ADR-074: Name the items at fault in the fixed-note re-asks before the final stage

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmX2Rioo5GmuPXoTf3JG5jsK answered 2026-12-16T21:56:06Z (answer cmsg_013vPvbKqECnSwXDG4Wp1FhmDjLmdYVu11aWNKE19K3K9F): "Fixes downloaded, use them in run 13". Independent review on the Mac: CONFORMING (every printed mcuref_ ID traced to the application's inventory, source_inventory.py:55 / hashing.py:34-36; no model text reaches a re-ask; legacy bytes unchanged). Merged into main as 0665877.
- Follow-ups (minor, docs and wording): the status scope line omits the mcuref_ IDs; the decomposition excerpt RULE is also appended to the seven graph messages (decomposition_faults.py:25); the plan_faults.py:4 docstring names unit_detail for unit_faults.
- Date: 16 December 2026
- Extends: ADR-073 (the `detail` hook of `run_with_reask`) to four more steps. Amends ADR-053 (reconciliation plan), ADR-055 (research-plan re-ask) and ADR-056 (shared step retry) only in the text of a re-ask; the native recovery of `AlphaSemanticRunner` gets the same addition for the reference profile only.
- Development note: [review-named-support-20261216](../../development/review-named-support-20261216.md) (ranking).

## Context

Every re-ask before the final stage told the model which rule it broke but not which item broke it. Run 12 showed the cost: with nothing to locate, the model returned the same answer. Live run 5 ended on the research-plan relationship rule (9 queries of one unit), and runs 1 and 2 ended on reconciliation plan rules (18 misused feature attachments; 46 resolutions of non-candidates). The audit ranked these fixed-text re-asks by how likely they are to end a run: research planning, decomposition grounding, reconciliation plan, normalization attribution.

## Decision

1. **One pattern.** For a re-ask only, a fault locator re-runs the one rule the check raised, item by item, with the validator's own predicates, and lists each item at fault: " Items at fault: <item>: <fixed reason>; ... ." plus a fixed one-line rule. At most 12 items, then "and N more" (`runtime/semantic/fault_text.py`).
2. **What may appear.** List positions (`intents[4]`, `candidates[1].mcu.mechanism`, `groups[0].materials[2]`), schema field names, schema enum values (evidence family, query family, material field), application-generated inventory reference IDs (`mcuref_` hashes) and fixed phrases. Never model text: no query_id, query text, term, MCU, feature, group or combination ID, value, rationale or excerpt.
3. **Never blame a valid item.** An item is named only when the validator's predicate rejects it. Later items that break the same rule are named too.
4. **Steps.**
   - Research planning, slice revision and plan-wide revision (`research/plan_faults.py`): all 15 plan-check messages and the plan-wide slices message.
   - Decomposition A and B (`mcu/decomposition_faults.py`): the six grounding messages and the seven graph messages.
   - Normalization (`intake/normalization_faults.py`): the attribution message and the per-field value message.
   - Reconciliation plan (`mcu/reference_plan_faults.py`): 14 structural messages (resolution inventory, duplicate and foreign groups, context discard, unrouted and unbound groups, context material, context feature attachments and their targets, label, duplicate material binding, literal span, material reference, statement). The other plan messages keep the fixed note alone.
   - The excerpt reasons of ADR-073 move to `intake/excerpt_faults.py`, unchanged.
5. **Unchanged.** Prompts, schemas, validators, verdict and fact guards, call caps, time limits, journals and first-attempt requests. A locator error leaves the fixed note alone. Decomposition and normalization details are added only when `step_guards` is set (reference profile); the legacy profile's re-ask bytes are unchanged.

## Evidence (offline, no paid calls)

- Run 5's saved answers (current code, per unit): 13 of 14 plan and revision answers pass; the last revision of unit 4 is rejected on the relationship rule and the re-ask names its 9 RELATIONSHIP queries with the reason.
- Runs 1 and 2's saved plans (public fixtures `live_smoke_02`, `live_smoke_03`): the re-ask names all 18 feature attachments and the 46 resolutions of non-candidates (12 shown, then "and 34 more").
- Run 11 had no rejection before Phase 7; run 12's only one before the review was a schema rejection, whose path was already named.
- Tests: `tests/unit/research/test_plan_faults.py`, `tests/unit/web/test_native_named_faults.py`, `tests/unit/mcu/test_reference_plan_faults.py`.

## Consequences

- Only second requests change, and only when a noted rule is broken. Each re-ask grows by up to about 3 KB.
- If rejected: drop the `detail` arguments and the `_native_detail` term; nothing stored depends on them.

## Not decided here

- Review context-binding format slips stay terminal (options note `/mnt/project-files/named-reasks/RANK1-OPTIONS.md`, needs the owner).
- Alignment, critique, family applicability and sufficiency re-asks keep fixed notes (ranks 6 to 9); see ADR-075.
