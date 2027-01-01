# ADR-152: Patents in a run

- Status: **Proposed**. Built at 0 paid calls and without a key. NOT approved, off by default. It must not be used before ADR-151's free live check has passed and its corrections are in.
- Branch: `claude/v12-search-patents-only`, on main with ADR-130 to 140 and ADR-151. It needs none of ADR-150, 154, 155 and 156. An earlier form on `claude/v12-search-patents` also had the follow-up round (ADR-150), which did not pass its test; it is replaced by this one.
- Date: 30 December 2026, without the follow-up round on 1 January 2027.

## Context

A run compares papers only. For a device idea the closest earlier work is often a patent. ADR-151 built the source; nothing calls it. Three things made it more than a registration: patents would compete with papers for the few places a part has, a run would seem to have covered patents after a handful of searches, and one invention has many publications.

## Decision

1. **A step of its own, `patent-step-v1`, after the paper search**. It has its own requests (1 to 16, the access token's included), four minutes at most, its own HTTP client, journal (`patent-attempts.jsonl`) and host. It is skipped when less than half of the run's time is left. The paper search is not touched.
2. **It sends the queries already written for papers.** No model call. For each part: queries written for patents, if the plan has any, then those for papers; the part's own before a combination's. **Every part gets its first search before any part gets a second.** A search that finds nothing usable is repeated with the query's three longest words, again only after every part had its turn. A query the source cannot search is left out before the turns are given, and listed. Fewer requests than parts plus one are refused.
3. **One patent a family, over all searches.** The EPO's family number joins them. The publication compared is the earliest one, dated on or before the cut-off, with an **English** abstract. Its date is **its own publication date**: this can miss an earlier member that the searches did not return, and cannot invent a precedent.
4. **One patent a part goes on**, the best placed over the part's searches (reciprocal rank, as for papers). It gets **one extra place** in Phase 6 beside the 1, 2 or 3 sources of the run, so no paper loses its place. A combination takes the patent most of its members' searches agree on. At most 8 parts and combinations get a place, so at most 16 more model calls, not counting re-asks. All others found are listed by family number in the record, and are not compared.
5. **The run's cap covers them or the run stops.** Right after the idea is split, which is the first moment the number of parts is known, the finish check's own numbers are taken with these added: the extra calls, the combinations' own comparisons with papers, which the finish check leaves out, and the larger Phase 7 request. Too small a cap, too large a request or too few patent requests end the run before any search. The splitting calls are spent by then, so the kit prints the worst case, with every added call, before the run. The finish check itself is unchanged.
6. **Finding no patent changes nothing.** The step then hands back the very result it was given, and Phase 6's record names patent places only when one was used. A patent found for one part is no candidate for another, not even an uncompared one. The patent entry of the coverage stays "no provider", whatever the step did.
7. **A failure keeps what was found.** A rate limit, a refused key or the end of the time or requests stops the step; the patents already found are still compared. What is lost is the claim: `complete` in `phase4/patents.json` is true only when every part had an answered search and nothing but the request limit ended the step.
8. **Exclusions for a dated test work on the whole family.** Every patent number seen on any page is noted with its family, also when its record is left out for its date or for lack of text; a page that gives no family for it does not undo that. A family is excluded when the list names it (`family:<number>`) or any member seen. A run with the dated-source guard and this step is refused, before anything is sent, unless its exclusion list has the line `patent-lookup:done`; a list that names a patent by number is refused too, because its siblings could not be known. `scripts/patent_family_lookup.py` finds candidate families from a private file of titles and authors, free; a person checks them. It searches every author, and calls a work searched only when each author's name could be used and every search was sent, answered and read to the end; otherwise it says what was missing.
9. **The key** is read from `epo-ops.env` beside the owner's protected file, before anything else, and reaches no record. As in ADR-157 the file is opened without following a link and judged by the open file; a path that leads through a link to another place is refused, and so is a file over 4,096 bytes. When this joins ADR-157, both use one helper.

10. **The reader report says what the step did.** Under "What was not checked" it states the searches tried and answered, the parts searched, the parts for which the provider failed or no search was finished, whether the step reached its request limit or was cut short, that only titles and English abstracts were read, that a patent search here is never complete, and "at most N papers and at most one patent per unit". Patents are then no longer listed among the kinds of source without a provider. A step that was skipped or broke off is said to have been so; a record that cannot be read, or that names a part the report does not have, is told as patents not searched. The text is made from the run's own settings and record after the report is accepted; no gate reads it, and without the step the report is byte-identical.

## Records

`run-settings.json` names the step, its requests and the most extra calls. `finish-check-v1.json` has a `patents` part with the calls and the floor. `phase4/patents.json` lists each query sent with its part and what came of it, and per part the family compared, the publication, its date, how it was found and the families not compared. A Phase 6 snapshot in which a patent took a place is `v3` and names how many. The step's requests and documents are added to the run's use **and** to its limits when a patent is handed on, so the room for a later request is what it was, except for the time the step took.

## Tests

- The recorded reference run three times: without the step, with it finding nothing, and with it finding a patent. Without and with nothing found, every question to the model, the evidence record, all gates and judge resolutions, the frozen export and the research result are the same. What is left out of the comparison differs between any two runs: times, the ids made from them, and the order of lines inside a question.
- With a patent found, every part and the combination compare it beside the paper they compared before; coverage, branches, stops and limitations are unchanged.
- Order, family join, exclusions by any member, dates, suspension, one failed search, request and time limits, an unexpected error.

## Review

An independent cloud review read the earlier form in three rounds. Round 1: not conforming. Setting the patent calls aside made the follow-up round skip itself (no longer part of this); and the lookup script called works searched that it had not fully searched. Round 2: the run conforms, the script still had gaps. Round 3: conforming with four small findings, all in the script, fixed after it with tests.

This form, without the follow-up round, was read once more against the earlier one and against main (at bd8b3772): conforming, with two sentences added here.

The Mac's first read (at bbcd7aa1): CONFORMING WITH FINDINGS, one minor, fixed: a linked folder on the way to the key file, or a file swapped between the look and the read, was not refused.

After both reads the full core tests found one more: the note for the reader report was looked up inside the block that writes the report, so an error there would have cost any run its reader report, also one without this step, and a scoped run or one with a review-failure notice the whole job. No real run is known that could meet it; six tests with a made-up id did. It now has its own guard: a run without the step looks nothing up and says nothing; with it the report says that the record cannot be read, also where both the settings and the record are lost.

## Limits

- Titles and abstracts only, and only English ones. No claims, no classes, no full text. A patent whose only abstract is in another language is counted, not compared.
- One page of 25 a search, ordered by our own word count (ADR-151).
- A patent dated between two members of its family is compared by its own date; the priority date is kept beside it and decides nothing.
- When one part gets a patent, the models see it in the shared packet while they judge the other parts too. The native gates of the other parts use only their own comparisons, but a limitation from the added patent (such as context that could not be fetched) is stated for the whole run, which can only add a caution.
- **The full report (`report.md`, `.json`, `.yaml`) is not changed.** Its coverage entries still say that patents have no provider, which errs on the careful side. The reader report says what the step did (point 10); its first line, "Search providers", names the patent office only when a patent was handed on.
- With the rule `direct-match-thin-description-v1` (ADR-131) one verified source that shows every stated feature may settle "exists already". That source can now be a patent's English abstract, as it could be a paper's. It can never lead to "new".
- Patents found but not compared do not weaken a gate. They are named in the record only.
- A search for one part's words finds patents about that part. Whether one patent holds the whole idea is seen only for patents found this way.
- A Phase 7 research request sends no patent search. It then rebuilds the evidence from its own search only, and stops when evidence compared before is missing from it, so it could not follow a run that compared a patent. No live run makes such requests today.
- If a later source gave papers a patent number, a paper and a patent joined into one source would count as a paper and keep both rankings. Today only the EPO gives patent numbers.

## What the live check may still change

Whether `ta all` joins words as assumed, how many matches a typical query has, whether English abstracts are marked `en`, and whether 25 results are enough.
