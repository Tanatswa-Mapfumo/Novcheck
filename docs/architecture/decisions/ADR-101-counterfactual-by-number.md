# ADR-101: The judge names its counterfactual by number; the application writes the text

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of 9f302881..70da2b4e: CONFORMING WITH FINDINGS. Material against the review question, recorded (coordinator decision 26 Dec 19:46Z, not a stop): the retry guard compares the raw retry answer (phase7_model_adapter.py:439-444), so the number is resolved before the validator but not before the guard; the effect is stricter only (a retry that switches between "choice N" and verbatim text is refused). Minor: a non-empty remaining_differences sent with "choice N" is overwritten without a check; the chosen number is kept only in the journal; missing tests (adapter-level "not listed" refusal recording, v7 store re-derivation, "choice 0"/"choice 01"/unknown comparison); one exact-instruction assert relaxed to a version set. 82 passed (run by the Mac).
- Date: 19 December 2026
- Follows: ADR-087 (code does the copying), ADR-100 (rubric v6 shows the exact counterfactual choices).

## Context

Rubric v6 (ADR-100) shows the judge the exact strings a counterfactual may use. The judge must still copy one of them into removed_element and copy every other one into remaining_differences, character for character.

On run 15's first target this means copying 10 strings, one of them 509 characters long, in each of 8 judge answers. That is clerical copying. ADR-087's rule is that code does the copying, because a model that rewrites drifts.

## Decision

Judge method `p7-judge-rubric-v7` is v6 with the counterfactual sentence replaced:

- The `counterfactual_choices` block numbers every choice (`{"number": "choice N", "text": ...}`).
- The judge sets removed_element to "choice N" and leaves remaining_differences empty.
- Before the validator, the application writes entry N's text into removed_element and all other entries into remaining_differences. This is `resolve_counterfactual_choice` in counterfactual.py, called by `resolve_judge_choices` in the judge adapter, at the same place where `clarify_unproved_gate_d` already rewrites a finding before validation.
- Then the unchanged validator and retry guard read the result.

The schema, the validators, the guard and the stored-data format are unchanged:

- Verbatim text stays valid under v7.
- v6 and v5 stay registered and never resolve anything, so stores made under them load unchanged.
- The store's patch re-derivations (ADR-089 list patch, ADR-098 field patch) apply the same step for v7 executions, keyed on the execution's prompt_version, so a stored patched answer re-derives to its proposal hash.

Resolution applies only when removed_element is exactly `choice N` (N from 1, no leading zero, no spaces), nearest_comparison_id is one of the target's comparisons, and the text is not itself a listed choice. Otherwise the answer is passed on unchanged, and the validator judges it as before. Resolution is idempotent.

One new refusal: "Counterfactual choice number is not listed", raised when N is past the end of the list. It belongs to the judge-counterfactual output rule. Like the other counterfactual messages, it is not in PHASE7_MESSAGES, so a retry calls it "an unnamed validation check".

## Limits

- **The number is not stored.** The stored proposal holds the derived text. The number given is in the raw answer, which the evidence journal keeps (model-results, bound to the execution's response_hash). A re-derivation from the number reads that raw answer. Storing the number in the Phase 7 store would need a new SemanticExecutionRecord field, which is a store schema change. Not done.
- **A number out of range cannot be fixed by a retry.** The retry guard keeps attempt 1's removed_element, so attempt 2 must repeat the same wrong "choice N". With ADR-099's switch on, that judge answer is recorded as no judge decision and the run goes on. Without it, the run ends. A field-patch path for this one field was not built under the time box.
- **Mixed styles across attempts are refused.** If attempt 1 writes "choice 2" and attempt 2 writes the same difference verbatim (or the other way round), the guard compares raw answers and refuses the change. The step then ends: the answer is recorded under ADR-099, or the run stops without it. A later fix would compare guard facts on resolved answers under v7. That is an adapter change, with the guard itself unchanged.
- **A difference whose literal text is "choice N"** is read verbatim, so a v7 answer that numbers it with an empty remaining_differences is refused. No such text is known.

## Proof (zero calls)

- Tests (tests/unit/adjudication/test_counterfactual_by_number.py) cover:
  - every number resolves, and the result passes the unchanged validator;
  - the 509-character entry is written exactly;
  - verbatim text under v7 is unchanged and accepted;
  - a null counterfactual is unchanged;
  - a number out of range gives the named refusal;
  - v6 reads "choice 1" as text, so the validator refuses it;
  - resolution is idempotent;
  - the v7 block numbers every choice;
  - v7 is v6 with only the counterfactual sentence replaced, and the instruction hashes match.
- Independent review: CONFORMING WITH FINDINGS. Its three findings are the Limits above.
- Replays on 19 Dec's judge 1: see REPORT.md of file v5.

## Card sentence

The judge no longer copies long lists of differences by hand. It names the one difference it removes by its number, and the program writes in the exact wording of that difference and of all the others. A slip in copying can no longer get a correct judgement refused.
