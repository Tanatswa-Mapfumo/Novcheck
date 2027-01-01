# Free measures before deep search is built: rules and stop rule

Fixed on 1 January 2027, before any request of these measures was sent. Ids and rules only; nothing from any idea or known source stands here. A change needs a new commit with its reason, before the answers it concerns are fetched.

## Question

A run keeps the first 1 to 5 results of each query. A diagnosis of the follow-up test found that of 19 known works for the ideas D04, D06 and D07, some query has 1 in its first 3 results and 8 in its first 100, and that 11 are in no query's first 100. Would fetching 100 results a request, adding one search by meaning for each part, and ranking them without a model keep more of the known works among the same 36 documents?

This is development on ideas already seen. It decides whether to build, and proves nothing about other ideas.

## What is fetched

**Changed once, on 1 January 2027, before any search answer was fetched** (only the known works had been looked up by id). A day without a key allows about 100 searches, and 103 are needed. So the searches the design uses now come first, which also shows at once whether a search by meaning is allowed and what it costs. And the decision waits only for the answers the design needs, as the first version of this page said; the version between asked for every answer.

OpenAlex only, no model call. Every answer is saved and never fetched twice. In this order:

1. Each known work by its id (free of charge).
2. For each part, one search by meaning (`search.semantic`) with the part's statement, cut at a whole word to 1,500 characters: 50 results, years up to the cut-off's.
3. Each distinct keyword query of the follow-up test's first round: same text, `to_publication_date` at the idea's cut-off, 100 results.
4. The same for the follow-up round's queries.

An answer that is hollow (a keyword answer with under nine tenths of the results its own count promises, no result by meaning, or no date or abstract field in any row) is a failure and is not saved. The saved rounds and the known works are fixed by a hash at the first fetch. Results pass the run's source guard (ADR-137) before anything is counted. A place is counted after the guard.

## The design being measured

- **Requests:** at most 24 an idea. First the search by meaning of every part, then the first round's keyword queries, one for each part in turn. The follow-up round's queries are not part of the design.
- **Order within a part:** two lists are joined by reciprocal rank fusion (constant 60, as in a run): (a) works by their fused places in the part's result lists; (b) works by the share of the part's words found in title and abstract, each word weighted by its rarity in the part's pool. Ties go by list (a), then by id. Works without an abstract come last, and a known work kept without one does not count.
- **Kept:** each part in turn takes its best work not yet kept, until 36.

## Measures

| # | Measure |
|---|---|
| 1 | Known works that exist under their id, have an abstract, and would pass the source guard |
| 3 | For each known work, the largest share of one query's words found in its title and abstract; and for how many queries the whole result list was seen (100 results or fewer) |
| 2 | Known works among the 36, and among the best three of any part, with the keyword queries alone |
| 4 | Known works among the 50 results by meaning, and how many of them no keyword query has in its first 100; then measure 2 again for the whole design |
| 5 | Known works one step away (references, related works) from the best three works of each part, and how many of them nothing else found. This means within reach, not kept: no such work has won a place among the 36 |

Words are compared after one simple cut of common endings, cruder than OpenAlex's own. Measure 3 can therefore miss a match, and it does not see the full text that OpenAlex searches for some works.

Shown beside measures 2 and 4, deciding nothing: each known work's best place in a part by the joined order, by list (a) alone and by list (b) alone. They show whether the order, not the fetching, loses a work. A better order found this way would be a new design, and needs the other ideas to test it.

## Stop rule

If the whole design keeps fewer than **4 of the 19** known works among the 36 documents of their idea, deep search is not built. If an answer the design needs is missing (1 to 3 above), the result is "cannot tell", not no. The follow-up round's answers serve measure 3 and the side figures only; until they are in, what rests on them is shown as incomplete. Two listed works that OpenAlex has merged count once. Nothing else decides.
