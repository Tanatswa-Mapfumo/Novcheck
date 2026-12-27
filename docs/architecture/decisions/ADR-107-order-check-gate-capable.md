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

The rubric that both runs executed under selects the check, so v7 records re-verify unchanged. Choice by number (ADR-101) covers v7 and v8 (`NUMBERED_COUNTERFACTUAL_RUBRICS`).

## Consequences

- Less cautious: a part whose two runs differ only in counterfactuals that neither run could use is no longer unstable. Its other four fields must still agree.
- That part cannot be ruled already-existing or new through the counterfactual, because neither run's counterfactual can set Gate D.
- Retries are unchanged, so a retry still cannot change a verdict.

## Tests

`tests/unit/adjudication/test_order_check_gate_capable.py` covers:
- pairs that are not gate-capable: stable under v8, unstable under v7;
- a gate-capable pair that differs: unstable;
- the other fields: still compared;
- the v8 request: equal to v7's;
- `evaluate_gate_d`'s condition: unchanged.

Registry tests are updated for the compact set.
