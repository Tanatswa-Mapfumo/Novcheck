# ADR-067: Best-ranked Phase 6 source choice (unit-rrf-v1, reference profile only)

- Status: Approved in principle by the owner (decision card, 15 Dec 2026 21:56 UTC, "Yes, the whole package"). Code **Proposed**, not on main: it travels in the search part (`claude/v9-search`). The Mac's independent review of 27 Dec found no material issue; it is merged only with the owner's card for the search part.
- Date: 15 December 2026
- Scope: `evidence/phase6_pipeline.py` (selection), `evidence/graph/assessment_ledger.py` (snapshot v2), `application/evidence_phase6.py` and the Phase 6 composition in `web/assessment.py`. `research/fusion/rrf.py` only names its constant. No prompt, golden file or legacy-path change.
- Amends: the F04 selection note (`docs/phase-6-completion.md`, "bounded source/version coverage") and ADR-059 (with one source per unit, *which* source matters most).

## Context

Phase 6 compares at most `max_sources_per_mcu` sources per target. Until now it chose them as "sources discovered for the target or its members first, then by `source_id`" (named here `discovery-hash-v1`). `source_id` is a content hash, so the pick among routed sources was arbitrary: a unit's rank-40 hit could be compared while its rank-1 hit was left unassessed. With one source per unit (ADR-059, run 9 onward) that arbitrariness decides the whole comparison.

Phase 4 already fuses each unit's ranked lists with reciprocal-rank fusion (ADR-017, k = 60), but Phase 6 receives normalised `SourceRecord`s, not the fused list. Every `DiscoveryPath` keeps `mcu_id`, provider, strategy, query, seed and `local_rank`, so the same score can be recomputed from stored data alone.

## Decision

- New named rule `unit-rrf-v1`. Sort key per eligible source (eligibility unchanged: full text or abstract with passages):
  1. discovered for the target or one of its members first (unchanged);
  2. highest fused score: the sum, over the target's and its members' discovery streams, of `1 / (RRF_K + best local rank in that stream)`, where a stream is (unit, provider, strategy, query, seed). This equals Phase 4's `rrf_score` for a single unit; a combination target sums its members' streams;
  3. best single local rank;
  4. `source_id` (fixed tie-break).
- Paths without a `local_rank` contribute nothing; such a source stays "routed" and sorts after every ranked routed source.
- `RRF_K = 60` now lives in `research/fusion/rrf.py` and is shared by Phase 4 and Phase 6.
- Only the reference profile (`private-alpha-reference-batch-v1`) uses it. The legacy profile, every test default and every component default stay `discovery-hash-v1`.
- Recorded: the Phase 6 ledger snapshot becomes `phase6-assessment-snapshot-v2` with `source_selection_rule: "unit-rrf-v1"`, and the rule joins the snapshot identity. Snapshots under the default rule keep the v1 kind, omit the field, and keep their bytes and identity. The model refuses a v2 snapshot without the rule and a v1 snapshot with one.
- This is a retrieval-rank order, never a relevance or quality judgement; sources beyond the bound stay recorded as unassessed (F04).

## Consequences

- Run 11's Phase 6 picks are unchanged under the new rule (every routed candidate tied), so the run 11 replays only differ in the snapshot kind and rule field.
- A reference-profile run now compares the unit's best-retrieved source first, which matters most at one source per unit.
- If rejected: pass `discovery-hash-v1` from `web/assessment.py`; no stored v1 artifact depends on this change.
