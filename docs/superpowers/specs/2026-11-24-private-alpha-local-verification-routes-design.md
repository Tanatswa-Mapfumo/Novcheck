# Local verification routes for private alpha

24 November 2026, revision2. Proposed design for independent architectural review
and then an owner design decision. The owner's “Approve bounded local runner
design” authorizes design and independent review only. No runner implementation,
installation, VM provisioning, provider execution or implementation-plan execution
is authorized. Main T6/T7 work continues under the prior approved workflow plan.

## 1 Problem and governing requirements

The ordinary qualified Darwin pytest leaf forbids descendants. Complete report
hash-seed owners and Darwin supervisor/worker owners need actual child processes.
Historical Linux worker passes exist, but changed shared JobStore locking prevents
claiming unchanged-source applicability without independent review. T0's qualified
route-gap assessment identifies these blocks at SHA256
cea8901781881ce62d3435aa040195e4240630f8db8844dd6d7b62e9fa5dabba.

Retain master §§31–38/49/60–62, ADR041–044, and every technical/native assertion in
the approved21November workflow plan T8/T9. This design concerns local proof
orchestration only. Native guard/kernel/bootstrap module allowlist, ready/ACK,
lease, reaping and no-descendants application policy remain unchanged. Scientific
validation, compatibility hashes, actual1800second assessment deadline and full
required owner coverage remain mandatory. New profile stays disabled. No AWS
contact, paid calls, protected DB/config/service changes or historical campaign
restart. Preserve original source, failed jobs, reviews and all evidence.

Revision1 is preserved as design-revision1-preserved.md. Its independent review
8fe33b9a108d423a20a48b7d38bc5121daa3d8b7974a7849793c1d1b4d3ccbbf
found three blockers: isolated Python ignores the proposed seed; postspawn
observation leaves unowned birth windows; NOTE_EXIT does not establish exact
status/reaping. Revision2 removes that host observation design entirely.

## 2 Approaches and recommended architecture

The author's recommendation is to retain the ordinary guarded host route for all
compatible owners, and run the exact exceptional owners inside an exclusively
owned local VM. A single VM lifetime contains the complete guest cohort, including
unregistered guest descendants and preguard hangs. Tests keep their real child
creation, Python seed settings and original production ownership behavior.

Use Apple's Virtualization framework as the proposed common host facility for
separate pinned macOS and Linux guest profiles. Apple documents support for both
operating systems, including macOS on Apple silicon:
[Virtualization framework](https://developer.apple.com/documentation/Virtualization).
Actual host capability, tools, entitlements and guest images remain unqualified;
this is an engineering proposal, not installed infrastructure or a readiness grant.

A postspawn kqueue observer cannot provide the missing lifetime authority, and
unguarded host pytest cannot supply cleanup evidence. Changing production Python
isolation/bootstrap to permit seed handling expands the wrong boundary. Two guest
profiles cost disk/provisioning work, but remove both failed assumptions while
keeping the original proof bodies. No third-party VM service is required by this
proposal; a later provider substitution would need reviewed ownership equivalence.

## 3 Host ownership and guest lifetime contract

A source-sealed minimal host manager owns one VZVirtualMachine object and one exact
instance directory; it accepts only versioned macOS/Linux profile manifests and
fixed test recipe IDs. No shell strings or arbitrary modules/host paths. Its
trusted parent supervisor owns this manager as an unreaped direct child. Only
that owned PID can be signaled. The manager does not spawn test/controller
processes on the host; they run inside the guest. Host OS virtualization services
are platform dependencies, never discovered or signaled as presumed descendants.

The parent holds the global resource-admission lock across boot, test, artifact
collection, guest stop and manager reap. Inherit the same open file description,
validate inode/device, and keep one demanding job across both guest profiles and
host tests. No unrelated descriptor may unlock/reacquire it. The manager receives
an inherited lease pipe and finite absolute monotonic deadlines. Parent lease EOF
or explicit stop triggers bounded VM stop even before guest readiness. The parent
has its own deadline and must terminate/reap a hung manager it still owns.

A durable per-instance run marker/fence is written before VM start. It is cleared
only after authoritative guest-stop evidence plus actual manager reap and completed
artifact/source accounting. Parent/manager death leaves this marker, independently
of advisory lock release. Every later admission checks all owned-instance markers;
uncertain state blocks further demanding jobs. Never clear a marker because a PID
is absent or a CLI returned0. Preserve the failed instance/disk/evidence.

The critical platform prerequisite is affirmative proof that terminating the owner
process cannot leave its VM executing. Do not infer this from manager PID absence.
Qualification must exercise owner SIGKILL and parent SIGKILL with a running guest
and show actual guest execution stops, including a guest workload ignoring graceful
shutdown. It must bind the observation to the owned VM incarnation and establish
bounded stop, not merely loss of an IPC heartbeat. If the framework cannot provide
this lifetime guarantee and an authoritative observation/reconciliation mechanism,
this architecture stays BLOCKED and needs revised design. No heavyweight owners
may be used to discover that prerequisite. The later plan must name the exact
platform API/evidence used and independently review it before implementation.

Normal stop requires a successful VZVirtualMachine stop callback and stopped state,
followed by actual manager exit/reap. Apple distinguishes stopping the VM from
requesting guest shutdown:
[VZVirtualMachine stop API](https://developer.apple.com/documentation/virtualization/vzvirtualmachine/stop(completionhandler:)).
A shutdown request, timeout, transport disconnect, CLI exit or vanished guest PID is
insufficient. Forced VM stop may establish outer containment cleanup, but missing
inner exits/phases remain INCOMPLETE. It can never manufacture a passing test.

## 4 Source environment and accounting

Pin host manager source/binary/entitlements/SDK/framework/OS, actual guest image
version/full SHA256, VM hardware identity and disk/config hashes, guest kernel/OS,
Python3.12, uv.lock and installed distributions. Images are preserved, not resumed
from an active test state. Each run starts from a clean powered-off base copy.
Never fetch a moving image alias during a test. No downloads or provisioning now.

Transfer an explicit secret-free source snapshot and locked dependencies. Exclude
.aws, .env, alpha-private, credentials, historical private databases/journals and
unrelated evidence. Fixed fixture databases are generated in the guest. Copy no
untrusted executable evidence. Disable shared folders, clipboard, host credentials
and external guest networking during tests. A narrowly scoped virtio socket/serial
control channel exchanges fixed descriptors and bounded data artifacts only;
validate all returned paths/lengths/hashes as untrusted data. Provisioning network
access is separately authorized and completes before test-mode egress is disabled.

Use fresh inventories for each actual guest/source/config/seed. Preserve explicit
pytest plugins, no autoload, offline lock policy, not-network selectors and Unix-only
socket allowance. Record actual setup/call/teardown, session exit, test subprocess
exit, inner guard readiness/dispatch/timeout/cleanup, guest stop and host manager
exit/reap separately. One receipt cannot stand in for another. Label results as the
actual pinned macOS or Linux guest, never host or AWS execution.

No memory caps, pressure/headroom/swap/paging vetoes or memory-triggered termination.
VM RAM/CPU/disk are recorded environment allocations, not test abort policies. Do
not add Docker --memory, ulimits or heap limits. Finite time, sequential admission,
functional ownership and explicit cleanup retain ADR042's policy.

## 5 macOS report and controller cohort

Preserve and execute complete original owners
`tests/unit/reporting/test_bundle_identity.py` and
`tests/unit/reporting/test_record_projection_policy.py` inside the guest. Their
real child commands using -B and PYTHONHASHSEED1/2 remain unchanged. Verify the
seed was effective in each fresh child, using a process-local diagnostic alongside
the original proof; an environment field alone is insufficient. Exact original
v1/v2 assertions and new v3 native build/reload remain distinct. No mocked acceptance.

New v3 proof builds actual native configurations, attempts, reservations, outcomes,
checkpoint, batch items, frozen findings and report, then reloads natively in
separate seeded interpreters. Retain accepted IDs, closed native parents, all3
exports, deterministic projections and unchanged read-only DB bytes/sidecars.
T8 separately implements a nonmutating legacy schema10 reader; do not change the
saved archive/golden hashes to hide additive migration11. Guest containment does
not substitute for native authority/revalidation.

Preserve complete `tests/unit/web/test_macos_supervision.py`,
`tests/unit/web/test_macos_live_worker.py` and the new
`tests/integration/test_private_alpha_budget_failure.py`. Their real controller
children and deliberately competing-reaper controls remain actual. Compile and
qualify the unchanged native guard in the pinned guest before dependent owners;
host guard receipts do not transfer by assumption. All application operations keep
the original fixed bootstrap/lease/no-descendants policy. Capture intentional inner
cleanup-false/fence results exactly; outer VM stopped does not rewrite them.

Proposed finite test allocations for later plan review: report build owner1800s,
seeded reload subprocesses retain their existing60/30s limits unless an exact new
v3 case requires reviewed600s; report protocol3600s whole bound. Darwin mechanical
cohort300s; new typed failure owner300s. Guest boot300s, collection120s, stop60s and
host reap30s are separately bounded overhead. No silent deadline extension; an
outer timeout is INCOMPLETE with actual cleanup evidence, not an assessment verdict.
Saved-scale proof retains its separate2100s owner and real1800s operation deadline;
its ordinary guarded route is unchanged and this guest design grants no paid or
latency claim. Exact nesting/selector budgets must be pinned in the later plan.

### Actual typed failure fixture

The approved T9 boundary injection uses a copied locked test-only venv with one
hashed deferred import hook, never a production test flag or bootstrap change.
It waits until worker.main imports web.assessment after original guard readiness
and ACK, then replaces only run_live_assessment at that application boundary.
A fixture coroutine invokes the real execution-budget planner/feasibility guard on
a valid native target graph whose mandatory floor exceeds the real durable remaining
snapshot. Assert native guard readiness there. The actual typed application
exception passes through fixed worker.main, real supervision, launch and JobStore
to FAILED with no downloadable formats. No synthetic adjudication or accepted IDs.

Pin the instrumented venv separately and assess all startup/import side effects.
Its proof is failure transport only; no scientific workflow, scale, performance or
paid readiness can rely on it. Include arbitrary secret-bearing error redaction,
stale/foreign/malformed failure files, fresh-owned-output slots, and actual deadline,
interruption/cleanup precedence. Do not substitute budget exhaustion for the exact
ASSESSMENT_BUDGET_INFEASIBLE exception. Original worker/guard/bootstrap code remains
byte-identical except the main plan's separately approved typed error relay.

## 6 Linux proof

First perform a bounded independent comparison of the original four Linux worker
cases' full consumed source/dependency closure. If shared JobStore changes affect
those assertions, retain historical identities and run all four current cases in
the isolated Linux guest. No Darwin emulation or unilateral Mac-only waiver.

The proposed guest uses the same owned framework lifetime contract, a pinned
arm64 Linux image and fixed Linux boot profile. The detailed plan must identify the
actual supported boot image/toolchain and controls before provisioning. Execute
only current worker cases and tiny pidfd/subreaper/ownership controls they consume.
Investigate the prior unresolved runner failure before any claimed reuse; do not
restart Phase3A or run heavyweight historical report owners. If tiny qualification
fails, preserve the failure and keep this route BLOCKED. Proposed worker owner120s,
focused runner controls300s, with separately recorded boot/stop/reap overhead.

## 7 Qualification and stage gates

Before any consuming owner, use tiny guest controls to demonstrate real success,
nonzero exit, phase omission, TERM resistance, orphan/grandchild/pre-readiness hang,
parent/manager loss, unknown command rejection, source/seed mismatch, interruption,
control-channel failure, stopped-state verification, durable stale fence and
admission exclusion across guests. Record exact guest execution and host shutdown,
not heartbeat/PID absence. Prove forced containment cleanup still leaves missing
inner work INCOMPLETE. Review exact framework owner-death observation feasibility
before detailed implementation, and keep capability unknown until affirmative.

Independent review and owner design approval complete this stage only. Implementation
planning needs separate authorization, independent plan review and owner approval;
runner implementation/execution needs explicit later authority. Design approval
cannot supply platform qualification. T8/T9 dependency readiness stays BLOCKED
until source-bound route qualification plus required native contract review grants.
Whole implementation review and formal acceptance remain OPEN. No new paid or AWS
authority is requested, and all existing work/evidence remains preserved.
