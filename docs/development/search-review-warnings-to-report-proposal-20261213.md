# Proposal: carry PASS search-plan review WARNING/INFO issues into report limitations

Date: 2026-12-13. Branch `claude/critic-status-rule` (at 884d310). Analysis only; no code changed, no tests run.

## Finding: the data already reaches Phase 8, hash-bound; only the projection is missing

| Stage | Where (file:line) | Change? |
|---|---|---|
| Phase 3 bind | `research/critique.py:488` `bind_review` stores the PASS review on `ResearchPlan.review` (`research/models.py:120-122`); `content_hash` excludes review fields (`:125-128`), validator binds `plan_hash`/`review_id` (`:159-166`). `_review` (`critique.py:463-485`) keeps WARNING/INFO under PASS; ADR-055 scoped re-critique adds `carried_`-prefixed prior issues (`critique.py:393-406`). Persisted: `phase3/search_plan_review.json` (`research/screening.py:82`), `phase3/search_plan_reviews.jsonl` (`application/research.py:107`). | No |
| Phase 4/5 | `ScreeningExecutor.execute` only gates on PASS (`screening.py:108`), records `plan_review_id` (`:227`); adaptive pipeline gates the same (`research/adaptive/pipeline.py:143-147`). | No |
| Phase 6 | Does not read the plan. ADR-056 precedent: `FAILED_MAPPING` (`evidence/phase6_pipeline.py:470-500`) surfaces via the existing `CANDIDATE_LIMITATION` row (`reporting/uncertainty.py:224-240`). | No |
| Phase 7 freeze | Bound plan (with `review.issues`) is put in `Phase7InputManifest.research_plan` (`application/vertical_slice.py:885`, digest at `:921`; model `adjudication/context.py:32`). Gates read only `plan.reviewed` → `research_plan_unreviewed` (`adjudication/gates.py:285-290`). Both profiles go through `run_vertical_slice` (`web/assessment.py:783`). | No; must stay so to keep verdict strength unchanged |
| Phase 8 bundle | `research_state: Phase7InputManifest` (`reporting/bundle.py:135`, v3 `:246`). `project_uncertainty` already emits one `RESEARCH_PLAN` row whose reason is the whole plan as canonical JSON (`uncertainty.py:195-217`); every untargeted row becomes a `required_limitation` of every language envelope (`bundle.py:400-427`) and so a `report_limitations` entry (`reporting/ir.py:726-737`). So today the issues are *present but unreadable* (one JSON blob, "Other recorded limitation", `reader.py:384-386`). | Yes (projection) |
| Phase 8 IR/validation | `ReportIR.report_limitations` (`ir.py:151`); `validate_report_ir` rebuilds the IR and demands equality (`ir.py:833-838`); `accept_compiled_report` (`evidence/graph/report_store.py:1124`). `project_uncertainty` also feeds coverage obligations (`obligations.py:142`) and envelopes, which are bundle fields → bundle digest. | Must be version-gated |
| Goldens | `tests/golden/phase8/*.json` all have `research_plan: null`; a projection that is a no-op without a review leaves them byte-identical. | No |

Spec: §16 requires the critic "MUST return structured corrections, not simply a pass/fail opinion"; §34 says the "Report Compiler MUST NOT independently search for new evidence or change verdict states". Nothing in `docs/specs/master-design-spec.md` requires PASS-review WARNING/INFO issues in the report, and nothing says they should lower verdict strength. So: display only, no gate change.

## Minimal option (recommended): reference profile only, IR-level rows from the bound review

- In `build_report_ir`, when the compilation's exact deterministic registry includes a new `p8-plan-review-limits-v1` (registry-selection pattern of ADR-050, `reporting/execution.py:173-191`, offered only beside `p8-bundle-v3`), append one entry per `bundle.research_state.research_plan.review.issues` item with severity WARNING or INFO, in review order. Each entry gives the issue_id, severity, category, MCU/family/query_ids and the `required_correction` text (or `explanation` if it has none). Severity is copied exactly, never mapped.
- Add it to `report_limitations` only, not to uncertainty/obligations/envelopes. That keeps bundle digests, `upstream_artifact_digests`, Phase 7 hashes and `language_permission` unchanged. Including issue_id keeps `dict.fromkeys` from merging two issues that have the same text.
- Reader/renderer: add a "Search-plan review notes" label. Do not put these entries under `rendering.py:244` "Material limitations", because INFO is not material. This needs a small render or reader version bump (`p8-render-v1` → v2 in the batch registry only).
- The legacy profile (`p8-bundle-v2`/v1 registries) and persisted attempts are untouched. The old registry rebuilds the same IR.

## Estimate, ADR, risks

- **Needs its own ADR: yes.** It adds a deterministic Phase 8 policy version and a new registry variant, changes what the reader shows, and makes a deliberate choice that critic notes are display-only and do not touch verdict strength. Those are contract decisions, like ADR-050 and ADR-056.
- **Size:** about 5 src files (`execution.py`, `ir.py`, `reader.py`, `rendering.py`, `web/assessment.py` config) plus the ADR and status. About 8 tests: no-op without a review, WARNING/INFO copied faithfully, MATERIAL never present, carried issues kept, old registry recomputes the same IR, legacy unaffected, reader label. About 1.5 to 2 days. No goldens change; add one new reference-profile fixture.
- **Risks:** (1) Wording drift: the reader must quote or paraphrase deterministically. Model text in the report needs the same firewall treatment as other recorded text. (2) ADR-055 gap: a prior plan-wide issue (no `mcu_id`, no `query_ids`) has an empty `touched` set and is **dropped**, not carried (`critique.py:397-403`). So "faithful" covers only what the final review holds. Fix that in the critic or document it. (3) Repeated rounds produce nested `carried_carried_…` ids. (4) A duplicate signal remains: the `RESEARCH_PLAN` JSON blob row stays, and removing it would need a bundle version bump. (5) Readers may still take WARNING notes as weakening the verdict unless the wording says they did not change it.
- **Alternative (larger):** a new `UncertaintyItem` kind `SEARCH_PLAN_REVIEW_ISSUE` with field refs into `research_state`. This is more traceable (Q9 obligations, authority refs), but it changes envelopes and obligations, so it needs `p8-bundle-v4` and new digests. Defer it.
