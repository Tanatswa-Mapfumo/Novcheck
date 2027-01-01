# What the first k searches of a part find: rules

Fixed on 1 January 2027, before any search answer was fetched. Ids and rules only. An addition to [the free measures](deep-search-measures.md): the same ideas (D04, D06, D07), the same saved answers, no further request. Their stop rule is not touched and does not read this.

## Question

A run plans more searches than it can send. A design gives each part a fixed share of k searches by words, sent first. Which k is worth trying?

## Measures

For k = 0, 1, 2, 3, 4:

1. known works in the first 3 results of each part's first k queries;
2. known works in their first 100;
3. known works kept among the 36 by the deep design with one search by meaning and the first k queries. k = 0 is the search by meaning alone.

Measures 1 and 2 are read for k = 1 to 4. The queries are the follow-up test's first round, in its order. A place is counted after the source guard. Order within a part, turns and the 36 are those of the first measures. As there, a known work kept without an abstract does not count in measure 3, while measures 1 and 2, which ask only what a search returns, count it; and two listed works that OpenAlex has merged count once.

In measure 3, five parts with k = 4 need 25 searches, one above the run's limit of 24. It is let in, and the output says so.

## Choice of k

The smallest k, at least 2, that keeps at most one known work fewer than k = 4 in measure 3, over the three ideas together. With 19 works a difference of one means nothing. If k = 4 itself keeps very few, this rule passes k = 2 without meaning anything; but then deep search has failed its own stop rule, and nothing is built on this k.

If an answer is missing, there is no choice yet.

## Limits

Those queries came from the test's script. The order of its four query kinds is not the planner's, and the ideas have no combination queries. So this picks a k to try and does not prove it. The fair test on other ideas must confirm it: there too the chosen k keeps at most one known work fewer than k = 4.
