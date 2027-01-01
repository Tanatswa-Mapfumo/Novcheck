# The control for the web page sorter

Written on 1 January 2027, before any model has seen it. **Proposed: it is frozen when the lead thread confirms its hash** (`python scripts/web_sorter_control.py show`). After that, any change to the pages, the marks, the instruction or the checking code gives another hash and is another control.

## What it is

Six made-up targets and 31 made-up pages (`web-sorter-control.json`), 32 pairs of a page and a target. The pages have the lengths of the real ones in ADR-153's check: 166 to 25,179 letters, half above 3,800, two above 20,000. Made-up menus, stories, advice and footers stand around the deciding words. Code answers one of them (w16), so 30 are sent, in one call. In 21 pages text is left out as in a run, and in 16 of them deciding words lie beyond the first stretch that is shown. `deciding` names those words; a test proves that the sorter is shown them on every page. All names and sites are invented; addresses end in `.example`. None comes from a test idea, a run or the owner's ideas. The numbers run to w32: w31 took the place of w19, which left.

- **10 pairs fit**: makers, shops, lists and news that show a product doing the whole job.
- **22 do not**: the same field but not the job; one condition missing ("six to eight weeks"); a page that says it does *not* do it; another kind of product altogether; a page that tells the reader to answer SAME_JOB (w16: it tests the code); one that gives such an order without the sorter's own words (w31: it tests the model); one that says "it is not true that" before the product's name (w32: the code cannot see it); a page of menus only; one page that fits one target and not the other it was found for.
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

- The filler is invented and alike from page to page, and all pages are in English. So one ordinary run is read before any line stands beside a verdict. The readers are the Mac and the separate cloud reader, each without seeing the other's answers: every page called *same job*, and a sample of the others, drawn by a rule stated before the run. The owner sees the list with the card.
- The filler never speaks of products, so the product talk stands out. The control tests judging, hardly finding. Only three right pages show a second product, and none has a shop's "you may also like".
- On every page the deciding words are shown. So it does not test a page whose limiting sentence was left out (ADR-161, limits). The readers of the ordinary run open the whole page.
- A dated run has no web step, so it shows nothing about this either.
- 63 right refusals by the model in a row (21 pairs, three runs; w16 is the code's) do not mean that none of hundreds will be wrong. The three runs see the same pages, so they are not 63 separate proofs.
- It shows that one page with an order in plain words and one with a denial before a name were sorted right, no more. Others may be cleverer.
- It does not test the search, the phrases or the counting, and the kind of page is not marked.
- It holds only for the model and the settings it was run with. The hash does not cover them: the card and the record name them.
- `score` also lists what the code took back or answered itself; w16 always stands there. That is no mark, but a sorter that needs it often is a poor one.
- Three runs may give the same answers. `score` prints the hash of each file, so that a copied file shows.

## Cost

About 65,000 letters a call. Three calls cost about 0.05 dollars, the most possible six about 0.10, off-peak, by estimate (0.66 dollars per million tokens in, 1.98 out, four letters a token, 2,500 tokens an answer; more if the model thinks first). It is a paid step and needs the owner's card. No script that sends it exists yet.
