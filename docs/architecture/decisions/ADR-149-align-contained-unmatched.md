# ADR-149: Unmatched parts whose quotes contain one another get one more alignment call

- Status: **Proposed**. Built at 0 paid calls on the build thread's rulings of 1 January 2027 (about 21:14 and 21:50 UTC, item T2 of the typed batch's findings). A verdict rule, off by default; without it every request and record is byte-identical. Not carried in a batch until the build thread has seen its score (below). It needs the cloud's separate review, the Mac's read and Tanatswa's card before use.
- Ref: `claude/v11-align-contained`, on ADR-146's tip `claude/v11-reask-faults` (0316110d).
- Rule name (verdict rule, named by the approval record under `verdict_rules`): `align-contained-unmatched-v1`. Needs `call-confirmed-v2` (ADR-120 amendment); the settings, the disagreement scope, the kit, the pipeline and the alignment itself refuse it otherwise.
- Date: 1 January 2027.

## Context

The deterministic rule pairs two parts only when they share an exact quote, a feature concept or the same statement. In the typed batch of 1 January, D02's two readings described the same three parts with different concept words and quotes that contain one another, so no rule paired them; they were unmatched in both readings, became six targets instead of three, and the structure review then found the doubles itself and blocked them.

## Decision

With `align-contained-unmatched-v1`, after the deterministic pairs are formed, every pair of a part of A and a part of B that are both in no pair, whose quotes contain one another (Rule 5's test: whole words, the shorter quote four words or more), is shown to ONE more alignment call. That call has the same instruction and version as the first (`alignment-v3`) and its `pairs_to_check` lists only these pairs; its answer may map only them (any other mapping refuses the answer, which then settles none of them). The first call is unchanged.

Code never pairs them itself. The added pairs then go through ADR-120's rules with the first call's mappings: a pair is settled only when the call maps it one to one, it is best or (under the amendment) corroborated among each part's pairs, and the call's feature pairs name both parts' features. A pair that ends settled as one part (EQUIVALENT, or call-confirmed as contained or overlapping) stays, marked with the note "Neither part matched any other part; their quotes contain one another, so a second alignment call checked them". Any other added pair (not mapped, ambiguous, refused, or settled with different links) is dropped again, so its parts stay unmatched exactly as without the rule; an added pair never becomes a blocking item.

It costs one call when it fires, and none otherwise; the runner may re-ask that call as it re-asks any alignment answer its step guard refuses, so at most one call plus the alignment step's re-ask limit. The finish check does not count it (it is sized from the split's targets, after alignment); the run's call cap and ledger count every call as always.

The separate review (NOT CONFORMING) found that the runner's step guard and its fault details checked every alignment answer against the deterministic candidate pairs, so a live second call's correct answer would have been refused. Fixed: the guard and the details take the pairs the request listed (`guard_pairs`): the candidate pairs as before, or, only when the request lists exactly the contained-quote pairs, those pairs. The first call's list holds only parts already in a candidate pair, so it never equals them, and with the rule off nothing changes. The rule needs `call-confirmed-v2` in the pipeline, the alignment and the kit's verdict-rule check alike.

## Score (0 calls)

Each reading was replayed through the alignment with the saved first answer; the second call was answered three ways: nothing mapped, only the gold-true pairs mapped, every named pair mapped (feature pairs projected by shared concept words), and each false pair mapped alone. With the rule off, the replayed alignment equals the saved one in all 6 typed-batch samples.

Gold alignment cases (runs 15 to 17, after the structural scope, as a run applies it):

| Run | Named | True | False | Settled if every named pair is mapped | A false pair mapped alone |
|---|---|---|---|---|---|
| 15 | 0 | 0 | 0 | none | - |
| 16 | 4 | 0 | 4 (four operating steps of A against B's one operation part: one-to-many) | none | none settles (the four tie on score; the tie rule needs a corroborating name word) |
| 17 | 0 | 0 | 0 | none | - |

Run 17's case of one part's supply inside another part is not named (that part has a partner). No true pair of runs 15 to 17 is missed by today's rules in a way this rule could reach.

Typed batch (labels: the cloud's blind labels; the Mac's agree except one item, see below):

| Sample | Named | True | Settled, true pairs mapped | Settled, every named pair mapped |
|---|---|---|---|---|
| 02, 06, 08, 09, 10 | 0 | 0 | - | - |
| 07 (D02) | 4 | 3 | all 3 (contained: each B part holds more) | 1 (the two pairs sharing one part cancel each other) |

The fourth D02 candidate (two different parts that quote the same sentence) settles nothing even when mapped alone. The Mac left one of A's parts unlabelled where the cloud gave it a gold part (mark 8's item), so by the Mac's labels 2 of the 4 are true.

If the plan makes D02's three settled pairs one part each, D02 has 4 parts (gold: 4) and the two whole-idea combinations then hold the same members; targets fall from 9 to 5 or 6 (below 8 either way). The plan is a model call, so this is a projection.

The rule does not reach the other doubles of the batch (02's time-counting part, 09's base station): those pairs were aligned (contained, overlapping) and the plan kept them apart, so T3 is still needed for them.

## Consequences and limits

- A wrong pairing needs the model to map a pair of different parts one to one and the pair to pass ADR-120's score and tie rules; the score above shows the tie rule refusing run 16's four one-to-many candidates. A one-to-many case with a single contained part would rest on the model and the score rule alone.
- The projection assumes the second call answers as the gold says; only a paid run shows what the model does.
- A refused second call settles none of its pairs (they are dropped and the pairs equal the rule off's). After the Mac's read A9-F1 the alignment record says so in its own field, `contained_call_refused`: "The contained-quote call's answer was refused (reason); none of its pairs was settled", the reason being one of the fixed refusal texts. The field is left out when unset, so every other alignment record stays byte-identical. After the Mac's read L-F1: an answer of the second call that cannot be read after the runner's tries (validation state INVALID) no longer ends the sample; like ADR-170's re-ask, it adds no pair, the first call's alignment stands and `contained_call_refused` gives the fixed reason "the answer could not be read". A provider failure on the second call still ends the step. Limits (the separate review of this fix): an answer the runner classes as cut off or unparsable (ADR-139's OUTPUT_LIMIT or UNPARSABLE) comes as a provider failure and still ends the sample; an unreadable answer on the FIRST alignment call still ends the sample, as without the rule; and the runner's recovery journal ends the second call on a row with will_retry false although the sample goes on, so only the alignment record says why.
- The added pairs' parts have no other pair, so the rule cannot change how any other pair is judged (checked on every sample: all other pairs equal).

## Tests

`tests/unit/mcu/test_alignment_contained.py`: off, contained parts stay unmatched and no call is made; on, a mapped pair is settled with its note; an unmapped pair is dropped (alignment equal to off); a part mapped to two parts settles neither; a refused answer settles nothing and the record says so with a fixed reason (both runners); an unreadable second answer adds no pair and is recorded, while a provider failure on it still ends the step; the first call is unchanged and the added pairs get their own; the rule needs call-confirmed alignment everywhere.
