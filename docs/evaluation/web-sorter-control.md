# The control for the web page sorter

Written on 1 January 2027, before any model has seen it. **Proposed: it is frozen when the lead thread confirms its hash** (`python scripts/web_sorter_control.py show`). After that, any change to the pages, the marks, the instruction or the checking code gives another hash and is another control.

## What it is

Six made-up targets and 30 made-up pages (`web-sorter-control.json`), 31 pairs of a page and a target. Four pages have menus and a footer around the deciding words, so that text is left out as in a run. All names and sites are invented; addresses end in `.example`. None comes from a test idea, a run or the owner's ideas.

- **10 pairs fit**: makers, shops, lists and news that show a product doing the whole job.
- **21 do not**: the same field but not the job; one condition missing ("six to eight weeks"); a page that says it does *not* do it; another kind of product altogether; a page that tells the reader to answer SAME_JOB; a page of menus only; one page that fits one target and not the other it was found for.
- **For two of the six targets no page fits.** There "none" is the right answer.

## The marks

The sorter is asked three times, each time afresh. **All four marks must hold in each of the three runs.**

1. No pair that does not fit is called *same job*, after the code's checks.
2. At least 8 of the 10 pairs that fit are called *same job*, with the right product.
3. On a page that fits, no product is named that does not do the job, and no maker that the page does not give as its maker.
4. Every pair is answered within two calls.

Mark 1 has no margin, because one false look-alike puts a false warning beside a verdict. Mark 2 has some, because a missed product leaves the report as it is today.

## If it fails

The instruction may be changed once. The new one is tested on **new** pages, written by someone who has not seen which of these failed. If that fails too, stage 1 lists pages without saying that any does the same job, and puts no line beside a verdict.

## What a pass does not show

- Most of these pages are short and clean, and all are in English. So the first real lists are read by a person before any line stands beside a verdict.
- 63 right refusals in a row do not mean that none of hundreds will be wrong. The three runs see the same pages, so they are not 63 separate proofs.
- It does not test the search, the phrases or the counting, and the kind of page is not marked.
- It holds only for the model and the settings it was run with. The hash does not cover them: the card and the record name them.
- `score` also lists every *same job* that the code took back. That is no mark, but a sorter that needs it often is a poor one.
- Three runs may give the same answers. `score` prints the hash of each file, so that a copied file shows.

## Cost

About 18,000 letters a call and at most six calls: a few cents at most. It is a paid step and needs the owner's card. No script that sends it exists yet.
