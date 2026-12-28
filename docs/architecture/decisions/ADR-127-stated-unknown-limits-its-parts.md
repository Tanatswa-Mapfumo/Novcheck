# ADR-127: A stated unknown withholds "new" only on the parts it concerns (research Rule 4)

- Status: **Proposed**. Built at 0 paid calls on the build thread's rulings of 28 Dec 2026 (18:44 and 18:53 UTC), from the owner's research (Rule 4). NOT approved. It needs its own owner card.
- Branch: `claude/v10-research-rules`, one commit after ADR-126 v2.
- Amends: ADR-117 V1 and Gate A's text checks; uses ADR-125's `verdict_rules` and ADR-126 v2's matching.
- Date: 28 December 2026.

## Context

Under scoped-v1 an unknown the idea states (`cir.unknowns`) is not a disagreement (ADR-117 V1), so it blocks nothing. Gate A's text checks still read every stated unknown for every target: the word "mechanism" (a part with no mechanism becomes a missing field) and the word "topology" (a combination's topology becomes a missing field). The research (Rule 4) says a stated unknown is a limit on the parts it concerns. Those parts cannot be called new, they can still be found to exist, and other parts are untouched.

## Decision

Rule `stated-unknown-limits-v1`, named in `verdict_rules` (needs scoped-v1 and the record):

1. At Gate A each stated unknown is matched to parts with ADR-126 v2's matching (a single word on id, label, feature concepts or a combination label; a two-word phrase on a statement).
2. A target is limited by a stated unknown if the unknown reaches the target's part or one of a combination's members, or if it reaches no part at all (then every target is limited).
3. Each such target gets the limit `stated_unknown_new_verdict_withheld`. Under it the policy withholds every new verdict. Both "already exists" verdicts stay possible.
4. The rule only adds a limit. Gate A's keyword checks ("mechanism", "topology", "relationship direction") still read every stated unknown for every target, as before. Narrowing them was built first and then removed after review: an unknown matched to the wrong part could free a combination's missing topology.
5. The report names the rule, and each limited part gets its own sentence.

Without the rule nothing changes.

## Effect

The rule is only stricter than scoped-v1 today. Under scoped-v1 a stated unknown never withholds a verdict. Under this rule it withholds "potentially novel" on the parts it matches, or on every target when it matches none. What the research gains here is that other parts are not limited.

Saved runs (0 calls), giving the parts each stated unknown reaches (0 means it reaches every target):
- run 11 (5 parts): [4, 0];
- run 13 (5 parts): [0];
- run 15 (5 parts): [0];
- run 16 (24 parts): [1, 6, 13];
- run 17 (12 reconciled parts): [0, 0, 5].

So on run 17, two of the idea's three stated unknowns match no part and would withhold "new" everywhere.

## Risks

- The matching residual risk of ADR-126 v2 applies. An unknown worded without any part's words limits every target; that is the safe side. An unknown that shares a word with a *different* part limits only that part. The part it really concerns can then still be called new. Example: an unknown about how a device moves liquid matches only the housing part, not the rotor. Making every stated unknown limit every target would close this, but it would undo the rule.
- An unknown that names a part by its word, but really concerns the whole arrangement, limits only that part and the combinations holding it. The whole-configuration combination holds every part, so it is limited too.

## Tests

`tests/unit/adjudication/test_stated_unknown_limits.py`:
- no rule gives no change;
- an unknown reaches only the parts it matches, and the fixture's unmatched unknowns reach every target;
- an unknown about the sensor part leaves the other part free, while a combination holding the sensor part is limited;
- the limit withholds the new verdict and keeps both "already exists" verdicts.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS. Material: the first build also narrowed Gate A's keyword checks, so an unknown matched to the wrong part could free a combination's missing topology. Fixed by removing the narrowing; the rule now only adds a limit. The wrong-part case for the "new" limit is stated as a risk. Minors resolved by the same change: a disagreement text with several sources, and the untested keyword narrowing.
