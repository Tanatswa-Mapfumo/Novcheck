# ADR-161: Web pages in a run, stage 1

- Status: **Proposed**. Only the sorter and its control are built, at 0 paid calls. No step, no setting, no report line: nothing calls it. NOT approved.
- Branch: `claude/v12-web-stage-1`, with ADR-153's source.
- Date: 1 January 2027.

## Context

Many products exist only as web pages. ADR-153's checks showed that the service finds well-known products, and that it always answers, also when nothing exists. So the risk lies in the sorting. A loose sorter would put "a product that may do the same was found" beside every part that reads "new".

## Decision

Stage 1 lists the products found and counts them, beside the verdict. It changes no verdict, gate, judge's question or frozen export. A page alone never settles "already exists", and finding none never makes "new" firmer.

**The sorter** (`research/web_sorting.py`):

1. Pages with the same address are joined. The first page of every search is read before the second of any, at most 120 pages with 1,200 letters each. The rest are counted as not read.
2. One model call sorts all of them: *same job*, *related*, *not this* or *cannot tell* for each page and each target it was found for. The instruction says that no page fitting is a normal result. What is left out is asked for once more; then it stays *unanswered*, which is never read as "nothing".
3. *Same job* needs a product's name and a passage that says what it does. Code checks both against the very words the model was given. The passage must match letter for letter and cannot cross left-out text. A name made only of the searched words ("solar panel cleaner") is no name. If nothing holds, the page becomes *cannot tell*, with the reason.
4. Only *same job* counts. The number of results never does.
5. **Counting is "at least".** Names that may be one product count once: model numbers are left out, and a name that begins with another is the same one. Shops, lists and news are never providers.

Code cannot prove that the job is the same. **The control** is there for that: `docs/evaluation/web-sorter-control.md`.

## Still to build, after the next merge

The step (`web-step-v1`) with its turns, time and record; the call that writes the phrases; the calls inside the run's cap; the line in the reader report. The lead thread's conditions for a part that has no product name:

- The whole idea always gets at least one search by kind of product. If no kind can be named, that is recorded as its own case and shown.
- Each part without a search is recorded with the reason, and the report says "no web search was made for this part".
- How crowded the space is comes only from pages sorted *same job*, as "at least N".

## Limits

- The passage stands in the page, but it can be about another product on the same page. The control has three such lists.
- A page's claim is not checked. A maker may promise more than the product does.
- 120 pages of 1,200 letters is a guess until the page lengths of the live check are known.
- A product whose real name is made only of common words of the search is lost.
- Counting as few as possible can join two different products whose names begin alike.
