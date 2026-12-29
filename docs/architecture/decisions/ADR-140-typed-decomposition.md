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
3. Steps, a local rule: a step stands as a METHOD_STEP part only when no listed COMPONENT carries it (its excerpt names the component). Otherwise it is attached, as an exact sentence in input order, to the operation list of the one whole-idea combination, with the ids it involves. The rule keys on COMPONENT only, whatever the idea's kind, so a material's novel making step stays a part even when it names an ingredient (CONTENT).
4. Functions are parts. The test (stated in the prompt): a FUNCTION has its own input or trigger and its own result named in the input, and another part or the user calls on it. A behaviour says how an existing part acts or must not act toward other parts. Separate functions must not be folded into one part with behaviours.
5. Behaviours are exact sentences on their part. They become features `behaviour:N` of the part and join its support, so a source has to show them; the reader says so.
6. A limit of 8 top-level parts, worded as a limit and never a target: further parts get a `parent_id` and are sub-parts (one level), keeping their quotes; they are listed with depth 2.
7. Exactly one combination with `whole_idea` true, whose members are every top-level part. Another combination with the same members is refused. With a single top-level part there is no whole-idea combination, and the steps it carries go, exactly, in its behaviours. Combinations, their members and their relationships name top-level parts only.
8. Feature ids beginning `behaviour:`, `sub:`, `step:` or `field:` are reserved for the fold.

Native checks at 0 calls (each a named re-ask inside the existing three attempts): the answer is first checked as v4 (grounding, graph and part scope on every candidate, positions as answered), then: behaviour and operation sentences are exact excerpts; a candidate whose every excerpt is worded as a step is a METHOD_STEP; a METHOD_STEP that names a listed COMPONENT is refused; more than 8 top-level parts; a bad parent; not exactly one whole-idea combination; its members not the top level; a repeat of it; operation steps elsewhere; an operation step naming an unknown id; a combination naming a sub-part; a reserved feature id; and, last, the fold itself followed by v4's grounding of the folded reading (FOLD_REFUSED), so an answer the runner accepts can never fail later outside the re-ask loop.

The accepted answer is folded into v4's form, so every later step reads what it reads today: a sub-part's quotes join its parent's support; its statement, features and stated fields (mechanism, purpose, object, intended effect, context) become the parent's features `sub:<id>`, `sub:<id>:<feature>`, `sub:<id>:field:<name>`; its relationships join the parent's with their feature ids renamed; its open questions join the parent's; operation steps become the whole-idea combination's features `step:<reading>:N` (ADR-128's carried-feature slot, named by reading so reconciliation's merge of two equal whole-idea combinations never collides); a combination member that is a sub-part is replaced by its parent, and a combination left inside one parent is dropped (it is that parent's detail). The folded reading is checked again by v4's grounding. Provenance is set by the application.

With the rule named, ADR-119's structural set-asides are not applied (the record is written, empty): the typed answer decides steps and the whole idea at source, and ADR-119's text test would set aside a step this rule keeps as a part. ADR-130 still runs after it.

Recorded in part-scope-v1.json under `typed_decompositions` (per reading: rule, prompt version, idea kind, top-level and sub-part counts, rows of id, kind, depth, parent, behaviour and step counts; ids and counts only, no idea text) and `typed_idea_kinds`. The reader adds "How each reading split your idea"; an unreadable record is said to be unreadable.

## Limits (stated)

- A long idea's sub-parts are not judged as targets: their verdicts rest on the element test of their parent (their quotes and features are the parent's), and combinations across two parents are not judged.
- The step test is by names: a METHOD_STEP whose excerpt names every word of a component's label (generic words left out) is carried. A label the step does not repeat escapes the check; it is then a part, the safe side (no part lost).
- The function/behaviour test is in the prompt only; no native check can tell them apart. The batch marks D07's functions.
- idea_kind is the model's statement; it is recorded and counted, never used.
- ADR-114 retention against a typed answer: an earlier candidate is held where the step rule moved it, and left out of the check, only when its statement is worded as a step, is as a whole one of this answer's operation steps (or, with one top-level part, a behaviour), and every feature concept, relationship concept and material field value it had lies in that sentence (a feature a source has to show). Every other candidate is checked as before, so a component can never be excused by being written into the operation list. A combination counts the sub-parts of its members as members (as the fold does), so a member made a sub-part still states an earlier combination. A paraphrased step can still use the third attempt.
- A behaviour worded as a step is not checked (the stricter side: it is a feature a source has to show). An operation step's `involves` ids are checked, not carried. A sentence may appear both as one part's support and another's behaviour; nothing refuses it.
- With this rule, set-aside-features-v1 and structural-scope-v2 do nothing (ADR-119 is not applied); they may still be named, so one record serves the batch. The carried-features list leaves `step:` features to the split section.
- Recorded ids are model-written (as in earlier records).

## Consequences

- No new calls; a typed re-ask uses an attempt the loop already has. The answer is somewhat longer (kinds, operation list).
- Batch: 5 relay samples plus D07 (software), D02 (a material whose novelty is a step), D05 (business), D10 (long); the record names this rule and ADR-139's two rules; the cap not selected.

## Review

- Cloud adversarial round 1 (29 Dec): NOT CONFORMING, four material. M1 answers the runner accepted could fail in the fold outside the re-ask loop (feature id collisions; a combination link naming a sub-part): fixed by reserved ids, the sub-part check and FOLD_REFUSED. M2 unnamed step ids collided in reconciliation's merge: fixed by `step:<reading>:N`. M3 retention and STEP_CARRIED could use up the three attempts: fixed as stated under Limits. M4 a sub-assembly inside one parent and a sub-part's fields, links and questions were dropped: combinations may no longer name sub-parts, and the fields, links and questions are carried. Minors: m1 (one top-level part) fixed by behaviours; m2 fixed by the sub-part check; m6 fixed in the carried list; m7 fixed (depth must be an integer); m9 fixed; m3, m4, m5, m8 stated above.

- Cloud adversarial round 2 (29 Dec): NOT CONFORMING, three material, all in retention's interplay with the typed rules. MAT-1 the round 1 exemption excused any candidate written into the operation list, so a component could be dropped: now only a step-worded candidate whose every feature, link and field lies in the sentence. MAT-2 with one top-level part the moved step goes to behaviours, which the exemption did not read: it does now. MAT-3 a member made a sub-part left an earlier combination unstated while SUB_PART_IN_COMBINATION refused restating it: retention now reads each combination with its members' sub-parts. Minor: a sub-part feature named like a field collided in the fold: fields are `field:` named and that prefix is reserved.

## Tests

tests/unit/mcu/test_typed_decomposition.py (28), tests/unit/web/test_typed_decomposition_runner.py (11).
