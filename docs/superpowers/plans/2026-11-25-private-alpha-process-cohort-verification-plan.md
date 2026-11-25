# Local process-cohort verification implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans`
> inline, task by task, retaining dependency checks. Steps use checkbox syntax.
> This proposed plan grants no execution authority.

**Goal:** Qualify the exact local host/Linux test routes required before workflow
T8/T9 feature code, preserving actual native assertions and explicit unknowns.

**Architecture:** A mandatory native CPython entry pins cohort lifetime, bounds
startup before Python, and authorizes the fixed test roles before `Py_RunMain`.
Trusted host controllers preserve real child/reaper operations. An independently
owned helper-free QEMU TCG process contains the four Linux worker tests.

**Tech stack:** Existing Python 3.12.13/libpython, Pydantic v2, pytest, uv lock,
Darwin C11/pthreads/CommonCrypto/sandbox, QEMU TCG and pinned Ubuntu arm64.

**Spec:** [Approved revision 2 design](../specs/2026-11-24-private-alpha-process-cohort-verification-design.md),
SHA256 `2596ceda1350c9737c8a16d2071557b57bd94ecc39a0c0e776490a7623260a0b`.
Independent review SHA256 `4abe4f516eee5254b694e5d66228c0738d59fee14f2bd15f15adf184099443ef`.
Owner answered **Approved** to that design, decisions A/B and planning/review only.
Application checkpoint remains `e46dbfb80dbda3f4d5e9a86f129a4b2b8f895a52`;
documentation baseline `0f079adee93e0b011963ab6ccd352172312e5832`.

## Global constraints

- AWS stopped/untouched; no provider calls, protected configuration/service/DB
  changes, profile activation, historical campaign restart or evidence deletion.
- Master §§31–38/49/61–62, AGENTS and ADR-041–044 remain governing. No scientific,
  verdict, native guard/kernel/production bootstrap allowlist or reaper change.
- Decision A applies only to the exact intentional orphan: preserve unknown
  individual status/reaper and absent worker terminal receipt. Other required
  statuses, including the future typed-failure proof, cannot use that exception.
- Decision B permits quarantine and a separately authorized attended restart if
  cleanup observation is lost. It is not permission to restart now or clear an
  uncertain fence. An interrupted run is never promoted by later recovery.
- One common Git admission lock and durable global fence; sequential demanding
  work, finite deadlines, exact source/environment/phase/exit/cleanup records.
- No memory/pressure/headroom/swap/paging caps or vetoes. Guest RAM is a recorded
  hardware allocation. No silent clipping, timeout extension or provider fallback.
- Explicit pytest plugins, no autoload, offline/socket policy and complete affected
  owners. Repeat only after relevant changes, actual failure or unresolved concern.
- The new executable's identity is real. Preserve ordinary `-B`/`-I` parsing,
  source command semantics and stdout. No optional `.pth` authorization gate.
- No implementation, build, download/installation, VM execution or native probe is
  authorized yet. Later approval must select host-only P0–P4 or also Linux P5–P6.
  P7 closes only the implemented/qualified scope. Linux scope explicitly includes
  the separate pinned provisioning changes below; no implicit tool upgrade.

## Review focus

1. An exec-error-pipe stall happens before a Popen object exists: P0/P1 must bound
   the parent independently and retain an unknown birth/fence.
2. A public descriptor is closed or overwritten while code remains alive: P1/P2
   must preserve a native pin and reject uncovered native manipulation.
3. Native fault prefixes modify process-wide Python I/O/clocks: P2/P4 must keep
   cohort control independent without bypassing the intended production fault.
4. An orphan has no writer-produced terminal receipt: P3/P4 must preserve absence
   and unknowns, not serialize an invented cleanup result.
5. A dependency resolver or VM backend silently expands the executable cohort:
   P5/P6 must reject unpinned installation, host helpers and accelerator fallback.

## Files and stable interfaces

New test infrastructure lives under `scripts/recovery/test_cohort/`, not domain
code. Create `__init__.py`, `models.py`, `wire.py`, `bootstrap.py`, `environment.py`,
`_entry_helper.py`, `births.py`, `controller.py`, `pytest_driver.py`, `cli.py`,
`probes.py`, `linux.py`, `guest.py`, and `native/{entry.c,guardian.c,protocol.c,protocol.h}`.
Keep each module focused; no new project dependency or Pyright scope relaxation.

| Unit | Exact public interface/contract |
| --- | --- |
| models | Frozen extra-forbid `CohortRunV1`, `BirthIntentV1`, `BirthOutcomeV1`, `CohortReceiptV1`, `RuntimeManifestV1`; explicit contract tags. Outcome values `ACCEPTED_START`, `OBSERVED_STARTUP_REJECTION`, `UNKNOWN`; terminal `PASSED`, `FAILED`, `INCOMPLETE`. |
| wire | `encode_startup(run: CohortRunV1, birth: BirthIntentV1) -> bytes`; `decode_frame(data: bytes) -> StartupFrameV1`; `argv_digest(argv: tuple[str, ...]) -> str`. Frame magic `NVCHKCF1`, version1, big-endian length-prefixed UTF-8 fields, no Unicode normalization, maximum65536 bytes; reject unknown roles/fields, trailing/truncated bytes. |
| bootstrap | `run_tool_recipe(recipe: ToolRecipeV1, *, root: Path, evidence: Path) -> ToolReceiptV1`; no arbitrary pytest/module/shell interface. |
| environment | `build_test_environment(root: Path, destination: Path, runtime: RuntimeManifestV1) -> EnvironmentReceiptV1`; copied environment only, no modification of original `.venv` or locked distributions. |
| births | `register_command(template_id: str, slots: dict[str, JsonValue], argv: tuple[str, ...]) -> str`; `install_birth_observer(run: CohortRunV1) -> None`. Only reviewed template producers and validated per-invocation slots can register, never model/provider output. |
| controller | `execute_owner(run: CohortRunV1, *, inventory: Path, owner: str, evidence: Path) -> CohortReceiptV1`; `verify_cohort_receipt(path: Path, *, root: Path) -> CohortReceiptV1`. |
| linux | `build_linux_recipe(runtime: RuntimeManifestV1, *, source: Path, evidence: Path) -> LinuxRecipeV1`; `run_linux_owner(recipe: LinuxRecipeV1) -> LinuxReceiptV1`. |
| provisioning | `stage_artifacts(manifest: ProvisioningPlanV1, *, destination: Path) -> ArtifactReceiptV1`; `provision_linux(manifest: ProvisioningPlanV1, *, authorization: Path, evidence: Path) -> ProvisioningReceiptV1`. No action without exact installation scope authority. |

Role IDs1–7 are, in order, `COORDINATOR`, `PYTEST_CONTROLLER`, `REPORT_LEAF`,
`GUARD_PROBE`, `PRODUCTION_CHILD`, `DIRECT_WORKER_NEGATIVE` and `QEMU_LAUNCH`. A coordinator is an
observer and holds **zero** public/private lifetime writers while awaiting EOF.
Covered Python processes retain native writer pins; QEMU cleanup uses its own
actual owned process exit/reap, not an assumption about QEMU preserving that pin.

Native entry accepts a read-only startup capability fd plus inherited lease,
public writer, private startup channel and evidence endpoints. Bind run nonce,
role, argv digest, source/environment/helper/guard digests and native absolute
deadlines. A coordinator capability uses absent-writer sentinel `UINT32_MAX`.
Reject descriptor collisions/stdio, wrong modes/types/inodes, missing ACK and role
substitution. Never send test/evidence prose or credentials in control frames.

Native C interfaces: `nah_startup_read(int fd, struct nah_startup *out)`,
`nah_guardian_start(const struct nah_startup *s)`,
`nah_begin_launch(uint64_t deadline_ns, uint64_t *generation)`,
`nah_finish_launch(uint64_t generation)`, and `nah_record_wait(pid_t requested,
int options, pid_t observed, int status)`. Return0 on success, nonzero on protocol
failure; no exported function releases the native lifetime pin or disables the
outer deadline. Reserve exit70 for rejected startup,71 for guardian intervention.
They are operational observations, not scientific findings.

All persisted models have required `contract_kind`, schema version1 and immutable
scope. `CohortRunV1` contains run_id, source/environment/runtime digests, machine and
boot digests, absolute owner/startup/cleanup deadlines, exact owner list, role/template
registry digest, evidence_root and fence path. `BirthIntentV1` adds unique birth_id,
actual parent identity, template/validated slots, argv digest and fresh startup
endpoints. `BirthOutcomeV1` binds that birth and actual PID/startup observations,
status and any actual wait tuple; unknown fields remain unknown. `CohortReceiptV1`
binds inventory/events/births/artifacts, real root status, timeout, natural EOF,
uncovered/surviving births, per-case negative classification and final state.
`RuntimeManifestV1` pins executable/libpython/helper, flags/origins, copied package
manifest/uv.lock, guard binary/receipt/source, OS/SDK and compiler jobs. No self-reported
model value supplies any of these authorities.
`ToolRecipeV1` contains only profile, exact argv/source/output paths and digests,
finite timeout/grace and inherited admission identity. `ToolReceiptV1` records
actual launch/READY/ACK/wait/output/cleanup and state, never a guessed descendant
status. `EnvironmentReceiptV1` binds all copied files/modes/origins and entry/helper
artifacts to the source/runtime manifest. `LinuxRecipeV1` binds the exact QEMU argv,
image/overlay/ISO/input hashes, unit name and budget allocation; `LinuxReceiptV1`
keeps guest phases/unit/cgroup facts, original worker receipts and the host QEMU
wait/cleanup separate. `ProvisioningPlanV1` is the exact companion JSON schema;
artifact/provisioning receipts record downloaded/verified/installed separately,
all authorized package/link changes and protected before/after fingerprints.

The binary startup header is magic8, version_u32, payload_length_u32, then in order:
role_u32; run_nonce32, birth_nonce32; source/environment/argv/helper/guard SHA256
bytes32 each; outer/startup absolute nanoseconds_u64 each; descriptor_count_u32 and
entries `(kind_u32, fd_u32, device_u64, inode_u64)`; path_count_u32 and entries
`(kind_u32, length_u32, UTF8_bytes)`. Big-endian throughout. Descriptor kind IDs1–7 are lock, lease, lifetime, ready, ack, evidence and startup-capability;
path kind IDs1–6 are repo, runtime, helper, guard, evidence and fence. Define these
in protocol.h and mirror exact values in wire.py. Require each role's exact kind set; reject duplicates,
unknown kinds, NULs or noncanonical/trailing bytes. argv digest uses count_u32 plus
length_u32/raw filesystem bytes for each argument, not shell quoting. Unit vectors
and C decoding must byte-match. The JSON contracts preserve the human-readable
field names and are not independently reinterpreted by the C side.

## Execution recipes and bootstrap boundary

All commands below are **future** commands. `E` means a fresh ignored directory
under `.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/`.
Existing pure-owner recipe remains:

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/run_checks.py E tests/unit/recovery/EXACT_OWNER.py --timeout 300
```

For RED use a fresh `E`, exact selector and `--red`; inspect actual child exit1,
assertion/missing interface and cleanup. An import typo or unavailable platform is
not semantic RED. Collect the complete owner again after its final relevant edit.

P0 creates the finite trusted-tool bootstrap, independent of the unqualified new
runner. Its prequalification entry and strict fixed-profile recipe reader use only
stdlib (including ctypes for the installed system sandbox API); reject extra keys
and invalid paths/budgets before importing any later Pydantic model layer. The
recipe schema is the same ToolRecipeV1 contract; its validated stdlib projection
feeds the native leaf. It uses the existing interpreter, global lock/fence and a
kernel default-SIGALRM hard deadline **before first Popen**. The soft loop alone
is insufficient. Each source-pinned tool launcher installs Darwin deny-process-fork
before ACK/exec of the exact allowed native tool. The first launcher is the existing
interpreter executing the pinned bootstrap.py file in fixed `tool-leaf` mode: after
interpreter exec it validates its capability, installs the system no-fork policy
through stdlib ctypes, emits READY, receives ACK, then os.execve of the exact tool.
It needs no newly compiled launcher. Parent intent/fence and default-signal alarm
precede construction; no child waits for ACK inside Popen pre-exec. Missing ACK
leaves birth unknown. Obtain actual clang frontend/link
argv using `clang -###`; parse, never execute shell text. Permit only pinned CLT
`clang -cc1` and `ld` jobs for the listed source/object/output paths, no plugins or
unknown response files. Run jobs sequentially with raw owned waits. No compiler
driver's unobserved helper tree or build system is assumed safe.

Bootstrap budgets: per tool30s, cleanup5s, complete native-entry build120s; a kernel
hard deadline at the enclosing limit+5s terminates a blocked supervisory attempt.
Unknown cleanup retains the fence. Record source, planned/actual argv, sandbox
READY/ACK, output digests and actual exit separately; artifact construction is not
application correctness or platform qualification.

First native controls are fixed tiny probe IDs, never arbitrary pytest selections.
The bootstrap observer keeps its own raw wait and independent witness endpoints;
the subject's negative/incomplete receipt and private fence stay preserved. Fixed
pre-exec-stall fixtures self-expire *after* the parent deadline, so external cleanup
can be observed without masking the property under test. Assert parent intervention
before fixture expiry. If the top observer actually loses cleanup evidence, stop
and invoke decision B; do not claim a successful control from source inspection.

The qualified bootstrap explicitly launches the actual native coordinator with
fresh inherited capability/lease/startup descriptors; a raw shell invocation of the
new interpreter without those capabilities must fail. Its `coordinator` profile is
unavailable until the source-bound fixed startup controls pass. Example commands:

```text
.venv/bin/python -I -B scripts/recovery/test_cohort/bootstrap.py coordinator --runtime RUNTIME.json --run RUN.json -- collect --output E --owners OWNER...
.venv/bin/python -I -B scripts/recovery/test_cohort/bootstrap.py coordinator --runtime RUNTIME.json --run RUN.json -- run --inventory E/inventory.json --owner OWNER --output FRESH_E
.venv/bin/python -I -B scripts/recovery/test_cohort/bootstrap.py coordinator --runtime RUNTIME.json --run RUN.json -- verify --receipt E/receipt.json
```

The direct-file bootstrap derives its checkout root from its own resolved file
location, checks that file/root against the supplied source manifest and inserts
only that verified root before importing the fixed scripts package. This preserves
-I without relying on cwd or modifying the original environment. Qualify this
entry with a fixed startup marker before accepting any coordinator recipe.

The bootstrap's own kernel hard deadline precedes this launch and covers the full
selected owner plus reserved startup/cleanup; the native coordinator has its own
earlier deadline. The bootstrap does not claim successful cohort cleanup from a
missing coordinator receipt. Fixed-ID startup probes are a separate profile; no
general pytest owner is dispatched through an unqualified entry.

CLI recipes contain only fixed operations/paths, no executable/module fallback.
Root policy is `darwin-trusted-test-cohort-v1`; only actual guarded payload leaves
may claim `darwin-no-descendants-v1`. Always record real executable, flags, package
versions, import origins and source/environment identity before/after execution.

### P0: Pure contracts, admission and finite trusted-tool bootstrap

**Files:** models.py, wire.py, bootstrap.py; create
`tests/unit/recovery/test_cohort_models.py`, `test_cohort_bootstrap.py` and fixed
`tests/fixtures/test_cohort/tool_probe.c`. Keep `scripts/recovery/macos_batches.py` and native production guard policy unchanged.
Use its existing global `.git/novcheck-macos-execution.blocked` dispatch fence; the
new coordinator checks that same marker under the common lock. The existing chain
`_admission -> execute -> run_guarded_module` must reject a retained marker before
any test payload birth. Prove the actual shared-path refusal in a fixed control;
source inspection alone does not grant all-route exclusion. P0 tests the new
admission contract only. The actual ordinary-route refusal control is assigned
to P3/P4, after the fixed coordinator metadata authority exists; it is not a P0
no-fork/pure-owner dispatch.

- [ ] Write `test_frame_round_trip_and_rejects_truncation_foreign_role_extra_bytes`,
  `test_new_admission_rejects_retained_fence_even_when_lock_is_free`,
  `test_bootstrap_rejects_unlisted_tool_or_plugin` and
  `test_startup_budget_includes_constructor_and_reserves_cleanup`. Assert exact
  version1, maximum65536, immutable scope/nonce and no cap/memory fields.
- [ ] Run both complete pure owners on the existing route; observe missing APIs
  and then minimal GREEN after implementing the interfaces above.
- [ ] Implement `ToolRecipeV1` fixed profiles `clang_plan`, `clang_cc1`, `ld`,
  `native_tool_probe` and coordinator-only `git_metadata`; output slots must be fresh and confined.
  Source snapshots run only fixed local Git read commands with external diff,
  hooks, fsmonitor and network disabled, through a direct owned no-fork tool leaf.
  The coordinator observes their actual waits before accepting a source snapshot;
  never substitute cached/model-declared source facts. Tool leaves are outside the
  Python workload witness and need their own zero-exit/reap receipts. Preserve all
  metadata failures; deny shell/unknown program, source or environment injection.
- [ ] Under the bootstrap recipe, compile only the tiny probe and establish real
  fork/posix_spawn denial, actual0/nonzero status, timeout, missing ACK and retained
  fence. Use independent payload markers. A failed bootstrap blocks P1. The fixed tool probe modes are `success` (stdout `TOOL_OK`, exit0),
  `exit7` (actual7), `deny_fork`/`deny_spawn` (actual EPERM plus distinct markers,
  exit0), and `resist_term` (actual forced signal/timeout). Unexpected creation
  waits/reaps the probe’s own tiny child and returns98; it never becomes success.
- [ ] Run applicable Ruff/format/strict configured Pyright; save the native-tool
  receipt and commit `test: establish finite native tool bootstrap`.

### P1: Mandatory native entry, descriptor pin and guardian

**Files:** native files, environment.py, _entry_helper.py; create
`tests/unit/recovery/test_cohort_environment.py` and fixed native startup probes
in probes.py. Consumes P0 wire/build receipts; produces the real runtime executable.

- [ ] Write `test_missing_or_raising_helper_never_reaches_payload`,
  `test_wrong_role_endpoint_or_ack_never_reaches_payload`,
  `test_observer_has_no_writer_pin`,
  `test_public_writer_close_cannot_release_native_pin`,
  `test_guardian_ends_parent_blocked_in_real_constructor_before_child_expiry`.
  First prove missing entry/interface RED; distinguish later behavioral negatives
  from that initial missing-binary failure. Keep independent child-side markers.
- [ ] Implement C startup and private `F_DUPFD_CLOEXEC` lifetime pin; validate the
  capability before Python. Start native lease/deadline observation before Python
  and first launch. Use native monotonic time/private I/O, independent of Python
  monkeypatches and the GIL. No PID discovery or second reaper.
- [ ] Build via P0 direct tool jobs with C11, pthreads, `-Wall -Wextra -Werror`,
  scoped deprecation-warning suppression for the existing Apple sandbox API and
  exact installed headers/libpython/rpath. Do not edit macos_guard.c. Record the
  new binary and loaded runtime origins, not the original uv executable identity.
- [ ] Register the fixed built-in native bridge `_novcheck_cohort_native` before
  initialization; mandatory helper calls use that bridge, not an optional extension
  import or a guessed dynamic symbol. Configure normal CPython argv parsing, then initialize. Compile/execute the
  mandatory helper from the **same source buffer whose digest was verified** under
  fixed module `_novcheck_test_cohort`; do not import a potentially shadowing module
  before checking its provenance. Call `Py_RunMain` only after mandatory successful
  installation and cohort ACK. P1 owns the minimal mandatory _entry_helper.py
  for the closed fixed startup controls and their ACK/marker contract; all general
  child-launch requests fail closed at this stage. P2 extends this same helper with
  birth observation/role-template authority and requalifies affected P1 controls.
  Report leaves install the unchanged guard first;
  probe/worker/controller roles do not receive fake production readiness.
- [ ] Copy the locked environment to a fresh runtime directory, preserving actual
  site/startup/package origins. No dependency resolution/reinstall or original
  `.venv` edit. Test `-I` seed-ignore behavior and ordinary seed1 repeat/seed2 actual
  hash diagnostics; no PyConfig forced seed or isolation override.
- [ ] Run complete environment pure owner, fixed startup/native controls and
  static commands; commit `test: add mandatory cohort interpreter entry` only with
  real status/marker/cleanup evidence. No general owner run yet.

### P2: Registered births and non-interfering observations

**Files:** births.py, _entry_helper.py, probes.py; create
`tests/unit/recovery/test_cohort_births.py`. Produces the mandatory helper source
initially created by P1, plus the role/template registry consumed by controllers.

- [ ] Write `test_mutated_unregistered_argv_is_rejected_before_birth`,
  `test_pass_fds_preserves_lifetime_through_fork_setsid_exec`,
  `test_actual_wait_tuple_is_recorded_once_and_returned_unchanged`,
  `test_fault_prefix_does_not_corrupt_private_cohort_io_or_clock`, and
  `test_pending_birth_is_not_known_no_child_when_constructor_raises`.
- [ ] Observe RED on pure contracts, implement real Popen wrapping and durable
  INTENT before creation. Validate slots, actual executable and argv digest;
  preserve return objects, descriptors, sessions and source command bytes. Arm
  the native parent startup deadline before entering construction. BORN/READY/ACK
  and no unresolved intent are required; separate every constructor/handshake
  interval from existing operation timeouts. Per birth maximum5s, clipped to the
  actual remaining owner/native deadline with cleanup reserved.
- [ ] Use fixed producer/template IDs and typed path/selector/prefix slots from
  the reviewed test helpers. Derive script identity from those pinned producers,
  not arbitrary returned text. Capture native/private I/O handles before payload;
  original production I/O, signal and clock mutations still execute normally.
  Append only the actual consuming wait's tuple, with no extra wait or repair.
- [ ] Run complete pure owner and fixed native birth controls, including fast exit,
  pre-exec stall, held GIL, early public close/dup and missing startup. Keep unknown
  subject status/fences even if the external probe observer proves physical drain.
- [ ] Refresh the runtime/helper manifest after its final change; rebuild the native
  binary only when a native build input changed. Repeat affected startup controls
  and static checks, then commit `test: bind actual cohort births and waits`.

### P3: Pytest controller, fixtures and exact receipts

**Files:** controller.py, pytest_driver.py, cli.py; create
`tests/unit/recovery/test_cohort_receipts.py`, `tests/fixtures/test_cohort/roles.py`;
modify only fixture/command-registration producers in the five original Darwin
and report owners, preserving their test bodies, native programs and assertions.

- [ ] Write `test_zero_phases_or_missing_session_exit_cannot_pass`,
  `test_forced_drain_after_root_exit_cannot_make_owner_pass`,
  `test_orphan_absent_receipt_is_distinct_from_competing_reaper_false_cleanup`,
  `test_foreign_source_or_seed_is_not_replayed_as_current`,
  `test_any_demanding_entry_refuses_uncertain_global_fence`,
  `test_recovery_refuses_unchanged_boot_wrong_machine_or_missing_authority`.
- [ ] Observe RED, then reuse the pure `EvidencePlugin` event schema and
  `batch_evidence.account_batch` without bypassing/weakening the existing
  guarded entry or policy assertions. Explicit plugins/socket/marker flags are
  identical; no autoload or hidden network allowance. Collect full owners at the
  actual new runtime/source; no expected node counts substituted for collection.
- [ ] CLI/receipt acceptance requires original phases/subtests/session result,
  root actual wait0, no timeout, resolved startups, unchanged source/environment,
  all original required results and natural lifetime EOF before forced drain.
  Validate root observer retains no writer. Unexpected survivors defeat PASS.
- [ ] Add explicit prebuilt-library fixture option/helper; default builds outside
  this route remain unchanged. Verify source/binary/receipt/compiler/OS before
  consumption. Add registration at pinned script producers only; preserve original
  generated bytes, stdout and actual 90/60/30/15/5-second subprocess arguments.
- [ ] Publish the terminal matrix from design §4 verbatim in receipt validation:
  exact intentional orphan exception only, absent terminal JSON stays absent,
  competing-reaper inner unknown/cleanup-false/fence stay intact. All other missing
  required child statuses reject the owner. No bulk fence clearing.
- [ ] Implement fixed coordinator operation `ordinary-admission-refusal`, not a
  generic owner. Under the real admission lock invoke unchanged macos_batches.execute
  and source_identity. At their metadata subprocess boundary accept only exact
  source-derived execution_identity/source_identity local Git argv and checkout;
  launch through P0 git_metadata's no-fork direct-file tool leaf outside the Python
  lifetime witness. Preserve original Git argv/output/exception semantics, actual
  tool READY/ACK/raw waits and failure records. Do not substitute source_identity.
  The positive control must reach the real O_EXCL retained-marker error, preserve
  the original test-owned marker inode/bytes, and independently show no pytest
  payload marker/birth. Earlier Git/startup failure fails the control. Use a unique
  test-owned marker only when no incident fence exists; cleanup removes only that
  exact owned marker after positive refusal and observed zero tool survivors.
  An actual incident fence is never overwritten, tested away or cleared.
- [ ] Add separate `recover` operation with `recover_incident(incident: Path,
  authorization: Path, *, root: Path, evidence: Path) -> RecoveryReceiptV1`.
  The frozen version1 receipt binds original incident/fence digest, separately
  recorded attended-restart authority, old/current machine digests and kernel
  boot-session UUIDs, archive path and outcome. Under the common admission lock,
  require same machine, changed real boot-session UUID, exact incident binding and
  explicit restart/recovery authority before archiving the original fence bytes
  and writing a separate recovery event. Never promote the interrupted receipt.
  Read current identity through a fixed local system interface, not caller-supplied
  values. Qualify deterministic logic using isolated temporary records; actual
  recovery remains unavailable without separate authority and an actual changed
  boot. No real restart or incident-fence clearing occurs during qualification.
- [ ] Run complete receipt pure owner, fixed receipt corruption/global-fence controls
  and statics. Existing macos_batches source stays unchanged, so do not launch its
  subprocess-producing owner through the ordinary no-descendants leaf or silently
  add it as a generic cohort role. A future relevant edit would reopen its complete
  compatible-owner proof before reuse;
  commit `test: account complete cohort owners and retained negatives`.

### P4: Qualify the host routes before dependent feature code

**Files:** create `tests/integration/test_local_cohort_qualification.py`;
maintained status/readiness documentation only after implementation receipts.

- [ ] Before general runs, execute a finite fixed-ID canary tranche via P0: invalid
  helper/role/descriptor/ACK, constructor stall, actual fork/exec descriptor chain,
  held-GIL guardian, source/seed mismatch, native pin retention, all-route fence
  exclusion (P3 ordinary-admission-refusal, including actual metadata tool waits),
  actual negative/absent inner evidence and offline socket denial.
  Each has source-bound actual status/markers and independent external observation;
  no arbitrary test command. Failure blocks its consumer, not a guessed fallback.
- [ ] After startup capability qualification, fresh-collect and run these complete
  original owners exactly once after their final relevant fixture/helper change:
  `tests/unit/web/test_macos_guard.py`, `test_macos_supervision.py`,
  `test_macos_live_worker.py`, `tests/unit/reporting/test_bundle_identity.py` and
  `test_record_projection_policy.py`. Mechanical envelope300s including10s cleanup;
  report1800 including30s cleanup. No shortening/expanding inner native allowances.
- [ ] Run the complete new qualification owner, asserting native guard probes
  reach the real kernel policy and the outer guardian remains alive/dormant during
  the original inner parent-death control. A parent-death pass caused by the outer
  guardian is invalid. Run the neutral post-native-ACK application-boundary failure
  fixture through actual worker/launch/JobStore. Its fresh isolated AlphaSettings
  sets deadline_seconds=60 explicitly (the valid minimum); bind that value to the
  actual native inner receipt. The300s outer allocation includes60s inner, clipped
  startup and reserved observation/cleanup. Protected live settings and the real
  saved-scale1800s assessment remain unchanged. Do not claim the future T9 typed
  error or an accepted novelty report from that neutral control.
- [ ] Run complete affected pure/native owners and statics once at final relevant
  source; reconcile reusable earlier receipts explicitly. Save host capability
  disposition `QUALIFIED_FOR_NAMED_ROLES` or `BLOCKED`; obtain the separate bounded
  named dependency review before T8/T9 consume it. This is not whole Phase8 readiness.
- [ ] Commit `test: qualify source-bound host cohort routes`. Host-only execution
  may stop here with Linux explicitly BLOCKED; it may not claim the whole design
  implemented or enable the batch profile.

### P5: Separately authorized pinned Linux provisioning

**Files:** linux.py, `scripts/recovery/test_cohort/provision.py`; create
`tests/unit/recovery/test_cohort_linux.py`; consume the reviewed
[artifact manifest](2026-11-25-private-alpha-runner-runtime-artifacts.json).

- [ ] First record one bounded independent applicability decision on the original
  four Linux worker cases and changed JobStore locking. No grant exists now. If
  granted, retain its exact source/scope and skip unnecessary provisioning; any
  relevant later worker/shared dependency edit invalidates blanket reuse.
- [ ] Otherwise require explicit Linux-provisioning execution authority. The
  frozen Homebrew snapshot selects QEMU11.1.1, 13 new dependencies, and exactly
  three upgrades: pcre2 10.47_1→10.48, glib 2.88.3→2.90.0, xz 5.8.3→5.8.4.
  Those are not authorized by design/planning approval. Preserve old keg bytes,
  evidence and receipts; no `brew cleanup`, uninstall, unlisted upgrade or automatic
  update. Actual metadata newer than this cache is **not** an authorized substitute.
- [ ] Persist a separate P5 provisioning run under the common lock/fence before
  any construction: enclosing1800s, partitioned into900 artifact staging,60 dry-run,
  480 installer,180 media assembly,120 cleanup,30 persistence and30 reserve. Each
  download has180s including10s cleanup, each installer/media job at most300s
  including30s cleanup, clipped to its stage/enclosing remainder. The supervising
  existing interpreter arms its default-signal kernel alarm before first Popen;
  a separate attended outer observer retains launch intents and actual owned waits.
  Record exact trusted installer/post-install/media commands from pinned inputs,
  their normal completion/output and installed-file checks; this provisioning
  observation is not native correctness qualification. On timeout/cancellation,
  attempt termination only of still-owned unreaped direct jobs and retain actual
  results/partial installation. If any installer/helper completion is unobserved,
  or the observer is lost, classify INCOMPLETE, retain the global fence and require
  decision-B recovery before demanding work. Process-group absence, root exit after
  a forced stop, or completed package receipts cannot repair unknown helpers.
  No automatic retry, rollback, restart or cleanup of preserved old kegs.
- [ ] Write `test_provisioning_rejects_unknown_digest_or_unlisted_upgrade`,
  `test_archive_paths_cannot_escape_staging`,
  `test_linux_argv_forbids_helpers_hvf_daemon_network_icount`,
  `test_original_keg_and_unrelated_link_changes_are_rejected`,
  `test_provisioning_stage_deadlines_clip_to_enclosing_budget`, and
  `test_lost_installer_observation_preserves_partial_results_and_fence`. Observe pure RED.
- [ ] Implement streaming SHA256-verified artifact staging. Use exact publisher
  blob URLs/checksums in the manifest; downloaded:false is not a verification receipt.
  Pin/cache local bottle/formula metadata before installation. Reproduce the frozen
  dry-run change set, then use only staged bottles in dependency order with auto
  update/cleanup disabled and network denied during installation. Reject source
  builds, unresolved dependencies, link collisions or any changed package set.
  Treat installer execution as bounded trusted provisioning, not a native test
  proof. Unknown cleanup remains fenced. Preserve partial installation honestly;
  do not roll back or delete existing work automatically.
- [ ] Stage exact Ubuntu24.04 arm64 release-20261017 image and uv0.13.4 Linux wheel.
  Export frozen requirements without building/installing the project; select only
  compatible locked Linux cp312/aarch64 wheels (no sdists), verify all hashes and
  assemble a secret-free read-only source/wheel/NoCloud ISO. Guest Python is the
  image's 3.12.3; source-only `.pth` points to `/opt/novcheck/src`. uv creates the
  guest venv and installs requirements offline with no build/index/Python download.
  No host/private configs, .aws, reports, journals or unrelated evidence transfers.
- [ ] Verify old kegs/unrelated links and actual host library applicability after
  the three explicit upgrades. Refresh only affected host qualifications if a
  consumed runtime changed. Run complete Linux pure owner/statics and commit
  `test: pin local Linux provisioning and offline recipe`.

### P6: Actual Linux guest and complete worker evidence

**Files:** linux.py, guest.py; create
`tests/integration/test_local_linux_worker_route.py`. No application code changes.

- [ ] Write real controls for actual TCG/no-host-fork, missing guest session exit,
  unexpected surviving workload, forged/foreign source frame and forced QEMU exit.
  Use a fixed trusted launcher denying host process-fork before its sole QEMU exec.
  Root owns that unreaped process; no guest helper is a host child.
- [ ] Use `-machine virt-11.1 -cpu cortex-a57 -accel tcg,thread=single -m 2048`,
  explicit firmware/data directory, an immutable base plus fresh owned overlay,
  read-only seed ISO, `-nic none`, serial file output and `-no-reboot`. No HVF/VZ
  fallback, daemon, shared filesystem, vhost-user, passt, migration or icount.
  Reject unavailable named machine/CPU/backend instead of selecting an alias.
- [ ] Boot offline. Use a unique systemd unit with `Type=exec`, `User=ubuntu`,
  `RemainAfterExit=yes`, `KillMode=control-group`, `NoNewPrivileges=yes` and no
  cgroup delegation. The guest controller runs outside that unit and observes
  actual `ExecMainCode`, `ExecMainStatus`, `ExecMainExitTimestampMonotonic` and the
  unit's kernel cgroup. Record remaining workload before any forced stop; require
  main exit0 and `cgroup.events populated=0` before success. Kill/stop only this
  validated unit/cgroup when cleanup is needed. Forced guest/QEMU termination
  cannot repair an incomplete suite. No Phase3A supervisor/campaign reuse.
- [ ] Emit strict nonce/source-bound serial frames with lengths, sequence and
  SHA256, preserving actual phases, subtests/session exit, guest environment,
  kernel/timer/inner worker receipts and monotonic timing. No commands from output.
  Compare host and guest observations; no synthesized exits or virtual-time claims.
- [ ] Run all four original `tests/unit/web/test_worker.py` cases with actual
  procfs/subreaper/death-signal behavior and unchanged 0.2/2-second operation and
  10-second subprocess allowances. Whole host recipe600s:15 setup,240 boot,
  15 collection,120 owner,30 artifacts,60 cleanup,15 persistence,105 reserve.
  Forced containment records actual QEMU exit/reap but missing tests stay INCOMPLETE.
- [ ] Fresh complete new route owner and affected scopes after final changes;
  commit `test: prove actual offline Linux worker route`. Request named Linux
  applicability/readiness review; no source-platform equivalence or performance
  result for the full assessment is inferred.

### P7: Source-bound review and workflow handoff

- [ ] Reconcile all chosen source/SDK/compiler/binary/environment/package/input
  manifests, complete owner coverage and each distinct probe/native receipt at
  its real applicable source. Do not inflate overlap or relabel expected negatives.
- [ ] Run remaining affected owners once; `ruff check .`, `ruff format --check .`,
  configured strict `.venv/bin/pyright --outputjson` plus
  `.venv/bin/pyright scripts/recovery/test_cohort --outputjson`; C warnings must be clean. Do not run
  pytest for documentation-only checkpoint changes or repeat unchanged T7's444.
- [ ] Obtain independent runner implementation review and separate named route
  dependency dispositions. Record host-qualified scope, Linux-qualified or blocked
  scope, whole runner implementation completeness, and formal acceptance OPEN.
  No independently required review/gate is consolidated.
- [ ] Save a clean local source checkpoint, restorable bundle/bare HEAD/tree proof,
  exact commands/results, original failures and continuation/status. No push,
  service activation, private DB/config update or paid submission.
- [ ] Return to the approved workflow T0/T8/T9 prerequisites. The new v3 native
  cross-process owner and actual T9 typed-failure owner remain required after their
  implementation; the neutral fixture/old v2 owners cannot replace them. Preserve
  schema10 archive hashes and the saved-scale2100/1800-second proof unchanged.

## Self-review and current handoff

Design §§1–2→constraints/scope; §3→P0–P3; §4/decisions A/B→P0/P3/P4;
§5→P4 and retained T8 v3 obligations; §6→P4 and retained actual T9 proof;
§7→P5/P6; §8→finite budgets/complete owners/P7; §9→stage authority and records.
Types and command names above define the producer/consumer boundaries. Every review
focus has a named test or fixed native control. No runtime tests have been run for
this plan. Independent plan review and owner execution approval remain pending.
