# ADR-150: marks for the first test of the follow-up search round

Frozen by the commit that adds this file. A change needs a new commit with a reason, before any paid sample. This file holds idea ids and rules only.

## The test

- **Ideas:** D04, D06 and D07 of the development half. Never the held-back half.
- **Parts:** the second labeller's own parts, written from the idea text alone before any source was seen. Not the gold wording: its author had read the gold sources.
- **First round:** OpenAlex only, with four queries a part that a script writes from those parts. Limits as in a full run: 24 requests and 36 documents, page floor 3. Free. The date guard is on, and each idea's own source is excluded.
- **First reading, before any call is paid:** the blind reader reads the first round's kept documents and marks the parts each shows. An idea whose parts are all covered is replaced by D09, then D10. If both are used up, the test runs on the ideas that are left; with fewer than two it does not run.
- **Paid:** the follow-up round's model call, one per idea, two at most. Up to 16 free requests. Ceiling 0.30 dollars and 6 calls in all, off peak only.
- **Second reading:** the documents the round added, mixed with an equal number from the first reading (all of them if fewer) and the controls, in one random order per idea. The reader is not told which are which.
- **It does not show** how the round does after real planned queries, any verdict, the setting aside of records without text, or ADR-154: an OpenAlex-only first round has neither.

## Covered

A part is covered when at least one kept document is marked by the blind reader as showing that part. Nothing else counts: a gold source covers only the parts the reader marks on it. For a document read twice, the second reading counts.

## The blind reader

Titles and abstracts only. For each document the reader names the parts it shows, or none.

Controls, mixed into the second reading and not announced: per idea 2 gold sources and 3 documents taken from another development idea's results, so 6 and 9 for three ideas. The readings count only if at least 5 of the 6 gold controls are marked as showing a part, and at least 8 of the 9 unrelated ones as showing none (for two ideas: 3 of 4, and 5 of 6). A gold control is one the search did not keep, if the idea has any; one it did keep stays a kept document and counts in the marks as well. Other controls count in no mark. If the controls fail, marks 4 and 5 are not decided and the round stays off.

## Marks

All are counted over the ideas together unless a mark says "no idea". The round passes only if all six pass.

| Mark | Passes when |
|---|---|
| 1. The answer is usable | Every idea gets an accepted answer within two calls. |
| 2. The items hold | At least 8 in 10 returned queries and terms pass the native checks. |
| 3. Nothing is lost | No idea ends with fewer document slots than after its first round, and no gold source kept by the first round is set aside. |
| 4. It covers more (deciding) | At least 2 parts not covered after the first round are covered after the second, and no part covered after the first is uncovered after the second. |
| 5. It is on topic | At least one document is added, and the reader marks at least half of the distinct works added as showing a part. |
| 6. It is cheap | No idea costs more than 0.06 dollars. |

Reported, not a mark: how many gold sources each round kept, and how many documents gave way.

If mark 4 fails, the round stays off, and the next step is to read the queries, not to pay for a second try against softer marks. If only another mark fails, the cause is fixed and stated before a new test is asked for.
