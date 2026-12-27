# ADR-107: the judge order check counts a counterfactual difference only if it could set Gate D (judge rubric v8)

Status: Proposed (27 Dec 2026, cloud). NEEDS TANATSWA'S CARD (item 13; card sentence in next-card/later/ORDER-CHECK-AND-OPTION-B-CARD.md). It can make a part assessable that today stays undecided.

## Context

Each disputed part is judged twice, once in each argument order (`judge.compare_counterbalance`). Any difference in five fields marks the part MATERIAL_ORDER_INSTABILITY:
- accepted arguments;
- decisive evidence;
- Gate C;
- Gate D;
- the counterfactual.

In run 15, part ref_98d8 was marked unstable only because one counterfactual left "equivalent after removal" blank and the other said no. Neither could set Gate D.

## Decision

A new judge rubric, `p7-judge-rubric-v8`, has the same instruction, schema and validators as v7, so its requests are the same bytes. The compact method set selects it.

Under v8, `normalize_judge_finding` leaves out a counterfactual unless it could set Gate D. A counterfactual could set Gate D (`counterfactual.counterfactual_can_set_gate_d`) when all of these hold:
- the judge proposes SUBSTANTIVE or NON_SUBSTANTIVE;
- it says equivalence holds after removal;
- it names a nearest comparison that the judge cited;
- it lists no remaining differences.

`gates.evaluate_gate_d` now calls the same function, so the two conditions cannot drift apart.

The rubric that both runs executed under selects the check, and the store's re-verification of a frozen judge resolution (`phase7_store`) normalizes the witness under the same rubric. v7 records re-verify unchanged, and v8 records re-verify under v8. Choice by number (ADR-101) covers v7 and v8 (`NUMBERED_COUNTERFACTUAL_RUBRICS`).

## Consequences

- Less cautious: a part whose two runs differ only in counterfactuals that neither run could use is no longer unstable. Its other four fields must still agree.
- That part cannot be ruled already-existing or new through the counterfactual, because neither run's counterfactual can set Gate D.
- Retries are unchanged, so a retry still cannot change a verdict.
- When a stable v8 pair has two different counterfactuals that cannot set Gate D, the first run's counterfactual is the witness. Gate D's record therefore names its nearest comparison and removed element, which enter the Gate D ID. Gate D's state cannot come from it.

## Tests

`tests/unit/adjudication/test_order_check_gate_capable.py` covers:
- pairs that are not gate-capable: stable under v8, unstable under v7;
- a gate-capable pair that differs: unstable;
- the other fields: still compared;
- the v8 request: equal to v7's;
- the cases of the shared condition. That `evaluate_gate_d`'s condition is unchanged was checked by independent review against the parent, and by the zero-call replay of run 15's real answers.

Registry tests are updated for the compact set.
