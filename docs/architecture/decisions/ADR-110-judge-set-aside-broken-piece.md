# ADR-110: set aside only the broken piece of a judge answer (item 10, option B)

Status: Proposed (27 Dec 2026, cloud). NEEDS TANATSWA'S CARD (item 10). The card sentence is in next-card/later/ORDER-CHECK-AND-OPTION-B-CARD.md; options are in NEVER-PASSING-RETRIES-OPTIONS.md.

## Context

Four judge mistakes can never be corrected by the one retry, because the retry guard keeps exactly the value the rule refused:
1. the counterfactual removes a difference that is not one of the nearest comparison's differences;
2. its nearest comparison is not among the cited evidence;
3. it is a counterfactual on a part with no comparison;
4. a need or research gap is filed under another part.

Under ADR-099 the answer becomes "no judge decision", and the whole answer is lost.

## Decision

A new metadata selector, `phase7_judge_set_aside=drop-v1`, is set on the reference profile's compact runners. When it is absent, every step is unchanged byte for byte.

When the judge's attempt 1 is refused by one of these exact validator messages, and its answer was kept as plain JSON with its audited hash, the application reads that answer strictly, as the store does, and removes only the broken piece:
- for rules 1 to 3, the counterfactual is set to null;
- for rule 4, the needs and gaps whose target is another part are removed, together with their IDs.

The rule messages are:
- "Counterfactual removed element is not a localized Phase 6 difference";
- "Judge counterfactual lacks its decisive nearest comparison";
- "Counterfactual equivalence needs a nearest Phase 6 comparison";
- "Proposed need/gap has foreign target".

The application also adds a fixed sentence naming what was set aside and the rule to the answer's `limitations`, which reach the frozen limiting factors and the report.

The unchanged validator then reads the rest:
- If it accepts the rest, that is the proposal. No retry is made, and no model call.
- If it refuses the rest, the step goes on exactly as before: the one retry, then ADR-099. A set-aside is never tried on an unreadable answer or after the model configuration changed.

The execution record stores `recovery_set_aside` (rule and piece) with attempt 1's answer and hash.

The store accepts a set-aside only when all of these hold:
- the stored answer is this call's own answer (its response hash);
- the committed judge configuration selects drop-v1;
- attempt 1's stored answer really breaks the recorded rule, checked with its choices written out;
- removing that piece, read as the adapter read it, re-derives the stored proposal hash.

## Consequences

Less cautious: a part whose judge answer is fine except for one broken detail is judged instead of left without a judge decision. Its argument groups and its Gate C proposal are used.

It cannot be ruled already-existing or new on Gate D through the removed counterfactual, because Gate D stays unresolved without one. A removed need belonged to another part, and this part's result never read it.

Only content is removed. Nothing is added or rewritten except the fixed limitation sentence. A retry still cannot change a verdict.

If the owner sees a broken counterfactual as a sign that the whole answer is unreliable, keep ADR-099 alone: the owner's call.

## Tests

`tests/integration/test_phase7_judge_set_aside.py`:
- a broken counterfactual is set aside, with 2 judge calls and no retry, and the run freezes and reloads with the sentence in its limitations;
- without the selector, the same answer is retried and recorded as no decision;
- the store refuses another rule, another proposal, another answer, a piece that was not broken, and a missing configuration or one without the selector;
- when the rest still fails, the retry and ADR-099 run as before;
- foreign gaps are removed while the part's own gaps are kept;
- an unknown selector value is refused.

`test_reference_composition` checks:
- drop-v1 is on the reference profile's compact runners only.
