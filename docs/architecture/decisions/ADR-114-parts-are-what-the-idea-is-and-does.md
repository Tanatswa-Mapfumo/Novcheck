# ADR-114: Only what the idea is and does becomes a part

- Status: **Proposed**. It is approved for building and merging after review by the owner's card of 27 Dec 2026, 17:09:20 UTC, which chose "Yes, build both fixes" on "Build the fix so only the idea itself is split into parts?". The option read: "Only what the idea is and does becomes a part; the rest stays as context. A run that cannot finish stops after about 10 calls, and you set a limit on parts per run. Merged after review. Nothing paid."
- Branch: `claude/v10-part-scope-v2`, on top of `claude/v10-part-scope` b638e726 (not rewritten), on Mac main ad0710b (ADR-113 merged).
- Revision: the Mac's review of b638e726 was NOT CONFORMING (M1 the phase 2 guard bans `re.search` in `mcu/`; M2 a real part could be refused only because its sentence is also a framing field, and model-written unknowns counted as framing; M3 the plan fold kept the containing group, so a mechanism group could absorb its components). This version replaces the design of b638e726 as described below; plan v4 and the plan containment check are withdrawn.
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

Under `part-scope-v1`, decompositions A and B only (the plan, review and every later step are unchanged; plan stays `mcu-reference-plan-v3`):

1. **Prompts.** Decompositions A and B become `decomposition-a-v3` and `decomposition-b-v3`: the v2 texts byte for byte plus a paragraph. It says a candidate is something the idea is or does (a component, a mechanism, a step of its operation, or a combination) and is never dropped; the framing stays in the CIR; a sentence the CIR also holds as framing that states what the idea is or does stays a candidate with its mechanism in the input's own words; a heading is layout; a summary of other candidates is a combination of them, never a candidate beside them.
2. **Framing check (native).** A candidate **with no mechanism** is refused (`candidate restates idea framing`) when every sentence of its statement is a whole sentence, or the whole text, of a grounded CIR framing field (the first field is named). Framing fields are problem, target users or context, significance claims, application setting, claimed advantages, constraints, user-supplied evidence, and an unknown only when its text occurs in the original input (a model-written unknown is never used). A phrase inside a framing sentence is never enough, and a statement with any other sentence is never framing. A leading `Label:` is ignored as a heading only when it is at most 8 words, starts a line of the original input, and names none of the candidate's feature concepts (function words aside). No regular-expression search is used (the phase 2 guard).
   - Mechanism escape (M2): a candidate that gives a mechanism is never refused by this check, so a real part whose sentence the normalizer also put in a framing field is kept by the re-ask, not deleted.
   - Re-ask: category `PART_SCOPE_FRAMING`, fixed note: never delete a component, mechanism or step; for each named candidate, if it states what the idea is or does keep it and set its mechanism from the input's words, otherwise leave it out (and any combination member or relationship naming it). On the reference profile the positions and CIR paths at fault are added, never model text.
3. **Summary check (native, M3).** A candidate of two or more sentences is refused (`candidate only repeats other candidates`) when every sentence of its statement (heading aside, same rule) is a whole sentence of another candidate of the same decomposition (never an identical duplicate) and those sentences come from at least two others. Every matching candidate is named, so the outcome does not depend on candidate order. The summary is the one asked to change: re-ask category `PART_SCOPE_SUMMARY`, fixed note: state it as a combination of the listed candidates (its statement as the combination statement, relationships only in the input's own words), move its relationships to that combination, change every combination or relationship that named it, and keep every listed candidate as it is. The positions are named. A component is never folded away; the contents always stay.
   - Overlapping windows: in a chain of two-sentence candidates (S1 S2, S2 S3, S3 S4), the middle one repeats its neighbours and is re-asked as their combination. Its relationship is then carried by that combination, as the direction allows; nothing is deleted.

Both checks run after the unchanged grounding checks, in the native decomposer and in the alpha runner's recovery loop, inside the existing attempt limit (at most two re-asks for each of A and B, so at most four more calls). Nothing existing is loosened: reconciliation, CONTEXT_ONLY, merge, retention and combination rules are unchanged.

## Consequences

- A framing fact is not searched as a part. It stays in the CIR, which the sufficiency, planning, Phase 6 and Phase 7 requests already carry.
- **Not covered: summaries across decompositions.** B's section beside A's steps is two decompositions; nothing native refuses it and the plan is unchanged. The v3 prompt asks each decomposition to state a summary as a combination; reconciliation may still keep a group beside its contents. If the targets then exceed the maximum, ADR-113's finish check stops the run right after decomposition and says so, at no further cost.
- **Not covered: today's approach.** The CIR has no baseline field, so a baseline part is not refused natively.
- **The escape can be used loosely.** A model may give a framing candidate a mechanism to keep it. The prompt forbids it; the cost is an extra part, never a lost one, and the maximum of targets bounds it.
- Run 15's reference idea loses its "Only indoors." and energy-advantage parts unless the model gives them a mechanism (both restate CIR fields). That changes run 15's part list if the reference idea is run again under `part-scope-v1`.
- **A heading that is really content.** A line-start clause of at most 8 words that names no feature concept of the candidate is still treated as a heading. Rare; the clause stays in the input and the other parts.
- Up to four more decomposition calls per run, only when the model does not follow the prompt. **Possible stop:** if a decomposition cannot be made to pass in its attempts, the run stops at decomposition (a few cents).
- An approval record written before this ADR has no `decomposition_scope` key and so allows `part-scope-v1`, which the 17:09:20 card approved. To run without it, the record must name `original`.
- ADR-113 amendment (probe judged against `--probe-full-run-cap`) and the job summary fields are unchanged from b638e726.

## Verification (0 calls)

- `tests/unit/test_phase2_architecture_guards.py` passes (M1).
- `tests/unit/mcu/test_part_scope.py`: framing and non-framing statements; the heading rule (line start, length, concepts); the reference idea's two framing candidates named by position and path in A and B; the mechanism escape; an unknown counts only when quoted from the input; the trimmed decomposition passes; the summary rule (whole sentences of two or more others, not a duplicate, a sentence of its own or a phrase; heading only as layout) and its named fault; versions and texts extend the earlier ones byte for byte.
- `tests/unit/web/test_part_scope_reask.py`: v3 A and B with framing candidates get one named re-ask without model text and the trimmed answer is accepted; v2 accepts the same answer without the new text; the native decomposer applies the same check; a summary candidate gets one `PART_SCOPE_SUMMARY` re-ask naming the positions and the fixed answer is accepted.
- `tests/unit/web/test_part_scope_kit.py`, `tests/unit/test_status_yaml_parses.py`: as on b638e726.
- **Proof on the saved evidence** (cloud, not committed): run 16's saved answers, none with a mechanism given on a framing candidate: A 14 of 26 refused as framing, B 6 of 13; no summary within either decomposition (B's sequence beside A's steps is the cross-decomposition case above). Run 15's saved answers: 2 framing in each of A and B ("Only indoors." and the energy advantage), no summary. The re-asked answers were never sent, so the final part count is an estimate: run 16 would likely still exceed 8 targets, and ADR-113 would refuse it right after decomposition.
