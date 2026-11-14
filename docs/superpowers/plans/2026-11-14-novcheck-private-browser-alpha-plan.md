# Novcheck Private Browser Alpha Implementation Plan
> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task; independent scoped reviewers remain separate under ADR044. Steps use checkbox syntax.

**Goal:** A private browser submits a real idea and downloads a native, cited Novcheck report using DeepSeek.
**Architecture:** New loopback-only web package and a DeepSeek LLMProvider adapter wrap the existing production assessment pipeline. Fresh per-request components and a single supervised worker preserve native authority; no changes to existing verdict, persistence or report contracts.
**Tech Stack:** Existing Python3.12+, httpx, Pydantic, SQLite; standard-library HTTP server and static HTML/CSS/JS; no new dependencies.
**Spec:** ../specs/2026-11-14-novcheck-private-browser-alpha-design.md
## Global constraints
- Preserve all scientific/security/provenance and native authority assertions; no test fixtures in production.
- ADR042 unrestricted memory, finite existing test timeouts, sequential heavy jobs and offline explicit-plugin test policy.
- Preserve dirty AWS worktrees; new branch/worktree from exact committed a3d87b4 only.
- No automatic public exposure, no secrets in browser/logs/source and no schema changes.
- Technical design and implementation plan need independent review and user approval before implementation under ADR044.
## Review Focus
- Oversized/empty/Unicode/malformed idea and date input: explicit safe validation and preserved original text.
- Provider error, empty/truncated JSON, key reflection, missing usage: operational error/redacted output/no fabricated facts.
- Cross-origin request, guessed job ID, encoded path traversal and script-bearing report text: reject/escape, no file or credential disclosure.
- Concurrent submissions, disconnect/restart and deadline: one actual worker, durable honest status and verified cleanup.
- Missing research/content/semantic support: native coverage/permission ceilings, no synthetic successful assessment.
---
### Task1: Isolated DeepSeek adapter and release configuration
Files: create src/novelty_harness/providers/deepseek.py; create src/novelty_harness/web/{__init__,config}.py; tests/contract/test_deepseek_provider.py; tests/unit/web/test_config.py.
Consumes: ports.llm.LLMProvider.generate_structured(task, schema, context, config)->StructuredResult; existing httpx and ProviderCallMetadata.
Produces: DeepSeekProvider(client:httpx.AsyncClient, api_key:str, model:str="deepseek-flash"); AlphaSettings loaded explicitly from server environment (DEEPSEEK_API_KEY and separate NOVCHECK_ALPHA_PASSWORD), preserving existing HarnessSettings fields.
- [ ] Write and run intended REDs for exact endpoint/auth placement, trusted/untrusted context separation, object JSON, real canonical request identity, timestamps, provider name/model, usage when supplied, and missing-key startup. Exercise the existing tests.contract.provider_contracts.assert_llm_provider_contract against the recorded DeepSeek transport, without live network.
- [ ] Add malformed/empty/truncated/tool/refusal/timeout/401/429/500/error-secret-reflection cases; all fail operationally and expose only safe error codes.
- [ ] Implement with JSON mode plus explicit schema text; no model tools, no regex JSON repair, no browser API key and no hidden retries beyond declared native recovery.
- [ ] Run complete new contract/config owners with explicit socket/asyncio plugins, Ruff/format/strict Pyright. Preserve exact commands/receipts; commit isolated deliverable.
## Required dependency gate before Task2 consumer implementation
This gate is development readiness only under ADR044 §4; it does not require formal full-repository acceptance. Task1 and the standalone authenticated job/UI boundaries may proceed independently; no native consumer code is written until this gate is ready.
- [ ] At exact isolated source, create docs/development/private-alpha-readiness.json with actual collected fully parameterized nodes and byte/mode/import/lockfile/environment bindings. An independent reviewer must approve the finite manifest BEFORE its execution and identify the consumed contracts below.
- [ ] Include COMPLETE owners: tests/unit/reporting/test_contracts.py, tests/unit/reporting/test_bundle.py, tests/unit/reporting/test_citations.py, tests/unit/reporting/test_ir.py, tests/unit/reporting/test_rendering.py, tests/unit/evidence/graph/test_report_store.py, tests/unit/evidence/graph/test_report_segment_authority.py, tests/integration/test_phase8_compiler.py, tests/integration/test_phase8_slice.py, tests/adversarial/test_phase8_authority_semantics.py, tests/golden/test_phase8_reports.py, tests/unit/test_phase8_architecture_guards.py, tests/unit/test_phase7_architecture_guards.py.
- [ ] Include complete upstream owners tests/unit/evidence/graph/test_phase7_store.py and tests/unit/adjudication/test_policy.py; retain original selector/parameter universes. Native positive/negative coverage includes actual real slice + summary preservation, accepted-report authoritative load/export/retry, source/context transplants, rollback/corrupt segmented storage, Q1–Q9/full IR/citations/format parity, no strengthened compact summary, no upstream mutation and stored-v1/v2/segmented compatibility.
- [ ] Run sequential source-bound commands under existing finite supervision/timeout and offline/explicit-plugin/socket policy. Record every phase, subtest, actual exit, cleanup and source identity. No memory caps. Existing receipts retain original identities and may inform the manifest but are not relabeled as fresh passes.
- [ ] Record the feature-specific scope READY only after complete required evidence and independent bounded readiness review. Genuine failures block their consumers; no caller-generated authority, skipped assertion or prior partial run can satisfy this gate. If this threatens today's delivery, report the concrete cost/blocker rather than silently narrowing required coverage.
- [ ] Final relevant source changes still require complete affected-owner verification separately; this prerequisite does not confer final release or formal acceptance.

### Task2: Production live pipeline composition
Files: create src/novelty_harness/web/assessment.py; tests/unit/web/test_assessment_wiring.py; tests/integration/test_private_alpha_assessment.py.
Consumes: UnderstandingComponents, SemanticRunner, Phase3ResearchComponents, Phase4ResearchComponents, Phase5EvidenceComponents, Phase6EvidenceComponents, Phase7Ports and its real model adapters, ReportCompilationRequest, run_vertical_slice, export_compiled_report.
Produces: async run_live_assessment(request:AssessmentRequest, *, settings:AlphaSettings, data_dir:Path, progress:Callable[[str],None])->AlphaAssessmentResult; result paths registered only after native authoritative export.
- [ ] Intended RED: production imports no tests; fresh scoped model adapters; actual graph-specific Phase7 roles from prepare-once native understanding; all NINE VerticalSliceComponents fields supplied (four prepared understanding ports, planner/reviewer, three explicit fail-closed unused legacy mapper/verifier/adjudicator ports); real research/adaptive/evidence/phase6/phase7/phase8 keyword components; all fixture continuations absent; no fixture adjudicator; original input/as-of preserved.
- [ ] Add a private PreparedUnderstanding adapter that validates the exact request and every stage argument, preserves every native stage output and separate drain update/audit, and forbids cross-operation reuse. Persist failed preparation and count its actual calls in the same request budget. Build immutable target-role mapping only after actual graph reconciliation; no core application port mutation or fixture outputs. Tests cover request/stage substitution, finalized ceiling, full call audit parity and preparation failure.
- [ ] Build existing provider registry/coverage/stopping policies and HTTP runtime, with explicit limited research bounds. Metadata/abstract-only content is labeled incomplete, never full text; no arbitrary URL fetching.
- [ ] Bind DeepSeek request count/output limit and provider/deep/document limits to actual request boundaries. Bind new 30min request deadline to cancellable worker supervision with native cleanup; no memory conditions.
- [ ] Native tests exercise real persisted freeze, accepted report load, all three exports, source/locator identity, no upstream rewriting, operational provider failure, limited-family warnings and failure before downloads. Use native fixtures only in tests; unchanged real validators.
- [ ] Run complete consuming report/bundle/identity/export/trace/segmented authority owners and relevant Phase6/7 capability/permission regressions in a finite source-bound manifest. Do not manufacture READY from partial runs. Commit/back up source before heavy tests.
### Task3: Private job service and browser
Files: create src/novelty_harness/web/{jobs,server,__main__}.py; create src/novelty_harness/web/static/index.html; include static package data if required; tests/unit/web/test_jobs.py; tests/unit/web/test_server.py; tests/integration/test_private_alpha_browser.py.
Produces: python -m novelty_harness.web bound to127.0.0.1:8765; GET / login form, POST /api/session password exchange, session-authenticated POST /api/jobs, GET /api/jobs/<opaqueid>, GET /api/jobs/<opaqueid>/report.{md,json,yaml}.
- [ ] Intended REDs: no external bind; invalid Host/Origin/token/content type/empty/oversized/malformed/date input rejected; secret absent in HTML/errors.
- [ ] Owner-password login uses constant-time comparison, throttling and exact Host/Origin; unauthenticated requests never obtain authenticated state. One authenticated local session with HttpOnly/SameSite=Strict cookie; CSRF token and explicit egress consent required; no key/job token in URL. No wildcard CORS/external assets.
- [ ] Single isolated worker holds an inherited OS lock under an independent finite supervisor across web restart; busy response rejects concurrent submissions until actual descendant cleanup; persisted lifecycle rejects stale-success/download on restart; disconnect does not cancel; finite deadline reaps only owned descendants.
- [ ] Opaque IDs and exact output allowlist block traversal, unknown-job and cross-session reads; render text with escaping; streamed downloads and native accepted authority prerequisites.
- [ ] Page provides accessible idea/date form, visible limits/provider disclosure, Run, honest stage/status/error and report download controls. No PDF/user accounts/public hosting.
- [ ] Run complete new web owners, test actual HTTP routes with permitted localhost transport narrowly scoped to browser-integration tests; retain default global network block. Run Ruff/format/strict Pyright; commit.
### Task4: Live proof, backup and owner handoff
Files: docs/private-alpha-quickstart.md; docs/development/private-alpha-status.yaml; scoped review and evidence external directory.
- [ ] Verify clean exact implementation SHA, locked dependencies, all completed affected owners, static gates and independent scoped implementation review; Critical/Important findings fixed with exact regressions.
- [ ] Owner configures DEEPSEEK_API_KEY and a separate NOVCHECK_ALPHA_PASSWORD in a server-only protected environment file outside Git; list-model/auth check reveals status/IDs only. No key in chat/shell arguments/logs.
- [ ] After explicit live usage approval, run one bounded real idea through browser endpoints and native report/export. Require real source locators, complete Q1–Q9/limitations and files; no demo substituted for live success. Record exact source/model/time/API observations without credentials.
- [ ] Preserve tested source and restore-verified bundle backup; no force-push/merge over other branches, and no automatic destruction of unfinished work.
- [ ] Start a durable loopback-only service, provide exact SSH-forward command and browser URL, show owner how to run/download and stop/restart safely.
- [ ] Report private-alpha capability separately from deferred formal acceptance; original Phase8/Phase9/system gate limitations retained. If live trial fails, fix genuine scoped defect, do not claim it works.
## Self-review
Requirement coverage maps design adapter/live execution/security/lifecycle/delivery to Tasks1–4. Every task has RED/GREEN/complete-owner evidence; interfaces retain native schema. Review focus mapped to Tasks1–3. No formal acceptance waiver or semantic refactor is proposed.
