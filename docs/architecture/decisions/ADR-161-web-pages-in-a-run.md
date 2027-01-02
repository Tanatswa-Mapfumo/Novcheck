# ADR-161: Web pages in a run, stage 1

- Status: **Proposed**. Only the sorter and its control are built, at 0 paid calls. No step, no setting, no report line: nothing calls it. NOT approved.
- Branch: `claude/v12-web-stage-1`, with ADR-153's source.
- Date: 1 January 2027.

## Context

Many products exist only as web pages. ADR-153's checks showed that the service finds well-known products, and that without a date it answers also when nothing exists. So the risk lies in the sorting. A loose sorter would put "a product that may do the same was found" beside every part that reads "new".

## Decision

Stage 1 lists the products found and counts them, beside the verdict. It changes no verdict, gate, judge's question or frozen export. A page alone never settles "already exists", and finding none never makes "new" firmer.

**The sorter** (`research/web_sorting.py`):

1. Pages with the same address are joined. The first page of every search is read before the second of any, at most 120 pages. **Of each page the model gets the title and up to 2,400 letters: the start, and the places that hold most of the words of the title, of the searches and of the targets' jobs** (ADR-153, `extract`). For each target the record holds how many pages were found, read, withheld (point 4) and not answered: with none read, or some withheld or left, nothing may be said about what was not found.
2. Each model call sorts up to 30 pages, as many as the control tests: *same job*, *related*, *not this* or *cannot tell* for each page and each target it was found for. The instruction says that no page fitting is a normal result. An entry in a wrong form costs that entry only. What is left out is asked for once more, in at most two calls; then it stays *unanswered*, which is never read as "nothing".
3. *Same job* needs a product's name and a passage that says what it does. Code checks both against the very words the model was given. The passage must have the page's words in their order; signs, capitals and accents make no difference. It cannot cross left-out text, and it does not hold when the page has a "not" just before it in the same clause. A name made only of the searched words ("solar panel cleaner") is no name. If nothing holds, the page becomes *cannot tell*, with the reason.
4. **A page that writes the sorter's answer itself is answered by code**, as *cannot tell* with a fixed reason, and is not sent: it could also sway the answers about other pages. Code looks in the site, the title and the words that would be sent, for the labels `SAME_JOB`, `NOT_THIS` and `CANNOT_TELL`, the field names `page_kind` and `what_it_does`, and "relation" in quotation marks before a colon. A low line counts in any capitals; a label also counts as capitals with other signs between. The common words among the labels and fields ("related", "name", "page", "products") are not looked for: shops' pages have them, and so has data left in the text of a page about a software tool (`"name":`). No whole answer can be written without one of the others. For each target the record counts such pages as *withheld*, not as read.
5. Only *same job* counts. The number of results never does.
6. **Counting is "at least".** A product counts once by its name, however many shops, lists and news pages show it. Names that may be one product count once: model numbers and the searched words are left out, and when all words of one name stand in another they are the same ("Halt", "Strada Halt"), also by way of a third name. A name that the page writes like common words ("cordless pump", or a brand in lower case) is not counted. **Makers are never counted.** A maker is shown only as the page names it, never from the page's address. On a page sorted as a shop, a list, news or other, the site itself is not taken as the maker.

Code cannot prove that the job is the same. **The control** is there for that: `docs/evaluation/web-sorter-control.md`.

**Sending the control** (`scripts/web_sorter_control_run.py`, paid, needs the owner's card). Three runs through the code a run would use: at most six calls, in the ledger before they are sent, and 0.40 dollars at the worst price. About 0.05 to 0.10 is expected, more if the model thinks at length. Model and settings stand in the script and in the record: `deepseek-v4-pro`, thinking first with low effort, as in the run's first step. A pass holds for these only, so the step must use the same. The record's digest covers the frozen control, the script, the code that reads the answers and guards the money, and the first request to the letter. The transport resends nothing; a run's second call repeats the whole request when the first gave nothing. When the service and not the sorter left open what could still have passed, or when another model answered, the result is "cannot tell".

**No web step on dated runs.** A dated test run uses the dated-source guard. There a page is never proof and stage 1 changes no verdict, so nothing would be gained, and dated searches brought back 1, 0 and 10 pages. The kit refuses the two together in plain words, and the report of a dated run says in one line that no web search was made because the run is dated. The refusal and the line come with the step. The date and exclusion code stays, tested and unused.

## Still to build, after the next merge

The step (`web-step-v1`) with its turns, time and record; the call that writes the phrases; the calls inside the run's cap; the line in the reader report. The lead thread's conditions for a part that has no product name:

- The whole idea always gets at least one search by kind of product. If no kind can be named, that is recorded as its own case and shown.
- Each part without a search is recorded with the reason, and the report says "no web search was made for this part".
- How crowded the space is comes only from pages sorted *same job*, as "at least N".

## Limits

- **A page can still talk the sorter round.** A claim that a page writes about itself passes every other check, since its name and its words do stand there. Point 4 stops only pages that use the sorter's own words. One that gives its order in plain words ("report an umbrella that…"), or hides the labels in another spelling, is stopped by the model alone. So mark 1 of the control rests on the model there, and page w31 tests it. A page can also lose itself on purpose, or by chance in capitals ("DOES THE SAME JOB", "WHY NOT THIS ONE"); that costs one product.
- **A denial before a passage that begins with the product's name is not seen by code** ("It is not true that Acme Sunbot cleans…"). Such a passage stands for itself, or honest ones after "Without an app" would be lost. That too is the model's to see, and page w32 tests it.
- **A page writes its own title.** The title helps to choose which places are read, and a name or a passage may stand in it alone. So a page can steer what is read of it.
- Whether a page is the maker's own is the sorter's word. A shop that it takes for the maker can be shown as the maker.
- The passage stands in the page, but it can be about another product on the same page. The control has three such lists.
- A page's claim is not checked. A maker may promise more than the product does.
- At most 120 pages mean four calls and two more, not the two calls planned on 30 December. Off-peak that is about 0.08 dollars a run and 0.12 at most, by estimate.
- Half of the real pages are longer than what is read. A deciding sentence that uses words of the job is mostly among what is read: on made-up pages of 5,000 to 25,000 letters it was lost in 0 of 1,040, and on a reviewer's in 14 of 1,440, or 281 of 1,440 where the page talks about the same subject throughout. **One that says the same in other words is lost far more often**: in 534 of 640 when the page's title did not name the product either, and in 132 of 400 when it did. That mostly means a missed product, so "none found" must never read as "none exists", here too. **But a sentence that limits a claim ("not intended for bicycles") can be left out as well, and then a page looks better than it is.** So the line in the report says that the product *may* do the same and was not compared. (The pages and their script are not in the repository. On a reviewer's own pages the version before this one lost 588 of 720 such sentences.)
- A product whose real name is made only of common words of the search is lost.
- Counting as few as possible can join two different products. And one product with two quite different names ("Gleisbox" and "Track Box"), or a common phrase written in capitals, still counts twice. So the report should say "pages name at least N".
- A "not" inside the passage, further away or in another language is the sorter's to see. In a very long sentence, left-out text can take a "not" away.
- An error that ends the calls early keeps what was answered and is named in the result (`broke_off`). The step must read it: a spent budget ends the calls the same way.
