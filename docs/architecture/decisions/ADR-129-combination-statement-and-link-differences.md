# ADR-129: Combinations judged from the idea's own sentence; a confirmed part's link difference goes to its combination

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's rulings of 28 Dec 2026 (18:53 UTC items c and f; 21:04 UTC rule 3; 21:34 UTC go). NOT approved. It needs its own owner card.
- Branch: `claude/v10-research-rules`, one commit after the ADR-120 amendment (call-confirmed-v2).
- Amends: Gate A's combination check, reconciliation's combination-links comparison, ADR-120's relation for call-confirmed pairs. Uses ADR-125's `verdict_rules` as its selector. Also adds, under call-confirmed-v2 only, the reader note asked for at 21:34 UTC (a tie-break names its shared word).
- Date: 28 December 2026.

## Context

Research Rule 5: a combination is assessable when the idea itself has a sentence that names two or more of its members and a relation between them; links agree when both readings link the same members and cite overlapping quotes, whatever the wording; a combination with no statement and no agreed link may only be found to exist, never be new. Today a combination with no agreed link is missing `combination_topology` (Undecided), and links agree only when their wording is equal.

Item f: on run 16, three call-confirmed true pairs (timer, lamp, sensor) were rebuilt DISTINCT only because the two readings linked each part's own features differently. Ruling (21:04 UTC): for a pair settled as strictly best, the link difference moves to the combinations holding the part, judged by Rule 5 link matching and shown to the reader; a pair settled through a tie-break keeps DISTINCT; features must still map one to one; attack it with twin components.

## Decision

Two rules, named in `verdict_rules` (they need scoped-v1, so part-scope-v3). `link-differences-to-combination-v1` needs `combination-statement-v1`; naming it alone is refused by the scope, the run settings, the adjudication port and the kit.

### `combination-statement-v1` (Rule 5)

1. **Gate A.** For a combination target with no agreed link and no "topology" in the unknowns or disagreements:
   - if one sentence of the idea relates two of its members, it is not missing its topology; it gets the limit `combination_links_from_statement` (shown to the reader; it withholds nothing);
   - otherwise it gets `unknown_combination_topology` and `combination_links_unstated_existence_only`. The policy treats the latter like ADR-125's limit: only a direct "already exists" match, never a partial match, never "potentially novel".
   - A "topology" keyword still makes it missing, as today.
2. **The sentence test** (`adjudication/combination_statement.py`). More matching here makes more combinations assessable, the unsafe direction, so it is strict:
   - a member is named only by its label's last word that is not a generic noun (its head noun), plural folded, and only when no other part of the graph has that word in its id or label;
   - the first member must open its clause as the subject: since the sentence start, ";" or ", and", only an article, "same" or the member's own name words may come before it ("the water pump ...", "..., and the same pump ..."). This replaced reliance on word lists of hedges and negations, which kept leaking ("probably", "nothing suggests", "unlike a bigger pump");
   - nothing may be set off after the relation: no comma, colon, bracket or dash in the rest of the sentence ("..., which is false", "..., supposedly");
   - two different members must be named in one sentence (split at `. ! ? ;` before a space, and at line breaks, so "1.5 bar" stays whole), and the first must be followed at once (after at most two linking words such as "that", "then", "also") by a verb of working together from a fixed list (drive, switch, feed, power, enable, control, trigger, supply, cut, ...), and the second member must be its object: at most two words between them, no punctuation, and none of a closed list of conjunctions, copulas and prepositions (only "on" or "off" after "switch" or "turn" may stand there); a first member just after "unlike", "like", "as", "besides" is compared, not the subject A comma, colon or hyphen between the first member and the verb breaks the relation too. A listed verb that is also a common noun or adjective (power, control, supply, switch, close, open, ...) counts only in an -s, -es, -ed or -ing form. "It has a sensor, a power supply and a lamp" relates nothing;
   - a question, and a sentence with a negator or hedge (not, never, no, without, n't, fails, unable, if, could, may, perhaps, suppose, prevents, avoids, ...) or one that sets out what already exists (known, usual, conventional, today, earlier, common, previously, historically, ...), is skipped.
3. **Links.** Reconciliation compares two readings' links on the same members by (subject, object) only, whatever the relation's wording, and requires the two combinations' quotes to overlap (equal, or one holding the other as whole words, the shorter at least four words). A reading with no links on those members never disagrees.

### `link-differences-to-combination-v1` (item f)

4. **Alignment.** A call-confirmed pair whose rebuilt relation is DISTINCT only because its feature links differ becomes EQUIVALENT when:
   - it is strictly best for both parts (no other pair of either part has an equal score), so a tie-corroborated pair keeps DISTINCT;
   - neither part has a twin in its own reading (another part with the same feature concepts). Then only the links tell the twins apart, so they stay decisive;
   - neither part has another candidate: if either part forms a pair with some other part (any pair the original rule formed, mapped or not, scored or not), the links may be what tells the right partner from a wrong one, so they stay decisive. That catches exact and near twins (on one side or both), a single wrong mapping and a cycle of three. A true partner sharing no concept, quote or statement is not a formed pair, so the guard cannot see it; the call cannot map such a pair either.
   Features already map one to one (ADR-120's call check).
5. **The note.** Rule 5 link matching on the pair: the same linked concepts in the same direction, the same number of times, with overlapping quotes, is only a wording note ("Links worded differently ..."). Anything else is a "Linked differently (checked on the combinations holding this part) ..." note listing the links of each reading.
6. **Reconciliation.** A "Linked differently" note becomes the combination-links item on every reconciled combination holding the part's outputs; under scoped-v1 it reaches only those combinations (ADR-117 correction). With no holding combination it stays an item on the pair's parts, traced exactly as the DISTINCT pair it replaces.
7. **Reader.** Both notes are printed under the pair in "Parts the two readings described differently".

### Tie-break note (call-confirmed-v2, 21:34 UTC ruling)

8. A pair settled through a corroborated tie-break carries "Settled by a tie-break: tied with another match; the name word(s) X are shared by these two parts and by no rival", printed in the same report section beside both wordings. Without call-confirmed-v2 the note never appears.

Without the rules, nothing changes. Decision 8 is part of call-confirmed-v2, so it changes that rule's output (the note) even when no ADR-129 rule is named.

## Effect (saved runs, 0 calls)

- **f, pairing (gold of 28 Dec, saved call / call mapping the gold pairs):** true pairs settled out of 16 go from 9 to 11 (saved) and from 12 to 14 (projected). False pairs stay 0. Run 16's timer and lamp now settle, with "Linked differently" notes; its sensor stays DISTINCT because its parts have other candidates (the guard). Runs 11, 13, 15 and 17 are unchanged.
- **c, sentence test on the saved reconciled combinations:** runs 11, 13, 15 and 16 have no combination with a sentence relating two members by head noun, so their link-less combinations move from missing (Undecided) to "already exists" only. Run 17: the two device combinations are matched to the idea's one sentence that states how sensor, relay, timer and lamp work together (hand-checked: it does state an interaction). The step combination is not matched; it stays "already exists" only. Both device combinations already have links, so the test is not needed there.
- **Links:** the saved runs have no two-reading link comparison that differs (as found for ADR-122), so the comparison changes nothing on them.

## Risks

- Two clauses in one sentence ("the pump feeds the boiler, and the tank is cold" style) can pass the sentence test although they may not state an interaction. A background sentence without a marker word passes too.
- Rule 5 link matching ignores the relation's wording entirely, so "A feeds B" agrees with "A drains B". That is the research rule; the note shows both wordings to the reader.
- A member named only by a synonym, a pronoun or a head word another part shares is not found. That direction only leaves the combination at "already exists" only.
- "Turns on" in the sense of rotating on something passes ("the pump turns on the valve").
- A verb missing from the fixed list leaves a combination at "already exists" only (the safe direction).
- Under call-confirmed-v2 a tied pair that ends DISTINCT also carries the tie-break note, so its disagreement text differs from a v1 run's (consistently in reconciliation and the scope).
- A first version named members by any distinctive label word. On run 16 it took a sentence explaining one part's working for a relation between two parts, so only the head noun counts now.
- f frees the part itself. Its link difference is then judged only on the combinations holding it, so a real difference in how the part works inside can no longer block the part's own verdict. That is the ruling.
- The holding combinations come from the reconciliation plan, a model answer. With none, the item stays on the parts.
- "Strictly best" uses ADR-120's score. Two parts of one reading with equal features and different excerpts are caught by the twin guard, not the score.

## Not built

- Rule 5's "potentially novel for a combination needs every member decided" and the search-adequacy test (Q11).
- A check that a source shows every member working together for "already exists". The direct-match test of Phase 7 is used as it is.

## Tests

- `tests/unit/adjudication/test_combination_statement.py`: the sentence test (lists, generic nouns, another part between, one member, two sentences, plurals, shared heads, descriptive words); Gate A without the rule, with a stated relation, without one, and with a topology unknown; the existence-only limit allows a direct match and withholds new; the link rule needs Rule 5 in the scope and the kit.
- `tests/unit/mcu/test_link_differences.py`: without the rule; a strictly best pair with different links; links worded apart; same concepts with quotes that do not overlap; a tied pair; the twin-component attack; the rule needs call-confirmed alignment; reconciliation puts the item on every holding combination, or on the pair's parts with none (traced to its parts); Rule 5 link comparison (wording, quotes, direction, a reading with no links).
- `tests/unit/mcu/test_alignment_tie_corroboration.py`: the tie-break note names its word and reaches the report; v1 never has it.

## Review

Round 1 (cloud adversarial subagent): NOT CONFORMING.
- M1: near-twins (one concept renamed, so not exact twins) mapped crosswise by the call were both merged with the wrong partner. Fixed: the swap guard in decision 4; test `test_near_twins_the_call_maps_crosswise_stay_distinct`.
- M2: the sentence test accepted lists with "two" or an adjective, negations, background sentences and a head noun used as a verb. Fixed: relating-verb list, negators, background markers; all reported cases are tests.
- Minors fixed: one-word quotes overlapped anything (four-word minimum); a link repeated on one side was a wording note (counts compared); the test docstring named a condition the code does not have; the pipeline now refuses the link rule without call-confirmed alignment before any call. m4 (tie note on a tie that ends DISTINCT) is stated under Risks.

Round 2: NOT CONFORMING.
- M1 again: the swap guard looked only at confirmed pairs, so one wrong mapping whose true partner was unmapped, a v2 tie drop, or a cycle of three still merged wrongly. Fixed: the guard now looks at every scored pair (decision 4). Cost: run 16's sensor no longer settles in the projected column.
- M2 again: listed verbs used as nouns or adjectives ("a power supply", "a control panel", "sits close to") passed as relations. Fixed: the verb must follow the first member at once, and noun-like verbs count only inflected. Questions, hedges ("if", "could", "fails to") and more background markers are skipped.
- Minors fixed: quote overlap is by whole words; the ADR says the tie note changes call-confirmed-v2's output. Disclosed residuals left: two clauses in one sentence, a member related to a non-member, background without a marker word.

Round 3: NOT CONFORMING.
- M1: a near-twin rival on one side only still merged. Fixed: the guard now needs neither part to have another candidate. Run 16's timer and lamp still settle.
- M2: plural and gerund nouns ("the pump switches and the valve sit", "pump supplies and valve spares") passed. Fixed: the second member must be the verb's object within four words with no "and", "is", "of" ... between. Past adverbs added as background markers.
- Minor: the guard sees only pairs the original rule formed (stated in decision 4).

Round 4: NOT CONFORMING.
- M1: a rival formed only by an equal statement scores 0 and was not counted. Fixed: any formed pair counts.
- M2: punctuation was dropped, so "pump supplies, valve spares", "pump drives, valve seats" and "pump-switching valve" passed; "the pump turns to face the valve" passed. Fixed: punctuation is a token and breaks a relation; the object must follow within two words.
- Saved-run effects unchanged (run 16 timer and lamp settle; run 17's interaction sentence is still the only one matched).

Round 5: NOT CONFORMING on the sentence test only; the link rule had no finding.
- M: an intransitive verb and a preposition ("the pump starts after the valve", "stops near", "moves toward", "opens like") passed. Fixed: every common preposition, "then" and "than" break the relation; only "on", "off", "into", "to" may stand before the object.
- m1 (non-member subject) was added to Risks, and is closed by the round-7 subject rule; m2 ("starts then the valve opens") fixed.

Round 6 (sentence test only): CONFORMING WITH FINDINGS, read strictly NOT CONFORMING.
- "Unlike the pump it drives the valve" passed ("it" was a linking word); hedges and blocking verbs ("perhaps", "suppose", "prevents") passed; "to"/"into"/"on" let place and movement through ("moves into the tank"). All fixed and tested. "Feeds into" and "fed" are now missed (safe direction).
- Re-reviewed in round 7. The sentence test is a closed-list heuristic; each round found narrower cases. The card should say so: a combination made assessable this way can still be judged wrongly, and the reader sees the limit `combination_links_from_statement` on it.

Round 7 (sentence test only, asked by the build thread): CONFORMING WITH FINDINGS, read strictly NOT CONFORMING.
- The contrast check was bypassed by an adjective ("unlike a bigger pump that drives the valve"); negations and hedges outside the word lists passed ("nothing suggests", "it is untrue that", "probably", "imagine"); a decimal point split a sentence and cut a negator off.
- Fixed structurally rather than by longer lists: the first member must open its clause as the subject (decision 2), and a mark ends a sentence only before a space. All reported sentences are tests. "Turns on the valve stem" (place, not switching) is left as a disclosed residual.

Round 8 (sentence test only): CONFORMING WITH FINDINGS, read strictly NOT CONFORMING. No bug from round 7; one bypass: a comma or colon opened a fresh clause, so "Probably, the pump drives the valve" and "Hypothesis: the pump ..." passed. Fixed: only ";" and "and" open a clause. Cost (safe direction): "When the tank is full, the pump stops the valve" is now missed. Not re-reviewed; the build thread asked to stop at a round with nothing material, and the remaining reachable cases are the disclosed two-clause risk.

Round 9 (sentence test only): CONFORMING WITH FINDINGS. No bug from round 8. A negation, hedge or attribution set off after the relation ("the pump drives the valve, which is false") passed; and "and" joining two subjects reset the subject rule. Fixed: nothing may be set off after the relation, and only ", and" opens a clause. Both only reject more. Not re-reviewed; stopped here as the build thread asked once a round's findings are fixed in the rejecting direction only.
