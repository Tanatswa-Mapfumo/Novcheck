# ADR-158: Groundwork for deep search: fetch many results, keep few

- Status: **Proposed, at risk.** Built at 0 paid calls before the free measures (`docs/evaluation/deep-search-measures.md`) have spoken. If their stop rule says no, this ref is dropped and nothing of it is proposed.
- Branch: `claude/v12-search-deep`, on `claude/v12-search-measures`, which stands on main d85e92d2.
- Selector: none. `Phase4ResearchComponents(deep_search=DeepSearch(results_per_request=N))` exists in code only. No setting, flag or approval field sets it, and without it every byte of a run is as before.
- Date: 1 January 2027.

## Context

A run may send 24 search requests and keep 36 documents, but every fetched result counts as a document. So each request takes 1 to 5 results, and the documents run out after 12 to 15 requests. In the follow-up test 1 of 19 known works stood in the first 3 results of some query and 8 in the first 100.

## Decision

Only what holds whatever the measures say about the design as a whole:

1. **Fetched and kept are counted apart.** With deep search the document limit is the number of works **kept**. Fetching is bounded by the request limit: at most 100 results for each request. At the end of the search the run keeps the best works up to the limit; `budget_usage.retrieved_documents` is the number of different works kept. The batches, fused candidates, clusters and chronology that later steps read hold only those. The counts of each part (`relevant_candidate_count`), the citation steps taken and the work a citation step started from still speak of everything fetched, and the limitation line says so of the counts. A kept work stays in every part that found it.
2. **Results a request** is a setting from 1 to 100. It applies to text searches of OpenAlex and Crossref. A search by meaning keeps its own limit of 50, citation steps keep their sizes.
3. **The order** is one pure function in `research/deep_search.py`, which the measuring script uses too: places in the part's result lists and the share of the part's words, joined by reciprocal rank fusion, works without an abstract last; then each part in turn gives its best work not yet kept. Same answers, same order.
4. **The record.** `phase4/deep_search.json` holds the counts, `phase4/deep_search_pool.jsonl` every fetched work by part and place with its ids, whether it has text and whether it was kept, without a title or a text. `sources` joins it to the other files: a work's `candidate_key` is made over all parts here and for each part alone there, and can differ. The run's limitations say how many works were ranked and not read. Coverage and the stop reasons are judged on everything fetched.
5. **Clustering reads each row once.** Joining the same work from different lists compared every pair and worked out both sides again each time: 3 seconds for 500 rows, several times in each step of a run. The values are now read once for each row (0.1 seconds). The result is the same.

## What is not built

- **Searches by meaning in the first round.** The run puts one for each part in the queue after the first round, and each costs a deep round, of which a run has one at most. So even with fetched and kept apart, one search by meaning is sent in a whole run, not one a part. A test shows it.
- The order of the requests, the text a search by meaning sends, and its limit of 1,500 characters without a paid plan.
- The three documents compared for each part are still chosen by the run's own order, not by this one. The gain can be lost there.
- A setting, a kit flag and an approval field.

## Risks

- It changes which evidence reaches a verdict. It needs both reviews and the owner's card before any use.
- The answers of a run grow to some 2,400 results, all held in memory until the end. The trace holds every fetched batch, with titles and abstracts, as it does today.
- Only an abstract in the record counts as text. Crossref records have none today, so a work that only Crossref returned goes last (ADR-156 would change that).
- All evidence families of a part share one order, so a family can lose all its works. Live runs search one family only.
- The words are compared after a crude cut of common endings, in English only.

## Tests

- `tests/integration/test_deep_search_run.py`: 24 requests of 100 results, 36 works kept, a deep work found and kept, the record without text, later steps see kept works only, the same answers give the same documents, one search by meaning, only text searches take the set size.
- `tests/unit/research/test_deep_search.py`: the order, ties, the choice, the bounds.
- `tests/unit/test_deep_search_measures.py`: the script with the shared order, its expected results unchanged.
- Unchanged behaviour: `tests/integration/test_phase4_unit_round_robin.py` with its pinned fingerprints.
- Clustering, old against new: 28,890 random sets of up to 14 rows, 21,560 of them with a join, no difference (run once, not a kept test).

## Review

Cloud review, round 1 (at 70986928): CONFORMING WITH FINDINGS. One material, fixed: with a setting below 100 the other kinds of request were cut to it as well, and references were lost without a word. Minors fixed or stated above. It compared the order with the script's former one on 5,000 random ideas, the clustering on 6,000 random sets and runs without deep search in six shapes: no difference. Round 2 (the delta to a4281663): CONFORMING WITH FINDINGS, the material one closed; one sentence here and one test assertion that could not fail, both put right after it.
