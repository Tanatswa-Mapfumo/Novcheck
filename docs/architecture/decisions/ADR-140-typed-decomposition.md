# ADR-140: A typed decomposition answer (decomposition v5)

- Status: **Proposed**. Built at 0 paid calls on the build thread's order of 29 Dec 2026 (21:35 UTC), after the split sampling batch showed the excess targets come from how the answer is split (steps listed as parts, restating combinations, behaviours listed as parts, a host split from what runs in it), not from components. NOT approved for use or merge: it changes what each reading lists as a part, so it needs the cloud's adversarial review, the Mac's review and the owner's card.
- Branch: `claude/v11-typed-decomposition`, on the merge ref `claude/v11-merge-card` d5250839.
- Rule name `typed-decomposition-v1` under ADR-125's `verdict_rules` (needs `scoped-v1`, so part-scope-v3). It sits under ADR-134's cap of 8; it does not replace it.
- Date: 29 December 2026.

## Context

The sampling batch's readings listed steps as parts (5 of 12 readings, 25 parts), 19 combinations that restate others, 6 behaviour parts and twice split a host from the timer it runs. ADR-119 sets some of these aside afterwards by text tests, and ADR-133's fold of steps was withdrawn after four review rounds. Here the reading itself says what each item is.

## Decision

With the rule named, `decompose_a` and `decompose_b` are asked for `decomposition-a-v5` / `decomposition-b-v5` (the v4 part-scope text plus a typed section). Without it every request, answer and file is byte-identical (tested: a v4 request carries no typed text).

The answer adds:

1. `idea_kind` (DEVICE, METHOD, SOFTWARE, MATERIAL, BUSINESS, MIXED), stated by each reading. It gates nothing. When the readings differ, each reading's own split is used, the record writes both kinds and `idea_kind_differs`, the reader says so, and the batch scorer counts it.
2. A `kind` on every candidate: COMPONENT, FUNCTION, METHOD_STEP, CONTENT, SERVICE_ELEMENT.
3. Steps (option A, chosen by the build thread after review round 3): a step that listed COMPONENT candidates carry is either an exact operation sentence of the whole-idea combination (with the ids it involves) or a METHOD_STEP whose `carried_by` lists those COMPONENT ids. Either way the APPLICATION attaches it, at 0 calls; no answer is ever re-asked to move a part. A METHOD_STEP with `carried_by` empty stays a part, whatever the idea's kind (so a material's novel making step stays a part). Nothing is inferred from wording or shape: only the model's own tie counts, only a top-level METHOD_STEP may carry one, and a tie to an unknown id or to a non-COMPONENT is a refusal that moves nothing.
4. Functions are parts. The test (stated in the prompt): a FUNCTION has its own input or trigger and its own result named in the input, and another part or the user calls on it. A behaviour says how an existing part acts or must not act toward other parts. Separate functions must not be folded into one part with behaviours, and no FUNCTION, COMPONENT, CONTENT or SERVICE_ELEMENT is ever folded.
5. Behaviours are exact sentences on their part. They become features `behaviour:N` of the part and join its support, so a source has to show them; the reader says so.
6. A limit of 8 top-level parts (attached steps and sub-parts not counted), worded as a limit and never a target: further parts get a `parent_id` and are sub-parts (one level), keeping their quotes; they are listed with depth 2. `parent_id` is the way out of the limit ONLY, and the application never chooses which sub-parts get a slot (the lift, all or nothing, the build thread's rule): when the answer holds 8 parts or fewer in total (top-level plus sub-parts; attached steps are not parts), every sub-part is lifted to the top level and added to the whole-idea combination (which held it through its parent), recorded as `lifted_sub_parts`; with more than 8 in total the hierarchy is honoured as answered and nothing is lifted, whatever room is left; with no whole-idea combination (one part as answered) nothing is lifted, since the one part holds the whole idea. Nothing is ever partly lifted, so no order is chosen and nothing differs between the two readings by the application's doing. Measured risk, stated: on a long idea a reading that nests deeply gets few targets and many elements; the D10 sample shows how the two readings' parents compare.
7. Exactly one combination with `whole_idea` true, holding every top-level part (a sub-part counts as its parent, an attached step as its carriers). With a single top-level part there is none. A combination may name any candidate.
8. Feature ids beginning `behaviour:`, `sub:`, `step:`, `field:` or `assembly:` are reserved for the fold.

Native checks at 0 calls (each a named re-ask inside the existing three attempts, none asking a part to move): the answer is first checked as v4 (grounding, graph and part scope on every candidate, positions as answered), then: behaviour and operation sentences are exact excerpts; `carried_by` only on a top-level METHOD_STEP and only naming listed COMPONENTs; more than 8 top-level parts; a parent that is not a top-level part (or is an attached step); not exactly one whole-idea combination (two or more top-level parts); a whole-idea combination not holding every top-level part; operation steps elsewhere; an operation step naming an unknown id; a reserved feature id; and, last, the fold itself followed by v4's grounding of the folded reading (FOLD_REFUSED), so an answer the runner accepts can never fail later outside the loop. ADR-114's retention rule reads a typed answer exactly as it reads v4 (every candidate at its position), with no exemption.

The fold (deterministic; replayable from a saved v5 answer at 0 calls; the folded reading is checked again by v4's grounding; provenance set by the application):
- A sub-part's quotes join its parent's support; its statement, features, behaviours and stated fields become the parent's features `sub:<id>`, `sub:<id>:<feature>`, `sub:<id>:behaviour:N`, `sub:<id>:field:<name>`; its links join the parent's (feature ids renamed); its open questions join the parent's.
- An attached step's quotes join the whole-idea combination's support; its statement, features, behaviours and fields become that combination's features `step:<reading>:<id>...`. When the whole idea folds into a single part (one top-level part, with or without a whole-idea combination), the step, and the whole-idea combination's operation sentences, go to that part, and the record names it. Its open questions go to its first carrier's part. Its own links between its features cannot sit on a combination (combination links join members), so they are kept in the fold record with ids.
- Operation sentences become the whole-idea combination's features `step:<reading>:N`. Step ids are named by reading so reconciliation's merge of two equal whole-idea combinations never collides.
- Combinations read a sub-part as its parent and an attached step as its carriers' parts. A link that would end inside one part is kept in the fold record. Combinations that become the same members are one (supports, links and steps merged; the record says which merged into which). A combination left inside one part gives that part its quotes as `assembly:<id>:N` features.

Where a step's facts go (condition 3): to the whole-idea combination only, never onto the features of the components it involves. A step says how the parts work together; put on a component, it would require any source that shows the component to show the step as well, so a component that exists on its own could no longer be found to exist. On the whole-idea combination a source has to show the step for the idea as a whole, which is where its novelty would live.

With the rule named, ADR-119's structural set-asides are not applied (the record is written, empty): the typed answer decides steps and the whole idea at source, and ADR-119's text test would set aside a step this rule keeps as a part. ADR-130 still runs after it.

Recorded in part-scope-v1.json under `typed_decompositions` (per reading: rule, prompt version, idea kind, top-level and sub-part counts, rows of id, kind, depth, parent or destination, behaviour and step counts, and `fold_notes`: each attached step with its carriers, destination, feature count and the links kept only in the record; ids and counts only, no idea text) and `typed_idea_kinds`. The reader adds "How each reading split your idea", with a line for every sub-part, attached step and merged or absorbed combination; an unreadable record is said to be unreadable.

## Limits (stated)

- A long idea's sub-parts are not judged as targets: their verdicts rest on the element test of their parent (their quotes and features are the parent's), and combinations across two parents are not judged.
- A step the model does not tie stays a part, and a component mislabelled as a step without a tie stays a part too: the safe side, no part lost. A step labelled COMPONENT stays a part.
- The function/behaviour test is in the prompt only; no native check can tell them apart. The batch marks D07's functions.
- idea_kind is the model's statement; it is recorded and counted, never used.
- An attached step's own links between its features, and a combination link that ends inside one part, are kept in the fold record only (the quotes holding them stay).
- A behaviour worded as a step is not checked (the stricter side: it is a feature a source has to show). An operation step's `involves` ids are checked, not carried. A sentence may appear both as one part's support and another's behaviour.
- With this rule, set-aside-features-v1 and structural-scope-v2 do nothing (ADR-119 is not applied); they may still be named, so one record serves the batch. The carried-features list leaves `step:` features to the split section.
- Recorded ids are model-written (as in earlier records).

## Consequences

- No new calls; a typed re-ask uses an attempt the loop already has. The answer is somewhat longer (kinds, operation list).
- Batch: 5 relay samples plus D07 (software), D02 (a material whose novelty is a step), D05 (business), D10 (long); the record names this rule and ADR-139's two rules; the cap not selected.

## Review

- Cloud adversarial round 1 (29 Dec): NOT CONFORMING, four material. M1 answers the runner accepted could fail in the fold outside the re-ask loop (feature id collisions; a combination link naming a sub-part): fixed by reserved ids, the sub-part check and FOLD_REFUSED. M2 unnamed step ids collided in reconciliation's merge: fixed by `step:<reading>:N`. M3 retention and STEP_CARRIED could use up the three attempts: fixed as stated under Limits. M4 a sub-assembly inside one parent and a sub-part's fields, links and questions were dropped: combinations may no longer name sub-parts, and the fields, links and questions are carried. Minors: m1 (one top-level part) fixed by behaviours; m2 fixed by the sub-part check; m6 fixed in the carried list; m7 fixed (depth must be an integer); m9 fixed; m3, m4, m5, m8 stated above.

- Cloud adversarial round 2 (29 Dec): NOT CONFORMING, three material, all in retention's interplay with the typed rules. MAT-1 the round 1 exemption excused any candidate written into the operation list, so a component could be dropped: now only a step-worded candidate whose every feature, link and field lies in the sentence. MAT-2 with one top-level part the moved step goes to behaviours, which the exemption did not read: it does now. MAT-3 a member made a sub-part left an earlier combination unstated while SUB_PART_IN_COMBINATION refused restating it: retention now reads each combination with its members' sub-parts. Minor: a sub-part feature named like a field collided in the fold: fields are `field:` named and that prefix is reserved.

- Option A (build thread, 22:32 UTC, after round 3; conditions 1 to 5 each tested): the move re-asks (STEP_CARRIED, the sub-part refusal, the repeated whole-idea refusal), the name heuristic, the step-wording re-ask and every retention exemption are removed. The fold acts only on a model-tied METHOD_STEP. Rounds 1 to 3's retention findings (M3, MAT-1 to MAT-3, MAT-A, NEW-1, NEW-2) no longer have a route: retention reads the answer as v4 and nothing is excused.

- Option A review round 1 (cloud): NOT CONFORMING, two material. MAT-1 with one top-level part and a whole-idea combination, the attached step and the operation sentences were lost (the combination collapsed into the part): they now go to that part and the record names it. MAT-2 a component or function given a parent below the limit stopped being a target: sub-parts are now raised while room remains under 8. Minors stated: an absorbed or merged combination keeps its quotes but not its own label; the re-ask detail is chosen by the answer's own prompt_version, so a v4 run whose answer wrongly claims v5 gets no position detail (the fixed note still holds).

- Option A review round 2 (cloud): NOT CONFORMING, one material, a regression of round 1's MAT-2 fix: with one answered part, its sub-parts and no whole-idea combination, raising a sub-part left two targets and no whole-idea combination, and a step tied to the sub-part landed on a component. Fixed: no sub-part is raised when the answer has no whole-idea combination (the one part holds the whole idea). Minor m1 fixed (a step's record names the combination that stands after a merge); m2 stated (the record's sub_parts count includes raised ones; promoted_sub_parts tells them apart).

- The lift (build thread, 22:50 UTC, after the stop rule): partial raising "while there is room" is replaced by the all-or-nothing lift above; two holes found before building and answered as stated (lifted parts join the whole-idea combination; no lift without a whole-idea combination).

## Tests

tests/unit/mcu/test_typed_decomposition.py (39), tests/unit/web/test_typed_decomposition_runner.py (12).
