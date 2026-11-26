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

P3–P7 continue under the recorded approval. P0–P2 scoped development checks pass.
Complete controller/host/Linux route qualification and independent reviews remain open. The actual ordinary-route retained-fence proof
belongs to P3/P4. Named T8/T9 dependency readiness remains **BLOCKED**. Whole runner
and workflow implementation reviews and formal acceptance remain **OPEN**.

No new ADR or semantic decision is proposed. All original scientific, identity,
legacy archive/hash and saved-scale obligations remain. AWS stays stopped; there
have been no paid/provider/search calls, private DB/config/service changes, Linux
installations, VM runs, restart or live-profile activation. Historical failed jobs
and evidence are preserved. Paid usage remains136/169,33 unused,zero new authority.

## P1 — mandatory native interpreter and fixed startup controls

P1 adds `environment.py`, `_entry_helper.py`, `entry_probes.py`, native
`protocol.h`, `protocol.c`, `guardian.c`, `entry.c`, and
`tests/unit/recovery/test_cohort_environment.py`. It extends the existing
bootstrap, models, probes and bootstrap owner. No application/production guard or
locked dependency changes were made. The actual test executable embeds the installed
3.12.13 library, uses normal CPython argument configuration and executes only its
verified helper source buffer before private READY/ACK and Py_RunMain. A native
lifetime pin and independent native guardian precede Python and child construction.
The P1 helper admits only fixed startup roles1/4; general roles remain closed.

The source environment is copied to a fresh owned directory with original link
provenance preserved. File bytes, modes, links, actual executable/library/package
origins and original/copy inventories are checked. Original `.venv` remains unchanged.
Machine and kernel boot identities are observed and hashed before birth. An exact
missing-binding regression failed before that correction; the complete affected
bootstrap owner then passed. The original API/header and typing drafts remain in
evidence; no type-check suppression or application configuration relaxation was used.

The seven-case environment owner failed on missing interfaces, then passed. The
fixed native operator failed on its missing API before any birth. An initial
16-control native result passed. Final inspection identified a real decoder
mismatch: C accepted dot path components that the Python contract rejected.
`P1/canonical-red-01/noncanonical-path/receipt.json` records actual exit0, native
READY/ACK and a payload marker for `/./Users/...`; that is retained as a failed
control, not relabeled. The C component check was corrected, and the fresh final
tranche passed **18 fixed entry controls**, including both dot forms.

The final proof records distinct seed1 processes with equal real string hashes, a
different seed2 hash, an isolated interpreter successfully ignoring an invalid seed
environment, real new executable/prefix/import origins, and agreement between native
and Python monotonic clocks. Wrong/missing capability, role, endpoint, argv, helper
and ACK reject payload. A public writer close leaves the native pin retained; the
coordinator holds zero writers while alive. Actual native held-GIL termination and
parent termination during a real blocked Popen constructor are observed. The latter
keeps its pending-birth private fence, unknown child status/reaper and absent terminal
receipt; separate natural outer quiescence does not upgrade that subject.

Plan expectation mapping uses fixed native control IDs rather than running these
process-creating controls in an unqualified pytest leaf:

| Planned expectation | Actual fixed proof IDs |
| --- | --- |
| missing/raising helper never reaches payload | missing-helper, raising-helper |
| wrong role/endpoint/ACK never reaches payload | wrong-role, wrong-endpoint, wrong-ack, missing-ack |
| observer has no writer pin | observer |
| public close cannot release native pin | public-close |
| guardian ends blocked constructor before fixture expiry | constructor-stall |

Final complete affected pure verification passed **22 cases / 66 phases / three
complete owners**, actual native exit0/cleanup true/no timeout. Final native entry
proof is `P1/native-final-green/result.json`; it separately retains 18 entry
controls, ten prerequisite tool controls and eight actual warning-clean compiler/
linker jobs. Counts are distinct; they are not additional pytest cases. Full Ruff
passed; formatting checked550 files; configured strict Pyright checked260 application
files with zero errors, and final additional strict checking covered eight script
files with zero errors. All source bytes/modes and original/copied environment
inventories match the final receipts.

Exact additional final commands (from the repository root):

```text
.venv/bin/python -I -B .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P1/native-entry-proof.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P1/native-final-green
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P1/pure-after-canonical-green tests/unit/recovery/test_cohort_models.py tests/unit/recovery/test_cohort_bootstrap.py tests/unit/recovery/test_cohort_environment.py --timeout 300
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
.venv/bin/pyright scripts/recovery/test_cohort --outputjson
```

All final commands returned exit0. P1/development-summary.json preserves exact
source bindings, original failures, statuses, inventories and static summaries.
This covers approved design §3.1/§4 and master §§49/61–62 with the native deadlines,
source identity and unrestricted-memory obligations retained. No new ADR is added.

P1 is scoped development evidence. P2–P7 continue under the existing inline approval.
General cohort dispatch, original host/Linux owners, named T8/T9 readiness, whole
runner/workflow implementation review and formal acceptance remain open. The new
live profile stays disabled; no paid, AWS, service, protected DB/config, installation,
VM or restart action occurred.

## P2 — registered births and actual waits

P2 adds `births.py`, `templates.py`, `birth_probes.py` and the seven-case
`test_cohort_births.py`; it extends models, mandatory helper, native bridge,
framing, copied-runtime builder and the environment owner. The approved design
§§2–4 and plan P2 are implemented for fixed controls only. The real Popen object,
original argv, sessions, extra descriptors and existing operation timers are
preserved. A durable INTENT and native launch deadline precede construction.
Native private READY/ACK, raw waits and clocks remain separate from the reviewed
production fault prefixes. Only actual consuming wait tuples are appended once.
Unknown constructor/startup facts remain unknown and privately fenced.

Initial pure RED had seven missing-interface failures. The copied-runtime
readonly and same-size/restored-mtime mutation regressions also failed before
implementation. P1 startup measured 1.33–1.47 seconds, which could mask an
original one-second native test. The owned copy is now readonly and an actual
inode/change-time epoch is byte-bound in its manifest. Entry validates that epoch
and freshly hashes critical native/source inputs; the coordinator fully rehashes
the copied inventory before/after execution. Original `.venv` is unchanged.
Actual wrapped child startup is approximately 0.6 seconds. P4 must still prove
the original short timeout behavior; this is not a route-readiness grant.

`P2/native-green-01` passed four birth cases before an overbroad synthetic
all-read fault stalled CPython's constructor pipe; native deadlines terminated
both processes with actual71 and observed cleanup. The final fault probe uses
production-shaped targeted faults and proves they remain active after the private
exchange. `native-green-02` passed all ten birth controls but its final verifier
incorrectly counted the self-excluded manifest. Actual comparison found that sole
extra file and no changed bytes/modes. Both failures remain preserved.

Final `P2/native-final-green-01` passed all ten birth controls and all eighteen
mandatory entry controls with actual waits/natural EOF. Constructor stall retained
an unresolved INTENT, absent invented outcomes and private fence; missing startup
retained UNKNOWN despite an actual separately observed child wait. The native C
build's eight actual jobs passed `-Wall -Wextra -Werror`; later Python/helper
changes reused that exact source/object/binary-verified build. Original and copied
environment byte/mode inventories passed final verification.

Final commands included:

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-execution-20261126/P2/pure-final-green-01 tests/unit/recovery/test_cohort_models.py tests/unit/recovery/test_cohort_bootstrap.py tests/unit/recovery/test_cohort_environment.py tests/unit/recovery/test_cohort_births.py --timeout 300
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
.venv/bin/pyright --outputjson scripts/recovery/test_cohort
```

The native call was `.venv/bin/python -I -B -` with a fixed stdin program calling
`bootstrap.qualify_births(root=root,evidence=p/'native-final-green-01',reuse_build=p/'native-green-01/native-build/build.json')`,
where `p` is this receipt's evidence directory plus `P2`. It asserted exactly ten
birth controls and eighteen mandatory entry controls; actual exit0. The full
command and results are preserved in the execution history and native log.
Pure verification passed **31 cases / 93 phases / four complete owners**, each
actual0/cleanup true/no timeout. Ruff/format554 and strict Pyright260 application
plus11 runner files passed with zero errors. `P2/development-summary.json` binds
source hashes/modes and precise outcomes. General role dispatch, P3 receipts,
P4 original owner qualification, Linux, named reviews and formal acceptance stay
open. No scientific/production source, paid usage, AWS or protected service change.
