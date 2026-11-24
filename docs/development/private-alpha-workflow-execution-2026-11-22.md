# Local workflow correction execution

The owner answered “approve” on 22 November 2026 to plan approval and inline local
implementation, retaining prerequisite checks. This supersedes approval-pending
status in the preceding planning handoff. The exact approval is preserved at
.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/owner-plan-execution-approval.json.
The approved plan SHA256 is
10309a0f3466a2dc76fcf7ecb98b83577f13d838a0caef0a2d0262b474e959f2.

[Plan](../superpowers/plans/2026-11-21-private-alpha-workflow-correction-implementation-plan.md)
and [design](../superpowers/specs/2026-11-20-private-alpha-reconciliation-and-call-planning-design.md)
remain unchanged. AWS stays stopped/untouched; no live provider calls or paid trial
are authorized. Existing work, original failed responses and receipts are preserved.

## T0: saved data and MCU dependency scope

Created tests/fixtures/alpha_harness_reference_recording.json,
tests/fixtures/reference_batch.py and tests/unit/mcu/test_source_inventory.py.
The credential-checked fixture copies only the approved non-confidential input,
actual saved CIR/A/B and three original structured rejected proposals, with source
and payload fingerprints. The approved text file includes one terminal newline;
the saved CIR omits that newline. Both forms are preserved exactly.

The new fixture test first failed for its missing fixture. After fixture creation,
all86unique cases in10complete MCU/fixture owners passed,258setup/call/teardown
phases, every native exit0/cleanup complete/no timeout. The original proposals still
fail unchanged for combination, material and feature loss. Existing attack,
uncertainty, versioning and native understanding controls remain.

Evidence: .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T0/.
red-01 records actual native exit1 and intended assertion; mcus-baseline-result.json
and inventory-02 plus green-00 through green-09 record exact selected nodes, locked
source/configuration, phases and cleanup. inventory-01 is preserved but was not used
across a changed tool-ID environment. CODEX_TOOL_CALL_ID is an observational command
identifier omitted by the operator before fresh inventory/execution; actual sandbox
configuration remains captured. A sandbox lock denial before the first dispatch
ran no test and is not counted as RED.

The independent reviewer granted READY_FOR_NAMED_DEPENDENCIES for existing MCU
support/directed graph/conservation/uncertainty/versioning/understanding and exact
saved negative controls for T1/T2. T2 additionally depends on verified T1. This is
not new-profile or native report readiness. Broader T3/T4/T8 applicability remains
separately assessed, with known process/platform route gates retained.

Applicable Ruff check/format on the two new Python files and whole strict Pyright
passed (0errors/warnings/information). No production behavior changed in T0.
The qualified tests used scripts.recovery.macos_batches.execute/run_batch with
finite300second deadlines and explicit offline asyncio/socket/plugin policy; exact
bootstrap commands/source receipts are in the evidence directories. No historical
campaign or heavyweight report run was restarted.

Implementation remains in progress from T1. Whole implementation review and formal
acceptance remain OPEN. Usage136/169,33unused, zero new paid-submission authority;
all26failed jobs remain. No service/configuration/schema changes occurred in T0.


## T1: pure reference construction

Implemented four new modules under src/novelty_harness/mcu/: reference_models.py,
source_inventory.py, reference_reconciliation.py and context_retention.py. Existing
legacy models/prompts/native criticism functions are unchanged. New immutable
contracts bind actual CIR/A/B, owner-qualified material/feature/edge references and
canonical scope IDs. Construction copies supported values and directed structure,
checks complete split routes/shared qualifiers, remaps/deduplicates exact combinations
with every source lineage, and proves context facts/features against typed actual
CIR/graph destinations. Model-written material and execution authority are absent.
Structural meaning review is still pending T2; no application profile is enabled.

Added7inventory cases and34constructor cases to the two complete new owners,
plus new test utilities in tests/fixtures/reference_batch.py. TDD evidence includes
7missing-inventory REDs,33intended missing-constructor REDs, and a later actual
DIDNOTRAISE context-feature scope regression before the minimal scope gate. An early
constructor test fixture used an invalid MCU ID and was corrected before production
implementation; a collapse test also omitted material and was strengthened to retain
that material so it exercises the intended combination rejection. Those failed
attempts remain preserved and are not relabeled as intended semantic REDs.

Final127unique cases/381phases passed across11complete owners: both new owners and
all approved group A owners. Every actual native child exited0 with cleanup complete
and no timeout. These overlap the earlier T0baseline; they are not added together.
Full Ruff check/format (514files) and whole strict Pyright (244files,0errors/warnings/
information) passed after the final relevant change. Initial5Pyright failures were
JSON-input typing: explicit JSON arrays replace runtime-equivalent tuples at the
existing canonical hashing API; no legacy encoding or guard changed.

Exact final test command:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T1/final-green-01 tests/unit/mcu/test_source_inventory.py tests/unit/mcu/test_reference_reconciliation.py tests/unit/mcu/test_decomposition.py tests/unit/mcu/test_alignment.py tests/unit/mcu/test_critic.py tests/unit/mcu/test_reconciliation.py tests/unit/mcu/test_overrides.py tests/adversarial/test_phase2_mcu_attacks.py tests/unit/test_phase2_architecture_guards.py tests/integration/test_phase2_understanding_pipeline.py tests/integration/test_phase1_slice_with_phase2_components.py
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

The ignored T1directory contains all exact collection/source/configuration, RED/
GREEN setup/call/teardown, exit/reap/cleanup and static receipts. T1implements the
approved design §5 mechanical construction/retention under FR-MCU002–005 and
AGENTS7/8. It is not whole implementation review, native batch/report readiness or
formal acceptance. T2andT3may consume only their independently granted prerequisites;
T4/T8/T9retain their explicit blockers. No live call, service/config/schema/AWS action
occurred; usage136/169,33unused and all26failed jobs remain.


## T2: independent review and explicit understanding profile

Added mcu/reference_prompts.py and reference_critic.py, and explicit integration in
mcu/decomposition.py, mcu/reconciliation.py, intake/pipeline.py and web/semantic.py.
New source-reference planning and structural criticism are separate calls. A critic
cannot replace graph bytes or clear mechanical rejection. It must bind the actual
inventory/plan/construction, run all six existing tests and independently justify
every context scope with a quote containing the retained fact. Null/material or
source disagreement retains existing ceilings; unclear context handoffs reject.
Final CIR/graph destinations are checked again after MCUVersion construction.

The new UnderstandingComponents profile is explicitly opt-in. Original v1 prompts,
class interfaces/defaults and legacy result serialization remain. New v2 decomposer
subclasses keep independent CIR-only inputs; alpha native recovery pins the selected
v2identity while retaining existing retry/terminal rules. Version dispatch preserves
old canonical bytes. A typed optional artifact callback preserves actual partial
inventory/plan/construction/review proposals before native failure. New accepted
result digests bind artifact refs and actual semantic audits, never fabricated calls.

Added26cases in tests/unit/mcu/test_reference_understanding.py. The initial24missing-
API REDs preceded implementation. A further context-support regression observed
DIDNOTRAISE with an unrelated real quote, alongside a passing valid-context control;
the new deterministic gate now requires support quoting the actual retained fact.
One initial GREEN failure was a test-only Python-mode datetime serialization error;
using the actual JSON-mode artifact fixed its precondition. Two initial strict-type
errors in JSON version dispatch were resolved with the existing JsonValue contract.

Final194unique cases/582phases across16complete new/MCU/alpha understanding owners
passed, every native exit0/cleanup complete/no timeout. This includes the prior127
and is not added to it. Full Ruff and format517files plus configured whole strict
Pyright246files passed with0errors/warnings/information after the final change.
Evidence: .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T2/;
final-green-01/result.json binds exact owner/selected node/source/configuration and
all supervision/phase receipts; pyright-final.json records typing. The exact final
command is the reviewed run_checks.py operator with all16owners in that job.json/
inventory; no application network or native report campaign was run.

This implements design §§4/5 and FR-MCU001–007/Master12/INV05/12 at the understanding
boundary. Current production configuration still selects the legacy profile.
Whole implementation review, new batch/report dependency readiness and formal
acceptance remain OPEN. T3 is next; T4/T8/T9 prerequisite blocks remain. No paid,
service/configuration/migration or AWS action occurred; usage136/169,33unused.


## T3: actual reservations and early budget admission

Added ports/execution_budget.py and application/execution_budget.py, extended
web/assessment.py and added the complete test_assessment_budget_preflight.py owner.
The pure versioned plan binds exact native MCU/combination target IDs, sorted
partitions, protocol measurements, actual locked journal reservations, outstanding
role/retry/tail obligations and scoped completion receipts. Unknown capability and
unknown contingencies remain explicit; feasibility is no completion guarantee.
The existing legacy composition uses its real 2N floor plus three known research
calls and zero required report-model calls. It saves the plan after actual prepared
understanding and stops a known infeasible operation before research. New batching
and the opt-in understanding profile remain disabled. Real repository-derived
receipt production and subsequent-stage hooks remain mandatory T6/T9 work.

The 26 initial RED cases reproduced missing APIs and two existing bugs: a complete
JSON journal row without its final newline could be corrupted by append, and raw
combination IDs differed from native comparison-profile target IDs. Strict read-only
snapshot and dispatch now reject malformed tails without repair/refund, and configured
roles use the native IDs. A later protocol-capacity regression failed DIDNOTRAISE
before the minimal model-level bound check; the one-remaining-call positive control
passed and dispatched exactly once. All failed receipts remain. A misspelled critic
owner in final-green-01 caused no collection; final-green-02 uses the actual owner.

Final development verification: 74unique/222phases across six complete new/affected
unit owners, plus three exact existing integration controls/9phases, all passed
with actual native exits0, no timeout and complete cleanup. The full heavyweight
integration owner is not claimed here and remains T9 final-source work. Full Ruff
check, format (520files) and configured strict Pyright (248files, zero diagnostics)
passed after the final relevant change. The pre-research hook proof is a controlled
unit composition; it is not the later full native failed-job transport proof.

Exact commands (evidence root is .novelty-harness/alpha-evidence/20261115/):

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T3/final-green-02 tests/unit/web/test_assessment_budget_preflight.py tests/unit/web/test_assessment_wiring.py tests/unit/web/test_config.py tests/unit/web/test_semantic_recovery.py tests/unit/web/test_normalization_attribution_guidance.py tests/unit/web/test_critic_recovery.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T3/counter-green-01 tests/integration/test_private_alpha_assessment.py::test_wire_budget_reserves_before_dispatch_and_survives_restart tests/integration/test_private_alpha_assessment.py::test_model_budget_denial_cannot_publish_even_after_native_report_fallback tests/integration/test_private_alpha_assessment.py::test_live_composition_supplies_real_exclusive_native_components
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

Implements design §7/G6 and the T3 portion of operational call accounting; no
scientific verdict or native authority is created by a budget plan. Existing wire/
prepared dependencies are independently READY; T4 persistence and T8/T9 platform
readiness remain blocked. Whole-change implementation review and formal acceptance
remain OPEN. No ADR added. Usage136/169,33unused; zero new paid authority, all26failed
jobs preserved, no service/configuration/AWS action.


## T4: native batch history and additive schema11, 23 November

The independent persistence addendum cleared the named legacy prerequisites at
9c3dc1d before T4 feature code. Its SHA256 is
c689a25763250c3121a91f517b771df67d6c25efa601e84d18b924b6b150f8c8.
The new batch profile remains disabled. No protected service, configuration,
private database, provider, AWS or paid-submission action occurred.

Added adjudication/batch_models.py, adjudication/batch_prompts.py,
ports/adjudication_batch.py and evidence/graph/phase7_batch_models.py and
phase7_batch_store.py. Extended adjudication/repository.py and the SQLAlchemy
repository with explicit native batch methods; migrations now create additive
schema11. The only legacy transition implementation change is a public wrapper
calling its unchanged transaction-local validator. Original artifact-v2,
execution-v1 and frozen-v1 model definitions/defaults remain unchanged.

Native configurations bind exact run/context/snapshot/case, full packet, sorted
partition, role and pinned prompt/schema/model configuration. Unique INTENTs
precede any provider access; append-only outcomes preserve actual request/response
identity, audit and unknown usage. Per-item artifacts reference the actual parent,
reservation, raw JSON selector and whole response hash. The native store derives
all children from stored validated outcomes and publishes a complete role pair
atomically; missing/foreign/duplicate scope and existing singular role/target
conflicts reject. FIRST_PASSES_COMPLETE requires the entire native target set.

Schema11 adds eight batch/wire/checkpoint/dependency tables with scoped composite
foreign keys, unique invocation/journal identities and additive parent-scope
indexes. Tests prove v10-to11 DDL/metadata failure rollback, byte-identical old
logical rows, reopen/FKs and refusal by the exact original v10 schema reader
(source copied from9c3dc1d and SHA-pinned). No old report/archive expectation was
relaxed. Existing current-schema assertions changed10to11, and the future-schema
rejection fixture changed11to12; original unsafe-migration predicates remain.

Added four cases in test_role_batch_execution.py and35 in test_phase7_batches.py,
plus tests/fixtures/schema10_migrations.py.txt. Seven existing schema-expectation
owners changed only their explicit current/future version numbers. RED evidence
includes the missing contracts/schema/store APIs, actual raw-JSON/default selector
mismatch, indexed target/role checks, missing frozen scoped fields, and a final
DIDNOTRAISE allowing provider failure to masquerade as completed rejection. The
minimal final predicate permits only SUCCESS plus INVALID/SCHEMA_REJECTED or
VALIDATED/NATIVE_REJECTED. Complete observed schema recovery still passes; an
unobserved or provider-failed response cannot authorize retry. No extra wall-clock
ordering veto was introduced: pre-dispatch authority is the T5 causal protocol.

The complete planned B/C/consumed-D schema owners and three additionally affected
Phase6 schema owners ran:473cases/1419passing phases,24complete owners. Every native
child exited0, no timeout, complete cleanup. The owner durations sum5290.660seconds;
report-store29cases took1620.367seconds, segment-authority5 took1061.990seconds.
These are aggregate test-owner timings, not assessment deadline measurements.

Afterward, the isolated audit predicate fix ran its complete affected new batch,
new model and architecture owners:42cases/126phases, all native0/cleanup complete.
There are two additional unique regression/control cases; these overlapping runs
are not added as unique totals. The production difference is confined to one new
batch-only function body. All legacy-consumed application/test/runner/lock bytes,
imports, public wrappers, signatures and other AST nodes match the473-case source.
The unchanged legacy receipts retain their original identity; the42-case run is
the final affected-owner evidence, not a claim all473ran after that fix. A final
101-character error string was split into adjacent literals; the entire module
AST and literal value remain identical to the42-case source. The raw source/AST
comparisons are preserved in audit-fix-source-reconciliation.json and
style-only-source-reconciliation.json under T4.

Full Ruff check/format (527files) and configured strict Pyright (253files, zero
diagnostics) pass at closure. Initial strict type diagnostics were corrected with
an explicitly typed artifact adapter and the shared public transition reader.
The final style-only lint failure and all earlier RED/operator receipts remain.

Exact final development commands:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T4/final-green-01 tests/unit/adjudication/test_role_batch_execution.py tests/unit/evidence/graph/test_phase7_batches.py tests/unit/adjudication/test_execution_provenance.py tests/unit/adjudication/test_roles.py tests/unit/adjudication/test_contracts.py tests/unit/adjudication/test_frozen.py tests/unit/adjudication/test_judge.py tests/unit/adjudication/test_policy.py tests/unit/adjudication/test_context.py tests/unit/adjudication/test_packet.py tests/unit/adjudication/test_gates.py tests/unit/evidence/graph/test_phase7_store.py tests/unit/evidence/graph/test_sqlalchemy_repository.py tests/unit/evidence/graph/test_assessment_view.py tests/adversarial/test_phase7_authority_semantics.py tests/unit/test_phase7_architecture_guards.py tests/integration/test_phase6_assessment_parity.py tests/integration/test_phase7_slice.py tests/unit/evidence/graph/test_report_store.py tests/unit/evidence/graph/test_report_segments_schema.py tests/unit/evidence/graph/test_report_segment_authority.py tests/adversarial/test_phase6_sol_review_regressions.py tests/adversarial/test_phase6_r13_commit_receipt_authority.py tests/adversarial/test_phase6_contract_consolidation.py --timeout 1800
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T4/audit-final-green-01 tests/unit/adjudication/test_role_batch_execution.py tests/unit/evidence/graph/test_phase7_batches.py tests/unit/test_phase7_architecture_guards.py --timeout 1800
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

Implements the T4 portions of design §§6.2–6.3 and validation G8/G8b/G9/G11, not
whole-group completion. The pure response schemas and pinned request method were
brought forward from T6 so T4 can reconstruct native requests; adapters and
orchestration remain T6. Wire metadata in these tests is explicitly staged: actual
HTTP/journal/SQL pre-dispatch proof remains T5, and complete frozen/checkpoint
closure remains T7. No method qualification, new-profile readiness, whole-change
implementation review or formal acceptance is claimed. No new ADR was added.

The separate route-gap review, SHA256
cea8901781881ce62d3435aa040195e4240630f8db8844dd6d7b62e9fa5dabba,
keeps T8 cross-process and T9 Darwin control proofs blocked; historical Linux
worker applicability also remains unconfirmed after shared JobStore changes. A
bounded local runner-design decision is pending; no redesign is authorized by
elapsed time. T8 additionally needs an explicit nonmutating legacy schema10
read path so the original archive/database/export hashes stay unchanged. This is
a compatibility obligation, not permission to change a golden assertion.

Usage remains136/169,33unused and zero new paid authority. All26failed jobs, original
responses, work and evidence remain preserved. T5 is next under the existing local
execution approval. Whole implementation review and formal acceptance remain OPEN.


## T5 actual dispatch identity and durable accounting

T5 implements design §§6.2–6.3 and validation G8b/G9/G11/G12 portions: a committed
native INTENT is bound in task-local context outside the model request. The actual
WireBudget hook locks the append-only journal, validates its complete prefix,
appends/flushes/fsyncs an identified reservation, then commits its exact SQLite
mirror before recorded HTTP transport. Failed append/fsync/mirror never dispatches;
charged unknown attempts cannot be retried or sealed as successful. Checkpoints
retain the complete charged legacy/v2 prefix and require observed native outcomes.
No SQL write transaction waits for the file lock. Endpoint authorization stays in
the unchanged web allowlist; host in the provider-neutral record is data.

Changed runtime/dispatch_identity.py and runtime/wire_records.py; added native
phase7_dispatch_journal.py and repository/port factories; extended WireBudget and
batch-store transaction-local validators. No DeepSeek prompt, payload or model
configuration changed. Legacy calls keep their five-field counted row format.
Added21 cases in tests/unit/web/test_wire_dispatch_identity.py, including nested,
concurrent and cancelled contexts, one physical attempt per intent, failures at
append/fsync/mirror/transport/publication, actual reopened journal/SQLite parents,
missing-mirror backfill rejection, mixed history/checkpoint integrity and absence
of body/authorization plaintext. These are deterministic exception failpoints and
actual durability/reopen checks, not separate OS-kill experiments.

Observed RED receipts retain the missing context/native dispatch APIs, host's
provider-specific literal constraint, and three missing checkpoint-method failures.
An unused checkpoint draft was preserved and removed before that dedicated RED;
this correction is recorded rather than claiming that draft followed TDD. Final
three additional cases exercise existing behavior and are recorded as coverage,
not invented REDs. Initial strict typing diagnostics were corrected by Generator
context-manager annotation and removal of an unused private parser wrapper.

Final source:203cases/609phases in10complete owners PASS; three exact existing
integration controls/9phases PASS. All actual native exits0, cleanup complete,
no timeout. The heavyweight integration owner remains required at T9 final source;
these three selectors do not claim whole-owner coverage. Ruff check PASS, format
531files PASS, strict Pyright256files zero diagnostics. The exact application,
test, runner and locked configuration bytes/modes match the final source receipt;
final-source-reconciliation.json retains that comparison. Earlier passing runs are
preserved and are not added to the unique final total.

Exact final development commands:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T5/final-green-01 tests/unit/web/test_wire_dispatch_identity.py tests/unit/evidence/graph/test_phase7_batches.py tests/unit/web/test_assessment_budget_preflight.py tests/unit/web/test_assessment_wiring.py tests/unit/web/test_semantic_recovery.py tests/unit/web/test_config.py tests/unit/web/test_credentials.py tests/contract/test_deepseek_provider.py tests/contract/test_deepseek_streaming.py tests/contract/test_report_ports.py --timeout 300
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T5/counter-green-01 tests/integration/test_private_alpha_assessment.py::test_wire_budget_reserves_before_dispatch_and_survives_restart tests/integration/test_private_alpha_assessment.py::test_model_budget_denial_cannot_publish_even_after_native_report_fallback tests/integration/test_private_alpha_assessment.py::test_live_composition_supplies_real_exclusive_native_components --timeout 300
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

Named dependency readiness retains the independent T0/T4 grants. Whole-change
implementation review remains pending and formal acceptance OPEN. New profile is
disabled; T6 adapters/orchestration and T7 freeze closure remain next. No new ADR.
The owner23November explicitly approved bounded local runner design and independent
review only; T8/T9 route qualification remains blocked until its separate stages.
No paid inference, private database/config/service change, AWS contact or historical
campaign restart occurred. Usage136/169,33unused and no new paid authority.


## T6 batch producers and atomic first passes

The two new application modules phase7_batch_model_adapter.py and phase7_batches.py
implement design §6.1–6.3/§7 and master §§31–33 for the explicitly disabled batch
producer path. Each adapter makes one actual semantic attempt with exact native
configuration/INTENT/reservation/audit bindings. Complete observed schema/native
rejection has one orchestrator-controlled retry; provider failure and cancellation
are durably UNKNOWN and abort. Every model request contains the full immutable
case packet plus selected IDs, with no opposing/prior-group response. Native work
obligations rederive exact scoped outstanding roles and budget before dispatch;
validated siblings cost zero future calls and remain sealed until atomic pair
publication. No partial group is published. Individual rebuttals/judges are unchanged.

Moved the exact existing configuration builder into adjudication/batch_prompts.py
for provider-neutral application use, retaining its native import compatibility and
configuration-ID algorithm. Added shared per-item clarification/native validation
and port configuration properties. Added10 native orchestration cases,13 recorded
adapter contract cases and fixtures/phase7_batch_transport.py. They exercise actual
DeepSeek adapter HTTP encoding/decoding, real fsync/mirrors/reopened native stores,
all targets/combination, multigroup packet preservation, rejected-role-only retry,
sealed receipt replanning, cancellation, rollback, budget denial, foreign target/
context/evidence, model-written authority, immutable input and unknown transport.
No provider network or inference is used.

Initial19 missing-API REDs precede implementation. Early GREEN attempts exposed
fixture-only keyword-argument and missing required empty-role fields, retained and
corrected without changing production predicates. A dedicated actual native RED
then exposed an inconsistency: the adapter conservatively clarified an unproved
GateD research request into an input need, while native parent validation still
rejected the raw request. Both now invoke the same clarification plus existing
validators. Exact raw parent/child selector JSON is preserved. T7 semantic readers
must derive that projection before using proposed needs/gaps; raw responses are
never rewritten. Its focused2case GREEN is retained.

One exploratory whole orchestration run used an insufficient300s owner envelope;
it timed out with actual exit-15 and cleanup complete after its first case passed.
It remains INCOMPLETE. Final tests use the approved1800s ordinary owner budget;
this changes no1800s assessment deadline. Tests use real multi-item default batches
plus an explicit max2 multigroup case, preserving every target. The saved-scale
quota/proof remains T9. The final new orchestration owner passed in262.774s.

Final200cases/600phases across9complete owners PASS, every actual native exit0,
cleanup complete, no timeout. Ruff check PASS, format536files PASS, strict Pyright
258files/zero diagnostics PASS. The final-source-reconciliation.json records exact
application/test/runner/locked dependency bytes and modes before documentation-only
checkpoint updates. Earlier overlapping runs are not added as unique final totals.

Exact final development commands:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T6/final-green-01 tests/unit/adjudication/test_batch_roles.py tests/contract/test_phase7_role_batch_model_adapter.py tests/unit/evidence/graph/test_phase7_batches.py tests/unit/adjudication/test_role_batch_execution.py tests/unit/adjudication/test_roles.py tests/unit/test_phase7_architecture_guards.py tests/unit/web/test_assessment_budget_preflight.py tests/contract/test_deepseek_provider.py tests/contract/test_deepseek_streaming.py --timeout 1800
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

Ruling: introduce the optional Phase7 composition record and consuming branch with
T7's tagged artifact/frozen reader integration. Introducing it through the old
artifact reader would knowingly create an incompatible intermediate path. This
moves integration work, not the final design or scientific behavior. This T6
checkpoint covers producers; it does not claim integrated freeze/report readiness.
Native freeze/checkpoint closure remains T7; reporting/composition/scale remain
T8/T9 and the profile stays disabled. Named dependency grants retain their original
scope; whole implementation review and formal acceptance remain OPEN. No new ADR,
paid calls, protected DB/config/service changes or AWS activity. Usage136/169,
33unused, all26failed jobs/evidence retained.


## T7 versioned native freeze and authoritative reload

T7 implements design §§6.2–6.4 and validation G8/G8b/G9/G10 portions, preserving master
§§31–37 and the verdict policy. FrozenAdjudicationV2 has an explicit contract/method
version, unchanged common finding/permission fields, exact
configuration/attempt/outcome/reservation sets and a wire checkpoint. The tagged reader
preserves old records and hashes. The old frozen.py and models.py files remain
byte-identical to the T6 checkpoint.

The native freeze/reload transaction rebuilds the Phase6 case and all ordinary
artifacts, validates the complete batch parent/item/history closure and native
wire-prefix joins, and atomically publishes the frozen manifest, dependency rows and
terminal transition. Historical checkpoints retain their original prefix after later
journal appends; a complete database-only reopen needs no external journal and cannot
authorize new dispatch. Unknown charged outcomes block success. Old method qualification
does not qualify the distinct batch method; both production qualification records remain
unqualified.

The optional Phase7BatchRoles composition record/branch deferred from T6 is now
integrated. Raw model response/item JSON remains unchanged while semantic consumers
derive the existing conservative GateD clarification. Trace parents represent actual
unique invocations, including rejected attempts; children reference parents and make no
extra-call claim. Two vertical-slice result annotations were brought forward from T9.
Legacy report bundles explicitly refuse the new frozen/artifact version until T8
supplies its policy; existing legacy positive reporting is verified in the affected
owners.

Changed files: adjudication/batch_frozen.py, execution.py, needs.py and repository.py;
application/phase7.py, phase7_roles.py and vertical_slice.py;
evidence/graph/phase7_batch_freeze.py, phase7_batch_store.py,
phase7_dispatch_journal.py, phase7_store.py, report_input.py and
sqlalchemy_repository.py; ports/adjudication.py and execution_budget.py;
tests/fixtures/phase7_batch_freeze.py and both batch execution/native-store test owners.
The new fixture uses real recorded DeepSeek HTTP, actual fsync/SQLite and existing
deterministic ordinary judge ports; this is native contract evidence, not a
live/full-SDK assessment.

Added 14 test functions / 29 collected cases across the two existing owners. Coverage
includes real rejected-role retry and all retained history, exact parent sets,
corruption/coherently rehashed checkpoints, native mirror joins, Phase6 revocation,
old-method separation, context restart, unknown charged transport, three atomic
publication failpoints and database-only reopen. Initial missing-interface REDs and
actual false-rejection DIDNOTRAISE REDs preceded the fixes. Native rejection labels are
now recomputed under the exact packet: valid output cannot be labelled rejected to
obtain a retry. An older authored fixture incorrectly used identical valid output as
both rejected and accepted; corrected to two genuinely native-invalid identical
responses, retaining distinct charged attempts and no published children. Original
source/receipts remain preserved.

An initial native integration run froze/reloaded correctly but exposed missing parent
trace publication; the shared trace path was restored and the focused 11-case native
proof then passed. The first final run stopped with 58 passes and four test-side
failures: an index corruption collided with a UNIQUE constraint before its intended
reader assertion, and three SQLite failpoints expected an unwrapped exception. Corrected
the test index to a noncolliding invalid selector and caught SQLAlchemy's public wrapper
while asserting its intrinsic SQLite cause. No production change or rollback assertion
waiver followed these four failures; the entire affected owner was rerun.

Final 444 unique cases / 1,332 actual setup/call/teardown phases across 23 complete
owners PASS; every native exit 0, cleanup complete and no timeout. Aggregate
native-owner elapsed 3,362.381 seconds is development-suite accounting, not an
assessment-deadline measurement. Ruff check PASS, format 539 files PASS and strict
Pyright 260 files / zero diagnostics PASS. All 715 captured source files matched before
documentation updates; all 567 application/test/runner/locked-configuration entries are
retained in final-source-reconciliation.json. The terminal audit is
final-development-summary.json, and all raw owner/source/phase/exit/cleanup receipts
remain in T7/final-green-02. Only documentation/status changes followed that final
source. Earlier overlapping passes are not added to the unique final total. Whole
implementation review remains pending; this is not formal acceptance.

Exact final development commands:

~~~text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T7/final-green-02 tests/unit/evidence/graph/test_phase7_batches.py tests/unit/adjudication/test_role_batch_execution.py tests/unit/adjudication/test_batch_roles.py tests/contract/test_phase7_role_batch_model_adapter.py tests/unit/web/test_wire_dispatch_identity.py tests/unit/reporting/test_bundle.py tests/unit/reporting/test_bundle_policy.py tests/unit/adjudication/test_execution_provenance.py tests/unit/adjudication/test_roles.py tests/unit/adjudication/test_contracts.py tests/unit/adjudication/test_frozen.py tests/unit/adjudication/test_judge.py tests/unit/adjudication/test_policy.py tests/unit/adjudication/test_context.py tests/unit/adjudication/test_packet.py tests/unit/adjudication/test_gates.py tests/unit/evidence/graph/test_phase7_store.py tests/unit/evidence/graph/test_sqlalchemy_repository.py tests/unit/evidence/graph/test_assessment_view.py tests/adversarial/test_phase7_authority_semantics.py tests/unit/test_phase7_architecture_guards.py tests/integration/test_phase6_assessment_parity.py tests/integration/test_phase7_slice.py --timeout 1800
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
~~~

Named dependency readiness retains the independent T0/T4 grants. Whole implementation
review and formal acceptance remain OPEN. The new profile stays disabled. T8 reporting
and T9 composition/scale still require qualified subprocess/platform routes; the
separately approved VM design/read-only feasibility stage ended with an independently
supported negative finding. No implementation plan may assume the missing owner-death
primitive. Updated this receipt, both maintained status files and the local
verification-route receipt. No new ADR, paid calls, protected DB/config/service changes
or AWS activity; usage 136/169, 33 unused and no new paid authority. All 26 failed jobs,
original responses, work and evidence remain preserved.
