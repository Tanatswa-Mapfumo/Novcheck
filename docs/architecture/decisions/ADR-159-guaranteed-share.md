# ADR-159: The same number of searches for every part, sent first

- Status: **Proposed**. Built at 0 paid calls. NOT approved: other queries run, so other evidence is found. It needs both independent reviews and the owner's own approval.
- Branch: `claude/v12-search-share`, on `claude/v12-search-openalex-first-on-main` (ADR-154 to 156).
- Selector: the run setting `guaranteed_searches` (2 to 4). Off by default; without it every byte is unchanged. It needs ADR-155.
- Date: 1 January 2027.

## Context

A plan holds many more searches than a run can send. In run 15, 6 of 53 planned queries went out. Nobody can say afterwards which part was searched well enough, because the mark "cut short" is set for the whole run, and also when every planned query was sent and answered: later steps of the run's own wait and have no budget.

## Decision

With `guaranteed_searches: k`:

1. **The share.** Every part gets k searches and every combination one. A part's are the first k in the order of today's round-robin schedule, a combination's is its first planned query. An ordinary query that names a combination stays with its part. The share is stated by kinds of search. Today there is one kind, by words; a search by meaning can become a second.
2. **The order.** Turn 1 holds the first search of every part, turn 2 the second, and so on. Then come the combinations, then the extras as today, then the later steps.
3. **Four requests are kept back** while the share runs. Only they pay for a retry or for the second source. A guaranteed search gets one retry, then the other source. The other source is asked when the search failed or came back incomplete, and when it came back empty and its target has no result yet.
4. **An outage.** After two searches in a row that failed because of the first source (ADR-155, point 3), the rest of the share goes to the other source first.
5. **Right after the share**, before any extra, the other source is asked for what is still missing: a part without a result, then a search without an answer, then a combination without a result or a part with titles alone (ADR-156).
6. **Documents.** A guaranteed search takes its even share of the documents left. The page floor of ADR-068 does not apply to it. A search that failed or came back incomplete so far, and a target asked and still without a result, keep a place among them for point 5.
7. **If the share and the four requests do not fit the limits,** the run goes on and the record says so.

## The record

`phase4/guaranteed_share.json` holds for every part and combination: each guaranteed search with its state (answered, empty, incomplete, failed, not sent and why) and its depth (how many results were asked for, how many were kept after the source guard), whether the target is cut short, whether nothing was found, and the counts of its extras.

- **Cut short**: fewer guaranteed searches than the rule asks, or one of them failed, came back incomplete or was not sent. A combination for which the planner wrote no query is cut short.
- **Nothing found**: at least one search was answered in full and empty, and none of the target's guaranteed searches kept a result. Only the first answer of each source counts here; results of a further page or of an extra are not looked at.
- **Incomplete**: the answer that counts came, but not the whole of it, with or without results. Where a search has answers of two sources, one that kept results counts before one that did not, then a whole one before an incomplete one. So a whole but empty answer never hides results, and such a search is cut short. In the counts of extras and later steps an incomplete answer is among the failed ones, and the report says "failed or incomplete".
- A search answered on its retry or by the other source is answered.

**Sealed** in the research result, as `equal_share` (`equal-share-v1`; the judges see it, and "guaranteed" could read as an assurance): k by kinds, the order rule, the requests kept back, the first source, the families that had a source, three counts of later steps (sent, failed, not run), and the guaranteed queries no source could take as a request (normally none). The last two cannot be worked out from anything else, so they are sealed too. A reader of the sealed result alone needs one more thing: the plan names a combination by its own id, the findings by the id of its comparison. Everything in the record follows from the sealed plan, result and limits by one function, `share_record`.

**The report prints only what it works out again** from the Phase 7 context. The file is compared, never printed. If it is missing or differs, the report says so; if nothing can be worked out, it says to treat every part as cut short.

**The report names the depth.** Beside "N of M searches were run and answered" it says, for every part and combination, the fewest results that one of its guaranteed searches was allowed, and that an answered search is not a full search. Appendix C gives both numbers for every search.

**No verdict code reads the record.** Gate B keeps its run-wide mark. A later change that lets a verdict read it (step B of the design note) needs a condition on depth as well as on the count: with 36 documents and sixteen guaranteed searches a search can be allowed two results, with more targets one, and it still counts as answered.
It must also not read `nothing_found` as "the run found nothing for this part". The mark speaks of the guaranteed searches by words only: in random runs, in 4 of 21 targets with the mark, a later search by meaning had kept results.

**What the judges see more than before** when the setting is on: the sealed field above, a few hundred characters, in the line of other research result fields. Not the record. The report's uncertainty entries show the whole research result and so this field too.

## Risks

- **Fewer results a search, more searches.** With 36 documents and 10 guaranteed searches each gets 3 or 4; with 16, 2 or 3. The extras then often get nothing.
- **Complete is not good.** The record says that the small share was run. On the three test ideas the first 3 results of every query of both rounds held 1 of 19 known works. No verdict may rest on it before the three conditions in the design note hold.
- **k is a guess** until the free measures of 2 January 2027. `docs/evaluation/first-k-searches.md` on `claude/v12-search-measures-k` holds the rule that picks it.
- **One retry instead of two** during the share. A source that fails twice and would answer the third time is replaced.
- **More parts can end with nothing than today when many searches come back empty or fail.** Today's schedule asks the other source for every empty first answer at once, without a limit of four. In 500 random runs with badly answering sources, 24 requests and 36 documents, the parts that ended with nothing were, with and without the share: 314 and 300 in the 437 runs where the share fits, 130 and 90 in the 63 where it does not. The record names every such part.
- **With more than two searches lost** during the share the four requests are used up. The rest waits until the share is done, and then depends on what is left.
- A research request of Phase 7 would write its own record over the first. Live runs have none today. If one is added, it must keep the first.

## Tests

- `tests/integration/test_guaranteed_share.py`: the cases of the design note's table, where the record says complete and today's mark says cut short; a retry; empty answers; an outage of one source and of both; a share that does not fit; a combination without a query; eight parts; the record worked out again from the sealed result after a round trip, in every test.
- `tests/integration/test_guaranteed_share_live_smoke.py`: a recorded run up to the freeze the report is written from; a changed and a missing file.
- `tests/unit/reporting/test_reader_search_share.py`: the exact sentences; no byte without the setting; a file alone is never believed.
- `tests/unit/web/test_share_note_in_a_run.py`: a share that cannot be worked out costs no run its report; without the setting nothing is looked up.
- `tests/unit/web/test_guaranteed_searches_setting.py` and `test_kit_guaranteed_searches.py`: who may select it, the flag and the approval record.

## Review

Cloud review, round 1 (at 6bdbebb): CONFORMING WITH FINDINGS. Nothing changes without the setting (150 random plans, same requests, files and trace). With it, no guaranteed search was lost where the share fits (700 random runs). One material finding: a part with empty answers could end with nothing because the other searches took all documents; corrected by the place kept in point 6. Four moderate ones, corrected: a later step lost at the last request was not counted as failed; the reason of a query no source accepts was given as a limit; a refused retry was named a budget stop in the request event; the tests missed faults in what counts as an answer. Of six minors, five are corrected or stated here; the sixth is only that the JSON schema of the serialized research result now names the new field, which nothing in the code uses.

Found by a recorded run down to its report, and missed by the review: the report knows a combination by another id than the plan, so it called every record with a combination unreadable. Corrected, with the ids compared in the recorded run.

Round 2 (at e6fd8d13): CONFORMING, four minor findings. Taken in: a part without any result is repaired before all else, which brought the 322 parts of the random runs to 314; a query counts as not accepted only when every source for it refused. Not tested then, and tested since: that an incomplete answer of a later step counts as failed.

Found after round 3 by comparing the messages of the known failing architecture tests with those of the base: the reporting package imported the search code, hidden behind a violation that is older than this work. The report now gets plain data (`reporting/search_share_notice.py`), worked out in `application/search_share.py`. The sentences did not change.

The second reader's read (at 36a2dd82): CONFORMING WITH FINDINGS, nothing blocking. Taken in: the depth of every search, in the record and the report (F1); the neutral name of the sealed field (F4). Cloud review of that commit: CONFORMING, two minor points of wording, taken in (an unknown size no longer hides a known one; an incomplete answer is called that).

The second reader's read of those two commits (at 07c3f8f3): CONFORMING WITH FINDINGS, nothing blocking. Taken in: a whole but empty answer hid the results of an incomplete one and the record said that nothing was found (D1); "incomplete" stood only beside kept results (D2); the number of unknown sizes is counted (D3). D4: a result sealed under the field's first name, before the rename, is refused now. So is a record file of the earlier commits that holds results under a failed search; the report then says that the run's own record is missing or says something else. None of either is known to exist. Cloud review of that commit: CONFORMING, five minor points, taken in (two of them the words of this ADR, one a missing test, one that the report now says "cut short" where it means that). Neither OpenAlex nor Crossref marks a search by words as incomplete today, so a live run does not show the state yet.

The second reader's read of the last commit (at cabc86aa): CONFORMING WITH FINDINGS, nothing blocking. Requests and kept results were the same as before in 160 random runs, and no record said empty, failed or not sent where an answer had kept results. Its note on `nothing_found` stands above, beside step B. Two more: "incomplete" names the answer that counts, so a search with one whole and one incomplete answer can read "answered"; and a record of the commit before, with results under a failed search, no longer loads (none exists).
