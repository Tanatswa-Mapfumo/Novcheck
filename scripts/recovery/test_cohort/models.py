"""Versioned, immutable test-cohort control contracts."""

from enum import IntEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
U32 = Annotated[int, Field(strict=True, ge=0, le=0xFFFFFFFF)]
U64 = Annotated[int, Field(strict=True, ge=0, le=0xFFFFFFFFFFFFFFFF)]


class FrozenContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Role(IntEnum):
    COORDINATOR = 1
    PYTEST_CONTROLLER = 2
    REPORT_LEAF = 3
    GUARD_PROBE = 4
    PRODUCTION_CHILD = 5
    DIRECT_WORKER_NEGATIVE = 6
    QEMU_LAUNCH = 7


class DescriptorV1(FrozenContract):
    kind: Annotated[int, Field(strict=True, ge=1, le=7)]
    fd: U32
    device: U64
    inode: U64


class PathV1(FrozenContract):
    kind: Annotated[int, Field(strict=True, ge=1, le=6)]
    path: str

    @model_validator(mode="after")
    def absolute_path(self) -> Self:
        if not self.path.startswith("/") or "\0" in self.path:
            raise ValueError("absolute NUL-free control path required")
        if any(part in (".", "..") for part in self.path.split("/")):
            raise ValueError("canonical control path required")
        self.path.encode("utf-8", errors="strict")
        return self


class StartupFrameV1(FrozenContract):
    role: Role
    run_nonce: Digest
    birth_nonce: Digest
    source_sha256: Digest
    environment_sha256: Digest
    argv_sha256: Digest
    helper_sha256: Digest
    guard_sha256: Digest
    outer_deadline_ns: U64
    startup_deadline_ns: U64
    descriptors: tuple[DescriptorV1, ...]
    paths: tuple[PathV1, ...]

    @model_validator(mode="after")
    def authority(self) -> Self:
        if not 0 < self.startup_deadline_ns <= self.outer_deadline_ns:
            raise ValueError("startup must fit the enclosing native deadline")
        if tuple(d.kind for d in self.descriptors) != tuple(range(1, 8)):
            raise ValueError("exact ordered descriptor kind set required")
        if tuple(p.kind for p in self.paths) != tuple(range(1, 7)):
            raise ValueError("exact ordered path kind set required")
        actual: list[int] = []
        for descriptor in self.descriptors:
            absent = descriptor.fd == 0xFFFFFFFF
            if self.role == Role.COORDINATOR and descriptor.kind == 3:
                if not absent or descriptor.device or descriptor.inode:
                    raise ValueError("observer must hold zero lifetime writers")
            elif absent or descriptor.fd < 3 or descriptor.inode == 0:
                raise ValueError("valid non-stdio endpoint required")
            else:
                actual.append(descriptor.fd)
        if len(actual) != len(set(actual)):
            raise ValueError("descriptor collision")
        return self


class ToolRecipeV1(FrozenContract):
    contract_kind: Literal["novcheck-tool-recipe-v1"] = "novcheck-tool-recipe-v1"
    schema_version: Literal[1] = 1
    profile: Literal[
        "clang_plan", "clang_cc1", "ld", "native_tool_probe", "git_metadata", "system_metadata"
    ]
    argv: tuple[str, ...]
    source_digests: dict[str, Digest]
    output_paths: tuple[str, ...]
    timeout_seconds: Annotated[float, Field(gt=0, le=30, allow_inf_nan=False)] = 30
    cleanup_seconds: Annotated[float, Field(gt=0, le=5, allow_inf_nan=False)] = 5
    admission_identity: Digest
    plan_receipt: str | None = None


class ToolReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-tool-receipt-v1"]
    schema_version: Literal[1]
    profile: str
    argv: tuple[str, ...]
    recipe_sha256: Digest
    source_digests: dict[str, Digest]
    state: Literal["SUCCEEDED", "FAILED", "INCOMPLETE"]
    actual_pid: int | None
    raw_wait: tuple[int, int] | None
    exit_code: int | None
    ready: bool
    ack: bool
    timed_out: bool
    cleanup_complete: bool
    error: str | None
    started_ns: U64
    finished_ns: U64
    log_sha256: Digest
    stderr_sha256: Digest | None = None
    artifacts: dict[str, Digest]
    planned_jobs: tuple[tuple[str, ...], ...]

    @model_validator(mode="after")
    def actual_status(self) -> Self:
        import os

        if self.raw_wait is not None:
            if (
                self.actual_pid != self.raw_wait[0]
                or os.waitstatus_to_exitcode(self.raw_wait[1]) != self.exit_code
            ):
                raise ValueError("actual wait/status mismatch")
        elif self.exit_code is not None or self.cleanup_complete:
            raise ValueError("missing actual consuming wait")
        if self.state == "SUCCEEDED" and (
            not self.cleanup_complete
            or not self.ready
            or not self.ack
            or self.timed_out
            or self.exit_code != 0
            or self.error
        ):
            raise ValueError("incomplete tool cannot succeed")
        if self.finished_ns < self.started_ns:
            raise ValueError("invalid tool timing")
        return self


class InventoryEntryV1(FrozenContract):
    path: str
    kind: Literal["file", "directory", "symlink"]
    mode: Annotated[int, Field(strict=True, ge=0, le=0o7777)]
    sha256: Digest | None = None
    target: str | None = None

    @model_validator(mode="after")
    def scoped_entry(self) -> Self:
        if not self.path or self.path.startswith("/") or "\0" in self.path:
            raise ValueError("relative inventory path required")
        if any(part in ("", ".", "..") for part in self.path.split("/")):
            raise ValueError("canonical inventory path required")
        if (self.kind == "file") != (self.sha256 is not None):
            raise ValueError("file digest required only for actual files")
        if (self.kind == "symlink") != (self.target is not None):
            raise ValueError("actual link target required only for symlinks")
        return self


class DarwinOSObservationV1(FrozenContract):
    contract_kind: Literal["novcheck-darwin-os-observation-v1"]
    schema_version: Literal[1]
    uname: tuple[str, str, str, str, str]
    product_version: str


class RuntimeManifestV1(FrozenContract):
    contract_kind: Literal["novcheck-runtime-manifest-v1"]
    schema_version: Literal[1]
    source_root: Path
    source_sha256: Digest
    environment_sha256: Digest
    executable: Path
    executable_sha256: Digest
    libpython: Path
    libpython_sha256: Digest
    helper: Path
    helper_sha256: Digest
    guard: Path
    guard_sha256: Digest
    guard_source_sha256: Digest
    guard_receipt_sha256: Digest
    uv_lock_sha256: Digest
    python_version: Literal["3.12.13"]
    machine: str
    platform: str
    compiler_receipts: tuple[Path, ...]
    files: tuple[InventoryEntryV1, ...]
    symlinks: tuple[InventoryEntryV1, ...]
    source_files: tuple[InventoryEntryV1, ...] = ()
    stdlib_platform: Path | None = None
    stdlib_platform_sha256: Digest | None = None
    os_observation: DarwinOSObservationV1 | None = None
    platform_provenance: Literal["GUARD_BUILD_WITH_NATIVE_DARWIN_COMPATIBILITY"] | None = None

    @model_validator(mode="after")
    def origin_paths(self) -> Self:
        for name in ("source_root", "executable", "libpython", "helper", "guard"):
            value = getattr(self, name)
            if not value.is_absolute() or "\0" in str(value):
                raise ValueError("absolute actual runtime origin required")
        return self


class EnvironmentReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-environment-receipt-v1"]
    schema_version: Literal[1]
    destination: str
    source_inventory_sha256: Digest
    copied_inventory_sha256: Digest
    source_environment_unchanged: Literal[True]
    runtime: RuntimeManifestV1


class CohortRunV1(FrozenContract):
    contract_kind: Literal["novcheck-cohort-run-v1"]
    schema_version: Literal[1]
    run_id: Digest
    source_root: Path
    runtime_manifest: Path
    source_sha256: Digest
    environment_sha256: Digest
    runtime_sha256: Digest
    machine_digest: Digest
    boot_digest: Digest
    owner_deadline_ns: U64
    startup_deadline_ns: U64
    cleanup_deadline_ns: U64
    owners: tuple[str, ...]
    role_registry_sha256: Digest
    evidence_root: Path
    fence: Path

    @model_validator(mode="after")
    def fixed_scope(self) -> Self:
        if not 0 < self.startup_deadline_ns <= self.owner_deadline_ns < self.cleanup_deadline_ns:
            raise ValueError("startup/owner/cleanup deadlines must retain their distinct bounds")
        if not self.owners or len(set(self.owners)) != len(self.owners):
            raise ValueError("nonempty exact distinct owner scope required")
        for path in (self.source_root, self.runtime_manifest, self.evidence_root, self.fence):
            if not path.is_absolute() or "\0" in str(path):
                raise ValueError("absolute cohort artifact paths required")
        return self


class CanaryChildSlotsV1(FrozenContract):
    marker: Path
    mode: Literal[
        "fast",
        "normal",
        "close-public",
        "dup-public",
        "preexec-stall",
        "reject-startup",
        "fork-exec",
    ]
    delay_ms: Annotated[int, Field(strict=True, ge=0, le=5000)]


class OriginalCommandSlotsV1(FrozenContract):
    command_kind: Literal[
        "report-build",
        "report-reload",
        "batch-report-build",
        "batch-report-reload",
        "projection",
        "guard",
        "supervisor",
        "live-worker",
        "direct-negative",
        "production-child",
        "pytest-controller",
        "launch-supervisor",
        "budget-launch-supervisor",
        "budget-production-child",
    ]
    arguments: tuple[str, ...] = ()
    directory: Path | None = None
    descriptor: Annotated[int, Field(strict=True, ge=0)] | None = None
    variant: Literal["fork", "exec", "spawn", "held-gil", "invalid-lease"] | None = None
    prefix_id: Annotated[int, Field(strict=True, ge=0)] | None = None
    timeout: Literal[1, 5, 10] | None = None
    artifact_sha256: Digest | None = None


class BoundCommandV1(FrozenContract):
    contract_kind: Literal["novcheck-bound-command-v1"] = "novcheck-bound-command-v1"
    schema_version: Literal[1] = 1
    run_id: Digest
    template_id: str
    producer_sha256: Digest
    role: Role
    slots: CanaryChildSlotsV1 | OriginalCommandSlotsV1
    argv: tuple[str, ...]
    argv_sha256: Digest


class BirthIntentV1(FrozenContract):
    contract_kind: Literal["novcheck-birth-intent-v1"] = "novcheck-birth-intent-v1"
    schema_version: Literal[1] = 1
    run_id: Digest
    birth_id: Digest
    command_id: Digest
    parent_pid: Annotated[int, Field(strict=True, gt=0)]
    parent_birth_id: Digest
    template_id: str
    role: Role
    argv_sha256: Digest
    registered_command: BoundCommandV1
    pytest_node: str | None = None
    hash_seed_environment: str | None = None


class BirthOutcomeV1(FrozenContract):
    contract_kind: Literal["novcheck-birth-outcome-v1"] = "novcheck-birth-outcome-v1"
    schema_version: Literal[1] = 1
    run_id: Digest
    birth_id: Digest
    status: Literal["ACCEPTED_START", "OBSERVED_STARTUP_REJECTION", "UNKNOWN"]
    actual_pid: Annotated[int, Field(strict=True, gt=0)] | None
    actual_wait: tuple[int, int] | None
    payload_authorized: bool
    error_category: Literal["OS_ERROR", "STARTUP_ERROR", "NONE"]
    interpreter_diagnostic_sha256: Digest | None = None

    @model_validator(mode="after")
    def honest_startup(self) -> Self:
        if self.status == "ACCEPTED_START":
            if (
                self.actual_pid is None
                or not self.payload_authorized
                or self.error_category != "NONE"
            ):
                raise ValueError("accepted startup requires actual PID and authorization")
        elif self.payload_authorized:
            raise ValueError("unknown/rejected startup cannot authorize a payload")
        if self.actual_wait is not None and self.actual_wait[0] != self.actual_pid:
            raise ValueError("foreign actual wait tuple")
        return self


class PhaseObservationV1(FrozenContract):
    nodeid: str
    when: Literal["setup", "call", "teardown"]
    outcome: Literal["passed", "failed", "skipped", "xfailed"]
    duration: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class OwnerObservationV1(FrozenContract):
    expected_nodes: tuple[str, ...]
    phases: tuple[PhaseObservationV1, ...]
    subtests: tuple[dict[str, JsonValue], ...]
    session_exit: Annotated[int, Field(strict=True)] | None
    root_pid: Annotated[int, Field(strict=True, gt=0)]
    root_wait: tuple[Annotated[int, Field(strict=True)], Annotated[int, Field(strict=True)]] | None
    timed_out: bool
    natural_eof_ns: U64 | None
    forced_cleanup_ns: U64 | None
    observer_zero_writers: bool
    pending_births: tuple[str, ...]
    surviving_births: tuple[str, ...]
    uncovered_births: tuple[str, ...]
    source_before: Digest
    source_after: Digest
    environment_before: Digest
    environment_after: Digest
    expected_seed: str
    actual_seed: str


class NegativeCaseV1(FrozenContract):
    classification: Literal["INTENTIONAL_ORPHAN", "COMPETING_REAPER"]
    nodeid: str
    terminal_receipt: Path
    fence: Path
    individual_exit_status: Annotated[int, Field(strict=True)] | None
    individual_reaper: Annotated[int, Field(strict=True, gt=0)] | None


class ArtifactPinV1(FrozenContract):
    path: Path
    sha256: Digest


class CoordinatorOperationV1(FrozenContract):
    contract_kind: Literal["novcheck-coordinator-operation-v1"]
    schema_version: Literal[1]
    operation: Literal["collect", "run", "verify"]
    owner: str
    output: Path
    inventory: Path | None
    receipt: Path | None


class EntryQualificationV1(FrozenContract):
    contract_kind: Literal["novcheck-entry-qualification-v1"]
    schema_version: Literal[1]
    source_sha256: Digest
    runtime_sha256: Digest
    entry_result: ArtifactPinV1
    birth_result: ArtifactPinV1
    coordinator_result: ArtifactPinV1


class CohortReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-cohort-receipt-v1"]
    schema_version: Literal[1]
    policy: Literal["darwin-trusted-test-cohort-v1"] = "darwin-trusted-test-cohort-v1"
    run: CohortRunV1
    owner: str
    state: Literal["PASSED", "FAILED", "INCOMPLETE"]
    inventory: ArtifactPinV1
    job: ArtifactPinV1
    pytest_events: ArtifactPinV1
    native_events: ArtifactPinV1
    observation: OwnerObservationV1
    births: tuple[BirthOutcomeV1, ...]
    negative_cases: tuple[NegativeCaseV1, ...]
    actual_argv: tuple[str, ...]
    actual_executable: Path
    flags: tuple[str, ...]


class CohortInventoryV1(FrozenContract):
    contract_kind: Literal["novcheck-cohort-inventory-v1"]
    schema_version: Literal[1]
    source_sha256: Digest
    environment_sha256: Digest
    runtime_sha256: Digest
    owners: tuple[str, ...]
    seed: str
    flags: tuple[str, ...]
    executable: Path
    nodes_by_owner: dict[str, tuple[str, ...]]
    collection_receipts: tuple[ArtifactPinV1, ...]


class CollectionReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-cohort-collection-v1"]
    schema_version: Literal[1]
    run_id: Digest
    run: CohortRunV1
    owner: str
    source_sha256: Digest
    environment_sha256: Digest
    runtime_sha256: Digest
    job: ArtifactPinV1
    events: ArtifactPinV1
    native_events: ArtifactPinV1
    root_pid: Annotated[int, Field(strict=True, gt=0)]
    root_wait: tuple[Annotated[int, Field(strict=True)], Annotated[int, Field(strict=True)]]
    natural_eof_ns: U64
    observer_zero_writers: Literal[True]
    forced_cleanup_ns: None
    session_exit: Literal[0]
    nodes: tuple[str, ...]
    seed: str
    flags: tuple[str, ...]
    executable: Path


class RecoveryReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-cohort-recovery-v1"]
    schema_version: Literal[1]
    incident: Path
    incident_sha256: Digest
    authorization: ArtifactPinV1
    machine_digest: Digest
    old_boot_digest: Digest
    new_boot_digest: Digest
    archive: ArtifactPinV1
    outcome: Literal["ARCHIVED_AFTER_AUTHORIZED_CHANGED_BOOT"]
    interrupted_receipt_promoted: Literal[False]


class HostProofV1(FrozenContract):
    contract_kind: Literal["novcheck-host-proof-v1"]
    schema_version: Literal[1]
    source_sha256: Digest
    runtime_sha256: Digest
    canary_receipts: tuple[ArtifactPinV1, ...]
    owner_receipts: tuple[ArtifactPinV1, ...]


class InterpreterFlagsV1(FrozenContract):
    isolated: Literal[0, 1]
    ignore_environment: Literal[0, 1]
    dont_write_bytecode: Literal[0, 1]
    hash_randomization: Literal[0, 1]


class InterpreterDiagnosticV1(FrozenContract):
    contract_kind: Literal["novcheck-interpreter-diagnostic-v1"]
    schema_version: Literal[1]
    run_id: Digest
    birth_id: Digest
    pid: Annotated[int, Field(strict=True, gt=0)]
    role: Role
    argv_sha256: Digest
    executable: Path
    prefix: Path
    base_prefix: Path
    python_version: str
    libpython_origin: Path
    flags: InterpreterFlagsV1
    module_origins: dict[str, str]
    pydantic_version: str
    hash_seed_environment: str | None
    effective_seed_mode: Literal["ENVIRONMENT", "IGNORED_ENVIRONMENT", "RANDOM"]
    builtin_string_hash: Annotated[int, Field(strict=True)]
