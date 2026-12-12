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

P0–P3 scoped development checkpoints are preserved. P4's corrected final-source
checks below pass; its separate named review determines route readiness. P5–P7
continue under the recorded full execution approval. Whole-runner implementation
review and formal acceptance remain open.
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

## P3 foundation checkpoint — task still open

27 November 2026. Receipt/collection/controller contracts, the pytest entry,
original source-program producers, prebuilt guard fixtures and fixed native
metadata controls are implemented as P3 foundations. Normal coordinator CLI
execution and its qualification gate remain unfinished; no general native owner
has run through this route. This checkpoint is not P3 completion or acceptance.

All five original native/report owners retain identical test bodies, assertions
and script expressions by AST comparison. Only three guard-library fixtures opt
into a verified prebuilt artifact when an actual builtin role2 entry is present;
their ordinary build defaults are retained. Original program text is recomputed
from pinned AST literals/f-strings and typed data slots. Persisted startup endpoint
frames now feed the planned `encode_startup(run,birth)` interface.

The six complete deterministic owners passed **55 cases / 165 phases**, each
actual exit0, cleanup true and no timeout. The exact command was the existing
`run_checks.py` recipe with evidence `P3/foundations-final-green-01`, the complete
`test_cohort_models.py`, `test_cohort_bootstrap.py`, `test_cohort_environment.py`,
`test_cohort_births.py`, `test_cohort_receipts.py`, `test_cohort_templates.py`
owners, and `--timeout 300`. Full Ruff lint passed; formatting passed565 files;
configured application strict Pyright260 and additional runner strict20 files
passed with zero errors. A final fixture line-wrap change preserves the entire
AST and every literal; its unexecuted native consumers remain P4 obligations.

Fixed native coordinator startup and initial Git controls passed. The original
ordinary-fence control then failed after three actual successful Git waits: the
unchanged CPython platform routine also requests `uname -p` and `file -b` of the
actual interpreter. Its strict metadata bridge rejected the first request before
a constructor. Root1657 actual wait was `[1657,256]`; all three Git waits were
zero with no-fork READY/ACK and cleanup. The original failed record's
`outer_cleanup_complete:false` also encoded absence of positive refusal; it has
not been rewritten. All597 exact executed source files were preserved separately.

Independent bounded review SHA256
`c71a6255064412d3cbb42eca7b95c60a76bad705dfa08bc5bda6dd65531450ae`
confirmed complete process accounting and a routine P3 correction within existing
authority. The fixed system metadata profile now permits exactly those two
source-derived calls, with executable/stdlib pins, original argv/decoding/stderr
suppression/effective environment, no-fork containment and actual consuming waits.
Only environment hashes are persisted. Default admission and same-boot incident
recovery stay closed.

The single independently reviewed continuation kept the exact owned marker
bytes/inode in place, used a fresh source/runtime/run/deadline binding, and reached
the original supervisor's actual O_EXCL refusal after **five actual tool waits**
(three Git, uname and file), all zero with READY/ACK. There was no pytest birth.
Only then was that exact marker removed. The old failed receipt and all evidence
remain intact. The narrow continuation is single-use, not generic recovery.
`P3/owned-control-final-disposition.json` records the separate outcomes.

The runtime builder and new prebuilt fixture additionally use direct kernel uname
data and the OS product plist, rather than spawning lazy platform helpers outside
the controlled identity path. A failing missing-interface regression then the
complete ten-case environment owner verified this. Historical platform display
provenance is explicitly distinguished from the new tagged native OS observation;
old manifests have no implicit current-observation grant.

The required bounded independent Linux applicability ruling is **NOT_GRANTED**,
SHA256`f54c5bd20bc1c3ebd9c2ffe9b70ad76634dcbc5df2c4f3e2724d90531d1505b6`.
Historical four-case receipts remain valid historical evidence; changed JobStore
transition locking needs fresh Linux execution through the already approved
conditional P5/P6 scope. No installation, download or VM execution occurred.

`P3/foundations-checkpoint-summary.json` binds this interim source. Native birth
consumers must be requalified after the final helper/entry change. P3 completion,
P4 full original owners, P5/P6, named reviews and formal acceptance remain open.
No scientific application, production guard/reaper, AWS, paid submission, protected
service/config/DB or profile-activation change occurred.

## P3 — scoped development complete

28 November 2026. The typed coordinator CLI, exact runtime binding and native
qualification gate are complete at P3 scope. All generic collection/run requests
require actual source/runtime-bound entry, birth and coordinator control results.
Arbitrary executable, shell, owner and path injection are rejected before birth.
The real supplied manifest must exactly match the runtime used to frame startup.
The separate recovery CLI remains unavailable without separately recorded
attended-restart authority and a changed actual boot; no recovery or restart ran.

Final six complete pure owners passed **62 cases / 186 phases**, actual exit0,
cleanup true, no timeout: `P3/pure-final-source-green-01/result.json`. Full Ruff
lint/format566 and strict runner21 passed. Application source remained unchanged
from the full260-file strict pass. The final native fixed tranche passed all
**18 entry +10 birth +3 coordinator controls** at the same runtime/source;
`P3/native-final-fixed-green-01/qualification-result.json` binds the results.
Native C inputs were unchanged and their verified build was reused. Full
original/copied environment inventories and every current source byte/mode matched.

The actual coordinator CLI then collected the complete original guard owner:
**five cases**, actual controller/coordinator exits0, private native READY/ACK,
actual consuming waits and natural lifetime EOF. No original guard test body
ran in this collection proof. The explicit socket/plugin/marker policies remained
active. `P3/first-qualified-collection-01/receipt.json` and its collection inventory
retain all facts. An owned pending subject marker stays as audit evidence; no
global fence remains and no uncertain marker was cleared.

Exact commands are preserved in `P3/final-fixed-proof.py`,
`P3/first-coordinator-collection.py` and their immutable logs/command records.
The pure command used the existing `run_checks.py` with all six complete
`test_cohort_*` owners and `--timeout 300`. Final static commands were
`.venv/bin/ruff check .`, `.venv/bin/ruff format --check .` and
`.venv/bin/pyright --outputjson scripts/recovery/test_cohort tests/fixtures/test_cohort/roles.py`.

P3 implements the approved design terminal/registration/controller obligations
and master §§49/61–62 without changing scientific or production guard/reaper code.
`P3/development-summary.json` binds exact final files and outcomes. P4 full
original owner execution, the neutral worker/launch proof, named host/Linux
dependency reviews, P5/P6 and independent whole-runner review remain outstanding.
This is scoped development, not route readiness or formal acceptance.

## P4 — final host checks passed; named review pending

28 November 2026. The complete original host owners now pass at final source:
**37 cases / 111 phases / five whole owners**: guard5, supervision21, liveworker7,
bundle identity1 and record projection3. Every owner was freshly collected and
executed sequentially through the qualified actual coordinator. Root waits were
zero with natural lifetime EOF, unchanged source/environment and no forced drain.
The new complete native qualification owner passed **two cases / six phases**
while reopening those native artifacts. Six complete pure owners passed
**68 cases / 204 phases**. Native fixed controls also passed18entry,10birth,
3coordinator and3host canaries. Named dependency readiness review is still pending;
this is not whole implementation review, Linux readiness or formal acceptance.

P4 adds `host_canaries.py`, `host_proof.py`, `neutral.py` and
`tests/integration/test_local_cohort_qualification.py`; it extends the helper,
closed source producers/contracts, metadata traversal and targeted regression
owners. All five original test bodies, assertions and program expressions are
AST-identical to T7; production guard, native bootstrap/reaper, worker, launcher,
JobStore and locked dependencies are byte-identical. The only original fixture
changes remain P3's explicit prebuilt guard fixture.

The neutral proof uses the actual `create_launcher -> launch.main -> worker.main
-> JobStore` path with an isolated nonsecret fixture configuration explicitly
setting deadline60 seconds, inside300 seconds with cleanup reserved. A fixed
source-bound callback is installed by the mandatory helper but invoked only at
the actual post-native-ACK application call. Its native guard was ready; actual
worker exit1 and original supervisor wait/cleanup were observed; JobStore ended
failed with no formats, worker result or model attempts. This proves the neutral
transport boundary only, not T9's later typed error or a novelty report. Protected
live1800-second settings were untouched.

Fixed original competing-reaper and hard-parent-death assertions passed. The
competing inner result remains exitNone/cleanupFalse with its fence despite the
separate actual consuming tuple. The exact intentional orphan retains an absent
terminal receipt and unknown individual status/reaper; the original marker,
actual supervisor kill/wait, worker-lock reacquisition and fence assertions ran.
No outer guardian lease loss/deadline intervention supplied that result.
Kernel fork/spawn denial and socket denial also reached actual policy code.

Several failed controls are preserved rather than relabeled. The initial fixed
host environment omitted pytest's autoload-disable variable; duplicate plugin
registration prevented its held-GIL body. A precise environment regression failed
then the complete bootstrap owner passed after the correction. The first complete
guard owner then recorded3FAIL/2PASS because the source factory looked for its
body assignment outside the original try block. Three captured original programs
failed exact pure reproduction before the specific source lookup fix; no original
program or assertion changed. A fixed fork/exec witness later hit a two-writer
marker race. Its deterministic child-branch regression failed; only the parent
now writes its marker while the child still performs real fork/setsid/exec.
Exact source snapshots and original statuses/cleanup remain for each attempt.

Crucially, all37 original cases passed at an earlier helper, but the new complete
qualification owner correctly recorded1PASS/1FAIL: the original one-second TERM
resistance control exited-15, indicating startup masked its intended body. No
readiness was granted. A bounded read-only profile measured the metadata epoch
walk at0.478 seconds. Replacing repeated Path/stat traversal with DirEntry scanning
kept every inode, device, mode, size, mtime, ctime, symlink target and path field
identical to the existing frozen epoch, reducing that check to0.200 seconds.
Fresh critical hashes and complete before/after byte inventories remain mandatory.
The final unchanged one-second test now actually required KILL(-9), with native
READY/dispatch, timeout and cleanup confirmed. No timer was reset or extended.

Final evidence is `P4/native-preflight-green-05`,
`P4/original-host-owners-green-04`, `P4/qualification-owner-green-01`, and
`P4/final-pure-green-01`. Exact finite operators are preserved as
`P4/native-preflight-proof-05.py`, `P4/original-host-owners-proof-04.py`,
`P4/qualification-owner-green-proof.py`; the pure command is the existing
`run_checks.py` recipe with all six complete recovery owners and `--timeout 300`.
Full Ruff passed, format checked570 files, strict infrastructure24 and configured
application260 reported zero errors. `P4/final-source-reconciliation.json` joins
all603 executed source bytes/modes and confirms original/production preservation.
`P4/development-summary-pending-review.json` records the exact scoped outcomes.

Linux still requires the separately approved P5/P6 work after its negative
independent applicability ruling. No installation/download/VM has run. AWS, paid
providers, protected service/configuration/DB, live profile activation and restart
remain untouched. Whole-runner/workflow review and formal acceptance remain open.


## P4 correction — actual per-interpreter evidence, 28 November

The initial independent named review preserved one Important finding, P4-NH-01:
the report route lacked the design §5 observation from each actual fresh report
interpreter. Startup-control observations alone did not fulfill that requirement.
The initial review remains at `P4/independent-named-host-readiness-review.md`, SHA256
`7c7e21e2abb7f1da741bbfa797b3a9f2cf2aec4529b423ee45463fc882b598fe`.
It granted only the neutral Darwin worker route at its exact older source; its
report disposition was BLOCKED. The preceding P4 results above retain that source.

The correction adds `scripts/recovery/test_cohort/interpreter.py` and
`tests/unit/recovery/test_cohort_interpreter.py`, and extends the immutable models,
mandatory entry helper, birth journal, qualification and receipt verifiers. Before
payload and native READY/ACK, every fresh interpreter writes a private record of
its actual executable, version, prefixes, loaded libpython, flags, module origins,
Pydantic version, PID, argv digest, requested hash-seed environment, effective seed
mode and built-in string hash. The original stdout/program/argv/env/inner timers
remain intact. The parent seals the record SHA256 into birth outcome evidence;
collection and owner verification reopen and validate it. Report children must
match the real same-source/runtime seed-1/seed-2 reference hashes. `-I` continues
to ignore seed environment; its observation does not claim a deterministic seed.
Older birth artifacts remain readable but cannot supply missing current proof.

All11 new missing-interface tests first failed, then passed. The complete seven
affected pure owners passed79 cases/237 phases with actual exit0 and cleanup true
in `P4/interpreter-final-pure-green-01`. The only later source edit annotated the
local collection-roots list for strict typing. Its complete old source is retained;
`P4/collection-typing-bytecode-equivalence.json` proves identical function bytecode,
names and variables. Those pure receipts are reused with this explicit relevance
comparison, not relabeled as a fresh execution. The first strict result's eight
unknown-type diagnostics and the fixed-control run launched before that result
was inspected remain preserved. The typed source then passed strict25 files.

At final source inventory SHA256
`7084463e659834afdcf3c03ea45f2c7cfdf60e912eb3de94c7a14f58f5fb8ad9`,
runtime manifest SHA256
`fba43746ec1f8941abc3bcb4a885dcf41ba64b55769d6ddf5ec8e75b66df98dc`,
all18 entry,10 birth,3 coordinator and3 host fixed controls passed. Five freshly
collected complete original owners passed37 cases/111 phases. Their actual report
records include seed1 hash4524624833977990533 and seed2 hash7970027141055945097;
the native verifier checks each child's own sealed record. The complete integration
qualification owner passed2 cases/6 phases, including the unchanged one-second
TERM-resistant body actually requiring exit-9, native READY/dispatch and cleanup.
Actual root waits, natural EOF and no forced drain are preserved in each receipt.

Exact final commands, with `R` equal to the execution-evidence directory named
at the beginning of this document, were:

```text
.venv/bin/python -I -B R/P4/native-preflight-proof-07.py
.venv/bin/python -I -B R/P4/original-host-owners-proof-06.py
.venv/bin/python -I -B R/P4/qualification-owner-green-proof-03.py
.venv/bin/python -I -B R/P4/diagnostic-final-reconciliation.py
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --outputjson
.venv/bin/pyright --outputjson scripts/recovery/test_cohort tests/fixtures/test_cohort/roles.py
```

All completed with exit0 in the required host observation environment. The first
read-only reconciliation invocation inside the workspace sandbox could not read
the actual boot-session identity; the unchanged operator completed under the
approved read-only escalation. Ruff passed,572 files were formatted, configured
strict Pyright260 and infrastructure strict25 reported zero errors. Final closure
`P4/diagnostic-final-source-reconciliation.json` reopens all605 source bytes/modes,
all copied runtime bytes/modes/links, the five actual owner receipts and integration
receipt. Original owners are byte-identical to the initial review snapshot; its
prior T7 AST comparisons and production/locked-input byte pins remain valid.

The separate correction review is required before route consumption. Linux remains
BLOCKED after its independent NOT_GRANTED applicability review: changed JobStore
locking requires fresh actual Linux worker evidence through approved P5/P6. P7
whole-runner review and T8/T9 feature proofs remain open. No new ADR, paid calls,
AWS activity, protected service/DB/configuration change, live-profile activation or
restart occurred. The136 used calls/33 unused capacity remain unchanged, with no
new paid submission authority and no completed live novelty assessment.

The correction reviewer inspected the source and reported no new blocking source
issue so far, then hit an account usage limit before writing the final disposition.
`P4/independent-correction-review-interruption.json` preserves that incomplete
review. It supplies no new grant. All605 corrected source inputs are separately
retained in `P4/corrected-source-preservation`; the passing development receipts
remain valid at their recorded source. Independent review will resume when
available; separately approved P5 preparation may continue meanwhile.


## P4 named correction closure

The independent reviewer resumed after the subsequent user continuation and wrote
`P4/independent-named-host-readiness-correction-review.md`, SHA256
`f8f9d1981f94bc4644f79b88ccc172e6e3811fc2c95068be6fc929534b3a1082`.
It closes P4-NH-01 and grants **A report** and **B Darwin worker/launch/JobStore**
`QUALIFIED_FOR_NAMED_ROLES` at the immutable corrected source checkpoint
`e18ade78f53c22427a6f3e2327d926552ddbd9f7`, tree
`f04323e878a7f60823aaba7ca8b01648f3144a61`, and native07 runtime identified above.
No unresolved Critical/Important finding remains in that bounded review. The
initial review and quota-interrupted review attempt remain preserved history.

The reviewer independently checked34 fixed controls,39 native cases/117 phases,
56 sealed owner/collection interpreter records, five actual report seed/hash
records, unchanged negative/neutral outcomes and the79-case pure reuse. The
checkpoint's complete bundle and new bare restore have matching HEAD/tree;
`P4/corrected-checkpoint.json` records that proof. `P4/development-summary.json`
records the scoped completion and limits. No new ADR or owner decision was needed.

Linux remains BLOCKED and P7 whole-runner implementation review remains OPEN.
Later P5 additions are excluded from the P4 grant; their presence cannot silently
change its source identity. Before later consumption, current-source relevance,
affected runtime qualification and the approved P7 handoff remain required. T8
v3/schema10/archive semantics and T9's actual typed failure are still future work;
the neutral fixture and existing report owners replace neither. Formal acceptance
and positive live novelty assessment remain open. All paid/AWS/protected-state
restrictions above persist.


## P5 preparation in progress — no provisioning claim

P5 currently adds `scripts/recovery/test_cohort/{provision,provision_models,linux}.py`,
`tests/unit/recovery/test_cohort_linux.py` and a nonsecret exact owner-record test
fixture. The latter tests parsing; it creates no runtime execution authority. Common
host helper/birth/receipt code, application code, production guard/reaper and locked
dependencies remain unchanged. These new P5 files are outside the P4 grant.

The implementation validates exact manifest/approval bytes and scope, immutable
input/receipt contracts, publisher formula/keg/architecture metadata, dependency
order and bottle version/revision/platform names; it streams SHA256 before exclusive
artifact publication, preserves mismatched partial bytes, prevalidates tar paths
and applies the data extraction filter, preserves old kegs/unrelated links, clips
each actual stage/job to the approved budget, retains unknown installer observations
and builds only the fixed helper-free offline TCG argv. `stage_artifacts` refuses
operation without actual scope context, common lock, matching durable fence and
active default-signal kernel deadline. Full `provision_linux` orchestration and
installation/media assembly remain unfinished; no active execution context exists.

Test-first evidence is `P5/pure-red-01` -> `pure-green-01` (18 cases),
`stream-and-budget-red-01` -> `stream-and-budget-green-01` (22 cases),
`dependency-order-red-01` -> `dependency-order-green-01` (27 cases), and
`authority-metadata-red-01` -> `authority-metadata-green-02` (35 cases).
Each complete GREEN has actual exit0 and cleanup true. The eight last missing-API
REDs were followed by a real32PASS/3FAIL: the new authorization model incorrectly
used64-character content digests for40-character Git commits. Correcting that type
preserved the original approval bytes; the full35-case owner/105 phases then passed.
No failed receipt was overwritten. The earlier27-case source's later formatting
is explicitly full-AST-equivalent in `P5/dependency-format-ast-equivalence.json`.

Final current commands used the existing `run_checks.py` finite recipe, destination
`R/P5/authority-metadata-green-02`, complete owner
`tests/unit/recovery/test_cohort_linux.py`, and `--timeout 300`; no live network is
allowed in that owner. Affected Ruff lint and format checks passed four files;
`.venv/bin/pyright --outputjson scripts/recovery/test_cohort tests/fixtures/test_cohort/roles.py`
reported28 files/zero diagnostics in `P5/authority-metadata-pyright-02.json`.
`P5/authority-metadata-summary.json` and `preparation-35-source` bind the exact scope.

A separate bounded read-only no-fork publisher HEAD preflight returned HTTP200 for
the exact approved Ubuntu image and Linux uv wheel URLs. It read zero artifact-body
bytes and verified no content digest. `P5/publisher-head-preflight.py` and its JSON
preserve the exact request/status records; this is availability evidence only.
No artifact staging/download, Homebrew modification, installation or VM has run.
The P5/P6 actual proofs and P7 review remain open under the existing full approval;
no new ADR, paid/model/search call, AWS or protected-state change occurred.


## P5 input components — 68 complete cases, construction still pending

The current input-component checkpoint adds `wheels.py`, `media.py`, their two
complete unit owners, an exact relevant-field projection of the frozen publisher
metadata, and corrections to `provision.py`/`provision_models.py` and their owner.
The complete three-owner final run passed68 cases/204 phases (48 preparation,
11 wheel selection,9 NoCloud media), each actual exit0, cleanup true and no timeout.
Its exact command was the existing `run_checks.py` recipe, destination
`R/P5/input-components-final-green-01`, the three complete
`tests/unit/recovery/test_cohort_{linux,wheels,media}.py` owners and `--timeout 300`.
The literal command/log/receipts are retained in that evidence directory. Full
Ruff lint and format checks pass580 files; strict infrastructure/fixture checks
report30 files and zero diagnostics. No application or locked-input byte/mode
changed from the independently reviewed P4 source. Exact new file/source pins
are in `P5/input-components-summary.json` and `input-components-source`.

Wheel selection requires a matching frozen-export SHA and uv.lock SHA for a wheel
compatible with the pinned CPython3.12/aarch64/glibc guest; it rejects Windows,
macOS, x86, musl, wrong Python ABI, sdists, unlisted registries/URLs and hash/version
mismatches. The actual aarch64 manylinux-boundary regression first failed, then
passed after correction; the initial missing API RED remains preserved. The
NoCloud writer uses ordinary file I/O for a CIDATA ISO/Joliet image with exact
flat names, dual-endian extents, readonly/exclusive publication and actual input
byte/epoch checks. Its nine missing-interface REDs precede the final wire/payload,
reproducibility and preservation checks. Primary layout references are linked in
its source. Actual guest mounting and NoCloud boot remain mandatory P6 evidence;
these unit checks do not qualify Linux. An earlier media command omitted the
runner path and exited2 before any test; its log is preserved as operator error.

The provisional equality between an embedded `.brew` formula and full published
Ruby source was incorrect: Homebrew strips the bottle block from the build copy.
The corrected inspector requires both the approved bottle archive and separately
pinned official source. It matches extracted formula/receipt bytes to unique
regular members of that verified archive and records independent embedded,
official, archive and receipt hashes. Changed archive/source/extracted metadata
and all previous architecture/version/namespace faults remain rejected. Four new
REDs preceded the complete39-case GREEN. The tar I/O protocol typing error and
its corrected explicit streaming hash are retained with exact source/results;
no installed/staged real metadata artifact was reinterpreted.

The first cache-path fixture guessed a first-letter shard and passed synthetic
checks. Applying it to the actual frozen snapshot rejected the five `lib*` sources,
which use `Formula/lib/`. Two real-data REDs reproduced the error. The fixture is
now an exact relevant-field projection of the approved snapshot, and source URLs
use its validated canonical path at the frozen core commit, with unchanged source
SHA. No alternate/latest path/version or weaker checksum is selected. The failed
metadata-binding attempt wrote no artifact and changed no host package.

The separate independent metadata scope review is
`P5/independent-metadata-scope-review.md`, SHA256
`e5d754a8364c6de30b3bec87bfaea8895f3ad4cf004d8890d301e5d4fecf49a6`.
It confirms these relationships fit the existing P5 authority and requires no new
owner decision. `post_install:false` retains its legacy Ruby-method meaning;
the frozen snapshot separately declares a gnutls certificate symlink and glib
modules directory. The exact companion binding is
`P5/frozen-declarative-actions-v1.json`, SHA256
`a722acb3dc0708a3003b92c3250976afb9ccc231e36d94be80068b97596e44c5`,
bound to the unchanged manifest, snapshot, core commit, versions and approval.
It is NOT_EXECUTED and records destination/parent facts as not yet observed.
Actual collision/parent checks, no overwrite, no service, old-keg/prefix preservation
and observed completion remain required before these actions execute.

No actual artifact body was downloaded, no Homebrew package/prefix was changed,
and no VM ran. Full finite `provision_linux` orchestration, trusted installer/media
command closure, protected-prefix reconciliation, offline bootstrap and P6 remain
unfinished. In particular, standard Homebrew pour-error cleanup can remove a partial
new keg; the eventual trusted wrapper must honor the approved no-rollback rule,
not invoke that default silently. P7 independent whole implementation and separate
source/platform readiness reviews remain open, as do T8/T9 and formal acceptance.
No scientific/native gate, production guard/bootstrap/reaper, protected state,
paid-provider accounting, AWS or restart authority changed.


## 28 November: owner redirects work to the local Mac product

The owner instructed: “dont focus on operating systems please. I wnt be runnongg on aws anymore”. P5/P6 provisioning, installation and VM implementation have stopped. No installation, artifact-body download or VM execution occurred. AWS remains stopped and must not be contacted. The approved runner plan expressly permits host-only P0–P4 execution with P7 closing only the chosen scope. Existing P5 components at `289ddb32a1eb2cf6e8591f210ee969447cff0a6d`, their 68 passing cases and all original evidence remain preserved. The unimplemented seven-case post-install RED specimen is byte-preserved outside test collection in the ignored P7 evidence directory; its missing-module failure is not a pass or completed implementation.

Current source reconciliation independently recomputes all 605 reviewed P4 files at identical bytes/modes, all 8,097 copied-runtime entries, native source/object/executable/libpython/SDK settings pins, and unchanged T7 application/locked inputs. Current 615-file inventory `f86a2932e5f8e2790b667d695f443334ebb43d6aea592bdf9ffd5880587ea8a9` adds only ten isolated P5 files, with no static imports from the P4 source into the new modules. This reconciliation is not a native rerun or automatic source-grant transfer. Evidence: `P7-host-only-20261128/source-reconciliation.json` under the existing runner execution evidence directory.

Exact new static commands: `.venv/bin/ruff check .` PASS; `.venv/bin/ruff format --check .` PASS (580 files); `.venv/bin/pyright --outputjson` zero errors (260 files); `.venv/bin/pyright scripts/recovery/test_cohort --outputjson` zero errors (29 files). Host implementation review and separate current-source named route applicability are distinct P7 obligations; their outcomes are recorded below when complete. No unchanged native owner or T7 444-case campaign was repeated for these documentation/source-relevance checks.

Next product work is T8 explicit bundle-v3/native report acceptance and the nonmutating saved-schema10 reader, followed by T9 local Mac composition and actual typed-failure/full recorded workflow proofs. Linux-only `run_job` proof is deferred and supplies no Linux support claim. New profile remains disabled; no paid submission is authorized. Whole feature review and formal acceptance remain open.

P7 chosen host handoff is complete. Distinct independent implementation review PASS, no Critical/Important findings (`independent-host-implementation-review.md`, SHA256 `1ff7f358eca9ad24d13e01b37ba5442b4b0a9ddbf6b7af09c5bdc5df642cd11a`); separate current-source A/B development applicability GRANTED (`independent-current-source-route-applicability.md`, SHA256 `78aec515d29085b15daa3b80695854c698818229bdb74233da5960ee33c8753e`). Linux does not block T8. Clean checkpoint `742768989bf5bdd091bebd2934e4d78159e470d4`, tree `aa34cdda8e9f4f9b04fcd4d0c505014419a47c38`, full local bundle SHA256 `8198d4f30bd44417cbfbb8af72ce456d349577ff055ef229be8fb14814087d3c` and new bare HEAD/tree restore verified. These are host development readiness and host implementation-review outcomes, not whole design or formal acceptance. Freeze the final relevant T8 source and obtain fresh runtime/fixed-entry qualification before native feature dispatch; do not rerun 615 now only to invalidate it with T8 edits.
