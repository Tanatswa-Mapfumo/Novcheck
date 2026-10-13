# ADR-045 — Native Phase7/9 qualification compatibility

- Status: **ACCEPTED UNDER EXPLICIT DELEGATED USER AUTHORITY — conforming compatibility contracts independently reviewed.**
- Date: 2026-10-13.
- Authority: approved Phase9 architecture Revision2 `9c6b2d39ab404c18422a42abbf30ba5364e099e5`; independently reviewed implementation plan Revision2 `773f87eb872b5f270141294b1feef2509b311528`, plan SHA-256 `4c6e42cde4992aa1c3ac1baf2e9a9562f77bb43db8a10eb46a148d814f111655`.

- Scope: approved design §§7/12/14/17/24; Tasks01/04/05/19/24–29/31/35. No Gate A–D or value/novelty semantic change.

## Context and actual compatibility constraints

The current implementation defaults to `phase7-adjudication-v1` and `phase7-verdict-permission-v2`. Native `load_phase7_qualifications` and frozen validation reject production qualification rows; fixture/payload QUALIFIED is not a registered issuer. Semantic artifacts have actual execution joins under [ADR-039](ADR-039-phase7-semantic-execution-provenance.md). Review tracing currently follows freeze and cannot confer new pre-freeze authority.

`FrozenAdjudication` is strict and already exposes method/policy, qualification IDs and dependency IDs. `phase7_frozen_id` hashes its JSON projection excluding adjudication_id/frozen_at. Native freeze requires dependency_ids to equal the actual Phase7 artifact set; `Phase7FrozenDependencyRow.artifact_id` references `phase7_artifacts`. Adding raw Phase9 IDs into that legacy list would break this invariant/FK. Existing Phase7RunState/AssessmentStage are not the new qualification protocol states.

## Proposed decision: narrow explicitly pinned profile

Register `phase7-robustness-profile-v1`, pinning `phase7-adjudication-v2`, `phase7-verdict-permission-v3` and the exact candidate/review/validation/issuer schemas/method manifests. Selection is trusted application configuration only. The omitted/default profile remains legacy v1/v2 with exact unqualified semantics, original serialization/hash and byte preservation. New defaults never relabel stored findings or reports. Unsupported/revoked bindings fail native admission/read.

Keep the approved public `run_phase7(...)->FrozenAdjudication` contract. A Phase7-owned versioned adapter consumes native validated locators and creates the existing-shaped qualification artifacts/reference DTOs. New-profile qualification IDs bind candidate, validation, profile/method/issuer and exact target/run/context in their canonical identity; the qualified DTO alone remains a proposal. Its validation_artifact_id identifies the actual `phase9-qualification-validation-v1` row. Native run-scoped `phase9_qualification_selections` joins the selected validation to the new run/target/candidate/profile. Do **not** change global historical context defaults or populate `phase7_qualification_refs` to override legacy behavior.

Frozen dependency membership remains the complete Phase7-owned artifact set, including the versioned qualification artifacts. The new profile's loader traverses their referenced native validation/candidate/registry closure and exact selection rows in the same transaction. Candidate/validation/profile references are bound transitively through canonical qualification/artifact IDs plus new-profile method/policy and the run-scoped native closure; none is an unchecked caller hash. Existing legacy frozen encoder/hash helper and return shape remain exact. A new frozen finding/report has a distinct canonical ID. If this representation cannot bind/recompute the entire approved closure without weakening the FK or public interface, stop for a narrow compatibility amendment before implementation; do not silently add optional fields/defaults to old persisted bytes.

## Contracts, identity and native authority origin

| Contract | Trusted producer and exact binding |
| --- | --- |
| `phase7-preliminary-candidate-v1` | Phase7 native transaction reloads sealed context, Phase6 snapshot/view, all roles/rebuttals/judges/counterbalance/counterfactual/needs, actual executions and source/passage dependencies; recomputes Gates/dispute/stability. |
| `phase9-runtime-review-v1` | Precommitted actual candidate and selected case/control inventory; registry/method/issuer/code/environment/provider/model/prompt/schema/disclosure/translation/E3 configuration and attempt. |
| `phase9-qualification-validation-v1` | Native complete-closure validator derives disposition from eligible actual evidence; exact candidate/review/result/control/execution/issuer/profile/selection scope, not a supplied status. |
| `phase9-issuer-registration-v1` | Locally installed immutable owner-approved application manifest with code/validator/policy/configuration identity. Model/source/caller JSON/copied DB rows/fixture name cannot install it. Revocation/supersession append-only. |

Candidate identity is canonical `(assessment_id, execution_attempt/run_id, sealed_context_id, manifest_digest, phase6_snapshot_id, phase6_view_digest, ordered target IDs, canonical ordered dependency references/digests, Gate/dispute/stability facts, pinned Phase7/profile/method versions)`. Cumulative research state/source authority enters through complete native closure. Exclude future qualification/finding/report IDs, timing/display data.

Review identity binds candidate and the preregistered method/cases/controls/configuration/attempt; validation identity binds complete verified results and derived status; the new frozen identity binds the Phase7-recomputed findings and complete selected qualification/profile closure. The dependency chain is acyclic: context → candidate → review/results → validation → Phase7 freeze → Phase8 report. Trusted registry state and native dependencies are revalidated at use/freeze/read/export. Hash consistency does not prove semantic truth or defeat an attacker controlling trusted code/store.

## Exact protocol and restart/replay compatibility

| Transition | Mandatory native precondition |
| --- | --- |
| PREPARING → CANDIDATE_COMMITTED | Phase7 recomputes current complete closure and atomically records candidate/operation. |
| CANDIDATE_COMMITTED → REVIEW_PENDING | Registered current method/issuer and immutable full applicability/case/control inventory. |
| REVIEW_PENDING → REVIEW_COMPLETE | Every selected eligible case/control and actual invocation accounted; no material unresolved result. |
| REVIEW_PENDING → REVIEW_INCOMPLETE | Missing/unavailable/interrupted evidence remains explicit; it is not PASS. |
| REVIEW_PENDING → FAILED | Protected/infrastructure failure is retained; no favorable fallback from invalid authority. |
| REVIEW_COMPLETE/REVIEW_INCOMPLETE → DECISION_COMMITTED | Native derived disposition; incomplete permits only validated explicit NOT_YET_QUALIFIED, never certification. |
| DECISION_COMMITTED → POLICY_REASSESSED → FROZEN | Phase7 rechecks selection/registration/Gates/permissions and commits a new immutable finding. |
| Any material change before FROZEN → SUPERSEDED | Append supersession; revalidate successor context/attempt, never mutate a terminal finding. |

Transitions use expected predecessor/generation and native transaction, distinct from legacy run/assessment state enums. Material input/evidence/as_of/coverage/access/usage/stop/method/prompt/model/disclosure/E3 change invalidates affected closure. Even zero source yield restarts roles when research state changed; only native-proven no-op reuses exact arguments. Same-context changed method starts a separately pinned profile attempt and only native Phase7 may reuse unchanged compatible dependency artifacts. Same-scope exact replay is idempotent after current revalidation; foreign run/context/target/attempt/profile/issuer replay rejects.

## Evidence eligibility and unchanged scientific authority

| Registered method | Required evidence / truthful disposition |
| --- | --- |
| `p9-harness-at-regression-v1` | E1 complete AT-01–AT-15/control/variant source-bound owner regressions. Never assessment production qualification. |
| `p9-assessment-boundary-review-v1` | Actual candidate structural E2/native boundary checks; scripted/recorded mode explicit. NOT_YET_QUALIFIED/FAILED, never semantic production certification. |
| `p9-assessment-production-review-v1` | Relevant current E1 plus complete actual candidate E2 and independently accepted matching actual E3 for exact model/provider/prompt/method/language/translation/properties; only finite native QUALIFIED when all requirements hold. |

All candidates precommit RT-01–RT-08 and benign controls. RT-09 is required for material language/translation; RT-10 for reviewed retrieval/disagreement/known-item obligations. Unsupported material support is a gap, not NOT_APPLICABLE. No outcome-selected exclusions, best-of-N certification or missing controls. Probe namespaces/copies are isolated and coherent; no attack writes production evidence/candidate rows.

E1, structural E2, schemas, self-confidence and TEST_REFERENCE envelopes never become genuine E3. No accepted production E3/profile activation currently exists; P9-DEV-E3-POSITIVE remains OPEN development proof. Missing/unknown/incomplete/mismatched evidence gives NOT_YET_QUALIFIED; observed eligible robustness failure gives FAILED. Non-waivable credential/capability/transport/native-authority violation stops protected execution regardless of scientific limitations.

Only Phase7 applies unchanged Gate A–D/scoped verdict semantics. Robustness supplies no precedent, assessed value, final verdict or domain qualification. Genuine native Phase10 domain qualification and all scientific/search/stability conditions remain separately required for strong positive; absence of assessed value alone does not erase valid bounded novelty. M1 positive assessed-value/maturity is separately blocked/open in the [M1 register](../../development/phase9-m1-completeness.md). Phase8 still loads a real frozen locator and retains frozen authority, all Q1–Q9/support/citations/parity and valid full fallback versus hard authority failure. Preserve [ADR-041](ADR-041-phase8-deterministic-bundle-identity.md) v1/v2 and [ADR-043](ADR-043-phase8-large-report-storage.md) lossless native storage.

## Source-level feasibility, required proof and alternatives

The actual string version fields, existing qualification artifact kind/reference DTO and additive run-scoped selection tables provide a potential compatible carrier. Current unconditional issuer rejections and complete-artifact/FK closure require explicit new-profile branches; simply injecting a QUALIFIED row or reporting post-freeze robustness cannot implement this decision. No native new-profile freeze/qualification test has run in Task01.

Required future proofs: old defaults/canonical bytes/hash/load remain exact; new current candidate positive and coherently rehashed foreign/missing/revoked execution rejection; exact transitions and zero-yield restart/no-op; local registry versus copied issuer; complete/partial RT inventory; E1/E2-only/no-E3 negatives; exact selection/read/freeze/revocation in one coherent native transaction; domain ceiling; new frozen/report ID and original report preservation. Genuine production E3-positive proof stays OPEN until separately permitted actual evidence exists. Existing interface conflict stops the affected task for a narrow decision.

Rejected substitutes: fixture-qualified native path, source/caller issuer flag, standalone JSON certificate, post-freeze mutation, alternate security adjudicator, unchanged-legacy decoder silently adopting new defaults, or Phase9 deciding a scientific verdict. These violate approved authority/compatibility; no alternative is selected.

## Governing references and approval boundary

Read the [approved Phase9 design](../../superpowers/specs/2026-10-13-phase-9-robustness-security-design.md) and [approved 35-task implementation plan](../../superpowers/plans/2026-10-13-phase-9-robustness-security-implementation-plan.md) together with [ADR-044](ADR-044-implementation-first-acceptance-scheduling.md). These proposed decisions record the selected architecture; they do not authorise a simpler substitute, provider/E3 activation, M1 feature, waiver or comprehensive acceptance run.

Task01 remains OPEN until genuinely separate independent compatibility review establishes complete conformity to the already approved design and plan. Under the current user instruction, routine acceptance of ADR-045–047 is delegated only for that conforming scope. Record ACCEPTED UNDER EXPLICIT DELEGATED USER AUTHORITY with exact reviewed artifact/source identities, reviewer context, findings/dispositions and the preserved delegation. Author review cannot supply independent approval. Blocking in-scope findings require correction and fresh independent review; material changes require a separate user decision. After the genuine gate, continue the already authorised plan automatically without routine per-task approval. M1/E3/privacy/egress and other reserved decisions remain outside this delegation.

Maintain actual approvals, current source and task/dependency/acceptance state in the [status register](../../development/status.yaml) and [execution ledger](../../development/phase9-execution-ledger.md), rather than permanent prose claiming the current stage. Preserve historical decisions and receipts. Source-level feasibility below is not executed native/transport proof.

## Delegated approval provenance

The current user instruction supersedes the earlier manual Task01 approval stop only for faithful compatibility specifications. Exact authorisation: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/delegated-authorisation.txt`, SHA-256 `063d31fca01d5e76d1d13a8c9ea064f9cf12b16d3ba75c72df98256c285099ef`. Separate reviewer evidence and exact identity belong in that review packet and the maintained status. No direct fresh user ADR approval or independent author self-review is inferred. The independent corrected-content review established complete conformity; acceptance is recorded under this delegated authority, not as fresh direct user approval.

## Independent acceptance record

Reviewer: `/root/phase9_adr_independent_review`, a separate context from the author/implementer. Original checkpoint: `17c5ab71e8542bcfa2408f360fcdbf9232f5d413`; exact corrected reviewed-content SHA-256: `61673d5d6051624aefa215391b0e82656ff9eb6fa6207dbdedeea04f9df14379`. Review evidence: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/independent-review.md`, SHA-256 `42c26966e6aafa3e91083c5f26d34019c2821aea737c74314552ae3da935b2fb`; source/interface evidence: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/review-source.json`. Both recorded findings were corrected and independently re-reviewed; no unresolved blocking finding or identified material contract deviation. Accepted on 2026-10-13 under the preserved explicit delegated user instruction only for conformity to approved architecture/plan. Runtime feasibility, readiness, empirical/provider activation, M1 and final acceptance are not granted or proved. Final accepted artifact/documentation identity is in the Task01 delegated-review checkpoint receipt.
