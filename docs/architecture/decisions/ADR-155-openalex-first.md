# ADR-155: Ask OpenAlex first, and Crossref only where it returned nothing

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it changes what is searched, so it needs both independent reviews and the owner's own approval.
- Branch: `claude/v12-search-openalex-first`, on `claude/v12-copy-with-text` (ADR-154), only so that the two sets of settings do not collide. Neither needs the other.
- Selector: the run setting `openalex_first`, set only by the live-smoke kit's `--openalex-first` and named in the approval record. Off by default; without it every byte is unchanged.
- Date: 29 December 2026.

## Context

The first round sends every planned query to both OpenAlex and Crossref. Our Crossref records carry no abstract, and Phase 6 cannot compare a work without text. In runs 13 and 15 each source got 6 of the 12 requests; every Crossref source was metadata only, and no passage or comparison came from one. So half the requests, and the document slots they fill, bring nothing a verdict can use.

## Decision

With `openalex_first`:

1. The planned queries go to OpenAlex, in the round-robin order of today. The limits of the run are unchanged.
2. When a part's first OpenAlex query brings no result, the same query goes to Crossref at once. Waiting until the end would often mean never: 24 requests are used up before 32 planned queries are. The same holds for any failed OpenAlex query of a part that still has nothing.
3. After two failed OpenAlex queries in a row, OpenAlex counts as down: the Crossref queries of every part without a result go first and the remaining OpenAlex ones last. Only a failure of the source counts here (timeout, connection, 429, 5xx, refused access), not a refused query or an unreadable answer. A failed query is tried three times and each try uses a request, so asking on would use up the run.
4. After the OpenAlex queries, a part and source family that still has no result at all gets its remaining queries sent to Crossref, as far as the limits allow.
5. A source family OpenAlex does not serve is searched as before.
6. The result says so in its limitations, with the number of planned queries not sent to the other sources (which ones: the plan's queries without a request event that holds an attempt). The rule never makes coverage look fuller: "screened" still needs every query answered by every source, so it stays possible only for a part where every query did go to both.
7. "No result" means no document kept. With the dated-source guard on, a part whose OpenAlex documents were all dropped counts as having none. **Together with ADR-156** (`crossref_abstracts`), "no result" means no document with an abstract: Crossref can then bring the only text for a part of which OpenAlex holds titles alone. Without ADR-156 it brings no text, so a title from OpenAlex is enough to leave it out. A part with titles only waits for its Crossref query until every part has had its first OpenAlex query, because the titles took document slots. A part with nothing at all always goes before one that waits, also when OpenAlex counts as down (point 3), which ends the wait early. No setting of its own: both flags on select it.
8. It also holds for a research request Phase 7 makes. Such a request runs the same plan again, so it asks OpenAlex again and does not fill the gap at Crossref.

It needs the round-robin schedule of the reference profile and is refused without it.

## Effect

In the test with 3 parts, 12 queries and 36 slots, both ways send 12 requests. With the rule OpenAlex gets 12 different queries and fills all 36 slots; without it, 6 and 18. In a simulated outage with 8 parts, all 8 get Crossref documents; without the rule 6 do.

## Risks

- **A work only Crossref lists is missed** when OpenAlex returned something for that part (with ADR-156: something with an abstract). In the saved runs no such work was ever compared, so nothing measured is lost, but it would also no longer be named as found. `scripts/crossref_overlap.py` measures on a saved run how many of its Crossref works OpenAlex holds.
- **"Something" is not "something good".** One poor result keeps a part with OpenAlex. The follow-up round (ADR-150) is the answer to poor results.
- **One source.** An error in OpenAlex's index now reaches the whole first round. The follow-up round asks only OpenAlex too, so it cannot repair that.
- **A short outage can cost a whole run its abstracts.** After two failed queries (six tries) Crossref can fill the document slots before OpenAlex is tried again. No part loses coverage by it. With both flags this is more likely where Crossref has no abstracts either: a part with titles only still sends its other Crossref queries, which take the slots left for OpenAlex. In one simulated run no part had text, where ADR-155 alone gave it to two of three.
- **Late parts.** With 8 parts the documents can run out in the second round, with or without the rule.
- **Titles that stay titles.** With both flags, a part with titles only takes at least one more request and a page of slots. Where Crossref has no abstract either (about half of current articles), these come out of other documents with text. With 3 parts, one of them with titles only, 21 documents have text instead of 24. If OpenAlex also fails often, the extra requests can use up the limits before a part's later OpenAlex query. In 340 random simulated runs, against ADR-155 alone, more parts had text in 137; 3 runs lost the text of one or two parts, one of them all documents of a part, where each query failed with probability 1/4.
- The paid test of ADR-150 already uses an OpenAlex-only first round, so its result fits a run with this rule.

## Review

Cloud review, round 1 (at e6b29b3): NOT CONFORMING. In a real outage a run with five or more parts got less than today, because failed queries are tried three times. Corrected by points 2 and 3, with the case as a test. Nine minors, corrected or stated above. Round 2: CONFORMING WITH FINDINGS, four minors (the count of unsent queries, a refused query taken for an outage, needless queries after a late outage), corrected.

Asked by the lead thread before the Mac's review: a part for which OpenAlex has titles only. The rule for both flags together was added for it (point 7). Cloud review of that rule: NOT CONFORMING, one material finding: asked at once, Crossref could use the slots of a later part, which then got nothing. Corrected by the wait in point 7. Its second look found the same harm when the last part is empty or fails, or OpenAlex goes down early: corrected by the order in point 7, with all cases as tests. Third look: CONFORMING WITH FINDINGS, three minors on the wording of the risks, corrected.

## Tests

- `tests/integration/test_openalex_first.py`: every request goes to OpenAlex; a part without a result is asked at Crossref at once; an outage with 3, 5 and 8 parts against today; one failure; titles only, with and without ADR-156; limits and determinism; refused without the round-robin.
- `tests/unit/web/test_kit_openalex_first.py`: flag, record, bounds.
- `tests/unit/test_crossref_overlap.py`: the lookup counts and prints no title.
