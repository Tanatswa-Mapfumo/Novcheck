# Private local runner execution receipt

26 November 2026. The owner explicitly approved inline implementation in response
to the reviewed full P0–P7 scope, including conditional Linux provisioning.
The exact answer, plan SHA256 and concrete installation scope are preserved at
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/owner-plan-execution-approval.json`.
The [approved plan](../superpowers/plans/2026-11-25-private-alpha-process-cohort-verification-plan.md)
and independently reviewed design remain byte-preserved. Execution baseline is
`d760ae93f773fbe7eee8ae4b08d228857e440625`. No paid/AWS, live-profile activation or
attended restart is authorized.

## P0 — finite trusted-tool bootstrap

P0's scoped development work implements immutable extra-forbid startup/tool
contracts, strict bounded binary framing, common-lock admission that refuses a
retained fence, finite startup/cleanup budgets and a fixed stdlib tool front door.
The existing interpreter installs the native no-fork policy before acknowledging
and directly executing the pinned compiler frontend, linker or fixed native probe.
The parent arms a kernel default-signal deadline before Popen, preserves intent
and a durable fence, consumes the actual owned wait and records exact status.
Unknown completion remains fenced. No generic test/module dispatch is enabled.

New files are `scripts/recovery/test_cohort/{__init__,models,wire,bootstrap,probes}.py`,
`tests/unit/recovery/test_cohort_models.py`, `test_cohort_bootstrap.py` and
`tests/fixtures/test_cohort/tool_probe.c`. The maintained status files and this
receipt record the authorization and stage. Existing application and production
guard/runner sources are unchanged.

The initial 13 missing-interface assertions failed with actual native owner exit1
and cleanup true. Both complete owners then passed. A further source-mutation test
reproduced DID NOT RAISE before input/output confinement was implemented. Final
verification passed **14 cases / 42 phases / two complete owners**, each actual
exit0, cleanup true, no timeout. The native fixed-control operator first failed on
the missing bootstrap API before any child birth.

The first native build failed because a direct CLT frontend did not receive an SDK
root: errno.h was unavailable. Actual exit1 and cleanup true are preserved in
`P0/native-green-01`. Pinning the resolved MacOSX26.2 SDK and its settings fixed that
recipe. Final `P0/native-green-03` retains **10 actual tool receipts**: compiler
planning/frontend/linking and controls for exit0, exit7, real fork/posix_spawn EPERM,
forced timeout and withheld ACK. Expected negative statuses stay negative. Actual
waits, policy READY/ACK, source/binary/SDK pins, output hashes and cleanup are saved.
This qualifies only the fixed native-tool bootstrap, not the future Python cohort.

Commands run from the repository root include:

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P0/pure-final-green tests/unit/recovery/test_cohort_models.py tests/unit/recovery/test_cohort_bootstrap.py --timeout 300
.venv/bin/python -I -B .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P0/native-tool-proof.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P0/native-green-03
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
.venv/bin/pyright scripts/recovery/test_cohort --outputjson
```

All final commands returned exit0. Ruff passed; format checked 546 files; configured
strict Pyright checked 260 application files with zero errors, and the additional
strict check covered five new script files with zero errors. Original static errors
and failed attempts remain preserved. Exact source hashes/modes, owner receipts,
native results and static summaries are in `P0/development-summary.json` below
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/`.

This implements the approved design's finite bootstrap and initial contract
obligations under master §§49/61–62 and ADR-042/044. The ledger assigns unused
run/birth/terminal/runtime contracts to their first P1/P2/P3 consumer while retaining
all final names, signatures and versions. It preserves the approved plan bytes.

## Outstanding scope

P1–P7 continue under the recorded approval. Mandatory native interpreter, lifetime
pin, guardian, birth registration and complete host/Linux route qualification are
not yet implemented or reviewed. The actual ordinary-route retained-fence proof
belongs to P3/P4. Named T8/T9 dependency readiness remains **BLOCKED**. Whole runner
and workflow implementation reviews and formal acceptance remain **OPEN**.

No new ADR or semantic decision is proposed. All original scientific, identity,
legacy archive/hash and saved-scale obligations remain. AWS stays stopped; there
have been no paid/provider/search calls, private DB/config/service changes, Linux
installations, VM runs, restart or live-profile activation. Historical failed jobs
and evidence are preserved. Paid usage remains136/169,33 unused,zero new authority.
