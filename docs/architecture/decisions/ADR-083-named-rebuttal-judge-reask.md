# ADR-083: A rebuttal or judge re-ask names the rule attempt 1 broke

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmQf8mFcJBnub99MTNMHpGQ5 answered 2026-12-18T21:44:55Z ("Done, finish run 15 (up to 24 calls)": the Mac reviews the fix, then carries run 15 on from its saved evidence to a report) and the owner's message "do it now" (2026-12-18T21:45:05Z). Independent Mac review 18 Dec: CONFORMING WITH FINDINGS (minor: the first-request test compares the system text only; a missing rule ends the run rather than falling back, fail-closed; reask_guard.py changes are docstrings only). Merged into main as 1dc0c75 (ADR-082 excluded). Earlier history: Branch `claude/p7-step-named-rule` on `claude/job-continuation` 376b1e7 (main 23ce483). Independent of ADR-082.
- Date: 18 December 2026
- Follows: ADR-056 (guarded Phase 7 retries), ADR-072 (named-rule-v1 batch re-ask), ADR-080.

## Context

Since ADR-072 a batch role re-ask names attempt 1's rule. Rebuttal and judge calls do not: `Phase7ModelAdapter._run` (`phase7_model_adapter.py:212`) appends only the fixed `RECOVERY_INSTRUCTION` ("The previous response failed strict validation…"). The model is not told what failed, and nothing tells it which facts the ADR-056 guard pins (`reask_guard.rebuttal_guard`, `judge_guard`). A retry that guesses wrong either repeats the fault (the run ends) or changes a pinned fact (STEP_VERDICT_CHANGED, the run ends). Run 15's continuation reaches 2 rebuttal and 6 judge calls, so this is the next blind retry on the path.

## Decision

A new configuration selector, `phase7_step_recovery_note` in the call metadata (`generic-v1` when absent, or `named-rule-v1`). The reference profile sets it on the rebuttal and judge runners only (`web/assessment.py` `runner(compact_role=True)`; `scripts/job_continuation.py` mirrors it). Under `named-rule-v1`, attempt 2 of `phase7_rebuttal` and `phase7_judge` appends, after `RECOVERY_INSTRUCTION`:

```
Rejected rule: <rule>. A retry may not add, remove or change any finding.<keep>
```

- **The rule** is derived from attempt 1's exception, on the path that rejected it (`step_recovery.step_rejected_rule`). A packet check rejection is named only when it is a plain `ValueError` whose text is exactly a `PHASE7_MESSAGES` constant. A schema rejection is named by the single model-validator constant, or the shared constant if every error is the same one, as in the batch path. Anything else becomes one of two fixed phrases: "the response did not match the output schema" or "an unnamed validation check". Model or runtime text never enters an instruction.
- **The keep line** lists exactly what each task's guard compares:
  - Rebuttal: the role, the target, and needs and gaps.
  - Judge: the argument groups (an argument listed in two groups may move only to uncertain, as the guard allows), `proposed_gate_c` and `proposed_gate_d`, the held `phase6_basis_ids`, the counterfactual's presence, `removed_element`, `substantial_equivalence_after_removal` and, only when the packet holds it, `nearest_comparison_id`, and needs and gaps.

  The keep line never invites a change the guard refuses. This is the lesson from ADR-075.
- **Prosecution and defence** single-target calls keep the generic recovery under the selector. The reference profile runs them as batches (ADR-072/080).
- **Store binding** (`adjudication/execution.py`): the approved invocation texts now come from `step_recovery.approved_invocation_texts`.
  - Without the selector, or for role kinds, the set is unchanged: the first instruction plus the generic recovery.
  - For a named rebuttal or judge configuration, the set is the first instruction plus one named recovery per `ALLOWED_RULES` entry, with that task's keep line.
  - The generic recovery, free text and another task's keep line are refused.
  - An unknown selector value is refused for every kind.

## What does not change

- No validator, guard, limit, prompt, method version or attempt-1 byte changes.
- Absent the selector, every attempt keeps its exact bytes.
- The selector is part of the call configuration, so it is in `model_config_id`. Stored runs before this ADR therefore keep validating as generic, and a new run's configuration says which note it used.
- The re-ask note journal (ADR-077) already starts at `RECOVERY_INSTRUCTION`, so it journals the named text.

## Limits

- Naming narrows the retry but cannot force it. Run 15's batch attempt 2 had the keep sentence and still dropped needs.
- A fault in a pinned field cannot be repaired by any retry, named or not, so the run still ends there:
  - a judge's unproved gate C (handled by ADR-082 instead);
  - a need or gap with a foreign target ("Proposed need/gap has foreign target"), because the guards pin need and gap targets on both tasks ("Input clarification scope differs from packet" is not listed: it can only fire on assessment, context or snapshot IDs, which are not pinned);
  - a rebuttal whose own target is not in the packet ("Role proposal scope differs from the case packet"), because the target is pinned;
  - a judge counterfactual whose nearest comparison is held but not decisive ("Judge counterfactual lacks its decisive nearest comparison") or whose removed element is not a localized Phase 6 difference (that check is not a `PHASE7_MESSAGES` constant, so it is named as "an unnamed validation check"), because the held nearest comparison, the removed element and the counterfactual's presence are pinned.
- Item 2(b), naming the exact IDs for ID-list rules (judge `phase6_basis_ids`, rebuttal links), follows as its own ADR in the ADR-080 pattern.

## Tests

`tests/unit/adjudication/test_step_named_rule.py` covers:
- the exact rebuttal and judge attempt-2 bytes;
- the schema phrase, with no model text;
- legacy bytes without the selector, and an unchanged first request;
- role calls staying generic;
- selector and rule refusal;
- the approved text sets;
- the store accepting a named rebuttal and refusing generic-under-named, free text, another task's keep line, and a named text under a generic configuration;
- a named judge execution carrying an approved text (the judge store document wraps the finding; the same function decides both kinds);
- rule derivation: single and shared model-validator constants, mixed or free text, a ValueError subclass, and a packet-check error chained from a schema error;
- the judge keep line allowing what `judge_guard` allows (a doubly listed argument settling as uncertain, an unheld nearest comparison changing);
- an unknown selector refused by the store for every kind.

`test_reference_composition` checks the runner metadata, and `test_job_continuation` checks that the script mirrors it.

## Review

Independent review 18 Dec: CHANGES REQUIRED. The judge keep line forbade the guard-allowed fixes for two rules; it used "conclusion" for `substantial_equivalence_after_removal`; pinned need and gap faults were missing from Limits; an unknown selector was accepted for role kinds in the store; the schema cause was read on the packet-check path; and there were test gaps. All are fixed. Re-review: CONFORMING WITH FINDINGS (two more pinned judge counterfactual faults and a rebuttal scope fault missing from Limits, one listed rule actually repairable, the store's unknown-selector test bypassed the store, two stale guard docstrings); all fixed.
