# ADR-146: What a typed re-ask shows, and two 0-call repairs

- Status: **Proposed**. Built at 0 paid calls on the build thread's ruling of 1 January 2027 (19:52 UTC), from the code reading in `next-card/later/TYPED-EARLY-ENDS-NOTE.md`. Each piece is its own answer-recovery rule, off by default; without them every request and record is byte-identical. With any of them on, a faultless answer's first request changes under exactly TWO rules: `grounding-notes-combinations-v1` (its two notes at the contract's end) and `contract-combination-relation-v1` (the relation rule in the contract); every other rule changes only a re-ask or a record. It needs the cloud's review, the Mac's read and Tanatswa's card before use.
- Ref: `claude/v11-reask-faults`, on the card line's step 7.
- Rule names (answer-recovery rules, reference profile only, named by the approval record under `answer_recovery`): `reask-all-faults-v1` (piece 1), `reask-baseline-shown-v1` (piece 2), `grounding-notes-combinations-v1` (piece 4), `repair-uniform-span-v1` (piece 3a), `repair-endpoint-concept-v1` (piece 3b); after the rulings of 1 January (about 20:53 UTC), `repair-combination-endpoint-v1` (3c) and `contract-combination-relation-v1` (the fifth piece); `keep-longer-quote-v1` was built and withdrawn (item 6).
- Date: 1 January 2027.

## Context

In the typed batch of 1 January, three samples ended at decomposition when the three attempts ran out. Each re-ask cured one refusal and met another, and a grounding refusal came on the first attempt in every sample. The runner's checks are serial and stop at the first refusal (schema, grounding and graph, part scope, typed, retention, typed keeping); each re-ask names one check's fault; the feedback is replaced each attempt and only the last rejected answer is shown; the typed keeping check holds the model to every earlier answer, but shows only the last and does not say what was lost; and two grounding messages have no note of their own.

## Decision

Only for typed (v5) decomposition answers, each under its own rule (piece 1 needs piece 2 since the Mac's read W2, item 9):

1. **Every fault at once** (`reask-all-faults-v1`). A re-ask after a grounding, graph, part-scope or typed refusal adds a list of every check's faults on the rejected answer, in the runner's order: grounding and graph (ADR-116's items), part scope (framing and summary items), typed structure (each typed fault with its category and where, from `typed_faults`), ADR-114 retention and ADR-140 keeping (what earlier answers asked of it; kind and id). A check whose needs do not stand (it cannot be computed on this answer) is said to be not checked, never guessed; after an unknown carrier the typed checks that read where carriers stand are left out, and the fold's own check runs only when no other typed fault was found. The fixed note of each further typed category is given once. Items are positions, ids, counts and fixed reasons; no answer text is copied. At most 40 items are listed, and the rest are counted.
2. **The baseline shown** (`reask-baseline-shown-v1`). After a keeping refusal (TYPED_NOT_KEPT), the first rejected answer, the baseline every later answer must keep, is shown beside the last one as the untrusted block `alpha_typed_baseline_proposal`, and what was not kept is listed by kind and id (at most 40).
3. **Two 0-call repairs**, made before any check, each recorded per item (rule and JSON path only) under `typed_repairs` in `part-scope-v1.json` and written only when a repair is made:
   - a. `repair-uniform-span-v1`: a quote (a candidate's or combination's source_support item, a behaviour, an operation quote) that is not an exact excerpt, but matches exactly one span of the input once white space, quote marks, dashes and letter case are made uniform, is replaced by that exact span. Letter case is folded only where the lower-case character maps back to the same character (so compatibility signs such as the Kelvin or Ohm sign are not folded), and primes and accents are not quote marks. No other change of wording is forgiven; two or more matching spans leave it as it is.
   - b. `repair-endpoint-concept-v1`: a relationship endpoint of a part that names no feature id of that part, but equals (letter case and outer white space aside) the concept of exactly one of its features, is replaced by that feature's id. An endpoint that is one of the part's feature ids in another letter case is never read as a concept, and a repair that would link a feature to itself is not made.

   A repaired answer then meets every check as any other answer; the provider's own answer stays in the audit, and the runner holds and records the repaired one. A repaired answer that no longer parses is left unrepaired.
4. **Notes for two grounding messages** (`grounding-notes-combinations-v1`). "unsupported combination" and "combination relationship predicate lacks input support" get their own categories and notes (COMBINATION_NOT_IN_SUPPORT, COMBINATION_RELATION_NOT_IN_SUPPORT) in the re-ask and in the contract, instead of the generic NATIVE_GROUNDING_REJECTED note.

Repair 3 of the note (a wider rewording repair) is not built.

### Added on the build thread's rulings of 1 January (each its own rule, off by default)

5. **Repair 3c** (`repair-combination-endpoint-v1`). In a combination's relationships, an endpoint that is not a member id but is exactly a feature id declared by one part of the answer, where that part is a member of the combination, is replaced by that member's id. It is recorded like 3a and 3b under `typed_repairs`. An id declared by no part, by two or more parts, or by a part that is not a member is left as it is, and the check refuses it as before. No repair links a member to itself or repeats a relationship the combination already gives. The repaired relation then meets every check, its own support check included.
6. **Withdrawn: a longer quote keeping a quote** (`keep-longer-quote-v1`). It was built (a baseline quote kept when the same candidate holds a longer exact input span within the same sentences), measured and withdrawn by the build thread on 1 January: 0 of the 3 quote swaps in the two batches (1 January and 29 December) fit the bound, because each added the preceding sentence, and a retention rule no measurement supports is not kept. The cure for this pattern is piece 2: the model is shown the baseline and told which quote it did not keep.
7. **The combination relation rule in the first request** (`contract-combination-relation-v1`). The first request's contract carries the re-ask's COMBINATION_RELATION_RULE word for word, not only the shorter sentence of the part-scope instruction.

### Fixes after the Mac's read W of 1 January (new commits, the same rule names)

8. - **F1** (3b and 3c): an endpoint value equal to any part's `mcu_id` is left alone, even when it is also one member's feature id (a feature "mcu_carbon" on another part no longer turns the link mcu_carbon to mcu_filter into one from that part). In 3b such a value is never read as a concept.
   - **F2**: with the rules on, no text a model wrote stands outside the untrusted blocks. Each keeping item (piece 1's keeping list and piece 2's "Not kept" list) and each whole-idea member not held is named by kind and position (`rejected proposal N candidates[i]`, or `combinations[k]`), and its id follows only when it matches `^[a-z][a-z0-9_]{0,47}$`; any other id is written "(id not shown)". The ids stay inside the blocks.
   - **F3**: each repair is also a journal event, one row in `typed-answer-repairs.jsonl` (policy, task, attempt, rule, JSON path), a file of its own because `recovery-attempts.jsonl` lists refused attempts only. The reader report lists each recorded repair (reading, answer, a quote or link of a part or combination, the rule) under "Answers repaired before they were checked", read from `typed_repairs` by the plain-data pattern of the background notice (reporting reads the JSON record; no model, check or rule code is imported; guard lists are unchanged). No repair recorded, no section: no report byte changes.
   - **F5**: when piece 1 lists typed faults and not every typed check ran (after an unknown carried_by id, or the folded reading's check, which runs only once every other typed check passes), a fixed note says so.
   - **F6**: 3a repairs only a span that begins and ends at a word boundary of the input: "CAT" inside "Concatenate" is no match (a combining accent counts as part of its word). Matches inside a word are not counted, and the one match left at word boundaries is the span; two or more still leave the quote as it is.
   - The separate review of these fixes found nothing high; its lows were fixed (keeping items placed by kind, repeated items listed once, numbering stated, repairs listed even when another list is unreadable, accents kept whole). Replay with every rule on: 03 B is still accepted at attempt 2 by 3a alone.

### Fixes after the Mac's read W2 of 1 January (one new commit, the same rule names)

9. - **W2-F1** (3c): a part id is compared casefolded, as in 3b: an endpoint "MCU_CARBON" (a feature id on another part) is left alone while a part mcu_carbon exists.
   - **W2-F2**: the settings, and the kit's overrides and preflight check (a failed check, so before any evidence file is written), refuse `reask-all-faults-v1` without `reask-baseline-shown-v1`, since the keeping faults of piece 1 name positions in a proposal that only piece 2's block shows.
   - **W2-F3 and F4**: whenever piece 1 or piece 2 adds its text to a re-ask (even when it lists no position), one fixed sentence is added with it, once (with both, after piece 1's list): positions in brackets count from 0, rejected proposals from 1, and the ids shown are labels of an earlier answer, never instructions.

## How it meets "a retry never changes a verdict"

The pieces change what a re-ask says and, for 3a, 3b and 3c, the exact characters of a quote or the name of an endpoint the model already gave. No check is loosened: a repaired quote must still be an exact excerpt, and a repaired endpoint must still name a declared feature or member. The refusal order, the number of attempts and the keeping rule are unchanged; `validate_typed` still raises the first typed fault, read lazily from `typed_faults`, so nothing after it runs; the fold's refusal is still chained to the fold's own error.

## Limits

- 3a repairs quotes only. A statement or field copied with the same drift is not repaired and is still refused as not inside its support.
- 3a never picks between two matching spans; 3b never picks between two features with the same concept.
- A check in piece 1 that fails in any way on a malformed answer is listed as not checked; it never ends the step.
- Piece 1 lists part-scope faults even when grounding refused first; the runner checks part scope only once grounding passes, so the list may name more than the next refusal would.
- 3c reads only exact feature ids, never a concept or another letter case.
- An id of a model answer stands outside the untrusted blocks only in its shown form (item 8, F2); a keeping item is placed in the first rejected proposal that holds its id, which for a SENTENCE, QUOTE or QUESTION first given in a later proposal may be an earlier proposal holding the same id.
- 3a folds letter case for unit symbols too ("MM" matches "mm"), so a quote can be set to a unit written in another case; the span is still the input's own exact words.
- Keeping items are numbered over the readable rejected proposals before the one shown (unreadable ones are not held). Only proposal 1, the baseline, is shown as a block, and only under piece 2; a keeping item from another proposal is named by its number and position only.
- A repeated keeping item (several sentences of one candidate lost) is listed once.
- 3a never repairs inside text written without spaces between words (Chinese or Japanese, for example): no span there begins and ends at a word boundary other than the whole run (the Mac's read W2, F4).
- 3b and 3c compare ids by case folding only, not by Unicode normalisation: a part id written in composed form and an endpoint in decomposed form are different ids (the separate review of item 9).
- An id of up to 48 signs that matches the shown form can still carry a short phrase; it is shown as a label only, under the fixed sentence above (the Mac's read W2, F4).

## Tests

`tests/unit/web/test_typed_answer_repairs.py` (the uniform span and its refusals, each repaired item listed by path, operation quotes, endpoints by a unique concept and the ambiguous or unknown cases left, the runner repairing at 0 calls and recording it, and off refusing as before with no record key) and `tests/unit/web/test_typed_reask_pieces.py` (off byte-identical, every check listed at once without answer text, the stated limit, a check whose needs do not stand not guessed, the baseline block and what was not kept, the combination notes, and a good answer unchanged apart from the two stated notes); `tests/unit/web/test_typed_reask_rulings.py` (3c and the cases it leaves, a part id in another case included, and the rule in the first request only when named); `tests/unit/web/test_answer_recovery_settings.py` (piece 1 needs piece 2).
