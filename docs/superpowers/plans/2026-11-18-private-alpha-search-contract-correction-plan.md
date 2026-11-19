# Private alpha contract correction implementation plan

Execution authority: latest owner instruction to fix all workflow issues promptly,
with proportionate verification. Design: ../specs/2026-11-18-private-alpha-search-contract-correction-design.md.
Independent architectural review: evidence8690ba08, READY. Preserve separate plan
and implementation review. No paid submission, new retry policy or AWS activity.

## 1. One regression batch before production edits

- Add tests/unit/research/test_query_perspective_context.py with native MCU/feature
  data: genuine relation overlap; full-label/full-endpoint phrase matching; wrong
  MCU, missing/extra/duplicate context IDs, missing endpoint, unrelated relation,
  proper-substring endpoint collisions, and legacy no-context behavior.
- Historical metadata overlap must pass relative to same-branch canonical text;
  unchanged historical words must fail, and no-canonical fallback stays conservative.
- Exercise real native strategist, reviser and critic with context; keep original
  seven canonical-collapse/optimistic-PASS attacks unchanged. Convert the recently
  introduced history-concepts rejection assertion to a positive regression: its
  old expectation describes this demonstrated false-positive, not a scientific
  requirement. Keep missing and genuinely unchanged-history negatives.
- Add a test-only recorded non-confidential magnet fixture from credential-checked
  result.data of job24, excluding raw reasoning/provider metadata/secrets. Preserve
  the original recorded malformed metadata; never repair it in tests or production.
- Add one real `_run_with_clients` workflow test using actual DeepSeek adapter over
  MockTransport, actual recorded understanding/family/plan output and complete native
  critic checklist. Return empty research results and empty scoped prosecution/
  defense proposals through real model adapters. No fake adjudicator, patched
  validator/pipeline/report. Require honest UNASSESSABLE/limited native result,
  frozen/accepted authority, repository-loaded export and JSON/YAML/Markdown parity
  with all Q1–Q9 and source original-input preservation. Unknown HTTP/task fails.
- Run new tests under existing finite offline coordinator. Require intended
  relationship/history metadata failures before changing production code. Baseline
  controls that already pass are reported honestly.

## 2. Minimal shared correction

- query_validation.py: preserve ordinary legacy relation predicate; add keyword
  native MCU context for a conservative exact relation + both resolved endpoint
  full-phrase exception. No partial-word matches. Missing/ambiguous context does
  not authorize the exception. Historical baseline uses canonical text when supplied,
  otherwise old concepts. Never modify query/MCU objects.
- planning.py: optional keyword actual MCU sequence; when supplied require unique
  IDs exactly matching plan.mcu_ids before validation. Pass each query's actual MCU
  to helper. SearchStrategist supplies its original actual arguments.
- revision.py: optional keyword MCU sequence, actual review-loop MCU propagation;
  retain exact original plan/review hash binding and native full validation.
- critique.py: use same helper with actual own MCU; retain deterministic MATERIAL
  issues, complete checklist, real references, hash-bound PASS and screening gate.
- deepseek.py fixed guidance: accurately state both corrected metadata rules; no
  concept deletion, padding, forced PASS or instruction/data authority promotion.
- No persisted schema/hash changes, old artifact mutation, retry, mode or budget change.

## 3. Complete affected verification once after final relevant edits

Use existing alpha-mechanical-check.py finite coordinator with full owners:
tests/unit/research/test_query_perspective_context.py, test_strategist.py,
test_search_critique.py, test_search_planning.py; tests/contract/test_deepseek_provider.py,
test_deepseek_streaming.py; tests/integration/test_private_alpha_assessment.py,
test_phase3_screening_pipeline.py, test_phase2_slice_with_phase3_planner.py,
test_private_alpha_browser.py; tests/unit/test_phase3_architecture_guards.py and
the existing complete web owners from the235-case receipt. Preserve explicit
asyncio/socket plugins, offline/marker policy, source/mode/lock manifests, actual
collection/phases/exit and owned native/loopback permissions. No historical gate campaign.

Run full Ruff lint/format, configured strict Pyright and JS syntax once at final
source. Additional execution is justified only by a new relevant change/failure.
If the complete workflow reveals another genuine integration defect, reproduce
it locally, fix test-first within this scope and retain the failed receipt; do not
replace native semantics with mocks or launch paid diagnostics.

## 4. Review and handoff

Independent implementation review must reconcile changed semantics, actual native
positive/negative/workflow receipts, compatibility and exact source. Preserve
clean commit and restore-verified bundle, actual runtime/auth/download proof with
zero inference. Keep dependency readiness169/274 and formal acceptance OPEN.
Record126/169 actual paid calls/43unused and no new submission authority. A later
live proof is separate from local integration evidence and requires its own
explicit submission decision. Preserve all failed jobs and all existing work.

## Native-anchor amendment (independent review d88cb2d5)

Supersede exact relation-label matching in step2 with the reviewed native feature
anchor baseline/full resolved endpoint predicate, without a query.concepts
shortcut. Preserve original seven attacks and the unchanged job24 recording.
Add actual nominalization/all-nine-row and metadata-invariance regressions; the
new exact-label/partial-label negatives are superseded, with contrary/extraneous
concerns exercised through retained native critic MATERIAL issues. State that
lexical acceptance does not prove meaning or force model criticism to detect every
bad phrase. Preserve prior failed receipts. Run only the necessary small RED and
then final complete affected/native-workflow/static checks after the amendment.

Clarification945a1c97: validated no-edge MCU context retains exact old behavior;
malformed context never falls back, nor does a missing endpoint with a declared
edge. Test both legacy True and False; no metadata-invariance claim for no-edge
context. Preserve all original attack fixtures and assertions.

## Workflow-discovered zero-budget correction (review74b6d73a)

The first full native proof completed report acceptance/reload/Q1–Q9/three-format
parity but failed its last real-provider-dispatch assertion: permit() wrongly
treated full_text_fetches=0 as vetoing actions costing no full text. Preserve that
877.745-second failed receipt and actual report archive, not a workflow PASS.
Implement the independently reviewed precise permit/check distinction: check()
retains aggregate exhaustion; permit() rejects actual/projected overshoot and
global elapsed expiry, but an unrelated zero-cost resource dimension at equality
does not veto an action. Explicit document-capacity checks before adaptive action
and physical wire request preserve no-followup HTTP once documents are exhausted.
No cap/charge/deadline/permission is weakened.

Test first with all resource dimensions, hard elapsed deadline and real Phase4
24-provider/12-document/1-deep/0-fulltext profile. Run complete budget/controller,
Phase4 retrieval integration/adversarial/architecture and affected alpha owners.
First run a cheap deliberately research-only production composition preflight
using actual preparation/context/HTTP/limits, stopped before adjudication/report.
Only after it passes, run one final native full-workflow proof at final source.
The full case keeps all report/provider assertions and the original recording.
No paid calls. Existing partial receipts retain original source/exit identities.

Final historical boundary amendment7e3fcce4: observe quoted/punctuated unchanged
terms failing before patch; tokenize historical baseline/terms consistently using
Unicode words, retain genuine positives and no-canonical negatives, exercise real
native planner/optimistic critic, then complete affected owners/static checks.
Retain successful report proof only with reviewed unchanged actual predicate
outcomes/plan-review hashes and unchanged downstream code; preserve its true
source identity. No redundant third heavy report run is required under those
explicit applicability conditions.
