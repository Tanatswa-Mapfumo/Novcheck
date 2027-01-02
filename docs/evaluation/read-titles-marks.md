# Four tests of a better search: rules and marks

Fixed on 2 January 2027, before any reader, query writer or model was asked. Rules and counts only; nothing from an idea and no known work stands here. A change needs a new commit with its reason, before the answers it concerns are seen.

## Question

The [free measures](deep-search-measures.md) kept 2 of the 19 known works of the ideas D04, D06 and D07 among the 36 documents of their idea. 7 are in no list, and 10 are in a list but not kept. Three changes could help: a model **reads the titles** and chooses (1), **wider words** in two of a part's queries (2), the model **names earlier works**, each then looked up (3).

These ideas were used to find the fault. A pass proves nothing about other ideas: it only earns a test on the five unused ones. Between passed and failed the result is "cannot tell", and nothing is built on it.

## Marks

| Test | What is done | Passed | Failed |
|---|---|---|---|
| **1a**, free | One fresh reader for each of D06's five parts reads that part's list and names its best 10 | at least 2 of the 5 known works kept | 0 or 1 kept: option 1 ends, 1b is not asked for |
| **1b**, paid | The same sheets for all 15 parts go to DeepSeek Flash, twice, in the orders 1 and 2: 30 calls | in both runs at least 5 of 19 kept **and** at least 3 of 19 among the best three of a part | in either run 3 or fewer kept |
| **2**, free | A fresh writer for each idea writes two new queries a part; 30 searches | at least 3 more known works in the lists | fewer than 2 more |
| **3**, paid | The naming call, twice for each idea: 6 calls on DeepSeek Pro, and up to 120 lookups | in both runs at least 3 of 19 named and found, one of them from the 7 in no list | in both runs none of the 7 |

**Too few to choose from:** if D06's lists hold fewer than 2 known works, 1a is not run, and if all 15 lists hold fewer than 5, 1b is not. The result is then "cannot tell", not no.

1b runs only after 1a passes. Pro takes Flash's place in 1b only if Flash does not pass, with the same marks. 1b and 3 need the owner's card and a sending script of their own, with its settings fixed before the first call.

## What a list holds (1a and 1b)

What one run could fetch for the part: its search by meaning (50 results) and its four queries of the first round (100 each), from the saved answers. The follow-up round is left out. The run's source guard is applied, each work stands once, and a work without an abstract is left out, since a run could not compare it. Each entry has a number, the title and the first 300 letters of the abstract. The order is mixed by a hash and shows no rank; 1a uses the order 0. The script says how many known works the lists hold before anything is read.

**Kept:** the five parts take turns, each with its best work not yet kept, until 36. The same order gives a part's best three, the works a run would compare with it. Code drops a number that is not in the list or stands twice, a number written as text, and everything after the tenth; what is left is scored, even a single number. Two listed works that are one count once.

## Who reads (1a and 2)

- A reader or writer is a fresh session that has seen no known work, no label, no earlier result and no note on this project. It starts in an empty folder outside the repository that holds **one copy of one sheet and nothing else**, opens no other file, and searches nothing. One session reads one sheet.
- The session that starts them only starts them, saves each answer unchanged, and scores. It adds nothing to the sheet and does not say what is tested.
- An answer names its sheet, and a reader's also the last number of its list. So a swapped answer, or one whose reader did not see the end of the list, cannot be used.
- An answer that the script cannot use is asked for once more, from a new reader with the same sheet, before any score is seen. The first answer stays beside it, and the script reports how often this happened. If the second cannot be used either, the test is "cannot tell".
- All sheets and answers of these tests go into one folder, `.novelty-harness/yardstick/read-titles`, and no second one is made. All answers are in before the first score. The script keeps their hashes and refuses others later.
- The readers of 1a are not the model a run would use. So a pass says only that title and first lines hold enough to choose by.

## Wider words (2)

- The writer gets the rules and the idea's parts, not the old queries. One query names the part's own thing with synonyms, the other is one level broader. It gives groups of words; code joins words of a group with `OR` and groups with `AND`, and searches title and abstract at OpenAlex, 100 results, up to the idea's cut-off date.
- The two new queries take the place of a part's third and fourth; where a part has fewer than four, of what follows its second. "More" compares the known works in the three ideas' lists after with those before, with the search by meaning in both and without works that have no abstract.
- No query is changed after the first one was sent. An answer that is missing or hollow is fetched again. A query that OpenAlex itself refuses or answers in an unusable way on two different days counts as finding nothing (a lost connection, a time-out or a server error is no refusal): the test can then still pass, but what would be "failed" is "cannot tell". Until every query is answered or given up there is no result.
- The results show whether OpenAlex read `OR` and `AND` as meant: if they find nothing at all, if fewer than half of them hold a term of every group (by the first four letters of each word), or nine tenths of those to queries with `OR` hold every term, the result is "cannot tell".
