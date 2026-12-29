# ADR-155: Ask OpenAlex first, and Crossref only where it returned nothing

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it changes what is searched, so it needs both independent reviews and the owner's own approval.
- Branch: `claude/v12-search-openalex-first`, on `claude/v12-copy-with-text` (ADR-154), only so that the two sets of settings do not collide. Neither needs the other.
- Selector: the run setting `openalex_first`, set only by the live-smoke kit's `--openalex-first` and named in the approval record. Off by default; without it every byte is unchanged.
- Date: 29 December 2026.

## Context

The first round sends every planned query to both OpenAlex and Crossref. Our Crossref records carry no abstract, and Phase 6 cannot compare a work without text. In runs 13 and 15 each source got 6 of the 12 requests; every Crossref source was metadata only, and no passage or comparison came from one. So half the requests, and the document slots they fill, bring nothing a verdict can use.

## Decision

With `openalex_first`:

1. The planned queries go to OpenAlex, in the round-robin order of today. The limits of the run are unchanged.
2. When a part has had two OpenAlex answers without a single result (or its last one, if it has fewer queries), its first query goes to Crossref at once. Waiting until the end would often mean never: 24 requests are used up before 32 planned queries are.
3. After the OpenAlex queries, a part and source family that still has no result at all gets its remaining queries sent to Crossref, as far as the limits allow. A failed request counts as no result, so if OpenAlex is down Crossref is asked for every part.
4. A source family OpenAlex does not serve is searched as before.
5. The result says so in its limitations: coverage of the other sources is partial. The rule can never make coverage look fuller: "screened" needs every query answered by every source, which this rule rules out. It also holds for a research request Phase 7 makes.

It needs the round-robin schedule of the reference profile and is refused without it.

## Effect

In the test with 3 parts, 12 queries and 36 slots, OpenAlex fills 36 slots with the rule and 18 without it, at half the requests.

## Risks

- **A work only Crossref lists is missed** when OpenAlex returned something for that part. In the saved runs no such work was ever compared, so nothing measured is lost, but it would also no longer be named as found. `scripts/crossref_overlap.py` measures on a saved run how many of its Crossref works OpenAlex holds.
- **"Something" is not "something good".** One poor result keeps a part with OpenAlex. The follow-up round (ADR-150) is the answer to poor results.
- **One source.** An error in OpenAlex's index now reaches the whole first round.
- The paid test of ADR-150 already uses an OpenAlex-only first round, so its result fits a run with this rule.

## Tests

- `tests/integration/test_openalex_first.py`: every request goes to OpenAlex; a part without a result is asked at Crossref at once; OpenAlex down; limits and determinism; refused without the round-robin.
- `tests/unit/web/test_kit_openalex_first.py`: flag, record, bounds.
- `tests/unit/test_crossref_overlap.py`: the lookup counts and prints no title.
