# ADR-083: A rebuttal or judge re-ask names the rule attempt 1 broke

- Status: **Proposed**. Needs the owner's card. Branch `claude/p7-step-named-rule` on `claude/job-continuation` 376b1e7 (main 23ce483). Independent of ADR-082.
- Date: 18 December 2026
- Follows: ADR-056 (guarded Phase 7 retries), ADR-072 (named-rule-v1 batch re-ask), ADR-080.

## Context

Since ADR-072 a batch role re-ask names attempt 1's rule. Rebuttal and judge calls do not: `Phase7ModelAdapter._run` (`phase7_model_adapter.py:212`) appends only the fixed `RECOVERY_INSTRUCTION` ("The previous response failed strict validation…"). The model is not told what failed, and nothing tells it which facts the ADR-056 guard pins (`reask_guard.rebuttal_guard`, `judge_guard`). A retry that guesses wrong either repeats the fault (the run ends) or changes a pinned fact (STEP_VERDICT_CHANGED, the run ends). Run 15's continuation reaches 2 rebuttal and 6 judge calls, so this is the next blind retry on the path.

## Decision

A new configuration selector, `phase7_step_recovery_note` in the call metadata (`generic-v1` when absent, or `named-rule-v1`). The reference profile sets it on the rebuttal and judge runners only (`web/assessment.py` `runner(compact_role=True)`; `scripts/job_continuation.py` mirrors it). Under `named-rule-v1`, attempt 2 of `phase7_rebuttal` and `phase7_judge` appends, after `RECOVERY_INSTRUCTION`:

```
Rejected rule: <rule>. A retry may not add, remove or change any finding.<keep>
```

- **The rule** is derived from attempt 1's exception (`step_recovery.step_rejected_rule`). A packet check rejection is named only when it is a plain `ValueError` whose text is exactly a `PHASE7_MESSAGES` constant. A schema rejection is named by the single model-validator constant, or the shared constant if every error is the same one, as in the batch path. Anything else becomes one of two fixed phrases: "the response did not match the output schema" or "an unnamed validation check". Model or runtime text never enters an instruction.
- **The keep line** lists exactly what each task's guard compares:
  - Rebuttal: the role, the target, and needs and gaps.
  - Judge: the argument groups, `proposed_gate_c` and `proposed_gate_d`, the held `phase6_basis_ids`, the counterfactual's presence, removed element, conclusion and nearest comparison, and needs and gaps.

  The keep line never invites a change the guard refuses. This is the lesson from ADR-075.
- **Prosecution and defence** single-target calls keep the generic recovery under the selector. The reference profile runs them as batches (ADR-072/080).
- **Store binding** (`adjudication/execution.py`): the approved invocation texts now come from `step_recovery.approved_invocation_texts`.
  - Without the selector, or for role kinds, the set is unchanged: the first instruction plus the generic recovery.
  - For a named rebuttal or judge configuration, the set is the first instruction plus one named recovery per `ALLOWED_RULES` entry, with that task's keep line.
  - The generic recovery, free text and another task's keep line are refused.
  - An unknown selector value is refused.

## What does not change

- No validator, guard, limit, prompt, method version or attempt-1 byte changes.
- Absent the selector, every attempt keeps its exact bytes.
- The selector is part of the call configuration, so it is in `model_config_id`. Stored runs before this ADR therefore keep validating as generic, and a new run's configuration says which note it used.
- The re-ask note journal (ADR-077) already starts at `RECOVERY_INSTRUCTION`, so it journals the named text.

## Limits

- Naming narrows the retry but cannot force it. Run 15's batch attempt 2 had the keep sentence and still dropped needs.
- A judge whose fault is a pinned field cannot repair it: an unproved gate C is pinned. That case is ADR-082.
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
- a named judge execution carrying an approved text.

`test_reference_composition` checks the runner metadata.
