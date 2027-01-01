# ADR-159: The same number of searches for every part, sent first

- Status: **Proposed**. Built at 0 paid calls. NOT approved: other queries run, so other evidence is found. It needs both independent reviews and the owner's own approval.
- Branch: `claude/v12-search-share`, on `claude/v12-search-openalex-first-on-main` (ADR-154 to 156).
- Selector: the run setting `guaranteed_searches` (2 to 4). Off by default; without it every byte is unchanged. It needs ADR-155.
- Date: 1 January 2027.

## Context

A plan holds many more searches than a run can send. In run 15, 6 of 53 planned queries went out. Nobody can say afterwards which part was searched well enough, because the mark "cut short" is set for the whole run, and also when every planned query was sent and answered: later steps of the run's own wait and have no budget.

## Decision

With `guaranteed_searches: k`:

1. **The share.** Every part gets k searches and every combination one. A part's are the first k in the order of today's round-robin schedule, a combination's is its first planned query. The share is stated by kinds of search. Today there is one kind, by words; a search by meaning can become a second.
2. **The order.** Turn 1 holds the first search of every part, turn 2 the second, and so on. Then come the combinations, then the extras as today, then the later steps.
3. **Four requests are kept back** while the share runs. Only they pay for a retry or for the second source. A guaranteed search gets one retry, then the other source. The other source is asked when the search failed, and when it came back empty and its target has no result yet.
4. **An outage.** After two searches in a row that failed because of the first source (ADR-155, point 3), the rest of the share goes to the other source first.
5. **Right after the share**, before any extra, the other source is asked for what is still missing: a search without an answer, a target without a result, a part with titles alone (ADR-156).
6. **Documents.** A guaranteed search takes its even share of the documents left. The page floor of ADR-068 does not apply to it. A search that failed so far keeps its place among them.
7. **If the share and the four requests do not fit the limits,** the run goes on and the record says so.

## The record

`phase4/guaranteed_share.json` holds for every part and combination: each guaranteed search with its state (answered, empty, failed, not sent and why), whether the target is cut short, whether nothing was found, and the counts of its extras.

- **Cut short**: fewer guaranteed searches than the rule asks, or one of them failed or was not sent. A combination for which the planner wrote no query is cut short.
- **Nothing found**: the answers that came were all empty.
- A search answered on its retry or by the other source is answered.

**Sealed** in the research result, as `guaranteed_share`: k by kinds, the order rule, the requests kept back, the first source, the families that had a source, and three counts of later steps (sent, failed, not run). These three cannot be worked out from anything else, so they are sealed too. Everything in the record follows from the sealed plan, result and limits by one function, `share_record`.

**The report prints only what it works out again** from the Phase 7 context. The file is compared, never printed. If it is missing or differs, the report says so; if nothing can be worked out, it says to treat every part as cut short.

**No verdict code reads the record.** Gate B keeps its run-wide mark.

**What the judges see more than before** when the setting is on: the sealed field above, a few hundred characters, in the line of other research result fields. Not the record. The report's uncertainty entries show the whole research result and so this field too.

## Risks

- **Fewer results a search, more searches.** With 36 documents and 10 guaranteed searches each gets 3 or 4; with 16, 2 or 3. The extras then often get nothing.
- **Complete is not good.** The record says that the small share was run. On the three test ideas the first 3 results of every query of both rounds held 1 of 19 known works. No verdict may rest on it before the three conditions in the design note hold.
- **k is a guess** until the free measures of 2 January 2027. `docs/evaluation/first-k-searches.md` on `claude/v12-search-measures-k` holds the rule that picks it.
- **One retry instead of two** during the share. A source that fails twice and would answer the third time is replaced.
- **With more than two searches lost** during the share the four requests are used up. The rest waits until the share is done, and then depends on what is left.
- A research request of Phase 7 would write its own record over the first. Live runs have none today. If one is added, it must keep the first.

## Tests

- `tests/integration/test_guaranteed_share.py`: the cases of the design note's table, where the record says complete and today's mark says cut short; a retry; empty answers; an outage of one source and of both; a share that does not fit; a combination without a query; eight parts; the record worked out again from the sealed result after a round trip, in every test.
- `tests/integration/test_guaranteed_share_live_smoke.py`: a recorded run up to the freeze the report is written from; a changed and a missing file.
- `tests/unit/reporting/test_reader_search_share.py`: the exact sentences; no byte without the setting; a file alone is never believed.
- `tests/unit/web/test_share_note_in_a_run.py`: a share that cannot be worked out costs no run its report; without the setting nothing is looked up.
- `tests/unit/web/test_guaranteed_searches_setting.py` and `test_kit_guaranteed_searches.py`: who may select it, the flag and the approval record.
