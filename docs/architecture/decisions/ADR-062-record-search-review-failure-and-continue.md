# ADR-062: Record a failed search-plan review and continue (owner per-run permission)

- Status: DRAFT, build only, unmerged. Pending the owner's answer to the option "Also record a failure and continue". Needs owner acceptance and an independent review before any run uses it. (ADR-061 is left free for a query-contract ADR on another branch.)
- Date: 14 December 2026
- Input: `docs/development/search-review-override-design-20261213.md` (branch `claude/override-probe-notes`), master spec §16 (L658), FR-SRCH-004 (L677), §46 (L1730, L1747: `SEARCH_PLAN_REVIEW_FAILURE`; "Failures MUST affect verdict permission where relevant"), Gate B (L1229).
- Scope: execution profile `private-alpha-reference-batch-v1`, marked live smoke run only. Legacy profile and the reference profile without the permission keep byte-identical behaviour and artifacts. No limit changes (documents 12, provider calls 24, 45-call cap, 32,768 output tokens, `max_revisions=2`: the three critic rounds and two revision rounds are unchanged).

## Context

The bounded review loop (`research/revision.py:review_and_revise`) ends BLOCKED when MATERIAL issues remain after the last revision. Today `application/research.py` then raises and the paid run ends with no report (run 8). The owner may want such a run to finish, with the failure stated, rather than be lost.

## Step-1 finding (verified before any product change)

The verdict path already refuses strong novelty for a plan that did not pass review:

- `adjudication/gates.py:289-290`: Gate B adds `research_plan_unreviewed` when the sealed `research_plan.reviewed` is false.
- `adjudication/gates.py:316-324`: `STRONG_POSITIVE_COVERAGE` requires `plan.reviewed` and no limitation.
- `adjudication/policy.py:121-128`: `STRONG_EVIDENCE_OF_NOVELTY` requires `STRONG_POSITIVE_COVERAGE` and no limitation from any gate.
- `research/models.py:255`: `ResearchPlan.reviewed=True` requires an actual PASS review bound to the plan hash, so the flag cannot be set for a failed plan.

So no gate logic is added. The design keeps the plan unreviewed everywhere.

## Decision

1. **Permission.** `AlphaSettings.search_review_failure_permission` (`NOVCHECK_ALPHA_SEARCH_REVIEW_FAILURE_PERMISSION`), a short non-secret identity (`^[a-z0-9][a-z0-9._-]{2,63}$`). Default absent (off). Accepted only with `live_smoke_run=true` and the reference profile; an overlay-permitted field. The kit flag `--search-review-failure-permission ID` writes it into the derived overlay; the approval record must name the same value as `"search_review_failure_permission": "ID"` (a record without the key cannot run with the flag, and a record with the key cannot run without the same flag). Recorded in `run-settings.json` (only when set; ADR-059 keys keep their bytes and order), the kit's `effective_settings`, and `summary.json`.
2. **What is covered.** Only the outcome "every round ran (`max_revisions + 1` reviews), the final review is BLOCKED and binds this plan, and MATERIAL issues remain open (listed, or counted unlisted under ADR-060)". An early BLOCKED (fewer rounds: the critic's own "revising cannot fix this") still stops the run.
3. **Record.** `search-plan-review-failure-v1` (`research/review_failure.py`), written to `phase3/search_plan_review_failure.json` next to `search_plan_reviews.jsonl`. It carries `failure_class=SEARCH_PLAN_REVIEW_FAILURE`, `plan_hash` (sha256 of the final plan's canonical JSON, `ResearchPlan.content_hash()`, the hash its reviews bind), the review ids, the open MATERIAL issues (id, category, explanation, correction, scope), the unlisted MATERIAL count, `plan_reviewed=false`, and the permission identity and source.
4. **The plan is never marked passed.** `revision.py` still returns BLOCKED; the plan keeps `reviewed=False`, no review. The legacy `SearchPlanReview` projection is `approved=false` with the open issues as corrections. Each consumer of review status:
   - `vertical_slice.py`: emits a FAILURE trace event `SEARCH_PLAN_REVIEW_FAILURE` and never the stage `SEARCH_PLAN_REVIEWED`. The lifecycle allows one named skip, `SEARCH_PLANNED -> SCREENING`, only through `advance_past_failed_plan_review`, whose `LifecycleEvent.skipped_for = "search-review-failure:<plan sha256>"` binds the skip to the recorded failure's plan hash (omitted when absent, so other events serialize as before). An unnamed or unbound skip label is an invalid artifact.
   - Retrieval (`research/adaptive/pipeline.py`) accepts a PASS plan, or an unreviewed plan together with a failure record that binds it (same assessment, same hash, still unreviewed). `research/coverage.py` then records screening as it happened instead of `PLANNED`; without a bound record it is unchanged.
   - Phase 3 fixture screening (`research/screening.py:108`) and Phase 7 research escalation (`application/phase7_research.py:87`) still require a PASS plan, so they fail closed (unchanged).
   - Gate B reads `reviewed=False` from the sealed manifest: `research_plan_unreviewed`, no `STRONG_POSITIVE_COVERAGE`.
5. **Report.** The reader report (`summary.md`, reference profile) opens, as its first line after the title and before the idea and "Checked against…", with: the search plan failed its review; the number of material problems; each listed one (text, category, id); that the run continued only on the owner's permission (with its identity); and that no result can be a strong "new" finding. The evidence appendix adds section F with the record. For that run the Gate B code `research_plan_unreviewed` reads "The search plan failed its review; the run continued only on the owner's permission." instead of "was not reviewed". The notice comes from the failure record after it is checked against the plan sealed into the Phase 7 context and the job's permission (`web/assessment.py:bound_review_failure`). The full report states it too: `report.md` opens with the same plain statement and the open material problems, and `report.json`/`report.yaml` carry the bound record under `search_plan_review_failure` (the accepted Phase 8 report itself is not changed; the statement is added at export, `reporting/rendering.with_review_failure`). The record is also exported as `search-plan-review-failure.json` (a new optional job format). On this path a failed reader export fails the job, so no job finishes without the statement. Without a record every reader and full-report byte is unchanged. The live-smoke kit summarizes the record only after validating it against its contract, the run's `phase3/search_plan.json` hash and the recorded permission, and fails loudly otherwise.

## Consequences

- With the permission absent, behaviour and artifacts are byte-identical. With it, a failed review is recorded and visible, and `STRONG_EVIDENCE_OF_NOVELTY` is unreachable: the strongest positive verdict is `POTENTIALLY_NOVEL`, and `MIXED` and negative findings from decisive evidence remain reachable.
- Known limits for review: (a) a critic BLOCKED on the final round cannot be told apart from a REVISE at the limit, because `review_and_revise` overwrites the status; both are covered. (b) The reader statement is projected at export time from the Phase 3 record, not from the frozen Phase 8 IR (the design note's manifest v2 route was not taken); it is bound by hash to the sealed plan instead. (c) Spec reading: FR-SRCH-004 allows deeper search after a failure that is "explicitly recorded and overridden"; this ADR treats the owner's per-run permission as that override.
- If rejected: remove the setting, kit flag, record, lifecycle skip, retrieval acceptance and reader notice; no stored artifact of another run depends on them.
