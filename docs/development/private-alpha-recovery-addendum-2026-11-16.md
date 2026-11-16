# Bounded alpha model recovery — proposed implementation clarification

The approved design/Task1 says native SemanticRunner validates/recoveries; Task2 counts all preparation/recovery/model-role calls under60. Actual SemanticRunner schema checks abort on first invalid schema; native Phase2 grounding checks run after the schema return. Actual trial has9 attempts across preserved failed runs and51 remain. Last actual output violated both nested extra-property schema and strict native grounding. Prompt-only tuning did not make the run reliable. No invalid output may be accepted or repaired deterministically.

Propose a WEB-ONLY subclass of SemanticRunner, leaving core/domain/native prompt versions/schema/validators unchanged. It calls the native superclass for each actual attempt, preserving every audit. For normalize/decompose it additionally calls the same public native extractive/decomposition validators before returning the model result to the actual native component (which validates again). Retry only rejected structured proposals/schema errors/GroundingError, at most3 total attempts per task; transport/provider failures, globalbudget, deadline and cancellations remain terminal. No semantic stage is replayed after a valid result; prepare-once stage values and separate updates still flow once to the native application.

Each rejected response is already fsynced credential-checked in model-results.jsonl. Append recovery-attempts.jsonl with task, attempt, safe native validation category and schema error paths/types (no exception prose/locals/secrets). Pass actual rejected JSON only as an untrusted ContextBlock; append trusted validation feedback derived from native validators and an explicit alpha-recovery-v1 policy tag. Do not alter/coerce the response. The next actual provider request must independently satisfy the unchanged native model and grounding checks. Exhaustion raises the real failure, no report or verdict. Actual SemanticRunner audits count every schema invocation; a schema-validated but grounding-rejected response retains its truthful schema audit and a separate explicit grounding rejection event, with no event rewritten.

Global actualwire journal and provider cap remain authoritative. All role runners fresh, same request provider shared; requestbudget includes everyretry. Original paidmodelallowance60overall with9reserved leaves51. A newcontinuation can only occur after actualcleanup and sourcecheck; originalfailedruns neveroverwritten. No automaticnewidea/silentproviderfallback. No deterministic gate bypass or forcedconclusion.

Test-first: invalidschema then validnativeproposal ->2actualcalls/INVALID+VALIDATEDaudits; schema-validbadgrounding then valid ->2actualcalls plusnativegroundingrejectionretained; repeatedinvalid max3 ->explicitfailure/3audits; providerfailure ->1call, no retry; originaluntrustedinstruction staysuntrusted; wirebudgetallcalls. Completeweb/provider/composition affectedowners plusRuff/format/strict; no nativecampaignrestart/formalclaim. Design/plan authority question: Is this a bounded adapter/recovery clarification under already approved Tasks1–2, or materialnewPhase2behavior requiring an explicit new userdecision? Return a narrow independent disposition before implementation. This file does not itself approve work.

Independent design/plan disposition: FITS approved Tasks1–2; READY with binding trust/audit/limit precisions, implemented and tested. Review: .novelty-harness/alpha-evidence/20261115/independentalpha-recovery-design-review.md, SHA2561f01f3b7d944df4141bf97bb5ab98a8ced566c32c16d6755cc8154533d7d7e79. No new user decision required per independent scope review.

Implementation-review correction: recovery is confined to Phase2 understanding preparation only. Research/Phase6/Phase7/Phase8 use the unchanged native SemanticRunner and their existing recovery/audit binding policies. The initial whole-factory wrapper failed Phase7’s delivered-request hash contract; no core hash check was weakened.


Final critic extension (policyv7): independent diagnostic/design/test-plan READY at
`independentalpha-final-live-diagnostic-review.md`, SHA256
`0e6e10c6cb730e21a15bdea8c9776d8a0e341c08ff7c1e950da407182ee49bbf`.
The preparation-only wrapper uses the full unchanged public native
`validate_criticism` against the original CIR and both original decompositions.
Wrong prompt version remains terminal first; only12 exact owned critic ValueErrors
and previously declared native graph/grounding rejections can cause re-proposal.
Every non-null structural judgment requires literal original support; unresolved/null
judgments and native low ceilings stay valid unchanged. Native owner repeats validation,
all actual audit identities/rejections remain, same3counter/globalcap. Nine new
controls pass; complete133affected development cases and static checks pass. No
additional model calls:51/60actual reservations used,9left, below a fresh full-proof
minimum10. Extra usage needs explicit approval; native report proof is incomplete.
