# ADR-068: Per-run search documents with a page floor (unit-round-robin-v2)

- Status: DRAFT. Approved by the owner (decision card, 15 Dec 2026 21:56 UTC, "Yes, the whole package": 36 documents a run with a page floor of 3, carried in the per-run approval record). Needs an independent review before a live run relies on it.
- Date: 15 December 2026
- Scope: `research/adaptive/scheduling.py` and `pipeline.py` (the new rule), `application/research_phase4.py` (pass-through), server-only `AlphaSettings`, the live smoke kit (`scripts/live_smoke.py`) and the search limits and run settings in `web/assessment.py`. No prompt, golden file, contract or legacy-path change.
- Amends: ADR-058 (unit-round-robin-v1 fair share) and the "no other limit changes" lines of ADR-058 and ADR-059.

## Context

Run 11 planned 56 queries, so 112 initial actions (OpenAlex and Crossref). Under unit-round-robin-v1 each request took `max(1, 12 // 112)` = 1 document, and the 12-document limit stopped search after 12 requests: 6 query texts, each seeing only its first hit. Raising documents alone widens reach at one hit per query; a page floor alone at 12 documents narrows reach. The owner approved both together, for one marked live run at a time.

## Decision

- New schedule `unit-round-robin-v2`: page = `min(D_rem, max(k, D_rem // A_rem))` for D_rem documents left and A_rem initial actions not yet run. With k = 1 it is exactly v1. The `InitialScreeningSchedule` trace and the Phase 4 limitation text name the rule with its k; v1's text and bytes are unchanged.
- New optional settings `search_max_documents` (13..36) and `search_page_floor` (2..3), both or neither, accepted only with `live_smoke_run=true` and the reference profile. When set, Phase 4 runs with `max_retrieved_documents = search_max_documents` and unit-round-robin-v2 at that floor. When absent, everything is as before (12 documents, v1).
- `max_documents` (default 12, `le=12`) and `max_provider_calls` (24) are unchanged for every other run. At 36 documents and k = 3 a full page set is 12 requests, within 24 calls; requests that return fewer documents use more calls, and the 24-call limit still stops the run.
- The kit carries the values: `--search-max-documents N --search-page-floor K` write them into the derived overlay; the approval record must name the same values as `search_max_documents` and `search_page_floor` (a record without them cannot run with them, and the reverse); the effective-settings check refuses a mismatch; the reservation and `summary.json` record them.
- Recorded in the job: `run-settings.json` gains `search_max_documents`, `search_default_max_documents`, `search_page_floor`, `search_scheduling` and `search_documents_source`, only when set.

## Consequences

- At 36 documents and k = 3 on run 11's plan: 12 requests of 3 documents, the same 6 query texts on both providers but three hits each, so Phase 6's best-ranked choice (ADR-067) has real alternatives. More query texts are reached only if a request returns fewer than 3 documents.
- More documents mean more sources in the Phase 7 display. The sizing note (search-limits-sizing-20261215) estimated 1.9 to 5.8k tokens per extra document per Phase 7 call; at +24 documents that is about +45 to +140k tokens a call, within the 1M context, and about +0.1 to +0.3 USD a run over 3 calls. Not measured.
- Every later request hash changes for such a run; plan hashes, review IDs and assessment IDs do not.
- If rejected: remove the two settings and flags; v2 is unused when they are absent.
