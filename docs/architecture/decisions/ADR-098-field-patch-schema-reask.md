# ADR-098: A rebuttal or judge retry for a wrong enum value asks only for that field

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of 28e926f7..7b788117: CONFORMING WITH FINDINGS (minor: the task-guard step inside keep_field_correction can never refuse, so the protection is the canonical-JSON comparison alone; field_faults at phase7_store.py:797 runs outside the try; no test for a rebuttal role fault or a type fault on an enum field). 22 passed; ADR-089 list-patch regression 27 passed.
- Date: 19 December 2026
- Follows: ADR-083 (named rule), ADR-089 (patch-style list retry).

## Context

Live, 19 Dec: the Phase 7 judge's attempt 1 gave `proposed_gate_c: "UNRESOLVED"`. That value belongs to `proposed_gate_d`; gate C allows DIRECT_ESTABLISHED, SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA, NO_DIRECT_IN_REVIEWED_SCOPE, DISPUTED, UNASSESSABLE or null. Everything else in the answer was valid. The runner refused it as a schema error. Under patch-items-v1 a schema fault gets the named whole-answer retry ("the response did not match the output schema"). The model rewrote the whole answer: both challenge IDs moved to uncertain, gate C became null, and the basis IDs and the counterfactual were dropped. The judge guard refused this as a verdict change, and the run ended.

Two things went wrong. The retry asked for the whole answer, so the model drifted. And even a perfect whole answer would have been refused: the guard pins gate C, and the only way to fix gate C is to change it.

## Decision

A fifth selector value, `phase7_step_recovery_note: patch-fields-v1`, works exactly like patch-items-v1 except in one case.

**When.** Attempt 1 is a rebuttal or judge answer that fails the schema, and every schema error is on a top-level enum field of the answer model (`field_faults`). Each such field is present, and its value is not one the schema allows. At most 3 fields may be named (`MAX_PATCH_FIELDS`). The enum fields are read from the model's JSON schema: `proposed_gate_c` and `proposed_gate_d` for the judge, `role` for the rebuttal. A test pins that `StepFieldName` is exactly that set.

**Everything else keeps today's behaviour**, that is the patch-items-v1 behaviour: unparseable JSON, a missing or extra field, a nested fault, a non-enum field, more than 3 fields, a whole-answer check, and ADR-089 list rules.

**The request.**
- **Instruction** (`field_patch_instruction`): the first instruction, "\nRejected rule: the response did not match the output schema.", a fixed head saying the application keeps the answer, one line per named field with its allowed values, and a fixed tail naming the fields in order. Each allowed value is printed as JSON, taken verbatim from the output model's schema, with null last when allowed. None of the whole-answer recovery text is sent. The refused value is model text, so it never enters the instruction.
- **Context**: the usual blocks plus an untrusted `rejected_fields` block holding each named field as attempt 1 wrote it.
- **Schema**: `StepFieldPatchV1 {fields: [{field, value}]}`, where `value` is a string or null. The patch models carry no docstrings.

**Applying the patch.**
- The patch must name exactly the asked fields, in the asked order (`check_field_patch`).
- The application writes the values into attempt 1's plain JSON (`apply_field_patch`), then reads the merged answer as the runner does: from JSON, in strict mode.
- `reask_guard.keep_field_correction` then checks the result. Outside the named fields, the merged answer must equal attempt 1 byte for byte in canonical JSON. Each named field must go from a value the schema refuses to one it allows. The task's own guard (`judge_guard`, `rebuttal_guard`) then compares attempt 1, read with the corrected values, to the merged answer.
- So an invalid-to-valid change in a named field is a correction. Every other difference is still refused by the unchanged guard: a valid-to-valid change, another field, or a group or basis change. `judge_guard` itself is not changed.
- Last come the unchanged validators.

**Failures are terminal, as on any attempt 2.** That covers a patch naming other or extra fields, a whole answer instead of a patch, a value that is still refused, or a guard difference. The patch's own failures log the fixed line "Phase 7 field patch could not be applied". There is exactly one retry.

**Binding.** `SemanticExecutionRecord` gains `recovery_fields` and `recovery_field_patch`. The record also stores ADR-089's `recovery_first_response` and `recovery_first_response_hash` (attempt 1's raw answer and its audited hash, here taken from the INVALID call audit).
- Both new fields are omitted when absent, so earlier records keep their bytes.
- They appear together and never with list items. The patch's fields must equal `recovery_fields`.
- `execution.py` admits `recovery_fields` only under patch-fields-v1. The approved invocation text is then exactly `field_patch_instruction(instruction, kind, fields)`: fixed text, the named fields, and the schema's allowed values.
- The stored proposal must hold each patched value.
- On record and on load or freeze, `phase7_store` re-derives the proposal. Attempt 1 must fail the schema in exactly `recovery_fields`. The patch is applied and read strictly, unproved gate D gaps are projected, and the hash must equal `proposal_hash`.
- Under patch-fields-v1 a list rule's retry is ADR-089's list patch unchanged, and its record verifies as before.

## What does not change

No validator, guard, limit, prompt, rubric or method version changes. Attempt-1 bytes are unchanged. Every earlier selector value keeps its bytes. A one-off check on 19 Dec built one packet, then ran the live case and an ADR-089 list case under generic-v1, named-rule-v1, named-items-v1 and patch-items-v1, once on the commit before this change and once after it. Both runs gave identical request hashes and execution records. A test pins the structure: under the old values the live case still gets the whole-answer retry, and a whole answer that corrects gate C is still refused, as it was live.

## Limits

- A rebuttal `role` fault cannot reach the patch. The rebuttal guard cannot read an unknown role, so that answer still ends the step, as today.
- A type fault on an enum field, such as a number, cannot reach it under the guard either. The judge guard cannot read it.
- The model still chooses the value. In the live case, null and a valid gate C are both accepted. The judge validator then decides whether that gate C fits the rest of the answer. A null gate C may make the finding weaker, but it is the model's own answer, not one the application invents.
- Not live-tested. The tests drive the real adapter with queued answers.

## Owner card

When the judge or rebuttal gives a wrong label in one field and everything else is fine, the retry now asks the model to fix only that label instead of rewriting the whole answer. Nothing else in the answer can change, so a correct answer is no longer thrown away because the rewrite drifted.
