# Replacement local verification routes

24 November 2026. Proposed architecture, revision 2; independent revision review
and owner design approval pending. Current application checkpoint is
`e46dbfb80dbda3f4d5e9a86f129a4b2b8f895a52`. The owner's “do it” authorizes the
focused replacement design and independent review. It does not approve this unseen
document, an implementation plan, execution, installation or a paid assessment.

## 1. Purpose and limits

Unblock the complete T8 cross-process report proofs and T9 Darwin/Linux control
proofs in the approved [workflow plan](../plans/2026-11-21-private-alpha-workflow-correction-implementation-plan.md).
Keep AWS stopped, the new profile disabled, all 26 failed jobs/evidence intact and
all provider calls offline. The 444 passing T7 cases need no repeat for this design.

Master §§31–38/49/61–62, ADR-041–044, AGENTS §§1–2/9–10 and every original native,
scientific, legacy-byte and export assertion remain governing. Production
`macos_guard.c`, bootstrap allowlist, READY/ACK, lease and reaper behavior stay
unchanged. No memory caps, pressure/headroom/swap/paging vetoes or historical
Phase3A campaign. Formal acceptance and whole-change review remain OPEN.

The previous VZ design and independently supported negative feasibility result
remain preserved. This proposal neither claims a VZ owner-death primitive exists
nor presents a third VM-manager variation of that assumption.

## 2. Approaches and author recommendation

| Approach | Result and tradeoff |
| --- | --- |
| Another VZ manager, PID/kqueue observer, or existing VM CLI | Reject for this task: no demonstrated external lifetime authority closes the already reviewed gap. |
| New privileged tracing service, arbitrary Darwin descendant sandbox, remote CI or another computer | Reject for this bounded local scope: additional privileges/platform or external-source authority; existing tests do not need arbitrary untrusted programs. |
| A closed set of trusted host Python control programs, plus one owned QEMU TCG Linux process | Author recommendation. Keep actual production child/reaper operations. Add a mandatory native interpreter entry, source-bound descriptor lifetime, explicit crash quarantine and small qualification controls. Linux software emulation has a process-owned CPU lifetime instead of an opaque VZ guest. |

This is the author's selection for review, not an owner-approved architecture.
It is a test-only route for enumerated, trusted executable code, not containment
for arbitrary Python/native programs. Retrieved/model content remains data and
never receives control-program execution authority.

## 3. Host process cohort and mandatory entry

Revision 1 and its NO_GO review remain preserved. Revision 2 removes optional
`.pth` authorization entirely. It also adds a native deadline before the first
blocking constructor and separates outer quiescence from missing inner status.

One fresh, single-threaded coordinator owns the common Git resource lock and one
unreaped direct pytest-controller child. A unique durable fence precedes **every**
possible birth. Record machine/boot identities, source/environment/recipe identity
and absolute monotonic deadlines before spawn. Every applicable demanding entry,
including ordinary Darwin `_admission`/guard dispatch, must reject that retained
fence under the same lock. A free lock does not override a fence.

### 3.1 Native entry, actual interpreter and authorization order

Build one small, test-only native CPython embedding executable in a separate copied
locked environment. Use the installed Python 3.12.13 `libpython3.12.dylib` and
headers; they were located read-only, not built or executed for qualification.
The front door is the **real new executable**, including `sys.executable`, never
an alias or false identity for the existing uv Python. Keep original test command
source and standard `-B -c` / `-I -B -m` argument semantics. Pin the executable,
libpython, startup files, dependencies, actual prefixes and module origins. No
production interpreter, private venv/config or bootstrap module is replaced.

C entry performs primitive role/descriptor/run-capability checks and installs its
native guardian before Python initialization. It privately duplicates and retains
the lifetime writer in native storage; no Python object owns that private pin and
no API releases it before process termination. A separately passed public writer
survives actual fork/close-fds/exec so the next image can establish its native pin.
The complete fixed source/native-startup closure may not close or overwrite the
private pin, transfer it out of the cohort or create an unregistered process.
Neither Python wrappers nor this design secure arbitrary hostile native code.
Uncovered native descriptor manipulation or spawning is a NO_GO.

Use documented `PyConfig_InitPythonConfig`, argv configuration,
`Py_InitializeFromConfig` and `Py_RunMain`. Let normal argv parsing implement `-I`
and Python environment/seed behavior; do not force isolated mode or override hash
seed. Python initialization may run only the pinned standard/site startup closure,
which is audited to launch no children or test/application payload. Before calling
`Py_RunMain`, C explicitly imports and invokes the exact mandatory cohort helper,
checks its result and origin, and completes role authorization. Missing helper,
ordinary import error, wrong endpoint/role, invalid/lost ACK or initialization
failure terminates nonzero **without Py_RunMain**. An omitted `.pth` cannot bypass
this gate because `.pth` is not the gate. No normal exception is silently ignored.
The independent payload-side marker must stay absent for each startup negative.

Report roles also load/verify/install the unchanged native no-descendants guard
before Python payload. Controller, native-guard-probe and production-worker roles
receive only the separate cohort lifetime guardian at this stage. They do not get
synthetic production guard readiness. Original probe code or `macos_child` must
still install and acknowledge the real production guard. The direct-worker
negative therefore remains genuine.

Each actual child gets a private startup channel passed before exec. The child
validates its role/descriptors and mandatory helper, then sends cohort READY and
waits. Its actual parent records BORN/READY and sends the separate cohort ACK
before user/test/application dispatch. The source-bound role/argv manifest allows
only the enumerated command/script digests and the real new executable. No shell,
`-S`, executable override or arbitrary native helper is allowed. This handshake
never replaces production native READY/ACK or expands its module allowlist.

### 3.2 Birth accounting, original faults and finite launch

The mandatory helper wraps real Popen construction to preserve public lifetime and
startup descriptors in `pass_fds`, validate role/arguments and persist INTENT before
creation. No fake subprocess, parent or return object; preserve sessions and actual
wait ownership. No extra wait/reap is introduced. Python fork/exec denial is not a
substitute for the native guard probes. Outside those already-guarded negative
probes, allowed host births use only the audited Popen paths.

The coordinator itself uses the native entry. Its independent C guardian is active
before its **first** Popen and every trusted parent arms a native per-launch deadline
before entering real construction or a startup exchange. The guardian reads the
actual native monotonic clock and the separate lease; it does not schedule Python
callbacks or depend on the GIL. A constructor blocked on CPython's exec-error pipe
can therefore end the supervisory attempt finitely even before a Popen object is
returned. A pending birth, unknown reap or dead writer remains INCOMPLETE/fenced.
A pre-exec descendant may still require attended recovery; no automatic termination
of every pre-entry failure is claimed.

Bound startup separately within the fixed enclosing owner: proposed maximum
5 seconds per host birth, clipped by the remaining native/owner deadline and
reserved cleanup. The original `run(timeout=90/60/30/15/5/...)` semantics and actual
operation results remain visible; those Python timeouts start after construction.
Do not claim that their unchanged arguments include added handshake time. Record
construction, handshake, original operation and teardown independently and include
all of them in the enclosing finite budget. Never reset the real production
supervisor's existing timer or the saved-scale operation clock. A startup overrun
fails the route, not a native semantic test fabricated as passing.

Cohort clock, private reads/writes and framed ACK records use independent native
operations/descriptors. Original tests still patch their actual production
`os.read`, `os.write`, `os.kill`, `os.waitpid` and `time.monotonic` paths, including
the original production authorization byte. Cohort framing is disjoint. An
observational wait wrapper can append only the tuple from the actual consuming
call and return it unchanged: no second wait, signal substitution or status repair.

Use a new test-only pytest-controller entry and explicit route identity such as
`darwin-trusted-test-cohort-v1`. Reuse pure phase accounting, not a false old root
policy claim. Do not bypass `pytest_child` checks. Only actual guarded leaves may
claim `darwin-no-descendants-v1`. A copied deferred T9 injection is installed by the
mandatory helper and can execute its callback only at the approved post-native-ACK
application boundary, never as a startup action.

Use the existing qualified guard binary/receipt through an explicit test fixture
helper. Default fresh-build fixtures outside this route stay intact. The three
owners' original test bodies/assertions remain; avoid an unobserved compiler
subtree during a cohort. Review binary/source/compiler/OS applicability and run
all five native guard controls before consuming the new entry. This is no claim
that the builder's fresh-compilation branch was rerun. Initial construction of
the native test entry is a separate bounded, source-pinned trusted-tool bootstrap
step in the later plan, not an already-qualified arbitrary pytest execution route.

## 4. Terminal evidence, failures and recovery

The coordinator retains the lifetime pipe's read end and closes its public writer
copy after root creation. Each allowed process's native pin stays open until
irreversible termination of covered user execution. Natural EOF plus that
qualified retention/source contract proves aggregate user-execution quiescence;
EOF alone does not prove death, individual exit status or reaping. The native pin
is not released by Python finalization. Cover fork/close-fds/exec, stdio collisions,
private-pin overwrites and source/native imports in the finite qualification.

A passing owner requires exact fresh complete inventory; every actual phase,
subtest and session result; actual zero pytest exit; the coordinator's raw wait
for its owned controller; resolved births and validated startup/role records;
unchanged source/environment; natural EOF before forced cleanup; and every
original assertion and required inner result. An unexpected survivor after root
exit defeats PASS even if later killed. Missing required child results cannot be
replaced by EOF. No signal after direct-child reap, PID discovery/kill, fabricated
status, process-group snapshot or heartbeat-based cleanup inference.

| Actual case | Required distinct retained evidence |
| --- | --- |
| Normal report/controller/worker flow | Original subprocess/production results and required statuses, actual native READY/ACK where applicable, root raw wait, all pytest phases and independent natural witness. |
| Deliberate competing reaper | Actual consuming raw tuple if observed, while production retains `exit_code=None`, false inner cleanup and its inner fence. Neither is rewritten to match the other. |
| Hard supervisor death with held-GIL orphan | Actual supervisor kill/wait and original marker/worker-lock-reacquisition/fence assertions. The worker terminal supervision receipt is **absent**, not a fabricated cleanup-false JSON. Orphan exit status/reaper stays unknown. Separate natural cohort witness may establish only outer user-execution quiescence. |
| Unexpected missing result, pending birth, invalid instrumentation or timeout | Owner INCOMPLETE; preserve actual/unknown facts and retained global fence if cleanup remains uncertain. |

**Owner decision A:** permit the limited outer quiescence predicate for the exact
hard-parent-death test while orphan status/reaper remains permanently unobserved.
This is separate from original assertions, expected negative inner evidence and
recovery. If individual orphan status/reap is required, this candidate is NO_GO
for that owner. Approval may not retroactively change an interrupted run.

On cancellation/timeout, signal only the still-owned unreaped direct root, close
the report/cohort lease and use the finite reserved drain. Native guardians provide
an independent termination attempt. Lost ownership or lack of EOF is not success.
Preserve INCOMPLETE and quarantine; all local demanding admission paths must stop.

**Owner decision B:** coordinator death, lost lifetime observation or an unresolved
pre-entry birth may require an attended Mac restart before testing resumes. This
is deliberately different from the rejected automatic VM-stop guarantee. Persist
originating machine and boot identities **before spawn**. After preserving evidence
and an owner-authorized restart, a separate recovery procedure verifies the same
machine and changed kernel boot-session UUID under the common admission lock,
archives the fence and records recovery, without upgrading the interrupted run.
Boot-session UUID was read on this host after read-only sandbox escalation; verify
it again on recovery. No reboot or fence clearing is authorized now. A disappearing
PID, released lock, due deadline, guardian expectation or elapsed time is insufficient.

## 5. T8 report and identity route

Run complete original `test_bundle_identity.py` and
`test_record_projection_policy.py` through the trusted controller. Their original
`-B -c` command source and effective `PYTHONHASHSEED=1/2` stay intact in the actual
new interpreter. The native entry accepts only pinned report script digests and
installs the **unchanged** native no-descendants guard before payload with the
separate coordinator-owned lease. Readiness/ACK uses private evidence, never stdout.
The actual guard remains authoritative; there is no broader production bootstrap
module allowlist or fake subprocess result.

Record each fresh interpreter's real executable, version, flags, module origins,
seed and actual built-in string-hash diagnostic. Cheap seed qualification verifies
repeat seed-1 stability and different seed-2 diagnostics; original native identity
assertions and future v3 proof remain independent and unmodified. Workers using
`-I` continue to ignore Python seed environment variables. Preserve ordinary CLI
configuration parsing; no forced seed or isolated-mode override.

The future v3 owner must build real native batch parents/checkpoint/items/frozen
findings/report, then perform native accepted reload in distinct seeded processes.
Retain accepted IDs, complete parents, native projections, all three exports and
unchanged read-only DB/sidecars. T8 still needs its nonmutating schema10 reader;
preserve original saved archive/database/golden hashes. No v3 implementation is
authorized by this design.

## 6. T9 Darwin and typed-failure route

Run complete original `test_macos_guard.py`, `test_macos_supervision.py` and
`test_macos_live_worker.py`; qualify the new fixture consumption first. Original
controller scripts still execute actual `run_guarded_module`, native bootstrap,
kernel guard, lease and raw reaper. Controller and direct unbootstrapped-worker
roles get the separate native cohort guardian only, **not** a synthetic production guard. The direct
worker negative therefore remains a real negative.

The planned typed-failure owner retains actual `worker.main`, launch, JobStore,
native READY/ACK, redaction, precedence and absence of downloads. Its separate
hashed deferred application-boundary injection runs only after native readiness;
it is not a production dispatch flag. Before T9 code, qualify that runner/injection
shape with a tiny neutral boundary failure; this is not evidence for the future
typed planner failure. The actual typed failure/native JobStore proof is still
required after implementation. Pin an explicit small test-only inner controller
allocation in the later plan; protected live settings and the real 1800-second
assessment deadline stay unchanged.

## 7. Actual Linux: one owned software-emulation process

First allow a bounded independent exact-source applicability review of original
four-case worker evidence. It is not currently granted: JobStore locking changed.
This design does not depend on that review succeeding. Otherwise use a pinned
QEMU `qemu-system-aarch64` TCG Linux guest for those four cases and focused runner
controls only. Do not put the large report/saved-scale workload in emulation.

Use explicit `tcg,thread=single`, versioned `virt` machine and named compatible CPU,
no HVF/VZ/KVM fallback, no daemonization, migration, icount, external devices,
vhost-user, passt, virtiofsd or helper processes. Before exec, a fixed trusted
launcher installs a separate host sandbox denying **process-fork** and fails closed
if unavailable. It permits the one fixed QEMU exec; production guard is untouched.
No guest or backend can fork a host helper. The coordinator keeps the exact QEMU
process as an unreaped direct child. Its actual exit/reap ends the software vCPU
threads; QMP/CLI success or heartbeat loss is not the cleanup boundary. This is an
architectural inference from TCG's documented in-process execution model and the
new no-fork condition, requiring tiny qualification before the Linux owner.

Prepare a powered-off Linux arm64 image and locked Linux Python dependencies only
under later explicit provisioning authority. Pin actual image/runtime/wheel hashes
and label results as the actual Linux guest, not historical Ubuntu/x86 evidence.
Transfer only an allowlisted secret-free source/dependency image. No host shares,
private configs/databases, .aws, credentials or prior private journals. Test mode
has `-nic none`, no host network backend, no auto-downloads and explicit offline
pytest plugins/socket restrictions. Serial/block-device artifact exchange uses
fixed paths, bounded protocol schemas and validated hashes, never returned shell
commands. All four original worker behaviors and original inner timeouts remain.
Record guest and host monotonic timing; no virtual-time acceleration/replay.

Normal teardown requires actual QEMU exit/reap even if guest poweroff was reported.
Forced exit can prove containment ended while leaving guest tests INCOMPLETE.
If the host owner dies and exit evidence is lost, retain the same crash fence and
attended-restart recovery; do not manufacture external backend lifetime authority.

## 8. Finite go/no-go and exact owner mapping

| Obligation | Candidate route and preserved proof |
| --- | --- |
| Original T8 two owners, and new v3 cross-process native proof | Host controller + guarded report children; real seeds, native closure, original assertions and exports. |
| T9 three Darwin owners and new typed-failure owner | Host controller + actual production child policy/reaper; expected negative receipts preserved. |
| Four Linux worker cases after shared JobStore change | Independent applicability grant if justified; otherwise actual offline TCG Linux execution, all four cases. |
| Saved-scale assessment, other compatible owners | Existing ordinary qualified Darwin leaf; 2100-second outer/1800-second operation and all combinations unchanged. |

One bounded qualification tranche precedes heavy/native consumers: endpoint identity
and early-close/dup/missing-helper or initialization failures before payload; actual
pass-fds inheritance through fork,
setsid and exec; pre-startup hang; fast exit and pending-birth owner death; held-GIL
native-guardian/lease controls; deliberate competing reaper and exact negative-field
preservation; seed diagnostics; all-route fence exclusion; offline enforcement;
QEMU no-fork enforcement and exact process-reap containment. Failures that lack
cleanup remain fenced; no negative control is relabeled PASS. Tests intentionally
destroying their observer may need the attended recovery before the next run.

Proposed envelopes for later reviewed planning: host mechanical cohort 300 seconds
including 10 seconds cleanup; report owner 1800 including 30 cleanup, preserving
original 90/60/30-second child limits; Linux host recipe 600 total (15 source/setup,
240 boot, 15 collection, 120 tests, 30 artifacts, 60 cleanup, 15 persistence, 105
unallocated margin). None is an execution grant. QEMU guest RAM is a fixed recorded
hardware allocation, not a memory-triggered test cap or host admission veto.

GO for implementation planning only if independent review finds the closed-source
native-entry/descriptor contract and explicit terminal/recovery decisions plannable
without a missing OS API.
Runtime readiness remains NO-GO until the finite qualification and named dependency
review pass. Uncovered child creation/descriptor release, altered native assertions,
unknown effective seeds, missing raw status where required, native-guardian interference,
unqualified native policy consumption, QEMU helpers/fallback, failed Linux timing
or an admission path ignoring fences is a blocking NO-GO. Do not repair failures by
weakening scientific gates or looping through new architectures. One independent
review and at most one bounded correction precede an explicit disposition.

## 9. Decisions reserved for approval and evidence

Owner design approval must explicitly cover the trusted test-only scope, mandatory
native interpreter entry and actual new runtime identity, prebuilt guard fixtures,
software-emulated Linux, decision A about the exact orphan quiescence predicate and
separate decision B about attended-restart recovery. A missing decision is not
implied by a general continue instruction. Passing this different test environment
is not blanket equivalence to the protected live service interpreter or paid
readiness; any consumed runtime applicability needs its own source-bound disposition. A proposed ADR may record this changed
test recovery contract; accepted ADRs are not edited. Detailed plan, its independent
review and explicit execution/provisioning approval remain separate under ADR-044.
There is no approval request for installation, restart or native experiments now.

Design evidence is under
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-design-20261124/`.
It contains the owner design authorization and exact current source inventory.
This document is a proposal, not a claim of implementation, qualified platform,
whole-feature readiness, model reliability or formal acceptance.

Primary references supporting architectural premises (not exact-host experiments):

- [Apple pipe lifecycle](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/pipe.2.html).
- [Python pass_fds and process ownership](https://docs.python.org/3.12/library/subprocess.html).
- [Mandatory CPython initialization and Py_RunMain](https://docs.python.org/3.12/c-api/init_config.html).
- [Python site initialization is optional](https://docs.python.org/3.12/library/site.html).
- [QEMU TCG user-space CPU threads](https://www.qemu.org/docs/master/devel/multi-thread-tcg.html).
- [QEMU supported emulation](https://www.qemu.org/docs/master/about/emulation.html).
- [QEMU invocation and disabled networking](https://www.qemu.org/docs/master/system/invocation.html).
