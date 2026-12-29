# ADR-150: marks for the first test of the follow-up search round

Frozen by the commit that adds this file. A change needs a new commit with a reason, before any paid sample. This file holds idea ids and rules only.

**Changed once, on 29 December 2026, after the free first reading and before any paid sample.** The first version had one word, "shows a part", for four uses. The first reader took it strictly (every element of the statement) and marked very few documents. At that bar mark 5 and the gold controls could hardly pass whatever the round did, so the test would have ended undecided for a reason that says nothing about the round. The reading now has two levels, and mark 4 has two ways to pass. The first reading's counts were known when this was changed. The builder proposed a softer rule for mark 4 (any two parts whose best level rises); it was not adopted, because two such rises are fairly likely even if the round is no better than the first one.

## The test

- **Ideas:** D04, D06 and D07 of the development half. Never the held-back half.
- **Parts:** the second labeller's own parts, written from the idea text alone before any source was seen. Not the gold wording: its author had read the gold sources.
- **First round:** OpenAlex only, with four queries a part that a script writes from those parts. Limits as in a full run: 24 requests and 36 documents, page floor 3. Free. The date guard is on, and each idea's own source is excluded.
- **First reading, before any call is paid:** the blind reader reads the first round's kept documents and marks the parts each shows in FULL (below). An idea whose parts are all covered is replaced by D09, then D10. If both are used up, the test runs on the ideas that are left; with fewer than two it does not run.
- **Paid:** the follow-up round's model call, one per idea, two at most. Up to 16 free requests. Ceiling 0.30 dollars and 6 calls in all, off peak only.
- **Second reading:** every document the first round kept, every document the round added, and the controls, in one random order per idea. The reader is not told which are which. Each idea's sheet goes to its own fresh reader, who sees no other sheet: a work can stand in two ideas' sheets, and a reader who saw both could tell that it came from the round or is a control.
- **It does not show** how the round does after real planned queries, any verdict, the setting aside of records without text, or ADR-154: an OpenAlex-only first round has neither.

## Levels

For each document the reader gives each part one of these, from the title and abstract only:

| Level | Meaning |
|---|---|
| FULL | It shows every element of the part's statement, including a named method, component or condition. |
| MAIN | It is about the same thing as the part, used for the same purpose, but at least one element of the statement is missing, different or not stated. |
| nothing | It shares only the field, the application or a keyword. |

A part is **covered** when at least one kept document has it at FULL. A part's **best level** is the highest any kept document gives it. Nothing else counts: a gold source gives only the levels the reader marks on it.

## The blind readers

The first reading was done at FULL, before the levels were written down. It stands, is not repeated, and serves one rule only: whether an idea has a part left open. The marks rest on the second reading alone, so that no mark compares two different readers.

Controls, mixed into the second reading and not announced: per idea 2 gold sources and 3 documents taken from another development idea's results, so 6 and 9 for three ideas. The readings count only if at least 5 of the 6 gold controls have a part at FULL or MAIN, and at least 8 of the 9 unrelated ones have nothing on every part (for two ideas: 3 of 4, and 5 of 6). A gold control is one the search did not keep, if the idea has any; one it did keep stays a kept document and counts in the marks as well. Other controls count in no mark. An unrelated control is never a gold source of any test idea. If the controls fail, marks 4 and 5 are not decided and the round stays off.

## Marks

All are counted over the ideas together unless a mark says "no idea". The round passes only if all six pass.

| Mark | Passes when |
|---|---|
| 1. The answer is usable | Every idea gets an accepted answer within two calls. |
| 2. The items hold | At least 8 in 10 returned queries and terms pass the native checks. |
| 3. Nothing is lost | No idea ends with fewer document slots than after its first round, and no gold source kept by the first round is set aside. |
| 4. It covers more (deciding) | No part's best level falls, and at least one of these holds: (a) at least 2 parts that were not FULL after the first round are FULL after the second; (b) the best level of at least 3 parts rises (nothing to MAIN, nothing to FULL, or MAIN to FULL; each part counts once). |
| 5. It is on topic | At least one document is added, and at least half of the distinct works added have a part at FULL or MAIN. |
| 6. It is cheap | No idea costs more than 0.06 dollars. |

Reported, not a mark: which of (a) and (b) held; the parts at FULL, and at MAIN or FULL, after each round; the documents the two readings mark differently at FULL; how many gold sources each round kept; and how many documents gave way.

If mark 4 fails, that means "not shown on these ideas", not "the round does not help". The round stays off, and the next step is to read the queries, not to pay for a second try against softer marks. If only another mark fails, the cause is fixed and stated before a new test is asked for.
