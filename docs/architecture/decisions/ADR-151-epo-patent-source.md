# ADR-151: A patent source: the EPO's Open Patent Services

- Status: **Proposed**. Built at 0 paid calls and without a key. NOT approved. It is not registered on any path a run can take, so it changes no run. Wiring it in is ADR-152, after the live check.
- Branch: `claude/v12-search-epo`, on `claude/v11-source-guard` (ADR-136 and ADR-137).
- Date: 29 December 2026.
- Changed by ADR-152: only an English abstract counts as text to compare; every number seen is noted with its family, so an exclusion can work on the whole family; one family takes one place over all searches of a run.

## Context

A run searches papers only. For a device idea, patents are often the closest earlier work. The EPO's Open Patent Services (OPS 3.2) is free, covers patents from many offices, and returns abstracts, which is what Phase 6 compares.

## Decision

1. **One adapter, `providers/epo_ops.py`, family PATENT**, on the same request, pacing, retry, budget and record code as the other sources.
2. **One search request a query.** It asks for bibliographic data and abstract together, so nothing has to be fetched afterwards. The query is the intent's first six content words, all required in title, abstract (`ta all`), with the run's date limit (`pd<=`). Accents are folded; two-letter words count only in capitals or with a digit (UV, 3D); a common word in capitals within ordinary text counts too (CAN, IT); words in another script are left out, and a note gives how many. If nothing matches and there were more than three words, the three longest are tried once. Two searches a query at most, or three when a token ran out early.
3. **Our own order.** OPS documents no relevance order. A page of 25 is ordered by how many of the whole query's content words each title (counted twice) and abstract hold. The caller's share of documents is cut after that, never before.
4. **One place per invention.** Publications of one family on a page become one result: the earliest with an abstract, or the earliest. A note names the ones folded in. The exclusion list sees only the one kept, so an excluded patent's sibling can still appear: a dated test must exclude every number of the family. Its priority date stays, so the family's age is not lost. Two queries can still bring two publications of one family; Phase 5 keeps them as two sources.
5. **Dates.** Publication and priority dates are exact days. A result after the limit is dropped here too, whatever the service returns. An undated one is kept with a note, unless the dated-source guard is on. The dated-source guard (ADR-137) applies as on every source.
6. **Key and secret.** The names are `EPO_OPS_KEY` and `EPO_OPS_SECRET`, in a private file of their own. They buy an access token of about 20 minutes. Key, secret, their encoded pair and the token are redacted from every trace and record. A token that runs out early is renewed once. The token request is one wire request: guarded, counted and listed.
7. **Pace.** Six seconds between searches (the EPO asks for no more than ten a minute), slower from the next search on when a successful answer's throttling header says so. A failed answer's header is not read. If the service asks for a pause longer than two minutes, the adapter fails at once instead of waiting: a suspension can be told as `Retry-After: 60000`, whose unit the documentation leaves unclear. The pause is kept as seconds, so later queries of the run are refused too, up to 16.7 hours in that example: the run goes on without patents.
8. **HTTP runtime.** `HTTPRuntime.request` takes an optional form body, needed for the token. Only field names enter the request hash. Without a form, request and hash are what they were, by test. The runtime also gains the longest wait and the pause a provider can ask for; no other provider uses them. **The EPO has its runtime for itself:** the adapter refuses one that another provider has used, and that runtime then refuses every other provider. Otherwise the pieces of its key would be blanked in other providers' records and hashes, and its pauses would hold up their searches.
9. **Patent numbers.** `normalize_patent_number` now also reads old Japanese numbers (JPH09...), series letters (USRE, USD, TWM), short numbers with a kind and Indian numbers, of known offices only (PMC1234567 and ISBN12345 have the same shape and are refused). Before, such a patent became a web source without a number. No source on a live path gives patent numbers, so no run changes.

   `same_patent` compares office and number without the kind, so an application and its grant are one source, and an exclusion works in every form of the number: with or without the kind, a Japanese number with or without its era letter, a US application number with or without the zero the EPO leaves out. Three exceptions, where the same number is another patent: utility models (U, Y) against patents; in Japan, two different kind letters; and Japanese S years below 46, which could also be H years. A Japanese number without a kind matches every kind. Number forms not listed in the code are not read: such a patent stays a source without a number. Not covered: two-digit years in old WO numbers.
10. **Records that cannot be used.** A record with neither title nor abstract, or one the service withholds ("not available through OPS"), is left out, and a note gives how many. A number that appears twice on a page counts once, with the fuller record.

## What is not known until the live check

The adapter follows the EPO's published description. The test answers are **hand-made from it, not recorded**, and every patent in them is invented. The live check settles:

- that `ta all "..."` joins words by AND, and `pd<=` works in one query with it;
- that the `Range` parameter sets the page;
- the order results come in (only reported);
- that an empty search answers 404, which the adapter reads as "no match";
- that the answer's structure is as assumed: titles, abstracts, dates, families, applicants.

A difference is fixed here before ADR-152 is written.

## Risks

- **Only 25 matches are read.** The service itself reaches 2,000 per search and reports no total above 10,000. If a query matches thousands and the order is by date, the best one may not be among them. The adapter reports no total today. ADR-152 must decide on a second page or narrower queries from the counts the live check gives.
- **Six required words can be too strict, three too loose.** Patent wording differs from ours. The follow-up round (ADR-150) could use it later.
- **English abstracts are not guaranteed.** The English one is taken when there is one, else the first. A foreign abstract is kept and will be compared as it is.
- **The 404 rule** would also read a wrong address as "no match". The address is fixed, and the live check covers it. The trace lists such a search as a failed request, although the result is an ordinary "nothing found".
- **Pace.** Ten searches take a minute. A run with 16 patent queries needs up to about three minutes for them.

## Live check

`uv run python scripts/epo_live_check.py --credentials <folder>/epo-ops.env`, on the Mac only: seven or eight free requests with fixed general words, ten at most, no idea text. It prints counts, dates and answers: yes, no, or "cannot tell". Whether words are joined by AND is settled by asking the same words a second way, joined explicitly and in reverse: the totals must be equal.

## Review

Cloud review, round 1 (at a7fce72): CONFORMING WITH FINDINGS. Six material findings, all fixed: the live check could not have told AND from a phrase; a suspension could stall the adapter for hours; accented and two-letter words were broken or lost; old Japanese and other real numbers were not read as patents; one odd record lost its page; withheld records were kept. Minors fixed or stated above. Round 2 on the fixes: CONFORMING WITH FINDINGS, nine minors, all fixed or stated above.

Mac review (at 3330b27): CONFORMING WITH FINDINGS, minors only, all fixed: an unreadable credentials file could print one byte of itself (every error now shows a fixed text or only its kind); the access token was plain text on the adapter (now an object that hides itself and cannot be pickled); the shared runtime; number forms.

Before ADR-152 wires it: the date guard on for yardstick runs, relatives of an excluded patent (one folded into another is not checked by the guard today), one family found by two queries as two sources, and the long suspension.

## Tests

- `tests/unit/evidence/normalization/test_patent_number_forms.py`: number forms read and refused.

- `tests/unit/providers/test_epo_ops.py`: query, order, families, dates and guard, no secret in any record, token life, pace, retry with fewer words, every named failure, the request limit, the shared provider contract, and Phase 5 reading a result as a patent.
- `tests/unit/providers/test_http_form.py`: absent form unchanged (bytes and hash), field names only, redaction.
- `tests/unit/providers/test_epo_live_check.py`: pass, a named difference, and refused files, with no secret printed.
