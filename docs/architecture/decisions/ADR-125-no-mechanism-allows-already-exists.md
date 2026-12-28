# ADR-125: A part with no stated mechanism may still be found to exist already (research Rule 7)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 (18:53 UTC), after the owner's own research on verdict rules (Rule 7). NOT approved. It needs its own owner card.
- Branch: `claude/v10-research-rules`, one commit on `claude/v10-run18-sweep` (66756754).
- Amends: ADR-117 and ADR-121 (the scope sealed in the Phase 7 manifest now also carries the run's research verdict rules).
- Date: 28 December 2026.

## Context

Gate A treats a part with no mechanism as a missing field (INSUFFICIENT) or, when the part has relationships, as a clarification. Either way `input_ready` is false and the part can get no verdict, not even "already exists". The owner's research (Rule 7) says a part described only by what it is can still be compared: a source that shows the part as described shows that it exists, but nothing can show that it is new without knowing how it works.

## Decision

1. A new run setting `verdict_rules` (record key `verdict_rules`, a sorted list; kit flag `--verdict-rule`, repeatable) names research verdict rules. It needs `disagreement_scope: scoped-v1` and an approval record that names exactly the same rules. With none named, nothing is written and every byte (manifest, scope, gate ids, run settings, kit preflight, report) is unchanged. `Phase7Ports` refuses rules without scoped-v1, and a malformed `verdict_rules` value in the run settings is reported as unreadable, never dropped.
2. The rules are sealed with the run's scope (`DisagreementScope.rules`, left out of the serialized scope when empty, so every scope digest and gate id is unchanged without a rule).
3. Rule `existence-only-mechanism-v1`: at Gate A, a part (never a combination) with no mechanism gets the limit `mechanism_unstated_existence_only` instead of the missing field or the clarification. This applies whether or not an unknown says the mechanism is unknown. Gate A is then LIMITED (unless something else blocks it) and asks for no input.
4. Under that limit the policy allows only the direct "already exists" verdict: Gate C DIRECT_ESTABLISHED (a source covers the part as described) with Gate D not applicable. The partial negative (a residual difference judged non-substantive) and every positive verdict ("potentially novel", strong) are withheld. Judging whether a difference matters needs the part's working.
5. The report names the rule before any finding and states the limit in plain words on each such part.

## Cost

Freed parts may now open a neutral review where both roles agree. Under scoped-v1 the finish floor already counts two judge calls for every target (ADR-121), so the floor does not change: 0 extra calls per part on the floor. The floor is not a cap: a freed part can carry several disputes, each judged in one or two orders, so the real spend may exceed the floor's two calls per part.

## Risks

- A part described only by name ("a lamp") is now compared and can be called existing. This is intended. The report says the answer is about the part as described, and no part can be called new under the rule.
- Gate C's DIRECT_ESTABLISHED comes from the Phase 6 comparison and the judges, which read the part's statement and features. A thin statement makes a direct match easier to claim. That is the reason the partial negative is withheld.
- Other gates still read every unknown for the words "topology" and "relationship direction" (ADR-117's A5 checks). This rule changes only the mechanism check.

## Tests

`tests/unit/adjudication/test_existence_only_mechanism.py`:
- no rule: the scope serializes as before (same digest), and Gate A is unchanged;
- with the rule, a part with no mechanism is LIMITED with no missing field and no input need, and a part with a mechanism is untouched;
- the rule frees nothing that an item still blocks;
- under the limit, a direct match is still "already exists", while a partial match and a new verdict are withheld;
- unknown or repeated rule names are refused, and a live manifest carries the rule;
- the kit needs scoped-v1 and the record to name the rule, and a hand-written overlay without scoped-v1 is refused;
- the report names the rule and its limit.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS, nothing material. It confirmed that no verdict path lets such a part be called new or partially matched, that the default is unchanged, that the rule cannot be switched on without scoped-v1 and the record, and that combinations are untouched. Minors fixed: the kit's preflight adds its check line only when a rule is named; `Phase7Ports` refuses rules without scoped-v1; a malformed `verdict_rules` value is reported as unreadable; the cost wording says the floor is not a cap. Left as stated: freed parts can raise Gate D research requests that cannot change their verdict (no research escalation is configured in the web assembly today).
