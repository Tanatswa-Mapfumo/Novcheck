# Local-alpha implementation receipt, 16 November 2026

Authority: the approved private-browser design and Tasks2–4 plan, plus the explicit
[prerequisite scheduling override](private-alpha-gate-override-2026-11-16.md).
Dependency readiness remains incomplete. This is development verification, not formal
Phase8/Phase9/system acceptance.

The web composition now prepares actual native understanding once, preserves each
stage's original result and separate audit/finalization update, constructs immutable
target-specific Phase7 roles, and calls the real research/adaptive/evidence/Phase6/7/8
pipeline. All nine legacy component fields are supplied; unused legacy methods fail
closed. No production test-fixture continuation or adjudicator is supplied.

DeepSeek is shared only within a request; semantic runners/model adapters are scoped
independently. HTTP attempt reservations are fsynced before dispatch and survive lost
responses/restarts. Research is restricted to OpenAlex/Crossref and provider abstracts
or metadata. The existing native coverage and adjudication/report validators remain
authoritative. Report downloads require actual accepted-report export, clean worker
exit and safe owned output registration.

The shared JobStore race has two regression tests: a late failure cannot overwrite
terminal success, and restart recovery cannot race a completion past a stale read.
All transitions use a separate per-job OS lock. The Darwin worker has a real fixed
entry, requires the installed native guard, and runs behind READY/ACK, an independent
deadline, inherited admission ownership, sole-child reaping and persistent fencing.
Malformed/missing result data becomes an accounted failure. Linux production entry is
explicitly unavailable; the older Linux supervisor findings remain open.

Verification evidence is under `.novelty-harness/alpha-evidence/20261115/`:

- `prepared-red-01` → `prepared-green-01`: 7 intended failures → 7 passes, native
  supervisor exit0, 21 passing phases, cleanup confirmed.
- `composition-red-01` → `composition-green-02`: 3 intended failures → 3 passes,
  exit0, 9 passing phases, cleanup confirmed. The first green attempt exposed a test
  double missing the adapter observation contract; that double was corrected.
- `job-race-red-01` → `job-race-green-01`: 2 reproduced races → 2 passes, exit0,
  6 passing phases, cleanup confirmed.
- `live-worker-red-01` → `live-worker-green-01`: 7 failures → 7 passes, including
  the actual guarded production entry's no-network configuration failure.
- `entry-red-01` → `entry-green-01`: missing entry failures → 3 passes.
- `config-binding-red-01`: exact credential-source mismatch reproduced; included
  in the final complete affected owner below after its correction.
- `alpha-focused-green-01`: all 91 selected cases passed in 17.35 seconds; actual
  coordinator exit0, unchanged source identity. Complete owners: DeepSeek contracts;
  config; credential setup; jobs; prepared understanding; startup; native Mac guard,
  supervisor and worker; production composition; actual loopback HTTP/browser routes.
  The expected socket-block warning confirms the browser fixture denied a nonlocal
  address. Test coordinators remove live credentials and keep explicit socket/asyncio
  plugins, default Internet blocking and the `not network` marker policy.

Exact test commands and source identities are in each `job.json`, `source.json` or
`batch.json`, `pytest.jsonl`, log and supervision/coordinator receipt. The focused
mechanical coordinator is bounded to120 seconds; each child control retains its own
finite owner. It is not scientific report acceptance evidence.

Static checks run after the relevant source changes:

```sh
.venv/bin/ruff check src/novelty_harness/web tests/unit/web/test_jobs.py tests/unit/web/test_launch.py tests/unit/web/test_macos_live_worker.py tests/integration/test_private_alpha_assessment.py
.venv/bin/ruff format --check src/novelty_harness/web tests/unit/web/test_jobs.py tests/unit/web/test_launch.py tests/unit/web/test_macos_live_worker.py tests/integration/test_private_alpha_assessment.py
.venv/bin/pyright src/novelty_harness/web
```

Ruff lint passes; formatter applied its configured style; strict Pyright reports
0 errors, 0 warnings and 0 informations. Final source verification and independent
scoped implementation review are recorded separately before any live proof claim.

Requirements: approved alpha design Adapter/live execution, Operational bounds and
persistence, Browser/security, Verification/delivery; master §2 governing semantics,
§38 reporting, §44/FR-AUD-001 and §54/FR-OBS-002 trace integrity. No verdict/schema
change or new dependency was introduced. The explicit user scheduling decision is
documented; no new ADR was required. Deferred prerequisite owners and comprehensive
formal acceptance remain open, and recorded transport/composition tests do not prove
a successful live report.

## Independent implementation review and exact corrections

The fresh independent review of `6e8dfc0..41fe70d` returned CHANGES REQUIRED, with no
Critical and two Important findings. Full original disposition is preserved in
`.novelty-harness/alpha-evidence/20261115/independent-alpha-implementation-review.md`.

1. HTTP200 responses could reflect the credential through model metadata or valid
   content. The adapter now rejects reflected credentials before adopting envelope
   fields, checks decoded inner JSON too, and emits a clean operational failure.
   Four recorded cases cover malformed metadata, valid content, escaped content and
   field names. All four failed before the fix and pass after it.
2. RAM-only job ownership stranded prior jobs after restart/re-login. Submission now
   returns a separate random recovery proof; only its hash persists in a protected
   file outside run artifacts. The browser retains the proof in session storage and
   recovers ownership with authenticated POST plus CSRF. Proofs never enter URLs.
   The actual HTTP regression stops/recreates the local server, recovers status and
   download for the original browser, and denies an unrelated authenticated session
   and wrong proof.

The first recovery-test attempt had a fixture NameError, recorded as an error rather
than an intended RED. The fixture was corrected; the intended missing-recovery RED
was then observed against the exact reviewed server bytes in `browser-recovery-red-02`.
The in-progress fix was preserved separately and restored with its SHA256 verified.
`review-fix-green-01` has all five regression cases and15 phases PASS, actual exit0,
confirmed native cleanup. `alpha-focused-green-02` repeats every affected owner:
96/96 PASS in18.38 seconds, actual exit0, source unchanged. Ruff lint/format check
passes for all changed code/tests; strict Pyright over `providers/deepseek.py` and
`web/` reports0 errors,0 warnings,0 informations. This is still development evidence.

The review set aside Linux production, comprehensive scientific acceptance and the
pending real trial. Ruling: Linux is explicitly refused at production entry; its
known findings remain open. Comprehensive acceptance remains open under the current
user scheduling decision. Actual live capability will be assessed only by the trial;
recorded component tests do not prove it. No broader scope was discarded silently.

Final operational boundary correction: provider-call-budget denials were recorded but the native compiler could legitimately use deterministic prose fallback afterward. The web adapter now explicitly rejects delivery whenever the actual provider observations include DEEPSEEK_CALL_BUDGET, without changing native scientific/report semantics. Fault-injected native fallback regression model-denial-red-01 → model-denial-green-01 observed the missing boundary then passed; all97 complete affected cases pass at alpha-focused-green-03 in18.82s, actualexit0, sourceunchanged. Static commands/results persisted in alpha-static-final-code.json (allactualexits0).

Independent bounded closure of the two original Important findings atc5cec4c PASS: independent-alpha-important-closure.md SHA25681d155b65447851881e2615b420b7ce9708fcbe4fa84306f8b1ebdf9fa34904c. The reviewer reopened immutable Git code/test blobs, RED/GREEN and static receipts; subsequent budget/audit changes are explicitly outside that narrow closure.

The first actual trial job3a50195ee13f4e1e8cf7c81c3dd46465 at594ce96 stopped after one actual DeepSeek response (860 input/218 output tokens supplied), schema-validated normalize_idea but no accepted normalization. Actualchildexit1, elapsed4.400247958998079s, cleanuptrue, notimeout; no research and no report/download. Exact post-schema exception reason was not retained. This exposed insufficient failed-stage diagnostics: the web boundary now fsyncs credential-checked actual model results before native validation and retains safe stage/error-type/stack locations without exception messages or locals. A deterministic native GroundingError reproduces missing diagnostics RED→GREEN in fault-audit-red/green-01. All98 complete affected cases PASS atalpha-focused-green-04 in21.07s, actualexit0, sourceunchanged; Ruff lint/format check and strictwebPyright0diagnostics. Native validators unchanged.

Ruling: continue the same non-confidential idea trial after correcting this scoped diagnostic defect, retaining all failed jobs and subtracting every prior actual dispatch reservation from the original overall60. The continuation controller requires prior terminal status plus confirmed cleanup and no fence, refuses duplicate reservations, records job lineage, and reduces the protected worker model cap to the exact remaining allocation. This is no new idea or increased model allowance; the worst-case total remains60.

Trial continuation2 at5786085 (joba9e2afba2f65440595902548bf204e81) returned an invalid schema normalization; continuation3 (job131cdba1ad174247988cdf0fb85e26f6, configured supporteddeepseek-v4-pro) passed schema but failed exactnativeGroundingError. The preserved actual output paraphrased/inferredmaterial and used one attribution for wholearrays rather than numericitempaths. Threeactualmodelattempts total, everychildexit1 cleanuptrue, no acceptednormalization/research/report.

The DeepSeek transport now clarifies existing trusted extractive constraints only when the native trusted instructions already require verbatim attribution: character-for-character values/excerpts, no inference for absentmaterial, correct JSONarrays, per-item numericpaths. No output is repaired or coerced, no domainprompt/schema/validator changed, and material scientific requirements are unchanged. The exact transport-contract guidance RED was observed (extraction-prompt-red-01). Full99 affectedcasesPASS atalpha-focused-green-05, unchanged appsource; final test-only lineformat followed by complete providerownerPASS atprovider-final-green-01. Rufflint/formatcheck allPASS and strictDeepSeek+webPyright0diagnostics. Trialallocationremains60overall minus3=57. Model-listendpoint previouslyverified both allowedmodels; separateprotectedconfig/proserverstartup receipts retainmodelselection.

Continuation4 at865643b (job5505879def2342e5a9e5d4bfec03d879) passed actual normalization and sufficiency, then GroundingError rejected decomposition source_support containing request.json#/input_text instead of an excerpt. Six actual model attempts overall,54remain; cleanupconfirmed and no reportclaimed. The transport now clarifies verbatim support for all native trustedverbatim instructions, distinguishing literalinputtext from JSONpointers/filepaths/URLs. Per-item exactattribution guidance remains conditional on nativeattributionrequirements. Domainvalidators and nativeprompts remainunchanged. support-prompt-red-01 intendedRED observed, full100casesPASS19.02s atalpha-focused-green-06 unchangedsource; final runtime-identical stringliteral linesplit verified withcomplete24caseproviderowner atprovider-final-green-02. Ruff lint/formatcheckPASS and strictDeepSeek+webPyright0.

Continuation5 at83e9493 failed after three calls in decompose_a: Pydantic rejected extra rationale properties in combination candidates. The preserved actual output also contained ungrounded material; no value was coerced, and no stage/report accepted. Nine actual attempts total/51remaining across fivefailedjobs, allactualchildexit1 cleanuptrue.

The independently reviewed bounded recovery clarification now uses a WEB-ONLY AlphaSemanticRunner subclass. Native superclass performs and records each actual schema call, and the same public normalization/decomposition grounding validators precheck exactauthoritativeinput before nativecomponents validate again. Up to3totalattempts pertask; no validstage replay. All responses and append-only rejected-attempt records retain semantic/provider request and responsehashes. Feedback contains fixedapplicationtext and schema-owned pathsegments only; modelcontrolled extra-field names, rawmessages/ctx/locals never gaintrust. Prior rejectedJSON remains an ordinary untrustedcontextblock. Providerfailure/budget/deadline/cancellation terminal. No nativecore/domain/schema/promptversionchange. Explicitlyfits approvedTasks1–2 per independentalpha-recovery-design-review.md (SHA2561f01f3b7d944df4141bf97bb5ab98a8ced566c32c16d6755cc8154533d7d7e79).

Six intended missing-feature REDs observed at recovery-red-02; initial6GREEN at recovery-green-01, then complete12 recovery controls and all112affectedcasesPASS atalpha-recovery-full-green-01 in18.39s, actualexit0 sourceunchanged. Testscover schema andgroundingrejection→valid, all3attemptsretained, malicious extra-field untrusted, valid-first1call, terminalprovider/deadline/cancel/budget, everyretryactualwirecap, actualnativedecompositioninput. Diagnostic integration expectation now truthfully3retainedfailedattempts instead of1. Rufflint/format andstrictwebPyrightPASS0diagnostics. No newpaidcallsduringdevelopment.

Narrow independent recovery implementation review at9bc59dd returned Critical0/Important1: applying re-proposals to Phase7 changes the delivered request hash expected by its native adapter and nests its native recovery. Original report independentalpha-recovery-implementation-review.md SHA256173ffeaf0769901b6159b741f55836257042c767de104b2aa69084f43bdc2831. The fix confines AlphaSemanticRunner strictly to actual UnderstandingComponents preparation; every downstream research/evidence/adjudication/report runner is nativeSemanticRunner with original policies. Actualfactoryscope assertion failed at exact9bc inrecovery-scope-red-02, then all112affectedcasesPASS18.03s atalpha-recovery-full-green-03, actualexit0/sourceunchanged, lint/format/strict0. The first regression attempt referenced the report adapter’s wrong privateattribute and is recorded as an error, not intendedRED; the corrected native-template assertion yielded the genuine failure. Fixsource was backedup/restoredwithSHA256ffb4e370113cfa6f959cf4a2a473776a02c0b0cc33aa1acf31100ebd1b33a2d7. Ninepaidattempts stillused/51remain; no furtherpaidcallsduringthisfix.

Recovery factoryscope independently CLOSED at38446a7: independentalpha-recovery-scope-closure.md SHA2562eab38e854d6091b2981058e58e155dda28bfc9090e3976d934883fb7feb043d. A subsequent sameidea continuation atunchangedsource returned normalize/sufficiency successfully but exhausted3actualdecomposition proposals; the final native check rejected featureconcepts absent from support. Overall17actualmodelattempts remainpreserved/43of60left; everyfailedrun retainsactualexit/cleanup.

Nativefeedback now selects fixed categories/notes by exact known application-authored validation messages, including FEATURE_CONCEPT_NOT_IN_SUPPORT. Dynamic/unrecognized strings are never copied into trustedfeedback orjournals. Allfieldvalues/excerpts remainnative-validated; no proposal is rewritten. Recoveryjournalpolicy increments tov2 to distinguish the additional native_category field from preservedv1events. Modelconfiguration explicitlyusestemperature0 for structured proposals; native model/config/requestauditbindings record the actualconfiguration. Two intendedREDs observed at recovery-feedback-red-01, all113affectedcasesPASS18.30s atalpha-recovery-feedback-green-02; complete recovery+composition finalownersPASS after runtime-identical format andv2tag (alpha-recovery-v2-final-green). Rufflint/formatPASS andstrictweb+DeepSeekPyright0. The firstgreenattempt preceded the categorypatch due an atomicpatchcontext rejection and is accuratelyretained as112pass/1fail; nofalsegreenclaim.

Provider guidance consulted without useridea/secret egress: [DeepSeek JSONOutput](https://api-docs.deepseek.com/guides/json_mode/) describes possible blank content despite a completed response. The adapter retains strict rejection; no malformed response is coerced into a finding. No additionalmodelbudgetorproviderfallback was introduced.

Continuation8 atf4677e0 also exhausted3nativegrounding proposals (23overallactualattempts/37left). No invalidoutputaccepted. The provider now accepts an explicit allowlisted thinking-mode/effort configuration from trusted LLMCallConfig metadata; its default remainsdisabled and existing contracts unchanged. Only the actual UnderstandingComponents runner optsintoenabled/low, with the same8192max_tokens and actualrequest/overall60caps. Downstreamnativeconfiguration/recovery remainsunchanged. Native model/config/request hashes bind the explicit metadata. Provider-internal reasoning text is not returned or persisted; finalJSONstillvalidatesunchanged. This is bounded modelconfiguration tuning, not newnative semantics or a stronger conclusion. Official [ThinkingMode](https://api-docs.deepseek.com/guides/thinking_mode/) and [ChatCompletionsAPI](https://api-docs.deepseek.com/api/create-chat-completion/) parameter guidance was verified16November2026.

Exactthinking-mode RED atthinking-red-01; complete114affectedcasesPASS18.13s atalpha-thinking-full-green-01, actualexit0/sourceunchanged. Testchecks explicitenabled/low, unchanged8192bound, notools, finalJSONonly and no providerreasoningtext in returned artifacts; prior defaultdisabled case retained. Rufflint/formatcheckPASS andstrictDeepSeek+webPyright0. No paidcallsduringthisdevelopmentchange. Sameidea continuation mayuseonlyremaining37.

Thinking-mode continuation9 at006f45a passed native normalization, sufficiency anddecompositionA after actual boundedre-proposals. DecompositionB failed a native danglingfeature relationship (7actualcallsinrun,30overall/30remaining); this was terminal underthedeclared rule and all artifacts/actualcleanup retained. Independent narrowdesign review c45264dcd43aafbaa78b113b859cd25f0b7c336e271590e79781dae0a079b75b confirms two clarifications fitapprovedTasks1–2 withoutnewuserdecision.

Recoverypolicyv3 recognizes ONLY the seven exactapplication-owned validate_graph messages, ONLY around the publicnative validate_decomposition call, through a web-owned typed rejection. Same shared3totalattemptcounter; no broadValueErrorretry, provider/deadline/budget/cancelhandlingunchanged; nativefinalchecksunchanged and no IDs/edgesrewritten. UnknownnativeValueError regression remainsoneattempt/terminal. A server-only max_report_calls setting0..12 default12 is forwarded to existingReportGenerationLimits. Forremainingtrial set0: actualnative frozenfindings/completeQ1–Q9/citations/IR/acceptedreport/reload/all3exports remainmandatory, using existingdeterministicreportfallback. RealReportPorts remainconstructed; no model-prose budget consumed. An errorprefreeze/budget/deadline stillenablesnodownloads.

ThreeintendedREDs plusonealreadypassingunknown-errorcontrol atgraph-budget-red-01; complete117affectedcasesPASS19.97s atalpha-graph-budget-full-green-01, actualexit0/sourceunchanged. Rufflint/formatcheckPASS, strictDeepSeek+webPyright0. No core/domain/scientificcontractchange. Noadditionalpaidcallsduringdevelopment. Sameidea remainingallowance30, not a reset.

Namedgraph/reportallocation independentlyPASS at5ae782f, reviewSHA2563c327ccf4619c4d375f5defe286502902806bdd59ae7f1726263b396afa758dd. Subsequentrunada3ddad4e2e4c23b39c51aad6f0613c failedafter2calls on native duplicate sufficiency attribution;32overallactualcalls/28left. Nativepublicapply_sufficiency_ceiling raises this exactpureformatconstraint beforeitsceilinglogic. Narrowdesignreview c2343019fe586a4650d0b2a0a2373c75a45e9ab4df1d5af66dfb6873f506bf36 confirms prep-only validationprecheckfits approvedscope: exacttask/model/CIR, discardprovisionalceiling, actualnative component laterrecomputeswithitsrealNormalizationResult. Onlyexactduplicateerrorisrecoverablewithsame3attempts/fixedfeedback. Validlowresolutionreturnsunchangedfirsttime. Wrongpromptversions/strategies remainterminalbeforeotherprechecks, includingcombinedwrongversion+duplicatecase. Policyv4distinguishesdeclaredconstraint.

OneintendedRED+twoalreadyGREENcontrols atsufficiency-recovery-red-01 →complete120affectedcasesPASS19.30s atalpha-sufficiency-full-green-01, actualexit0/sourceunchanged; Rufflint/format andstrictDeepSeek+webPyright0. No nativeceilings/validators/permissionchange, no acceptedlowresultretried. Sameidea nextallocationonly28remaining, no optionalmodelprosecalls.

Sufficiencyformatrecovery independentlyPASS at40c9d03, reviewSHA256638ccde1155784ccd62948e23446315c14d700537df9ffb7fe26ffee0750b391. Currentthinkingrunfe33c66db56d451fb60f0441259f5e43 passed normalization, recoveredduplicateattribution, passedA, and returned a finalB proposal with validcontent/graph but strategy=INDEPENDENCE_FOCUSED; the unchanged nativeB strategy guard rejectedit. Sevenactualcallsinrun/39overall/21remaining. No wrongtagwasrewrittenoraccepted.

Preparation now supplies the exactnative A/B strategyandpromptversion identity explicitly as trustedprotocoldata onEVERYproposal, includingafterrecoveryfeedback. Values comeonlyfromownednativeconstants/taskdispatch; no scientificconclusion is specified, and wrongtagresponses remainterminalnativefailures. Recoverypolicyv5trace distinguishes thisclarification. OneexpectedmissingidentityRED+onealready-greenwrongtagterminalcontrol atprotocol-identity-red-01 →complete122affectedcasesPASS19.26s atalpha-protocol-full-green-01, actualexit0/sourceunchanged. Rufflint/format andstrictDeepSeek+webPyright0. No extraattempts, acceptedstagesreplay, domain/schema/validatorchangeoroutputcoercion. Nativefull9-questiondeterministicreportprofile0retainedtoreserve remaining21callsforscience.

Continuation12 fbdd8246b36848dca5ca5dce247b1988 at16b6076 stopped on a truncateddecomposition response with actualsuppliedoutputtokens8192, correctlyprovider-invalid;42actualattemptsoverall/18remaining. The transport now requests compactJSONwithoutindentation/commentary and permitsomittingonlyunknown/defaultoptionalkeys, explicitlyretainingeverymaterialcontribution/relationshipandallrequiredcontent; same8192cap. The preparation adapter now provides ALLexistingownednativegrounding/graph/attributionconstraints upfront (the same fixednotesusedforrecovery), soamodel neednot discovereachconstraintthroughpaidfailures. No nativeconstraintchanged, rawoutputrewrittenoracceptedstage retried; protocolv6 versions the caller clarification.

CompactJSON intendedREDcompact-json-red-01 →all123PASS atalpha-compact-full-green-01. Firstproposalcontract intendedREDinitial-contract-red-01 →complete124affectedcasesPASS19.48s atalpha-initial-contract-full-green-01, actualexit0/sourceunchanged; Rufflint/formatandstrictDeepSeek+webPyright0. Earliernativepublicconstraints shouldhavebeen madeexplicitbeforeliveusage; thoseavoidablereproposalcyclesare retained honestly. Sameideatrial still60overallcap, nextworker atmost18.


## Final critic correction and live-proof budget boundary

The first magnet/paper trial (`253f0024b822475fb4f67cf0f299a250`, source
`eeecb72`) returned six model responses and then failed native reconciliation:
paraphrased material statements, an invented support excerpt and five non-null
structural judgments lacking support. All fourteen failed jobs have actual exit1,
confirmed cleanup and preserved original artifacts. Actual durable dispatch
reservations total51, leaving9 of the approved overall60. No billing cost is inferred.
The prior thirteen plant-pot jobs remain failed; the simpler proof case was selected
under the user's delegated non-confidential idea choice, never relabelled a success.
Reconciliation receipt: `.novelty-harness/alpha-evidence/20261115/live-proof-reconciled-51.json`.

An independent diagnostic/design/plan disposition is READY for the bounded critic
correction, but live-proof budget readiness is BLOCKED: even a conservative fresh
nonempty-assessment minimum is10 mandatory calls before additional evidence work,
judging or repairs. Review SHA256
`0e6e10c6cb730e21a15bdea8c9776d8a0e341c08ff7c1e950da407182ee49bbf`,
`independentalpha-final-live-diagnostic-review.md` in the same evidence directory.
No further model request was launched. The protected local profile was reduced to9
remaining calls with a protected0600 backup; optional native report prose remains0.
A new bounded live assessment requires explicit additional usage approval. The
original allowance is not silently reset, and the prerequisite bypass is not usage
approval or permission to bypass scientific validators.

`web/semantic.py` policyv7 adds fixed application-owned critic validation guidance on
the first/every proposal and invokes full public native `validate_criticism` using
exactly one original CIR and each original decomposition. Native prompt-version
mismatch stays terminal first. Only12 exact owned critic ValueErrors, the existing
known graph errors and native GroundingError select bounded re-proposals; unknown
exceptions stay terminal. The same three-attempt invocation counter, global dispatch
cap, native schema audit, exact request/response joins and untrusted rejected JSON
remain. The actual native critic validates again and alone produces reconciliation;
valid unknown tests and unresolved/low ceilings return unchanged. No native validator,
schema, prompt version, domain core, later semantic runner or accepted-stage policy
was changed. Code SHA256 after formatting:
`18289a75ccdd3d9657fb43d308889d7bb1cf16391e5da2b7e2f06187b1d043a7`.

Requirements: approved alpha Tasks1–2 recovery/native composition and Task4 honest
proof/handoff; master§§10–12, FR-MCU-006, §44/FR-AUD-001 and §54/FR-OBS-002.
Changed implementation: `src/novelty_harness/web/semantic.py`;
new regression owner: `tests/unit/web/test_critic_recovery.py`.
The nine cases cover invalid material/support/non-null judgment/reference regeneration,
original-context and audit joins, injected text remaining untrusted, unchanged native
unresolved ceiling, wrong version terminal before grounding, unknown failure terminal,
three-actual-proposal cap and first-request native contract.

Observed RED: `critic-recovery-red-01` seven failures/two existing controls pass.
The first reference fixture accidentally used an ID rejected at schema level; it was
corrected to schema-valid `mcu_undeclared_output` and the intended native
`invalid resolution output reference` RED re-proved against exact `eeecb72` in
`critic-resolution-red-02`. The implementation was preserved and restored by SHA256;
no existing work discarded. `critic-recovery-green-01` honestly retains eight passes
and that one fixture assertion failure. Corrected complete owner:
`critic-recovery-green-02`, nine passes, actualexit0/sourceunchanged.

Final complete affected development command:

```sh
.venv/bin/python -B .novelty-harness/alpha-evidence/20261115/alpha-mechanical-check.py \
  .novelty-harness/alpha-evidence/20261115/critic-full-green-02 \
  tests/contract/test_deepseek_provider.py \
  tests/unit/web/test_config.py tests/unit/web/test_credentials.py \
  tests/unit/web/test_jobs.py tests/unit/web/test_assessment_wiring.py \
  tests/unit/web/test_launch.py tests/unit/web/test_macos_guard.py \
  tests/unit/web/test_macos_supervision.py tests/unit/web/test_macos_live_worker.py \
  tests/unit/web/test_semantic_recovery.py tests/unit/web/test_critic_recovery.py \
  tests/integration/test_private_alpha_assessment.py \
  tests/integration/test_private_alpha_browser.py
```

Result133passed/one expected Internet-block warning in17.77seconds, actualexit0,
sourceunchanged, coordinator18.289seconds. Explicit offline plugins/default Internet
block and credential-scrubbed environment retained. The first complete run
`critic-full-green-01` used the outer filesystem/network sandbox and is preserved as
16failed/109passed/8errors: localhost `bind` and native sandbox initialization were
actually denied with EPERM. No product change was made for that environment failure;
the exact complete set reran once with required local execution permissions and passed.
Native test children retain their own qualified supervision. This tiny boundary suite
is development verification, not the deferred scientific/native acceptance campaign.

`critic-static-final.json` preserves exact commands and actualexit0 for Ruff check,
Ruff format --check (28files), configured strict Pyright on DeepSeek plus web
(0errors/warnings/info), and `node --check src/novelty_harness/web/static/app.js`.
No dependencies changed; AWS untouched. Full `uv run python scripts/verify.py`, clean
detached scientific acceptance and remaining native prerequisite gates were not run
and remain OPEN. The source-bound native live report/export proof remains INCOMPLETE;
no verdict, cited report or usable-live-release claim is inferred from offline tests.

Independent critic implementation review PASS, Critical0/Important0, source SHA18289a75..., nine targeted cases plus complete133/399-phase corrected run/static reconciled. Artifact `independentalpha-critic-implementation-review.md`, SHA256 `0786b59938a65eb516ebc089b18d0ba8058f63c36fd38fb0631760ed2e705960`. No further paid authority; nine-call live-proof blocker remains.
