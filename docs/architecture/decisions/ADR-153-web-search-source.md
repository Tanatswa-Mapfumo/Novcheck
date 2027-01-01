# ADR-153: A web search source

- Status: **Proposed**. Both live checks have run (1 January 2027). The source is built (`providers/deepseek_web.py`, `research/web_pages.py`) and tested with recorded answers only. Nothing calls it: no run can search the web. NOT approved.
- Branch: the checks `claude/v12-search-web` (run from 433c1918), the source `claude/v12-web-stage-1`.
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

## What the checks found (1 January 2027, once each, 19 searches, at most 0.0143 dollars)

Counts as reported by the lead thread from the owner's machine.

| Question | Answer |
|---|---|
| `before:` keeps later and undated pages out | Yes, on thin evidence: the three dated searches brought back only 11 pages (1, 0 and 10), all early enough. The plain searches had 26 dated pages that had to be kept out |
| `after:` | Cannot tell |
| `site:` keeps other sites out | Yes |
| Pages with a date; with page text | 26 of 30; 30 of 30 |
| Old pages whose text names a later year | 3 of 11 |
| Length of a page's text, plain searches | 263 to 25,077 letters, half above 3,290 |
| Scores | 1.7 to 2.3 in the three plain searches, nearly alike within each; 0.5 to 0.6 for the made-up phrase |
| A search for nothing finds nothing | **No: 10 results**, for a made-up phrase in quotation marks |
| Finds well-known products | Yes: 32 of 40 names, 9 of 10 kinds with two or more, no names of other kinds |

Without a date every phrase was answered; with one, a search came back empty. So neither an empty nor a full answer says anything about what exists, a phrase in quotation marks is not held to, and every page must be sorted before it means anything (ADR-161).

## The source

- **One host, one shape.** `DeepSeekWebSource.ask` sends one phrase, asks for 20 results with page text, which is what the product check measured, and hands on address, title, page text and the stated date. The snippet and the summary are left out.
- **Behind a port.** The later step knows `WebSearch` (`ports/web.py`), not this class. The Phase 1 guard against concrete providers does not see it, because its operation is called `ask`. That guard allows operations in a Protocol and in the shared search base only, so providers built on that base pass. The model provider and four wrappers break it, so on main it fails already. This source breaks it too. The shared base does not fit: it may send a request again and always asks for a day. `tests/unit/test_web_source_rule.py` applies the same rule to `ask`, holds the break to this one class and compares it with the port. Whether that is enough is the lead thread's to say.
- **What may leave the machine:** a plain phrase of at most eight words and 80 characters. Quotation marks, operators, addresses, line breaks and long numbers are refused before sending. Code cannot tell a short sentence of the idea from the name of a kind of product: the later step must compare each phrase with the idea's text, and on a dated run with the exclusions (`Exclusions.name` takes any text).
- **Money:** at most 22 searches. Each is written to a private journal before it is sent, with the highest cost so far; an unknown outcome counts as paid. No retries. A journal that exists is refused, so a second start pays nothing.
- **Scores** go to the journal, the lowest and the highest of each search, for later study. Nothing reads them: they are alike within a search, so they cannot tell a good page from a bad one, and one made-up phrase cannot set a floor.
- **Failures:** 401, 402, 403 and 429 stop every later search. Anything else is `FAILED`, never `EMPTY`: an answer in another form, an empty list beside an error, or a search that is not finished when its time is up.
- **Dates** (`admit`): on a dated test run `before:` is added, and our own guard still checks every page: undated, after the cut-off, or naming a later year in its address, title or text means left out and counted. On an ordinary run undated pages are kept, and a date after today is shown as no date.
- **The idea's own source** on a dated run: left out by number (DOI, preprint, patent) or title in its address, title or text. Numbers are found in the ways pages write them: any version of a preprint, a patent with or without signs and kind code, the publisher's part of a DOI alone. An entry that is not exactly one DOI, arXiv number or patent number with its country is refused, also an OpenAlex number, which the other exclusion list takes: the step must sort them out first. A short old patent number is found only with its country or its zeros. A title is also found by its first six words. Where in doubt it leaves out too much. A dated run without a title on its list is refused, and so is a title of fewer than four words.
- **The words that are read** (`extract`): the page's start and the places with most of the searched words, up to a fixed length. The words looked for are those of the page's title, of the searches and of the targets' jobs, without common words; a word counts for less the more places it stands in. Places begin and end with a sentence where they can.

Limits: a page can have been edited in the same year, without naming a year, or naming it in a short form ("05/03/24"), so on a dated run no page is proof. News that names neither number nor title gets through; a person reads the kept pages before such a run is scored. A later year can be a forecast, so some good pages are lost.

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

- `tests/unit/test_web_source_rule.py`: the rule against concrete providers, applied to this source.
- `tests/unit/test_web_product_check.py`: the counting rule, the line on both sides, the frozen list by its hash, the card, the ceiling, counts only.
- `tests/unit/test_web_live_check.py`: the card and its single use, the kit's own folders, counts only, the spend file, the cases it cannot tell, a stop at a refused key, the ceiling.
