# ADR-120: Call-confirmed pairing (selector part-scope-v3)

- Status: **Proposed**. Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 14:15 UTC. NOT approved: selecting `part-scope-v3` in a run, and merging, need the owner's own card.
- Branch: `claude/v10-call-confirmed-pairing`, one commit on ADR-119 (`claude/v10-structural-set-aside`).
- Supersedes, for part-scope-v3: ADR-118's acceptance, drop and veto rules. ADR-118's wording notes and report lines are kept. Part-scope-v2 keeps ADR-118 exactly as reviewed.
- Date: 28 December 2026.

## Context

ADR-118 paired parts by score, with the alignment call used only as a veto. Four review rounds showed that every score-only rule can be bent:
- a cross pair winning on excerpts;
- a whole-architecture OVERLAPPING pair;
- an original SUBSUMES pair acting as a wrong "partner".

On run 17, R1 alone left 10 of 12 pair items. The build thread asked for one clear rule in place of a tie-break, a cross-pair rule and a request change stacked as patches. In this rule the call decides, the score only guards, nothing is dropped, and a silent call changes nothing.

## Decision

Under `part-scope-v3` only (alignment rule `call-confirmed-v1`, `apply_call_confirmed`):

1. **What the call sees.** The call checks every original pair the deterministic rule judged UNRESOLVED, OVERLAPPING or SUBSUMES. It does not check EQUIVALENT or DISTINCT pairs.
   - Prompt `alignment-v3`, block `pairs_to_check`.
   - The answer schema is unchanged.
   - The reference check and the retry note accept exactly the listed pairs.
   - Each extra pair adds about 15 request tokens.
   - The original rule's request is byte-identical.
2. **Settled.** A pair is settled when either of these holds:
   - the original rule judged it EQUIVALENT, and neither part is in another EQUIVALENT pair (the later "Ambiguous multiple matches" step would demote both; review M2); or
   - the call mapped it one to one, and all of the following are true:
     - neither part is mapped in any other pair;
     - neither part is in an original EQUIVALENT pair with another part;
     - it is best or tied-best by `match_score` among all original pairs of each of its parts;
     - its feature pairs name real features of both parts, one to one by id and by A's concept name: at least one when both parts have features, none when either has none (reviews M3 and N1).

   The score is a guard only and never pairs anything by itself, so a tie is broken only by the call. A call-settled pair's relation comes from features and links alone, by the original rules without the free-text comparison. The features the call mapped count as the same concept, so a pair with no shared concept is never called OVERLAPPING by default. A name both readings already use is never renamed, and no B feature takes an A concept that B already has, so a mapping cannot cross-wire concepts both readings name or hide a reversed link (review N1). Each field worded apart becomes a note keeping both wordings, which the report shows (ADR-118).
3. **Separate parts.** Some UNRESOLVED pairs are recorded as `SEPARATE_PARTS_SHARED_TEXT`: those the call did not map, whose two parts each have a settled partner other than each other, where at least one of those two partners was settled by the call. So a silent call changes nothing (review M1).
   - Such a pair is shown to the reader and not counted as a disagreement; reconciliation counts only DISTINCT and UNRESOLVED.
   - This extends main's `unrelated_cross_pair` rule, which already drops a cross pair when both sides have EQUIVALENT matches.
4. **Everything else stays as the original rule judged it, and nothing is dropped.** A call that maps nothing settles nothing, so today's blocking stays.
5. Only original pairs can settle. A mapping of a pair the rule did not form (no shared text, concept or statement) is refused by the reference check.

## Evidence (0 calls)

- **Run 17 PROVEN** (saved answers; the saved call mapped timer, lamp and switch, and that answer is reused as v3 mappings):
  - 10 pairs: 5 SUBSUMES, 2 SEPARATE (lamp with B's timer, switch with B's timer) and 3 UNRESOLVED (relay with B's sensor, relay with B's timer, A's timer with B's sensor).
  - The switch tie is settled by the call.
- **Run 17 PROJECTED.** If a v3 call also maps sensor and relay (one feature pair each, the same-named concept), which the v2 request never showed it, the result is 0 UNRESOLVED and 5 SEPARATE. This rests on a model answer.
- **Run 16:** of the 4 UNRESOLVED pairs the saved call mapped, 3 settle (1 OVERLAPPING and 2 DISTINCT; DISTINCT means the mapped concepts' directed links differ, so those stay counted). 1 stays UNRESOLVED because its feature pairs fail the feature-pair check (real ids, one to one).
- **Run 15:** unchanged; the call maps nothing.

## Consequences and remaining risks

- (a) A wrong mapping by the call can settle a wrong pair if it is best or tied-best. The true pair is then a competing mapping, which the one-to-one check refuses only if the call also mapped it. A wrong settlement can also turn true UNRESOLVED pairs touching those parts into uncounted SEPARATE pairs (review: one wrong tied mapping turned 2 UNRESOLVED pairs into 0). The report lists every SEPARATE pair.
- (a2) Because the call's feature pairs decide which differently named concepts are the same, a confirmed pair with no shared concept name can become EQUIVALENT. That is the call deciding, inside risk (a).
- (b) SUBSUMES or OVERLAPPING pairs the call confirms are still "related, not the same part" for reconciliation. Settling decides only which cross pairs are separate.
- (c) The request changes under part-scope-v3, so this cannot be replayed exactly at 0 calls for pairs the v2 call was never shown.
- No validator, store or limit change beyond the alignment check's listed set for `alignment-v3`.

## Notes: research guards tested and not adopted (28 Dec 2026)

The owner's research (Rule 2) proposed three guards on top of this rule. Each was scored at 0 calls against the gold pairs that the cloud and the Mac labelled independently and agreed for runs 15, 16 and 17 (16 true pairs). Per the build thread's ruling of 18:53 UTC, this rule is kept as built: the call breaks ties. None of the three guards is adopted.

| Rule | True pairs settled (saved call) | Projected (call maps the gold pairs) | Wrong pairs settled |
|---|---|---|---|
| main | 5 | 5 | 0 |
| ADR-120 | 9 | 12 | 0 |
| ADR-120 plus the three guards | 7 | 10 | 0 |

- **Tie guard** (a tie stays UNRESOLVED): not adopted. It loses run 17's switch pair, which only the call can settle.
- **Mechanism-sentence guard** (mechanisms quoted from different sentences block): not adopted. It loses run 17's timer pair.
- **Composite guard** (a composite pairs only with a composite): not adopted. The quote-containment test finds no composite in any of the three runs, so it neither allows nor stops anything there. Run 16's composite pair is lost for another reason, its link signatures (see the later rule on links).

Precision was 1.0 for every rule, so these runs cannot tell the guards' safety value apart.

**Adversarial pass (one false merge found).** Two left parts with no features and two right parts, all quoting one shared sentence, tie on every pair. If the call maps them swapped, this rule settles both swapped pairs. The two true pairs then become SEPARATE_PARTS_SHARED_TEXT, which is shown but not counted. The tie guard would have kept all four UNRESOLVED. A wrong mapping of pairs that do not tie settles nothing, because a pair that is not best is never settled. This is risk (a) above in its sharpest form: where the text cannot tell the parts apart, the call alone decides, and a wrong call settles silently, though the report lists every SEPARATE pair. The mechanism and composite guards would not stop this case: the left parts state no mechanism, and none is a composite.
