# ADR-127: A stated unknown withholds "new" only on the parts it concerns (research Rule 4)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's rulings of 28 Dec 2026 (18:44 and 18:53 UTC), from the owner's research (Rule 4). NOT approved. It needs its own owner card.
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

## Amendment v2: an unknown tied to no part withholds nothing (28 Dec 2026, 19:59 UTC ruling)

Rule `stated-unknown-limits-v2`, selectable instead of v1 (v1 stays selectable; naming both is refused in the record, the kit, the ports and the scope):

1. As v1 for an unknown that matches parts: those parts and the combinations holding them get `stated_unknown_new_verdict_withheld`.
2. An unknown that matches no part withholds nothing. The report lists it as a general stated unknown, with a sentence saying it is tied to no part and held nothing back. Each matched unknown is listed with the parts it limited.
3. Gate A's keyword checks still read every unknown for every target, as in v1. They remain the net for an unmatched unknown about mechanism, topology or direction.

Reasons (build thread): the research's Rule 4 says an unknown touching no part is a general limit shown in the report and does not block (its run 15 example); scoped-v1 withholds nothing for it today; and under v1 an idea that honestly states two background unknowns could never be called new anywhere. v1 does not close the wrong-part risk either. "Every unknown limits every target" is not built.

Saved runs under v2 (0 calls), parts each stated unknown limits ("none" = tied to no part, withholds nothing):
- run 11: [4, none];
- run 13: [none];
- run 15: [none];
- run 16: [1, 6, 13];
- run 17: [none, none, 5].

Run 17 with Rule 4 v2, Rule 6 v2 and Rule 7 together: no target could reach "potentially novel". The critic's note shares "timer" with four parts, so under Rule 6 it is a note scoped to parts, and any note puts the G1 limit on every target.

Residual risk: as v1 (a wrong-part match), plus an unmatched unknown that does concern a part now limits nothing beyond the keyword checks. That is the research's choice.

Tests added: an unmatched unknown leaves a part free under v2 that v1 limited; the keyword checks are unchanged; both versions refused in the scope, kit and ports; the report rows come from the same word check and are worded as general or per part.

Review of v2 (cloud, adversarial): CONFORMING WITH FINDINGS. Material: report rows were built only from scope items, so an unknown that never came back as a disagreement could limit parts with no row. Fixed: under v2 the report has one row per stated unknown, read with the same word check as Gate A. Minors fixed: an unknown widened by another source now also gets its own v2 row; the preflight check fails when both versions of a rule are named; the per-part wording says "could keep from being called new" (a part cut by the target limit was never assessed). Minor left: no web-settings test for v2 (the settings validator reads the same list as the scope model).
