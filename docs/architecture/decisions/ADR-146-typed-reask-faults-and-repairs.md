# ADR-146: What a typed re-ask shows, and two 0-call repairs

- Status: **Proposed**. Built at 0 paid calls on the build thread's ruling of 1 January 2027 (19:52 UTC), from the code reading in `next-card/later/TYPED-EARLY-ENDS-NOTE.md`. Each piece is its own answer-recovery rule, off by default; without them every request and record is byte-identical. It needs the cloud's review, the Mac's read and Tanatswa's card before use.
- Ref: `claude/v11-reask-faults`, on the card line's step 7.
- Rule names (answer-recovery rules, reference profile only, named by the approval record under `answer_recovery`): `reask-all-faults-v1` (piece 1), `reask-baseline-shown-v1` (piece 2), `grounding-notes-combinations-v1` (piece 4), `repair-uniform-span-v1` (piece 3a), `repair-endpoint-concept-v1` (piece 3b); after the rulings of 1 January (about 20:53 UTC), `repair-combination-endpoint-v1` (3c), `keep-longer-quote-v1` and `contract-combination-relation-v1` (the fifth piece).
- Date: 1 January 2027.

## Context

In the typed batch of 1 January, three samples ended at decomposition when the three attempts ran out. Each re-ask cured one refusal and met another, and a grounding refusal came on the first attempt in every sample. The runner's checks are serial and stop at the first refusal (schema, grounding and graph, part scope, typed, retention, typed keeping); each re-ask names one check's fault; the feedback is replaced each attempt and only the last rejected answer is shown; the typed keeping check holds the model to every earlier answer, but shows only the last and does not say what was lost; and two grounding messages have no note of their own.

## Decision

Only for typed (v5) decomposition answers, each under its own rule:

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
6. **A longer quote keeps a quote** (`keep-longer-quote-v1`). In the typed keeping check (ADR-140), a baseline quote that no candidate now holds counts as kept when the same candidate now holds an exact input span that contains it, and that span stays inside the input sentences the baseline quote lies in. It is then listed as LONGER, not lost, and the candidate ids are recorded under `typed_longer_quotes` in `part-scope-v1.json`. A sentence ends where part scope's own split ends it (white space after ".", "!" or "?"), and also after an ellipsis sign, after closing quote marks or brackets that follow the mark, and at any line or paragraph break (each stricter). A quote that starts or ends in the white space between two sentences is never kept this way. A span that reaches into any other sentence is lost, as today, and so is a longer quote held only by another candidate. Only QUOTE items change: ids, sentences, questions, kinds, ties and parents are held as before.
7. **The combination relation rule in the first request** (`contract-combination-relation-v1`). The first request's contract carries the re-ask's COMBINATION_RELATION_RULE word for word, not only the shorter sentence of the part-scope instruction.

## How it meets "a retry never changes a verdict"

The pieces change what a re-ask says and, for 3a, 3b and 3c, the exact characters of a quote or the name of an endpoint the model already gave. No check is loosened by pieces 1 to 4: a repaired quote must still be an exact excerpt, and a repaired endpoint must still name a declared feature or member. The refusal order and the number of attempts are unchanged. `keep-longer-quote-v1` is the one bounded loosening, of the keeping rule only: the words of the lost quote still stand, in the same candidate, inside the same sentences. `validate_typed` still raises the first typed fault, read lazily from `typed_faults`, so nothing after it runs; the fold's refusal is still chained to the fold's own error.

## Limits

- 3a repairs quotes only. A statement or field copied with the same drift is not repaired and is still refused as not inside its support.
- 3a never picks between two matching spans; 3b never picks between two features with the same concept.
- A check in piece 1 that fails in any way on a malformed answer is listed as not checked; it never ends the step.
- Piece 1 lists part-scope faults even when grounding refused first; the runner checks part scope only once grounding passes, so the list may name more than the next refusal would.
- The bound of `keep-longer-quote-v1` is the sentence. On the two batches (1 January and 29 December) every seen swap of a quote for a longer one added the preceding sentence, so none falls inside the bound (measure in the project folder).
- The split is not a full sentence parser: a mark with no white space after it ("x.Y") and an abbreviation ("e.g. a pump") are read as part scope reads them.
- 3c reads only exact feature ids, never a concept or another letter case.
- Ids in the lists are the answer's own ids; they are shown as ids, as the ADR-074 details already do.

## Tests

`tests/unit/web/test_typed_answer_repairs.py` (the uniform span and its refusals, each repaired item listed by path, operation quotes, endpoints by a unique concept and the ambiguous or unknown cases left, the runner repairing at 0 calls and recording it, and off refusing as before with no record key) and `tests/unit/web/test_typed_reask_pieces.py` (off byte-identical, every check listed at once without answer text, the stated limit, a check whose needs do not stand not guessed, the baseline block and what was not kept, the combination notes, and a good answer unchanged apart from the two stated notes); `tests/unit/web/test_typed_reask_rulings.py` (3c and the cases it leaves, the sentence bound, a longer quote of another candidate, keeping off and on through the runner with the record, and the rule in the first request only when named).
