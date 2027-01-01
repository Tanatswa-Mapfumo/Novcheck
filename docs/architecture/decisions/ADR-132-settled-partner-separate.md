# ADR-132: A part with its own settled match is never also "contained" in another part

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm2Wy28mZQykR2W52n1eMEw1, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmQ4fjy4uaNPzBGkZwf969qU: Tanatswa, 31 Dec 2026 20:55 UTC, option "Yes, merge and run the test"; merged on main by fast-forward to d5250839. Earlier: Built at 0 paid calls on the build thread's request after the Mac's and the cloud's independent gold labels for run 18 (29 Dec 2026). NOT approved for use or merge: it changes what reaches reconciliation, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-pair-guard`, on `claude/v11-typed-parts` (450e09b3), which is on main e49170a.
- Amends: ADR-120 and its amendment (call-confirmed-v2). Uses ADR-125's `verdict_rules`; rule name `settled-partner-separate-v1`, refused without `call-confirmed-v2`.
- Date: 29 December 2026.

## Context

Run 18 (29 Dec, stopped at the finish check) had a pair problem in its saved alignment. Reading A's timer was paired with reading B's switch as RIGHT_SUBSUMES_LEFT ("the timer is contained in the switch"). Both labellers' gold says they are different parts.

- The call did not settle this pair. The deterministic feature rule did: A's parts have no features, and an empty feature set is contained in any other set whenever the two parts share a quoted sentence.
- Both parts already had their own settled partner: the timer with B's timer, and the switch with B's switch. Both pairs are tied, and the call settled them with names to corroborate.
- No harm was done live: nothing merged, the graph kept both parts, and there was no verdict. But a reconciliation plan reading the pair could merge the two parts or drop one.

ADR-120 already handles the UNRESOLVED form of this: an unmapped pair whose two parts each have a settled partner is SEPARATE_PARTS_SHARED_TEXT, shown to the reader and not counted. The SUBSUMES form was left out.

## Decision

Rule `settled-partner-separate-v1`, named in `verdict_rules` with `call-confirmed-v2`. It is applied at alignment.

- A LEFT_SUBSUMES_RIGHT or RIGHT_SUBSUMES_LEFT pair becomes SEPARATE_PARTS_SHARED_TEXT when all of these hold:
  - its "contained" part has no features at all, so the containment rests on a shared quoted sentence alone (a containment resting on real features is left as it is);
  - the call did not map it;
  - each of its two parts has a settled partner other than the other part;
  - at least one of those settlements was the call's.

  These are the same conditions ADR-120 uses for an UNRESOLVED pair.
- EQUIVALENT, OVERLAPPING and DISTINCT pairs are unchanged. So is any pair where a part has no settled partner (the containment may be its one real match).
- A call that maps nothing changes nothing.
- Refused, in all four checks and in the pipeline: the rule without `call-confirmed-v2`.
- The reader report names the rule.

Without the rule every byte is unchanged.

Of the guards the Mac proposed, this one was chosen:

- "No SUBSUMES when either side has no features" would hit every true pair on run 18. Reading A's parts there all have no features, so the result would rest on the call alone.
- "One side's quotes wholly inside the other's" depends on how the readings quote. That changes from run to run.
- The settled-partner test uses only what the pairing has already decided, and it only ever moves a pair to "shown, not counted".

## Effect on the gold (0 calls; ids and counts only; saved call and gold-true projected call)

| Run | True pairs settled (with and without the rule) | Non-gold contained pairs | Pairs changed |
|---|---|---|---|
| 15 | 5 of 5 | 0, 0 | none |
| 16 | 3 of 6 saved, 4 projected | 1, 1 | none |
| 17 | 3 of 5 saved, 5 projected | 0, 0 | none |
| 18 | 5 of 5 | 1 to 0 | A timer / B switch: SUBSUMES to SEPARATE |

- No true pair is lost or changed.
- Run 17's one-to-many case (the supply inside B's sensor) is unchanged.
- The pair left on run 16 is the two readings' stated-unknowns candidates. Neither has a settled partner, so the rule leaves it, and it is not a different-part pair.

## Risks

- **What it changes is what the reconciliation plan, its critic and the reader see.** No gate moves. SUBSUMES was never an unresolved item (only DISTINCT and UNRESOLVED are), and both SUBSUMES and SEPARATE give the same minor-disagreement stability. So the planner reads "separate" where it read "contained", and it is less likely to merge or split the two parts. The planner prompt does not explain the SEPARATE label; it already does not under ADR-120.
- **A real one-to-many case with an empty contained side can be shown as separate.** The review reproduced this: a featureless "assembly" quoting two sentences, whose own partner was also settled. There the SUBSUMES label pointed the wrong way (it said the actuator contained the assembly), so the signal lost was already wrong. Both parts stay listed.
- **It depends on the settled pairs being right.** A wrong settlement would make a true containment look separate. ADR-120's tie corroboration is the guard there.

## Tests

`tests/unit/mcu/test_alignment_settled_separate.py`:

- Without the rule, the run 18 shape stays contained.
- With the rule, the cross pair is separate and the true pairs are unchanged.
- A silent call changes nothing.
- A part without a settled partner keeps its contained pair.
- A containment resting on real features is left as it is.
- The rule is refused without call-confirmed-v2 (alignment, scope, kit, settings).

## Review

One adversarial round (cloud, 29 Dec): CONFORMING WITH FINDINGS, none material. The one-to-many case it reproduced led to the empty-contained-side condition. The Risks text was corrected (no gate moves). The settings refusal now has a test. The ports and pipeline refusals are not tested on their own; they mirror the same check.
