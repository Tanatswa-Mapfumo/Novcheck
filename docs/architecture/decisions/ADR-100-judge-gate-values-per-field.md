# ADR-100: Judge rubric v6 states each rule against the exact choices it checks

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of 05d2213c..9f302881 (without job_continuation.py and web/assessment.py): CONFORMING WITH FINDINGS (minor: the range also carries the ADR-098 x ADR-099 refused-field-patch recording, untested; no adapter test that a v6 request carries both blocks and v5 does not, nor a byte test that first-pass and rebuttal requests are unchanged; rule=str(rule) would turn None into "None"; stale registry comment and test docstring). 63 passed (run by the Mac).
- Date: 19 December 2026
- Follows: ADR-072 (stated output rules), the third try at finishing run 15.

## Context

The third try (19 Dec, 13:19 to 13:30 UTC) stopped at the first judge. The judge answered `proposed_gate_c` "UNRESOLVED", which is not one of that field's values. Its retry rewrote the whole answer and was refused.

The judge's own rules invited the slip. Rule (9) (judge-gates) ends: "Otherwise leave them null or use DISPUTED, UNASSESSABLE or UNRESOLVED." "Them" means both gate fields at once. But UNRESOLVED is a value of `proposed_gate_d` only, and DISPUTED is a value of `proposed_gate_c` only. The allowed values otherwise appear only in the JSON schema at the end of the instruction.

Sweep of every enumerated field of the rebuttal and judge answers (the sent requests of 19 Dec): gap_type, material_gate, priority, requesting_stage, missing_external_fact_type, role, evidence families, proposed_gate_c and proposed_gate_d. Only this sentence names a value for a field that does not take it. Every other mention in the rules is correct.

## Decision

Judge method `p7-judge-rubric-v6` is v5 with three sentences replaced and two judge-only context blocks added. No check, guard, schema or stored data changes.

### 1. Gate values per field

v5's rule (9) sentence is replaced. The new sentence says which value each field may use instead, then lists each field's allowed values exactly as the schema has them:

> Otherwise leave proposed_gate_c null or use DISPUTED or UNASSESSABLE, and leave proposed_gate_d null or use UNRESOLVED. proposed_gate_c takes only DIRECT_ESTABLISHED, SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA, NO_DIRECT_IN_REVIEWED_SCOPE, DISPUTED, UNASSESSABLE or null (never UNRESOLVED); proposed_gate_d takes only SUBSTANTIVE, NON_SUBSTANTIVE, UNRESOLVED, NOT_APPLICABLE_TO_DIRECT or null (never DISPUTED).

- The schema and the validators (VALIDATORS_V2) are unchanged.
- The compact method set uses v6. v5 stays registered, so answers recorded under it verify on load.
- A test checks that v6 differs from v5 only in the sentences named here, and that the lists equal the schema's enums.

### 2. Counterfactual choices (second fault of 19 Dec)

Judge 1's attempt 1 also failed "Counterfactual removed element is not a localized Phase 6 difference". The rule was stated, but the valid strings were visible only inside raw comparison fields: for the nearest comparison, 7 missing elements (one repeated, several of the form "X: X."), 3 relationships in `ref_feature_<id>` form and one 509-character joined configuration gap. The judge wrote the readable "Sensor enables Timer.", which is none of them.

- v6 requests carry a `counterfactual_choices` block: per comparison of the target, the sorted set `validate_counterfactual` accepts (`counterfactual_choices` in counterfactual.py; the validator keeps its own computation).
- Rule (10) now says: copy removed_element exactly from that comparison's choices, put every other choice in remaining_differences, give counterfactual null when none fits; a comparison with an empty list cannot be nearest.
- A test proves every listed choice, with all others remaining, passes the unchanged validator, and that a reworded choice is still refused.

### 3. One target, and the basis IDs listed

From the rules table's new "stated in request" and "choices visible" columns (docs/architecture/judge-rules-table.md, gaps section): the judge was never told in plain words which target its finding, needs and gaps are for, and the allowed basis IDs were not labelled.

- v6 requests carry a `basis_choices` block with exactly `judge_basis_ids` (the set the validator and the retry guard read).
- The judge-basis sentence now names the one target (the target_id of both blinded arguments and of basis_choices) and says phase6_basis_ids hold only IDs listed in basis_choices, copied exactly.

### Not done here (left for a later card)

- The rebuttal's role and target are only implied (rules table gaps). Changing the rebuttal instruction would change the rebuttal request bytes, so a fourth try could no longer reuse the 19 Dec rebuttals at 0 calls.
- A whole-answer retry does not show attempt 1's answer although the keep line asks to keep its values (a `previous_answer` block). This changes approved retry text and needs its own selector.
- Retries that can never pass: for a bad removed_element, a foreign need target and two more rows the guard keeps the very value the validator refused. Only a guard change fixes these; under ADR-099 they are recorded as no decision.

## Proof on 19 Dec's real answer (zero calls)

- Carry-on render from probe-02 on this branch: first passes and rebuttals reused at 0 calls; rebuttal requests byte-identical to the third try's; first-pass pins d3ce3ef3…35c3 / 6e51c7b5…221a; the first judge request holds basis_choices and counterfactual_choices.
- Judge 1's real answer checked against the v6 blocks: its basis IDs are all in basis_choices and every target ID is the judged target. Its two faults are exactly the two rules v6 now states with choices.
- Replay with judge 1's real answer corrected only as the v6 request says (gate C from gate C's own list; the counterfactual copied from counterfactual_choices; everything else unchanged): accepted at attempt 1, no retry; the run freezes (12 calls in replay).
- Replay with the real answer unchanged and a refused field patch: recorded as no judge decision (ADR-099) and the run freezes (13 calls).

## Consequences

- Judge requests change (new instruction hash 81eee752…cc0e). First passes and rebuttals are unchanged.
- The slip is less likely. ADR-098 (field patch) and ADR-099 (record and continue) handle it if it still happens.

## Card sentence

The judge's instructions now list the allowed labels for each of its two verdict fields separately, show the exact list of differences and evidence IDs it may name, and say which part it is judging, so it can copy them instead of guessing. No check is loosened.
