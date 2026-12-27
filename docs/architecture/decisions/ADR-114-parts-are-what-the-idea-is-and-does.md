# ADR-114: Only what the idea is and does becomes a part

- Status: **Proposed**. It is approved for building and merging after review by the owner's card of 27 Dec 2026, 17:09:20 UTC, which chose "Yes, build both fixes" on "Build the fix so only the idea itself is split into parts?". The option read: "Only what the idea is and does becomes a part; the rest stays as context. A run that cannot finish stops after about 10 calls, and you set a limit on parts per run. Merged after review. Nothing paid."
- Branch: `claude/v10-part-scope`, on top of `claude/v10-early-stop` (ADR-113, the card's other fix).
- Date: 27 December 2026.

## Context

Run 16 split a 3,965-byte idea into 24 parts and 3 combinations. Only about 10 of the 24 were the invention. The rest were the idea's layout:
- its problem, today's approach, claimed advantages, expected measurements, where it is used, constraints and unknowns, each as one or more parts;
- each section of the text again as a "section" part standing beside the step parts it contains.

Three causes:
1. Decomposition A made almost every sentence a candidate (26), B made every section one (13). The granularity text of decomposition v2 asks for framing to stay framing, but nothing enforces it.
2. Reconciliation must keep every candidate. Its merge rule and CONTEXT_ONLY rule (refused for any candidate with relationships) leave no way to drop framing or fold a section into its own steps.
3. Nothing limits the number of parts (ADR-113 now refuses such a run right after decomposition; this ADR stops it from happening).

The CIR already holds every framing fact in its own fields (problem, target users or context, significance claims, application setting, claimed advantages, constraints, unknowns, user-supplied evidence). It has no field for the idea's mechanism, so the mechanism lives only in the parts.

## Decision

A selector `decomposition_scope`, values `original` (default, every request byte unchanged) and `part-scope-v1`. Only a marked reference-profile live smoke run may select `part-scope-v1`; live_smoke selects it by default, and an approval record must name `original` to run without it.

Under `part-scope-v1`:

1. **Prompts.** Decompositions A and B become `decomposition-a-v3` and `decomposition-b-v3`: the v2 texts plus a paragraph saying a candidate is only what the idea is or does (a component, a mechanism, a step of its operation, or a combination), the framing stays in the CIR, a section heading is layout, and a summary never stands beside its contents. The plan becomes `mcu-reference-plan-v4`: the v3 text plus the containment rule below. The v2 and v3 texts are unchanged byte for byte.
2. **Framing check (decomposition, native).** A candidate is refused (`candidate restates idea framing`) when every sentence of its statement is a whole sentence, or the whole text, of a CIR framing field (the sentences may come from different fields; the first field is named). A phrase that only occurs inside a framing sentence is never enough, and a statement with any other sentence is never framing. A leading `Label:` before the first sentence is treated as a section heading and ignored only when it is at most 8 words, starts a line of the original input, and names none of the candidate's own feature concepts (function words aside). The check runs after the unchanged grounding checks, in both the native decomposer and the alpha runner's recovery loop.
   - Re-ask: category `PART_SCOPE_FRAMING` with a fixed note (remove those candidates and any combination member or relationship naming them, keep the rest unchanged), and on the reference profile the positions and CIR paths at fault (`candidates[3]: its statement only restates the idea's constraints[0]`), never model text. The existing loop's attempt limit applies: at most two re-asks for each of A and B, so at most four more calls in all.
3. **Containment check (plan, native).** A plan is refused (`represented group statement contains another group's statement`) when one output group's statement contains another's as one or more whole sentences (a phrase inside a sentence never counts, so a component named inside a mechanism sentence stays its own part). The fix is to fold the contained group into the containing one. The pairs are chosen so that folding ALL of them at once passes the unchanged checks: they are taken in a fixed order (longest containing statement first) and a pair is kept only if, with every pair kept so far, each fold's material fields still nest (for every field one value contains every other), every combination keeps at least two distinct groups, and no combination relationship joins a group to itself. Only kept pairs are refused and named, so the re-ask always has an answer: apply exactly the named folds (a test applies them to every variant of the reference plan and the constructor accepts the result).
   - Re-ask: the existing ADR-053 plan re-ask (one), category `PLAN_CONTAINED_GROUP`, with the group positions to fold. The note also says to retarget context bindings and feature attachments that named a removed group. If the plan has a second, unrelated fault, the positions may be missing and the fixed note alone is sent.

Nothing existing is loosened. CONTEXT_ONLY, merge, retention and combination rules are unchanged; framing never reaches reconciliation, so no framing candidate needs CONTEXT_ONLY.

## Consequences

- A framing fact is not searched as a part. It stays in the CIR, which the sufficiency, planning, Phase 6 and Phase 7 requests already carry, so nothing is discarded.
- **Risk: a real part described only inside a framing sentence.** If the normalizer puts a mechanism sentence into, say, the problem statement or a claimed advantage, the decomposer cannot make it a part (a statement must be literal input). Its facts stay in the CIR as context. Run 16 had one such sentence, a claimed advantage whose cause another part already carries.
- **Not covered: today's approach.** The CIR has no field for the baseline, so a baseline part is not refused natively. The v3 prompt asks for it to stay framing; the model may still make it a part.
- Run 15's reference idea would lose its "Only indoors." and "uses less energy than a fixed timer" parts (both restate CIR fields). That is the intended rule, and it changes run 15's part list if the reference idea is run again under `part-scope-v1`.
- Up to four more decomposition calls (two re-asks for each of A and B, inside the existing attempt limit) and one more plan call per run, only when the model does not follow the prompt. ADR-113's finish check counts known calls as before.
- **Possible stop.** If the normalizer put mechanism sentences into framing fields, a decomposition could have no candidate left that passes. The run then stops at decomposition after its re-asks (a few cents); it does not continue with a wrong part list.
- **A heading that is really content.** A line such as "The sensor wakes the relay: The lamp turns off when the room is empty." whose second sentence is a framing field, and whose first clause names no feature concept of the candidate, would still be treated as a heading. Rare; the clause's facts stay in the input and the other parts.
- An approval record written before this ADR has no `decomposition_scope` key and so allows `part-scope-v1`, which the 17:09:20 card approved as the new behaviour. To run without it, the record must name `original`.
- The live smoke job summary now shows the scope, the maximum of targets and the finish check's outcome (ADR-113 review minor 5).

## Verification (0 calls)

- `tests/unit/mcu/test_part_scope.py`: framing and non-framing statements; the heading rule (line start, length, concepts); the reference idea's two framing candidates named by position and path in both decompositions; the trimmed decomposition passes; containment needs whole sentences, never collapses a combination, and refuses only foldable sets; a summary bound to the whole input is refused only under the selector, and folding exactly the named groups gives a plan the constructor accepts (all five variants); the reference plan is unchanged under the selector; versions and texts extend the earlier ones byte for byte.
- `tests/unit/mcu/test_part_scope_plan_reask.py`: end to end through `reconcile_reference_decompositions`, plan v4 is requested, a plan keeping A's and B's identical parts as separate groups is re-asked once with the named category and positions, and the folded plan is accepted; without the selector the same plan is accepted at once with v3.
- `tests/unit/web/test_part_scope_reask.py`: v3 decompositions A and B with framing candidates get one named re-ask without model text and the trimmed answer is accepted; v2 accepts the same answer without the new text; the native decomposer applies the same check.
- `tests/unit/web/test_part_scope_kit.py`: kit default, overlay, settings bound, record rule, session wiring, job summary.
- `tests/unit/test_status_yaml_parses.py`: docs/development/status.yaml parses (four long values re-quoted, text unchanged; it had not parsed since at least ec5cde1).
- **Proof on the saved evidence** (cloud, not committed): run 16's saved answers. Decomposition A: 14 of 26 candidates refused as framing (problem 2, advantages 3, measurements 3, setting 1, constraints 1, users 1, unknowns 3). B: 6 of 13 (its problem, advantages, measurement, setting, outcomes and unknowns sections). Run 16's saved plan under the containment check: the operation-sequence group is refused beside 4 of its 5 step groups, the measurement section beside 2 of its 3 items and the constraints section beside 2 of its 3 (the third of each stays out because folding all three would collapse decomposition A's combination of them); folding exactly the named groups gives a plan the constructor accepts (16 parts, since that plan was built from the v2 candidates that still include framing). What would remain is about 7 to 8 parts (the baseline, a summary part, four component parts, the operation sequence with its steps, perhaps one step left beside it) and 1 combination, so about 8 to 9 targets; ADR-113 refuses more than 8 at no further cost. That is an estimate: the re-asked answers were never sent. Run 15's saved answers: "Only indoors." and the energy advantage refused in both decompositions; its saved plan passes the containment check.
