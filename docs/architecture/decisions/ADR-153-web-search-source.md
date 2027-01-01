# ADR-153: A web search source

- Status: **Proposed**. Only two live checks are built (`scripts/web_live_check.py`, `scripts/web_product_check.py`). No adapter, no wiring: no run can search the web. NOT approved.
- Branch: `claude/v12-search-web`, on `claude/v11-source-guard` (ADR-136 and ADR-137).
- Date: 30 December 2026.

## Context

The harness finds papers, and with ADR-151 patents. Many products exist only as web pages. A web page is weaker evidence than either: its date can be the last edit, and its text can change.

## Which provider to check first

DeepSeek's own search. It needs no new account or key, no new party sees the query words, and at 0.75 dollars per 1,000 successful searches it is the cheapest of the four compared (Exa 7, Tavily 8, Brave 5). How well it finds products is not known. Exa is the second choice if it misses known ones.

From its documentation (read 29 December 2026): `POST https://api.deepseek.com/v1/tools/search`; up to 50 results; the page text only on request; a date that may be null; `before:`, `after:` and `site:` in the query. Its guide lists `before:` and `after:`, its reference does not. Neither says what happens to pages without a date. It states no terms on storing results.

## What the live check settles

Nine fixed searches of general words, once, under 0.01 dollars. It prints counts and dates only. A filter counts as holding only if the same words without it brought a page it had to keep out; otherwise the answer is "cannot tell". The counts stand beside each answer, because the samples are small.

| Question | Why it matters |
|---|---|
| Does `before:` keep later pages out, and undated ones? | If not, the cut-off rests on our own date guard alone, and slots are lost to pages it drops. |
| How many results have a date, and page text? | An undated page cannot be used on a yardstick run. A page without text cannot be compared. |
| Do the snippet and the summary stand in the page text? | Only the page's own words may be quoted. |
| Does the text of a page dated before the limit name later years? | A hint, not proof, that its text is newer than its date: a later year can also be a forecast. |

## The product check

The nine searches show how the service works, not whether it finds products. `scripts/web_product_check.py` asks that: ten searches, once, 0.0075 dollars, ceiling 0.008. The same card may cover both checks, together under 0.02 dollars, each with its own record and folder.

Frozen in the script before any search: ten kinds of product, four well-known names expected for each (mostly brands), the counting rule and the line. The record holds the hash of both script files, so no change to them can run on an old record. The kinds were chosen by hand, away from every test idea's field and the owner's own ideas. The names are the builder's own knowledge, written down before any search.

- **Rule:** a name is found when it stands in the title or page text of a result of its own search: the same letters in the same order, not part of a longer word. Capitals, accents, trade marks and up to three signs between its parts make no difference, so a name can, rarely, match across the end of a sentence. Snippet and summary do not count.
- **Line:** at least 24 of the 40 names, and at least 2 of 4 in at least 8 of the 10 kinds. Below either, the web step does not count products with this service.
- **Why there:** a count told to a reader as "at least N" may miss some, but one that misses every second famous product would mislead.
- **Cannot tell**, with the reason: an unanswered search could still change the answer; results came but none had page text; or the line is met but more than 4 names turned up in searches for other kinds; those names are shown. One page with text is enough for a no, so read the count of pages with text beside it.

A yes does not show that small or new products are found. Nor does it prove that each name stood for the product: Snark, Lionel, Gerber, Rega, Meade, Oase and Juki are also common words or people's names, so a few could match by chance. Famous ones are the easy case, so a no is the stronger answer. Run the first check before this one: it shows whether page text comes back at all.

## Conditions for building it

1. The live check has run and its answers are recorded here.
2. The rule for what a web page alone may settle is selected. The wiring refuses to run without it. That rule belongs to the verdict side and is not written here.
3. Every web result carries the kind of its date (published, modified or none), its site, and whether the page text was fetched. DeepSeek calls its date the "publication time"; the check cannot prove that, so its kind stays "published, as stated by the provider".
4. The date guard (ADR-137) applies unchanged. Undated pages are dropped on yardstick runs.
5. Only fetched page text can become a passage, never a snippet or a summary. That needs a new kind of passage, so two reviews.
6. Each paid search is journaled before it is sent, with its own limit. The model-call ledger does not count searches.

## Review

Cloud review of the check (at 42344d2): NOT CONFORMING, two material findings, both fixed: a record with one changed byte could run again, and some answers said yes or no where nothing could be told. Four minors fixed.

Mac review (at 42344d2): NOT CONFORMING, one material finding, the same one-use fault seen wider: a record saved again with other spacing, or used with another evidence folder, ran again. Now the record names its one kit folder by the hash of its place, both paths must belong to that folder, and the card's use is marked there by its id. The id is part of the record, so a mark by id also covers the record in any spacing. Five minors fixed: the ceiling is checked before each search; the key file's place and mode; private files; the cost given both ways, since billing for a search without a result is not known; a date on the limit itself counts as "cannot tell".

Cloud review of the product check: NOT CONFORMING at first, two material findings, both fixed: the record's hash left out the code of the rule, and the rule missed common spellings ("Magnatiles", "Celestron™", "Winsor and Newton"). Five minors fixed or stated. Second read: CONFORMING WITH FINDINGS, four minors, fixed or stated.

## Tests

- `tests/unit/test_web_product_check.py`: the counting rule, the line on both sides, the frozen list by its hash, the card, the ceiling, counts only.
- `tests/unit/test_web_live_check.py`: the card and its single use, the kit's own folders, counts only, the spend file, the cases it cannot tell, a stop at a refused key, the ceiling.
