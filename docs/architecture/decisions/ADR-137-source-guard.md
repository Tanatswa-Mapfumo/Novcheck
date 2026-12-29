# ADR-137: A source guard for yardstick runs (date cut-off and excluded sources)

- Status: **Proposed**. Built at 0 paid calls on the build thread's request of 29 Dec 2026 (yardstick, change 5). NOT approved: it is on the paid path and needs the Mac's independent review.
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
   - its publication date is after the run's `as_of`, or
   - it has no readable publication date (a yardstick run must prove chronology).

   A result dated on the cut-off day is kept. Each drop is appended to `source-guard-v1.jsonl` in the job, with the provider, the source id and the reason. No text is written.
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
- **Year-only dates.** OpenAlex writes a year-only work as YYYY-01-01, which the guard cannot tell from a real 1 January date; such a work of the cut-off year is kept at a cut-off on or after 1 January. Yardstick cut-offs should not fall early in a year a source of the idea's field is likely to appear in; the lookup script shows each gold source's date. (Crossref year-only records are dropped as undated, as the search's Crossref parser keeps full dates only.)
- **Ids in notes.** Provider notes are made before the guard, so a dropped work's id (never its text) can appear in the run's limitation notes.
- **An excluded work can reach the run under another id**, such as a preprint, a second DOI or a repository copy. The write-up should list every known id of its source.

## Review

Cloud review round 1: CONFORMING WITH FINDINGS, nothing material; no route found by which a result bypasses the guard. Minors fixed: more id spellings normalised (www.doi.org, api.openalex.org, percent-encoding), comment lines in the exclusion file ignored, the lookup script reads Crossref dates as the search does (full dates only) and detects OpenAlex ids exactly. Minors stated: year-only OpenAlex dates and ids in notes (Risks); preprint or second DOIs (Risks).

## Tests

- `tests/unit/research/test_source_guard.py`: id spellings; late, undated and excluded results dropped and recorded; the cut-off day kept; off by default; settings bounds.
- `tests/unit/web/test_kit_source_guard.py`: off by default (overlay and record unchanged); the guard needs a dated idea file; exclusions read, normalised and carried; the record names both exactly.
- `tests/unit/test_gold_source_lookup.py`: reachable, late and missing sources, against a mock transport.
