# ADR-130: Constraints, benefits and context are attributes of parts (typed parts)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm2Wy28mZQykR2W52n1eMEw1, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmQ4fjy4uaNPzBGkZwf969qU: Tanatswa, 31 Dec 2026 20:55 UTC, option "Yes, merge and run the test"; merged on main by fast-forward to d5250839. Earlier: Built at 0 paid calls on the owner's answer to the research review (29 Dec 2026, 13:09 UTC: "i agree with everything except 1 which i think should be b"), relayed by the build thread; the review's C3 accepted the types and kept both readings. NOT approved for use or merge: it touches what is judged, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-typed-parts`, on main e49170a.
- Amends: ADR-119's structural scope (a second step after it, before alignment); uses ADR-125's `verdict_rules` as its selector, rule name `typed-parts-v1`.
- Date: 29 December 2026.

## Context

A reading sometimes lists as a "part" a sentence that only restates a constraint ("only indoors"), a claimed benefit ("uses less energy than ...") or the context of the idea. Such a part has no mechanism, so it is judged at the level stated. On frozen run 15 the two-word location constraint was matched to an unrelated review paper about airborne particles indoors; under an asymmetric gate the report would have told the author that this part "already exists". The research (C3) proposes typed parts: constraints, benefits and context are attributes of a part, never judged alone. ADR-114's framing re-ask already names such candidates, but it asks the model again and does not remove them.

## Decision

Rule `typed-parts-v1`, named in `verdict_rules` (needs scoped-v1 and part-scope-v3, as ADR-125). Applied by `mcu/typed_parts.py` to each reading after the structural scope (ADR-119, and its v2 guard when named) and before alignment.

1. A candidate becomes an attribute only when all of these hold. Otherwise it stays a part exactly as today, which is the safe side.
   - It has no mechanism and no open questions, and the reading gives it no role of its own: no purpose, intended effect, target or type.
   - Its statement only restates framing fields of the idea, read as ADR-114 reads it: every sentence is a whole sentence of a field, and every sentence restates a field of the SAME kind. The kind is a constraint (`constraint`), a claimed advantage (`benefit`), or the problem, its users or setting, its significance, or the application setting (`context`). A sentence from the user's own evidence, a stated unknown or a field of another kind keeps it a part, in whatever order the sentences come.
   - No link of its reading names it: no combination's link and no other part's own link.
   - Every combination of its reading that holds it keeps at least two other members.
   - A constraint also needs at least one feature to carry and no link of its own.
   - A benefit or context must be a member of no combination: removing it would loosen the combination with nothing carried in its place.
2. An attribute attaches to the parts of its reading whose id, label or feature words it shares, or to the members of a combination whose label it shares. These are the ADR-126 v2 word rules, on names only, never on statements. With no such part it attaches to the whole idea.
3. A constraint narrows what it is attached to.
   - Its features are carried, as ADR-128 carries features, onto every combination of its reading that held it or holds a part it names. When it names no part they go onto every combination. So no combination ever loses a member without gaining its features.
   - The comparison then checks them, and a combination can be found to exist only where a source shows them too. This is only stricter.
   - A constraint with no combination to carry it stays a part.
   - A single part's own comparison is unchanged: a part is compared at the level the idea states it.
4. A benefit or a context is a claim about the idea, not a structural feature. It is listed with what it is attached to and is never checked against sources.
5. Every attribute is recorded in `part-scope-v1.json` under `typed_attributes` (reading, kind, id, label, CIR path, attached to, carried onto; the key is absent unless the rule is named). The reader report lists each one under "Constraints, benefits and context, kept with the parts" and names the rule.
6. Refused (all four checks): the name outside scoped-v1, and the pipeline's typed step without the structural scope.

Without the rule every byte is unchanged.

## Effect on saved runs (0 calls; ids, kinds and counts only)

| Run | Reading A parts | Reading B parts | What was typed |
|---|---|---|---|
| 11 | 4 to 4 | 5 to 3 | A: nothing (its benefit is a member of a combination). B: 1 context, 1 benefit |
| 13 | 5 to 3 | 5 to 4 | A: the indoor constraint (carried onto its combination) and the energy benefit. B: the energy benefit only |
| 15 | 5 to 3 | 5 to 3 | Each reading: the indoor constraint (carried onto each reading's combination) and the energy benefit |
| 16 | 26 to 21 | 13 to 10 | Problem, benefit and setting statements. B's setting part that mixes a constraint with context sentences stays a part |
| 17 | unchanged | unchanged | Nothing: every part states a mechanism |

On run 15 the constraint that was matched to the unrelated paper is no longer a part, and the combination must now show indoor use too.

## Review

One adversarial round (cloud, 29 Dec) found four ways a real part could be lost, all fixed before the first commit, each with a test:

- a part another part links to was typed, leaving that link pointing at nothing;
- a structural part with an empty mechanism but a role of its own was typed;
- a constraint with no features was typed and then checked nowhere;
- the kind came from the first sentence only, so a sentence of the user's evidence after a constraint was typed with it.

A second round confirmed those fixes and found one more, also fixed with tests: a combination that held a typed member could lose it with nothing carried in its place (a constraint naming a part of another combination, or a benefit inside a combination). Its minors are fixed or stated (the kind follows the field order when one sentence is both a constraint and the user's evidence; the heading split differs from ADR-114's in rare cases, always keeping the part).

The Mac's independent review (29 Dec) found ADR-130 conforming with findings, both about the report, both fixed: a constraint's line now says it was checked as a condition of the device, and that a component named only in it was not judged as a part of its own; every benefit or context line now says itself that it was not checked against sources.

## Risks

- **A component stated only as a constraint sentence, with no mechanism and no role filled in, is typed.** Its features are still carried onto the combinations, so a source must show them there, but it is no longer judged alone.
- **A paraphrased constraint stays a part.** The match is a whole-sentence one, so a constraint the reading rewords is still judged alone, as today.
- **Attaching by words can name the wrong part.** A benefit is only listed, so nothing is lost. A constraint carried onto the wrong combination only makes that combination harder to match.
- **On layout-heavy ideas, attributes attach broadly** (run 16: through combination labels). This affects the listing, not any verdict.
- **The two readings are typed separately.** If one reading types a sentence and the other keeps it as a part, the part from the other reading remains and is aligned as today.

## Tests

`tests/unit/mcu/test_typed_parts.py`:

- A constraint becomes an attribute and is carried onto its combination.
- A benefit and a context are listed only.
- A constraint naming a part attaches to it.
- Each exception stays a part: a mechanism, an open question, a role of its own (purpose, effect, target or type), a statement saying more than the framing, the user's evidence or an unknown, sentences of two kinds in either order, a combination's link or another part's link naming it, a constraint with a link of its own or with no features, a combination that would fall below two, a constraint with no combination.
- A benefit needs no combination.
- The two readings are typed on their own.
- Nothing typed returns the same objects.
- The report reads the record and refuses a malformed row.
- The reader's lines.
- The pipeline refusal.
