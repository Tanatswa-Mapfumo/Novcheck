# ADR-137: A source guard for yardstick runs (date cut-off and excluded sources)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm2Wy28mZQykR2W52n1eMEw1, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmQ4fjy4uaNPzBGkZwf969qU: Tanatswa, 31 Dec 2026 20:55 UTC, option "Yes, merge and run the test"; merged on main by fast-forward to d5250839. Earlier: Built at 0 paid calls on the build thread's request of 29 Dec 2026 (yardstick, change 5). NOT approved: it is on the paid path and needs the Mac's independent review.
- Branch: `claude/v11-source-guard`, on `claude/v11-kit-model` (ADR-136).
- Selector: the run setting `source_guard: source-guard-v1` and `excluded_sources`, set only by the live-smoke kit's `--source-guard source-guard-v1` and `--exclude-sources FILE`. Both must be named exactly in the approval record. Off by default; without them every byte is unchanged.
- Date: 29 December 2026.

## Context

A yardstick idea is written from a known source, with a cut-off date. A fair run must find neither that source nor anything published after the cut-off. Today:

- the first-pass screening sends the run's `as_of` to OpenAlex and Crossref, and their parsers drop later records;
- the retrieval path (`text_retrieve` and the OpenAlex citation and related-work paths) parses with no cut-off (`date.max`), so later work can enter;
- an undated record is kept, with a note;
- nothing can exclude a named source.

Only OpenAlex and Crossref are registered on the live path (`web/assessment.py`).

## Decision

1. **`research/source_guard.py`.** For each provider page, before any result reaches screening or retrieval, a result is dropped when:
   - its id, DOI or URL is on the exclusion list (ids are lower-cased, and DOI and OpenAlex prefixes are removed), or
   - its publication period does not lie wholly on or before the run's `as_of`, or
   - it has no readable publication date (a yardstick run must prove chronology).

   **Date precision (round 2, the Mac's finding).** A date is read at the precision the provider gave. Crossref results carry their `date_parts`; a year counts to 31 December and a month to its last day, and the work's latest possible first-publication day is the earliest of its published, online, print and issued periods. The plain Crossref parser pads partial dates, so when a guard is set it attaches the date parts (`date_parts`) for the guard; with no guard its output is unchanged. OpenAlex gives a full day, but pads month-only records to the 1st and year-only records to 1 January, so a date on the 1st of a month counts to that month's end and 1 January to the year's end. A full day on the cut-off day itself is kept; a 1st-of-month date in the cut-off month is not. The cost is that some genuinely dated works near the cut-off are dropped; the "reachable" gold answer is computed the same way. Each drop is appended to `source-guard-v1.jsonl` in the job, with the provider, the source id and the reason. No text is written.
2. **Every page passes it.** `HTTPSearchAdapter.search` and `NativeRequests.native_batch` (all retrieval paths) apply the guard when one is set (`set_source_guard`). With none set, the page is returned unchanged.
3. **Settings.** `source_guard` is `off` or `source-guard-v1`; `excluded_sources` is a comma-separated string of ids. The guard is refused outside a marked reference-profile live smoke run, and an exclusion list without the guard is refused. The assessment sets one guard on both providers, with the request's `as_of` as the cut-off.
4. **Kit.**
   - `--source-guard source-guard-v1` needs `--idea-file` and `--as-of`; `--as-of` is the cut-off.
   - `--exclude-sources FILE` lists one id per line (or comma-separated). The ids are normalised and sorted.
   - The record must name `source_guard` and `excluded_sources` exactly, or neither.
   - The paid run refuses when the effective settings differ.
5. **`scripts/gold_source_lookup.py`.** A zero-call script for the Mac: for each gold source id in a yardstick file, it asks OpenAlex and Crossref whether the work exists and whether it is dated before the idea's cut-off. It prints the gold sources the search could not reach, so an "exists" label never rests on a source our search cannot see.

## Risks

- **A wrong date in a provider record** (for example a reprint dated later) drops a real prior source, or lets a later one in. The guard trusts the provider's date. The lookup script shows each gold source's date before a run.
- **Undated records are dropped.** That can hide a real prior source with no date. On a yardstick run this is a cost, not an error: the "reachable" gold answer counts only dated sources.
- **Partial dates** (closed in round 2). Before the fix a year-only date padded to 1 January passed a cut-off later in the same year (the Mac's example: as_of 2025-06-01, date-parts [[2025]], kept). Now every partial date counts to the end of its period, for both providers. The yardstick cut-off 2024-03-01 stays.
- **Paths checked by the cloud (round 2), as the Mac asked.** Every provider the live search registers is OpenAlex or Crossref (`web/assessment.py`); Semantic Scholar, GitHub and patent adapters are not registered, so they cannot reach a run. Search goes through `HTTPSearchAdapter.search`, which returns `self.guarded(page)`; every retrieval path (lexical `text_retrieve`, OpenAlex semantic `retrieve`, OpenAlex `expand` for backward, forward and related works, Crossref pagination) returns through `native_batch`, whose first line applies the guard; Crossref has no expansion. No provider module keeps a cache or store of earlier pages that a later call returns without passing the adapter: grep finds no cache in `providers/`, `research/` or the assessment, and recorded responses are used only by tests. With the flags absent no guard is set: `guarded` returns the page object itself, the Crossref parser adds no field, and no record file is written, so a run without the flags is byte-identical.
- **Ids in notes.** Provider notes are made before the guard, so a dropped work's id (never its text) can appear in the run's limitation notes.
- **An excluded work can reach the run under another id**, such as a preprint, a second DOI or a repository copy. The write-up should list every known id of its source.

## Review

Cloud review round 1: CONFORMING WITH FINDINGS, nothing material; no route found by which a result bypasses the guard. Minors fixed: more id spellings normalised (www.doi.org, api.openalex.org, percent-encoding), comment lines in the exclusion file ignored, the lookup script reads Crossref dates as the search does (full dates only) and detects OpenAlex ids exactly. Minors stated: year-only OpenAlex dates and ids in notes (Risks); preprint or second DOIs (Risks).

Round 2 (the Mac's partial review by reading, 18:39 UTC 29 Dec): one possible MATERIAL finding, partial dates padded to the first day; fixed as above with tests. The Mac has not yet run the tests.

Round 3 (the Mac's review by reading at 2cb0f2d9, 19:31 UTC 29 Dec): CONFORMING WITH ONE MINOR. The search path's Crossref parser handed the guard published, online and print dates but not "issued", which the native path keeps, so a work dated only by "issued" was kept on retrieval and dropped as undated on search. Fixed: when guarded, the search parser also passes the raw "issued" date (read from the response item, so the wire model and every id hash stay unchanged), with a test.

## Tests

- `tests/unit/research/test_source_guard.py`: id spellings; late, undated and excluded results dropped and recorded; the cut-off day kept; off by default; settings bounds; partial dates count to the end of their period (Crossref year and month, a padded day without parts not trusted, OpenAlex 1 January and 1st of month); the plain Crossref parser attaches date parts only when guarded.
- `tests/unit/web/test_kit_source_guard.py`: off by default (overlay and record unchanged); the guard needs a dated idea file; exclusions read, normalised and carried; the record names both exactly.
- `tests/unit/test_gold_source_lookup.py`: reachable, late and missing sources, against a mock transport.
