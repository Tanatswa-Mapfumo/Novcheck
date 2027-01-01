# ADR-142: After a v4 part-scope re-ask, the next answer keeps every open question and input quote

- Status: **Proposed**. It is opt-in and for the reference profile only. With the rule not named, every request, answer and file is byte-identical. It touches decomposition retention, so it needs a cloud review, the Mac's read and the owner's card before any merge.
- Branch: `claude/v11-scope-kept`, on `claude/v11-typed-on-main` e3bf4d70.
- Asked by the build thread on 1 Jan 2027: the older v4 retention gap, as its own small ADR.
- Date: 1 January 2027.

## Context

When a v4 decomposition answer is refused by a part-scope re-ask (ADR-114: framing or summary), the retention rule holds the rejected answer's candidates by features, statement sentences, relationships and combinations. It does not hold:

- a candidate's unresolved questions;
- the answer's global unknowns;
- a source quote that is not the candidate's statement.

A re-asked answer can therefore drop an open question, or a quote that tied a part to the input, and nothing says so. The typed answer (ADR-140) already holds both (`typed_kept_faults`, the QUESTION and QUOTE points). This rule does the same for v4 answers.

## Decision

The rule `scope-retention-questions-quotes-v1` is an answer-recovery rule, named by the approval record under `answer_recovery`:
- kit flag `--answer-recovery scope-retention-questions-quotes-v1`;
- setting `NOVCHECK_ALPHA_ANSWER_RECOVERY`;
- run-settings key `answer_recovery`;
- reference profile only.

It acts only in a v4 part-scope decomposition (`decomposition-a-v4` / `b-v4`). A typed run keeps ADR-140's own checks, and a run without part scope has no scope re-ask, so the rule does nothing in either.

**Held.** Every answer that a part-scope re-ask rejected for framing or summary is held, in order, as "held proposal N".

**Required of every later answer:**
- **QUESTION:** each unresolved question of each held candidate, and each held global unknown, is an unresolved question of some candidate or a global unknown. This holds for candidates named as framing too, the strict side, as in ADR-140.
- **QUOTE:** each source quote of a held candidate or combination that is an exact excerpt of the input is a source quote of some candidate or combination. A candidate named as a summary keeps its quotes.
  - This is not held for a candidate named as framing in that answer, identified by its position: its quotes are background words, and ADR-114 lets it be set aside.
  - A quote that is not an excerpt may go, because grounding refuses it anyway.

**Order of the checks.** The check runs after ADR-114's candidate retention, so a lost part is still named as a lost part. A loss is refused with its own message and category, `PART_SCOPE_QUESTIONS_QUOTES`. The re-ask names the losses by position only (for example "candidates[0] of held proposal 1: source_support 1"), never by text, with its own fix line. It shows the held proposals as `alpha_part_scope_held_proposal_N` blocks, with a sentence saying they are untrusted. When ADR-114's retention refuses the same answer, its question and quote losses are named in that same re-ask. The rule's note is added to the native contract only when the rule is named. It stays within the loop's three attempts, and a loss never fixed ends the step as any other refusal does.

**What does not change:** ADR-114's candidate retention and its records, grounding, the typed path, alignment, reconciliation and every verdict. No new model call is made.

## Consequences

- A v4 scope re-ask can no longer lose a question or an input quote silently. The cost is a possible extra re-ask, within the same three attempts.
- **Liveness.** An answer that keeps everything is accepted at once (tested). Every required item can be met by copying it into any candidate, so no dead end exists in the rule's own terms. It can still combine with ADR-114's requirements in one answer, as ADR-140 does.
- **Limit.** Identity is exact text. A question reworded is a loss, which is the strict side, as in ADR-140.
- **Risk, K1 (the Mac's read, 1 Jan):** the held set is the union over every held proposal. A question that a second held proposal reworded must then be kept in both wordings, and a one-character difference costs an attempt out of the same three. This is accepted as the strict side and is measured in a later batch with the rule selected.

**Batch scorer.** The frozen ADR-140 batch scorer (a61b9462) does not count PART_SCOPE_QUESTIONS_QUOTES among its retention kinds. That is ruled by the build thread on 1 Jan: ADR-142 is not in that batch, and the scorer's hash must not move. A later batch run with ADR-142 selected needs a scorer version that counts it, frozen before that batch.

## Review

Cloud adversarial review (1 Jan 2027, at 109ea46c): CONFORMING WITH FINDINGS, no material finding. Minors fixed:
- m1: the held blocks now have their own untrusted sentence.
- m2: the detail now has its own fix line.
- m3: question and quote losses are named together with an ADR-114 retention loss.
- m4: the scorer is left as ruled, see Batch scorer above.
- m5: lint.
- m6: framing is matched by position, not by id.
- m7: a comment.
- m8: more tests.

## Mac's read

At b653ccf3: CONFORMING WITH FINDINGS, one minor.
- Off is byte-identical: the kit's dry run is the same at d6d6f61c and at b653ccf3.
- On, the rule only adds refusals.
- No dead end was found.
- 337 tests: 325 passed and 12 skipped.
- K1 is recorded under Consequences. It needs no code change.

## Tests

tests/unit/web/test_scope_kept.py has 19 tests:
- Off (default or false): the loss stays accepted, and every request is byte-identical to the default.
- On: a dropped question, global unknown or quote is re-asked under the new category, with positions and no text. The contract states the rule.
- The honest answer is accepted at once.
- A loss never fixed ends the step after three attempts.
- A framing candidate may take its quotes with it, and without that naming the same loss is a fault.
- Faults name positions only.
- Off, whole requests (untrusted blocks too) and the written records are byte-identical.
- On:
  - the recovery row's category, the held block and its untrusted sentence;
  - a grounding refusal between the scope refusal and the last answer keeps the held proposal;
  - a part loss and a question loss are named in one re-ask;
  - a combination quote of a second held proposal is numbered "held proposal 2";
  - a summary-named candidate keeps its quotes;
  - v2 and v3 runs, without part scope, are unchanged.

The existing suites on this branch pass unchanged (325 passed and 12 skipped with the new file; typed retention table and liveness 956 passed and 415 skipped): part-scope re-ask, semantic recovery, answer-recovery settings, typed retention, typed runner, part-scope kit, unreadable retry, assessment wiring, live-smoke kit and critic recovery.
