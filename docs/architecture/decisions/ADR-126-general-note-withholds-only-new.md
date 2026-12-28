# ADR-126: A note that names no part withholds only a "new" verdict (research Rule 6)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 (18:53 UTC), from the owner's research (Rule 6). NOT approved. It needs its own owner card.
- Branch: `claude/v10-research-rules`, one commit after ADR-125.
- Amends: ADR-117 and ADR-121 (live scope), using ADR-125's `verdict_rules` setting.
- Date: 28 December 2026.

## Context

Under scoped-v1 at g0, an item that names no part (a plan or review item, a candidate question that cannot be traced, an unknown the idea does not state) holds back every target. ADR-117's g1 already withholds only new verdicts, but it was evidence-only, and it would also have freed untraced structural items. The owner's research (Rule 6) says a general note should block only "potentially novel", while a note about a particular part should be scoped to that part.

## Decision

Rule `general-note-new-only-v1`, named in `verdict_rules` (needs scoped-v1 and the record, as ADR-125):

1. Only a **note** changes: an item that would reach every target and that is not an alignment pair, a failed structural test or a combination-links item. Those three kinds still hold back every target when they cannot be traced, exactly as before.
2. A note is matched against every graph part. It **overlaps** a part when it shares a word of three letters or more (plurals folded: -s, -es, -ies; a short list of common function words left out) with the part's id, label, statement or feature concepts, or with the label or statement of a combination holding the part. Matching more only ever blocks more. A note that overlaps parts reaches exactly those parts (PARTS): they are blocked outright, and so is every combination holding them.
3. A note that overlaps no part is a **general note** (new reach `GENERAL_NOTE`). Every note, general or scoped (marked `note`, left out of the scope when false), also adds the existing g1 limit to every target: every new verdict is withheld everywhere, and "already exists" stays possible on parts no item blocks. A note that shares a word with the wrong part can therefore never leave the right part free to be called new.
3a. A candidate's own question traced by ADR-124 is not a note. Without the run's bound construction and review, a question cannot be told apart from other text and is treated as a note.
4. Gate A refuses a sealed scope with a note unless the rule is named, the note's parts are exactly the parts it overlaps (none for a general note), and it is not a combination-links text. It cannot tell a forged note on a pair or test text, which needs a tampered sealed manifest (as for a forged PARTS item).
5. The report words each general note as holding back only a "new" verdict, and names the rule.

Without the rule every byte is unchanged.

## Risks

- Word overlap is a blunt test, set to over-match. A note about a part that uses none of its words, nor its statement's or its combinations', becomes a general note: that part can still be found to exist already, never new.
- Because statements are matched word by word, most notes on saved runs overlap most parts, so the rule frees little there. Saved runs (0 calls; counts only):
  - run 11: 1 note, scoped to 5 of 5 parts;
  - run 13: 1 note, scoped to 5 of 5;
  - run 15: none;
  - run 16: 3 notes, scoped to 24, 8 and 24 of 24 parts;
  - run 17: the critic's one note reaches all 12 reconciled parts (by statement words), so it is not a general note under this definition.
  All other items were stated unknowns or structural. The research's case of a truly general note did not occur on saved data.

## Tests

`tests/unit/adjudication/test_general_note.py`:
- the overlap test (feature word, statement word, plural folds, three-letter words, common words ignored);
- no rule gives no change;
- only notes change, and an untraced pair, a failed test naming no part and an unmatched combination item still reach every target;
- a note sharing a part's word reaches only that part;
- a general note gives the g1 limit and no block at Gate A;
- a note scoped to one part blocks it and still withholds new verdicts on every other part (review A), and a note's parts must be exactly those it overlaps;
- a general note is refused without its rule or when it names a part;
- the report wording.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS. Material A: a note scoped to the wrong part left the right part wholly free. Fixed by marking every note and adding the g1 limit to every target for any note. Material B: a traced candidate question lost its own part. Fixed: such questions are never notes. Minors fixed: three-letter words, -es and -ies folds, a function-word-only common list, statement and combination words, the merged docstring, the re-adjudication script's wording. Minor D (a forged note on a pair text) is stated above.

## Amendment v2 (build thread ruling, 28 Dec 2026 19:36 UTC)

Matching single words of a part's statement made v1 close to "block every part", which is not what the research describes. A new rule name `general-note-new-only-v2` changes only the matching. v1 stays selectable for comparison, and naming both is refused.

- A single word matches only a part's id, label or feature concepts, or a combination's label (which reaches its members).
  - Words of three letters or more count, function words are ignored.
  - Light folds apply: plurals, -ing, -ed, -er and -or.
  - Each pair of neighbouring words is also joined, so "on-time" meets "ontime".
  - The id's generated `mcu`/`ref` prefix and a hash are not words of the part. v1 matched them, so a note using the word "MCU" reached every part.
- A part's statement, and a combination's statement, match only by a shared phrase: two content words that follow one another once function words are left out, in either order, with the same folds.
- Everything else is as v1: combinations holding a reached part are blocked, and every note puts the g1 limit on every target.
- Each part's limit now has its own report sentence, which points to the list of open questions where each note is printed with the parts it reached.

Parts reached per note on saved runs (0 calls), as v1 / id, label and feature words only / v2:

| Run | Parts | Notes | v1 | Words only | v2 |
|---|---|---|---|---|---|
| 11 | 5 | 1 | [5] | [5] | [5] |
| 13 | 5 | 1 | [5] | [1] | [1] |
| 16 | 24 | 3 | [24, 11, 24] | [2, 2, 0] | [4, 2, 0] |
| 17 | 12 | 1 | [12] | [4] | [4] |

Run 17's critic note shares one word with four reconciled parts: the label or feature concepts of the timer-related parts. Under v1 it also matched the id prefix of every part.

**Residual risk (v2).** A note about one part can become a general note when it:
- names the part by a paraphrase, a pronoun or a synonym;
- spells a number as a word;
- uses another spelling (British or American);
- uses an acronym of two letters;
- shares with the part only a single word of its statement;
- is about a part whose label and features are only common words.
That part then keeps "already exists" open, and only the g1 limit (on every target, for every note) stops it from being called new. No word rule can close all of this. Every note is printed in the report with the parts it held back. A note scoped to parts is also said to keep every other part from being called new, and each limited part's own sentence points to that list.

**Review (v2).** Cloud adversarial review: CONFORMING WITH FINDINGS. Material, both fixed: the report said a general note "shares no word with any part" (now "the word check tied to no part"), and a combination label did not match by single word (now it does). Minors fixed: joined neighbouring words, light stem folds, phrases in either order across function words, the -es fold in phrases, and refusal of both versions in config, kit preflight and the Phase 7 ports (not only in the sealed scope). A note scoped to parts is now reported with its wider limit. Left: an offline g1-mode report now has its own sentence for the g1 limit (wording only).
