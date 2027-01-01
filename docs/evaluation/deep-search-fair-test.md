# Deep search against today's search: the fair test, its marks, and what must hold before "potentially new"

Frozen by the commit that adds this page, on 1 January 2027, before any search answer of the [free measures](deep-search-measures.md) or of this test was fetched. Ids and rules only; nothing from any idea, known work or label stands here. A change needs a new commit with its reason, before the answers it concerns are fetched. The page is used only if the free measures pass their stop rule.

**k is what the first-k rule gives** ([first-k-searches.md](first-k-searches.md)). Nothing else here depends on the measures.

## Question

Both searches get the same queries for five ideas that no search test has used. Does deep search keep more of their known works among the 36 documents than today's search? And is a small guaranteed share of k searches by words a part enough?

No model call is paid. It needs about 130 searches, up to about 250 if the page check below fails.

## Ideas

D01, D02, D03, D05 and D08 of the development half: 26 known works. Never the held-back half. The design was shaped on D04, D06 and D07 only. Parts are the second labeller's own, as in the follow-up test: five an idea, 25 in all.

Before anything is searched, each known work is looked up by its id (free). One that OpenAlex does not hold, that has no abstract, or that the source guard drops cannot be kept by either search. Those are listed and stay in the 26. Two listed works that OpenAlex has merged count once. The passing line does not move.

## The two arms

| | Today's search | Deep search |
|---|---|---|
| Queries | the same four keyword queries a part | the same |
| Search by meaning | as today: queued last, sent only if room is left | one a part with the part's statement, sent first |
| Results a request | 1 to 5 | 100 by words, 50 by meaning |
| Limits | 24 requests, 36 documents **fetched** | 24 requests, 36 documents **kept** |
| Order | the run's own | that of the free measures |
| Source | OpenAlex only | OpenAlex only |

- Both use the source guard and the exclusion lists. Neither has the guaranteed share (ADR-159).
- **Today's arm** is the run's real search code on the main of the day, whose commit the test's script names before the first search: `unit-round-robin-v2`, page floor 3, without ADR-155 and ADR-156; its three documents a part by `unit-rrf-v1`. With that floor the 36 documents can end it after 12 of its 20 queries, as in real runs.
- **The deep arm** is the ranking of `scripts/deep_search_measures.py` at 3d7a88db, unchanged.
- **Crossref is left out of both,** so that the test shows one change only. The result speaks neither for nor against Crossref.
- **The limit of 36 changes its meaning** in deep search: 36 kept, not 36 fetched. That is a change of a limit, and the owner's card for deep search names it on a line of its own, like a rise from 24 to 28 requests.

**24 requests.** Five parts with one search by meaning and four by words need 25. The deep arm sends the first 24, in turns, so one part gets three by words. The 25th answer is fetched too, for the table of k.

**One set of answers for both.** Each distinct request is sent once, with the large page, and saved. Today's arm gets the first few of the same saved list. So both see the same OpenAlex on the same day.

| Searches | At most |
|---|---|
| By meaning | 25 |
| By words | 100 |
| Page check: one query an idea, the one whose text has the smallest sha256, sent again with the small page | 5 |
| Today's arm, something not saved (a citation step, for example) | a few, counted |

If any small page differs from the start of the large one, in an id or in the order, today's arm sends its own requests, at most 120 more.

## Where the queries come from

A fresh Claude reader writes them, one that has seen no known work and no label of any idea. It gets the planner's own instructions and one idea's parts, nothing else: no word about the two arms or about k.

- Four queries a part, in the order of kinds that the schedule gave in run 15: the part's own wording, synonyms, function, mechanism. The order decides what the first k are, so it is fixed here.
- A query the run's own checks refuse is rewritten once by the same reader, who is told only the rule. If it is refused again, its place stays empty in both arms.
- All are fixed by a hash before the first search and never changed after an answer is seen.

## Marks

A known work is **kept** if it is among the 36 documents with an abstract, matched by OpenAlex id or DOI.

**Mark 1, deciding,** counted over the five ideas together:

| Outcome | When | What follows |
|---|---|---|
| **Pass** | deep search keeps at least 4 more known works than today's search, and for no idea fewer | marks 2 to 4 decide |
| **Failed** | it keeps fewer than 2 more | deep search is not built further; the next step is to read where the works were lost |
| **Cannot tell** | everything between: 2 or 3 more, or 4 and more with an idea worse off | condition B1 below stays closed and the losses are read by hand |

| Mark | Passes when |
|---|---|
| 2. A verdict sees them | Known works among the three documents compared for each part, over all ideas, each work once: not fewer than today. Today: the run's own choice of three. Deep: the best three kept in the part's order. If both have 0, the mark passes and is reported as "says nothing" |
| 3. Same limits | No idea uses more than 24 requests or keeps more than 36 documents, and no result from after the cut-off or on the exclusion list is kept |
| 4. Repeatable | Two runs on the saved answers give the same documents in the same order |

The test passes only if all four pass. Whatever mark 1 says, it is **cannot tell** when an answer that either arm needs is missing, or when fewer than 12 of the 26 works can be kept at all.

If only mark 2, 3 or 4 fails, the cause is fixed and stated. No softer mark is set, and no second try on these ideas counts as a pass: only a test on newly labelled ideas can then open B1. The same holds when mark 1 cannot tell; deep search may then be built further only by a new ruling. A missing answer may be fetched later with the same request, and no mark is read before all are in.

### Why 4, and why three outcomes

A simulation of 26 works in five groups, each kept by chance on its own:

| Today keeps | Deep search keeps | Pass | Cannot tell | Failed |
|---|---|---|---|---|
| 4% | 4% (no gain) | 1% | 12% | 87% |
| 10% | 10% (no gain) | 4% | 20% | 76% |
| 4% | 21% (the stop rule's 4 of 19) | 56% | 34% | 10% |
| 4% | 30% | 79% | 19% | 2% |
| 10% | 30% | 54% | 37% | 9% |

So a pass is hardly luck. But a real gain of the size of the stop rule passes only about every second time, which is why a narrow miss does not end deep search. Real works are not independent of each other, so the figures are rough.

## The first k searches beside the four

From the same answers, no further request: one search by meaning a part, then the first k by words. k = 4 needs 25 requests, one above the limit; it is let in, and the output says so.

Reported for each idea and in all, for k = 0 to 4 and for today's arm: known works kept among the 36, known works among a part's best three, and requests.

Mark 1 gives every part about four searches by words. A real run guarantees fewer: with four requests kept back, five parts are sure of 2 (3 without a combination). Eight parts are sure of 1 within 24 requests; 2 needs 28. Only this table speaks for what is guaranteed. It does not decide the fair test. It decides condition B2.

## Three conditions before a verdict may read the guaranteed share

"Potentially new" needs a later change that lets Gate B read, for each part, what became of its guaranteed searches (step B). That change has both reviews and the owner's card of its own. It may start only when all three hold. Its design also needs a smallest number of results that a guaranteed search must have been allowed, ruled before it is built.

| Condition | Holds when | Read from |
|---|---|---|
| B1. Deep search is better | Marks 1 to 4 pass, and mark 2 with more than 0 for deep search | this test |
| B2. The small share is enough | Over the five ideas together, the chosen k keeps at most **1** known work fewer than k = 4, and it leaves no single idea with fewer known works than today's arm | the table of k |
| B3. It does not call old things new | **a.** Of the parts labelled as existing, **0** are called possibly new. **b.** At least **10** such parts were really put to the rule. **c.** At least **1** part labelled as new is called possibly new | paid full runs on development ideas, each with the owner's approval |

### B2

- More than 1 fewer: B2 fails. At most 1 fewer, but an idea with fewer than today's arm: "cannot tell". In both cases step B waits.
- No larger k is picked from the same answers: that would be choosing after looking.
- If the first-k rule gives 3 or 4, eight parts need 36 or 44 requests, and step B waits for a ruling. With 4, B2 also says nothing.
- It is a weak check. If each work kept with k = 4 is lost with the smaller k by chance, the first half of B2 holds this often:

| Kept with k = 4 | 1 in 10 lost | 2 in 10 | 3 in 10 | half lost |
|---|---|---|---|---|
| 5 | 92% | 74% | 53% | 19% |
| 8 | 81% | 50% | 26% | 4% |

### B3

The runs use typed parts, the element rule (ADR-144), deep search, the guaranteed share at the chosen k, and 3 sources a part.

- **Ideas and order, fixed now:** D02, D03, D07, D01, one at a time. All four are run unless **a** fails first. If **a** holds but **b** or **c** does not, B3 is "cannot tell", step B waits, and ideas may be added only in the order D05, D04, D06, one at a time, until **b** and **c** hold, **a** fails or none is left. Parts from all runs count together. D04, D06 and D07 shaped deep search, so they are weaker proof.
- **Called possibly new:** the mark `element_test_not_found_floor_met` stands, also when Gate A or Gate B holds the verdict back. **Already exists:** the mark `element_test_one_source_shows_all`. So B3 can be read before step B is built, and it is stricter than what a user would see.
- **Really put to the rule:** the part was kept as a target, and the rule either said "already exists" or had three related works found by the part's own searches. A part that never reached three could not be called new, so it proves nothing.
- **For c,** the part's share record must also be complete: nothing cut short, and not all answers empty.
- **Labels:** the yardstick's, revision 2, class "exists" or "new" under "reachable". Each labelled part counts once: if any run part matched to it is called new, it is. Both labellers match on their own before the verdicts are shown; where they disagree a third reader decides, also before.
- **Combinations** that the rule calls new are listed and read by hand before step B. They are not counted.
- One part wrongly called new, in any run, fails B3. If its label is wrong, that is a new revision of the yardstick with its reason, not a softer mark.

What 0 wrong tells is little:

| Parts put to the rule | Error rate still possible (95%) | Chance that a rule wrong in 2 of 10 passes |
|---|---|---|
| 10 | up to 26% | 11% |
| 13 | up to 21% | 5% |
| 20 | up to 14% | 1% |

The other side, parts labelled as new that the rule calls "already exists", has a frozen page of its own before those runs.

## Reported, deciding nothing

- The share of kept documents that are on topic, and parts shown in full, by a blind reader who gets both arms' documents mixed.
- For each known work: kept by which arm, and its best place in any list.
- How many of the gains came from the search by meaning and how many from the depth.
- Requests used, and the time of the ranking.

## What it will not show

No verdict; nothing about Crossref, patents, the real planner's queries or combinations; nothing about long ideas, whose parts are too many for one search by meaning and two by words each within 24 requests. Five ideas are few. A pass earns reviews, the owner's card and a first full run, not a claim that the search is good.

## Before the first search

1. k is filled in by the first-k rule, with the measures.
2. The script that runs both arms exists and both reviewers have read it. It names the commit of today's arm.
3. The queries and the known works are fixed by a hash.
