# ADR-154: Take a work's text from the copy that has it

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it changes which evidence reaches a verdict, so it needs both independent reviews and the owner's own approval.
- Branch: `claude/v12-copy-with-text`, on `claude/v11-source-guard`.
- Selector: the run setting `copy_with_text`, set only by the live-smoke kit's `--copy-with-text` and named in the approval record. Off by default; without it every byte is unchanged.
- Date: 29 December 2026.

## Context

When OpenAlex and Crossref both return the same work for one part, Phase 5 joins the two copies and reads the work's text from one of them, `_best_candidate`. That choice is by provider order, and Crossref is first. Our Crossref records never carry an abstract. So the joined work becomes "metadata only", its abstract from OpenAlex is dropped, and Phase 6 cannot compare it.

The effect is backwards: a work that both searches find, often the most relevant one, is the one that is lost. It was found in the review of the follow-up search round (ADR-150) and reproduced through real Phase 5. In run 15's saved first round no work was returned by both providers, so that run lost nothing this way. Other runs are not checked.

## Decision

With `copy_with_text`, `_best_candidate` puts a copy that carries an abstract before one that does not. The full rule:

| Copies of one work | Copy whose fields are read |
|---|---|
| One has text, the other does not | The one with text |
| Both have text | Provider order, as today |
| Neither has text | Provider order, as today |

The choice never changes which works are counted or how they are joined: that is settled by the identifiers before a copy is chosen, and the source id comes from the identifiers. It changes which copy's fields are read. For a work also found for another part, the joined record follows its best-access copy, so its date and address can change with the text. Example from the review: a book chapter dated 1 June by OpenAlex and 1 May by Crossref took the Crossref date once its joined copy had text.

That could decide whether a work counts as earlier. So with `copy_with_text`, when the joined copies' own public dates (each copy's earliest public date, and the date its cited version would carry) lie on both sides of the assessment date, no date is picked: the public dates of the joined record and its versions are withheld, the record says so in its limitations, and the chronology check answers UNCERTAIN. A Crossref copy dated only by month or year counts when its whole period lies on one side; a month or year that contains the assessment date decides nothing by itself. The cost: a preprint before the date joined to its journal version after it is uncertain too, although the preprint may be a true earlier source. With the dated-source guard (ADR-137) on, no copy after the date reaches this step.

## Risks

- More works reach comparison, so a run makes more use of its source slots. The limit of three sources a part does not change. A part that had fewer than three with text can now fill its slots, which means more comparison calls. The finish check (ADR-113) already counts three for every part.
- The text comes from OpenAlex's rebuilt abstract, as it does today for every work only OpenAlex returns.

- When the same text is joined from two parts under two source types, the work can carry two version records with one text. One passage is made and one comparison runs.

## Review

Cloud review (with ADR-150, at 6bc6101): CONFORMING WITH FINDINGS, minors only: two sentences here were too strong and are corrected (dates and addresses, number of calls).

The Mac's review (at 33936cbf): CONFORMING WITH FINDINGS, one minor: the choice of copy could move a work across the assessment date. Corrected by the withheld date above.

## Tests

`tests/integration/test_copy_with_text.py` (the fault with the setting off, the repair with it on, provider order when both or neither has text, dates on both sides of the assessment date), `tests/unit/web/test_kit_copy_with_text.py` (flag, record, bounds).
