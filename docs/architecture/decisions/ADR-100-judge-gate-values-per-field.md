# ADR-100: The judge rules give each gate field its own allowed values

- Status: **Proposed**. Needs the owner's card. Branch `claude/v5-wip`.
- Date: 19 December 2026
- Follows: ADR-072 (stated output rules), the third try at finishing run 15.

## Context

The third try (19 Dec, 13:19 to 13:30 UTC) stopped at the first judge. The judge answered `proposed_gate_c` "UNRESOLVED", which is not one of that field's values. Its retry rewrote the whole answer and was refused.

The judge's own rules invited the slip. Rule (9) (judge-gates) ends: "Otherwise leave them null or use DISPUTED, UNASSESSABLE or UNRESOLVED." "Them" means both gate fields at once. But UNRESOLVED is a value of `proposed_gate_d` only, and DISPUTED is a value of `proposed_gate_c` only. The allowed values otherwise appear only in the JSON schema at the end of the instruction.

Sweep of every enumerated field of the rebuttal and judge answers (the sent requests of 19 Dec): gap_type, material_gate, priority, requesting_stage, missing_external_fact_type, role, evidence families, proposed_gate_c and proposed_gate_d. Only this sentence names a value for a field that does not take it. Every other mention in the rules is correct.

## Decision

Judge method `p7-judge-rubric-v6` is v5 with that one sentence replaced. The new sentence says which value each field may use instead, then lists each field's allowed values exactly as the schema has them:

> Otherwise leave proposed_gate_c null or use DISPUTED or UNASSESSABLE, and leave proposed_gate_d null or use UNRESOLVED. proposed_gate_c takes only DIRECT_ESTABLISHED, SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA, NO_DIRECT_IN_REVIEWED_SCOPE, DISPUTED, UNASSESSABLE or null (never UNRESOLVED); proposed_gate_d takes only SUBSTANTIVE, NON_SUBSTANTIVE, UNRESOLVED, NOT_APPLICABLE_TO_DIRECT or null (never DISPUTED).

- The schema and the validators (VALIDATORS_V2) are unchanged.
- The compact method set uses v6. v5 stays registered, so answers recorded under it verify on load.
- A test checks that v6 differs from v5 only in that sentence, and that the lists equal the schema's enums.

## Consequences

- Judge requests change (new instruction hash d7ad576b…b5a8). First passes and rebuttals are unchanged.
- The slip is less likely. ADR-098 (field patch) and ADR-099 (record and continue) handle it if it still happens.
