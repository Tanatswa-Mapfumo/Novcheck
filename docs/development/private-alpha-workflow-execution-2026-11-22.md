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
