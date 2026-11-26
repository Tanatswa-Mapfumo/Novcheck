"""Versioned, immutable test-cohort control contracts."""

from enum import IntEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    profile: Literal["clang_plan", "clang_cc1", "ld", "native_tool_probe", "git_metadata"]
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


class BoundCommandV1(FrozenContract):
    contract_kind: Literal["novcheck-bound-command-v1"] = "novcheck-bound-command-v1"
    schema_version: Literal[1] = 1
    run_id: Digest
    template_id: str
    producer_sha256: Digest
    role: Role
    slots: CanaryChildSlotsV1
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
