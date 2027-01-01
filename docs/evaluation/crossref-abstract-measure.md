# Free measure: has Crossref the abstracts OpenAlex lacks?

Fixed on 1 January 2027, before any lookup. ADR-156 (Proposed) takes abstracts from Crossref. Six lookups found none, and six are too few. No key, no model call, no cost. Only counts are printed; answers stay in a folder git ignores.

## Which works

From the OpenAlex answers that the deep-search measures saved (docs/evaluation/deep-search-measures.md), after the source guard. Everything but the follow-up round's answers must be there.

- **First ten:** works among the first 10 results of any planned keyword query, counted after the source guard. A run of today looks at 1 to 5.
- **Kept:** works the deep-search design keeps among the best 36 of an idea.

From each group: the works without an abstract at OpenAlex and with a DOI, each DOI once over the three ideas, in the order of the SHA-256 of the DOI. At most 150 of the first ten and 50 of the kept. A work in both is asked once and counted in both.

## Lookups

One request to Crossref for each DOI, one a second, kept first. No repeat within a run. A failure is not saved. A later run asks for it again, after the works never asked. A 404 counts as "not held" only with Crossref's own words for an unknown DOI; any other is a failure. A 401, 403 or 429 stops the run, and so do five failures in a row of any kind. At most 220 requests over all runs, repeats included.

"With an abstract" means: the record has one, and without its markup it holds at least 100 letters or digits. The same text in several works counts once, as some publishers put a notice there.

## Marks

On the first ten, as a share of the works Crossref holds:

| Share with an abstract | Meaning |
|---|---|
| under 5% | I recommend not merging ADR-156. ADR-155 stands without it |
| 5% to 15% | open; the lead thread rules |
| over 15% | worth its card |

Nothing is decided until nine in ten of the chosen works are answered. With fewer than 60 works held, the lead thread rules. The kept group is reported only: the design puts works without an abstract last, so it will be small or empty, and a 0 there says nothing about Crossref.

## Limits

- Three ideas from few fields. Publishers differ much, so the number of DOI prefixes is printed beside the works.
- At 150 works a true share of 10% reads as roughly 5% to 15%.
- Works that only Crossref returns are not in the saved answers, so this says nothing about them.
- A DOI that Crossref answers with a redirect counts as a failure. One whose form a web address cannot carry counts as a failure or as not held.
- The rule for a text is simpler than ADR-156's own, which also drops texts under 8 words.
- It shows how often a text is there, not whether it changes a verdict.
