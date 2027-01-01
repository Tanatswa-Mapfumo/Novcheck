# Free measure: has Crossref the abstracts OpenAlex lacks?

Fixed on 1 January 2027, before any lookup. ADR-156 (Proposed) takes abstracts from Crossref. Six lookups found none, and six are too few. No key, no model call, no cost. Only counts are printed; answers stay in a folder git ignores.

## Which works

From the OpenAlex answers that the deep-search measures saved (docs/evaluation/deep-search-measures.md), after the source guard. Everything but the follow-up round's answers must be there.

- **First ten:** works among the first 10 results of any planned keyword query, which is where a run looks today.
- **Kept:** works the deep-search design keeps among the best 36 of an idea.

From each group: the works without an abstract at OpenAlex and with a DOI, each DOI once over the three ideas, in the order of the SHA-256 of the DOI. At most 150 of the first ten and 50 of the kept. A work in both is asked once and counted in both.

## Lookups

One request to Crossref for each DOI, one a second, kept first. No repeat within a run. A failure is not saved, and a later run asks for it again. A 401, 403 or 429 stops the run, and so do three server or network failures in a row. At most 220 requests over all runs, repeats included.

"With an abstract" means: the record has one, and without its markup it holds at least 100 letters or digits.

## Marks

On the first ten, as a share of the works Crossref holds:

| Share with an abstract | Meaning |
|---|---|
| under 5% | I recommend not merging ADR-156. ADR-155 stands without it |
| 5% to 15% | open; the lead thread rules |
| over 15% | worth its card |

Nothing is decided with fewer than 60 works held, or with fewer than nine in ten of the chosen works answered. The kept group is reported only.

## Limits

- Three ideas from few fields. Publishers differ much, so the number of DOI prefixes is printed beside the works.
- At 150 works a true share of 10% reads as roughly 5% to 15%.
- Works that only Crossref returns are not in the saved answers, so this says nothing about them.
- It shows how often a text is there, not whether it changes a verdict.
