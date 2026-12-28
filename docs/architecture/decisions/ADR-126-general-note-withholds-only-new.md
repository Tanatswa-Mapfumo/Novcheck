# ADR-126: A note that names no part withholds only a "new" verdict (research Rule 6)

- Status: **Proposed**. Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 (18:53 UTC), from the owner's research (Rule 6). NOT approved. It needs its own owner card.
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
