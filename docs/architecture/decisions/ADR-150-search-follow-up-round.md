# ADR-150: One follow-up search round after reading the first results

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it changes which evidence reaches a verdict, so it needs both independent reviews, and it raises the search request limit, so it needs the owner's own approval.
- Branch: `claude/v12-search-loop`, on `claude/v12-copy-with-text` (ADR-154), itself on `claude/v11-source-guard` (ADR-136 and ADR-137).
- Selector: the run setting `search_follow_up_requests` (1 to 16), set only by the live-smoke kit's `--search-follow-up-requests N` and named exactly in the approval record. It needs `copy_with_text` (ADR-154). Absent by default; without it every request and every file is unchanged.
- Date: 29 December 2026.

## Context

Every search query is written before any result is read. The planner guesses the field's vocabulary from the idea's own words, and a document that names the thing differently is not found. Nothing in the run looks at what came back and asks what is still missing.

Three facts shape the design:

- The first round already spends its whole limit. Eight targets need 32 paper requests at four queries each; the limit is 24.
- Phase 6 compares only documents that carry an abstract, at most three per part. Crossref results carry none, so they fill document slots but are never compared.
- Each document adds about 1,800 input tokens to every Phase 7 call. Requests are free; documents are not.

## Decision

1. **The first round is unchanged.** Same plan, same requests, same limits (24 requests, up to 36 documents). `research/adaptive/pipeline.py` is not edited. The round is `research/follow_up.py`, run on the finished first round by `Phase4ResearchComponents`. A Phase 7 research request never gets one.
2. **One model call** (`search_follow_up`, prompt `search-follow-up-v1`) sees each target with its features, its queries and its best five results with an abstract (900 characters each). A combination is a target of its own and is shown its members' features and queries; its new queries are shared among its members, the one with the fewest first. For each target it returns the features no result shows, words the results themselves use, and up to two new queries.
3. **Native checks.** A missing or extra target, or an answer that breaks the schema, gets one re-ask. Below that, a bad item is dropped alone and named in the record: an unknown feature, a term that does not stand as whole words in the title or in the abstract of the result it cites (so "relay" is refused where the text says only "relays", and a term inside unspaced Chinese or Japanese text is refused too), a blank, repeated or surplus query, or one that breaks the provider query contract (ADR-063).
4. **Up to 16 requests of its own**, beside the 24. Every target's first query goes before any second one. OpenAlex only, because its results carry text; five results a page. There is no third round.
5. **Which documents are added, and which give way.** The number of document slots used is never below the first round's and never above the run's limit.
   - *Added:* at most 12, only with text, only if that part did not already have the work with text. A work known only without text counts as new. Each query's best result goes before any query's second. A work found for a second part waits until every other new work has had its turn. Free slots are filled first.
   - *"With text"* is judged as Phase 5 judges it: a document has text when any copy of the work has, from either provider and for any part, because Phase 5 joins the copies (ADR-154). Copies are joined as Phase 4 and Phase 5 join them: by provider id or DOI across parts, and within a part also by web address or by title, authors and date.
   - *Gives way, in this order:* first-round records without text, worst placed first (no copy of them can be compared); then first-round documents with text that stand below third place in their own part, the lowest place first. A record without text stays if the round brings that work's text for another part, because it then leads its own part to that text. "Place" is the part's own fused rank in the first round (reciprocal rank fusion, the same scores Phase 6 selects by).
   - *Never displaced:* a part's best three documents with text, any document tied with the third, and any document with text that was found for more than one part.
   - *When every slot holds text* (as it would with an OpenAlex-only first round): 36 documents over 8 parts is 4.5 a part, so up to 12 stand below third place and can give way. If all slots hold protected documents, nothing is added and the record lists what was not.
   - No slot is held back in advance, so round one's own documents hold every slot the round does not fill.
   - One exception to "never compared": a part with fewer than three documents with text is filled by Phase 6 with other parts' documents, in id order. The round can change which.
6. **It keeps clear of what the run still needs.**
   - *Calls.* Before each of its at most two model calls it checks, read-only, that two calls fit beyond those still to come: Phase 6 for every part and every combination (the finish check, ADR-113, counts the parts alone), both first passes of every group, the rebuttals and the judges, plus one in five more for re-asks and resends. That is an allowance, not a proof: a run with an unusual number of re-asks can still run out, and one or two of those calls would then have been this round's.
   - *Time.* It is skipped unless at least half of the run's time is left. The whole round has a time box of 600 seconds and its searches 120, so a provider that asks for a long pause cannot hold the run.
   - *Errors.* Any failure, its own time box included, leaves the first round standing. The run's own deadline and any cancellation still stop the run.
   - The setting therefore needs the finish check.
7. **It is always visible.** `phase4/follow_up.json` records what ran, what was dropped, sent, added and set aside, or why nothing was. The research result's limitations say the same in one sentence, including that the search-plan critic did not see these queries. They are not added to the plan and count toward no coverage cell.
8. **Limits sealed for Phase 7** are the first round's plus the requests this round really sent and the documents they returned. Usage counts the same requests and documents, so the requests and documents left for a Phase 7 request are exactly what the first round left. Search time is really spent and is not given back. A round that is skipped or sends nothing leaves the limits as they were.

## Risks

- **A new document can push a better-placed one out of a part's three compared sources.** That is the point of the round, but the fused rank is shared: a first place in a new query's list weighs as much as one in a planned query. The paid test measures it.
- **The queries are not reviewed by the critic.** They pass the same native contract. The limitation sentence says so.
- **The model can be led by what was found.** The prompt asks for what is missing, and forbids reading an empty result as absence.
- **Slots are not distinct works.** One work found by four queries, or for two parts, holds that many slots, today and with the round. A run can therefore end with fewer distinct works than its first round had, though never fewer slots.
- **The trace shows the first round only.** The round writes no trace events. Its requests are in `request_events.jsonl` and its choices in `follow_up.json`; the Phase 4 files are rewritten with the final documents.
- **Budget gate.** Gate B's budget check gives the answer it would have given after the first round alone: requests and documents rise by the same amount in usage and limits. (In every live run today that answer is "not allowed", because the full-text limit is zero.)
- **Cost.** One call of roughly 15,000 input tokens, about 0.03 dollars off peak (an estimate, not measured), and up to 16 free requests. Phase 7 sees no more documents than the run's limit already allowed. It does see more text: a record without text becomes one with an abstract, and up to 16 query rows are added. The spend stop's assumed input is set by the document limit and does not change; the paid test must report the real size.

## Marks before any paid test

`docs/evaluation/ADR-150-marks.md`, frozen in a pushed commit before the first paid sample, and changed once before it, with the reason in the file.

A limit of that test: added documents and controls always carry an abstract, while a first-round document can have a title only. A reader could tell from a title-only entry that it comes from the first round. Before and after are read by the same reader, and a title alone rarely earns a level, so this is accepted.

## Review

Cloud review, round 1 (at 4254945): NOT CONFORMING, three material findings, all fixed.

- A provider cooldown could hold the round for hours and end the run at its deadline. Fixed with the time boxes and the time check.
- The call margin left out Phase 6's comparisons of combinations and any re-ask. Fixed in `calls_to_spare`.
- A work first found without text was refused when it came back with text. Fixed in `merge_round`.

Minors fixed: ties with third place, combination queries shown and shared, the kit's summary names the setting, "documents" now reads "slots". Minors stated above: filler documents, the trace, Phase 7 size. (The sealed limits then rose even when the round was skipped; corrected after the Mac's review.)

Cloud review, round 2 (at 3466328): NOT CONFORMING. Time and calls closed. Three material findings with one cause: this round judged "with text" per copy, while Phase 5 joins the copies first and then took the Crossref copy, text or not. Fixed by ADR-154, which the round now requires, and by judging text per work across parts and providers. A property test through real Phase 5 and Phase 6 selection now holds: no work a part compared before the round, found by a search for that part, loses its slot. Minors fixed: a query never sent is listed as not sent, not as a provider failure; results returned before a time box expires are counted. Minor stated: at the shortest deadline (1,800 s) the round may start with 900 seconds left.

Cloud review, round 3 (at 6bc6101): code CONFORMING WITH FINDINGS, minors only. Fixed: a query is listed as not sent only if no request went out for it, and one stopped part-way is a failure; the model is shown a result's text when another part's copy holds it; a record without text is kept when its text arrives for another part; every common spelling of a DOI is one work. The marks file could not be scored as written (a gold source covered every part, and the swap depended on a later reading); it was revised before any paid sample.

The Mac's review (at 4eaab5ee): CONFORMING WITH FINDINGS, three minors, all fixed. The sealed limits rose by the round's full allowance, so unspent room could read as room for a Phase 7 request; they now rise by what was used. A field term could match inside a word or across the title and the abstract; it must now be whole words within one of them. "Has text" was judged by provider id and DOI only; it now follows every join Phase 4 and Phase 5 make.

## Tests

- `tests/integration/test_follow_up_comparisons.py`: which works each part compares before and after, through real Phase 5 and Phase 6 selection, with 24 random two-provider rounds.

- `tests/integration/test_search_follow_up.py`: the real Phase 4 pipeline and providers on made-up works. First-round requests unchanged; what is replaced and what is protected; what counts as sent; no change when skipped, refused, failed, repeated or without text; the re-ask and its own margin; every native drop; the request limit; usage inside the sealed limits.
- `tests/integration/test_search_follow_up_live_smoke.py`: the recorded reference workflow reaches the freeze with the round; nothing asked or written without it; the calls set aside for the finish; the settings' bounds.
- `tests/unit/research/test_follow_up_merge.py`: every rule of point 5, and 240 random rounds.
- `tests/unit/web/test_kit_search_follow_up.py`: the kit's flag, bounds and the exact match with the record.
