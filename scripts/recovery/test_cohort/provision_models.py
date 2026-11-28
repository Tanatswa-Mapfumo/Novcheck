"""Immutable contracts for the separately authorized pinned provisioning route."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue

from scripts.recovery.test_cohort.models import U32, U64, Digest, FrozenContract

GitCommit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class BottlePinV1(FrozenContract):
    cellar: str
    url: str
    sha256: Digest


class PackagePinV1(FrozenContract):
    name: str
    version: str
    revision: U32
    installed: tuple[str, ...]
    bottle: BottlePinV1
    dependencies: tuple[str, ...]
    # Frozen manifest's legacy Ruby-method flag. Declarative steps are separate.
    post_install: Literal[False]
    source_sha256: Digest
    action: Literal["NEW", "UPGRADE_KEEP_OLD_KEG"]
    formula_metadata: str
    downloaded: Literal[False]


class UpgradePinV1(FrozenContract):
    # Preserve the publisher schema's field name without shadowing Python syntax.
    from_: str = Field(alias="from")
    to: str


class ImagePinV1(FrozenContract):
    url: str
    sha256: Digest
    checksums_source: str
    manifest_source: str
    python: str
    downloaded: Literal[False]


class WheelPinV1(FrozenContract):
    filename: str
    url: str
    sha256: Digest


class UvPinV1(FrozenContract):
    publisher_metadata: str
    version: str
    artifact: WheelPinV1
    downloaded: Literal[False]
    executed: Literal[False]


class ProvisioningPlanV1(FrozenContract):
    contract_kind: Literal["novcheck-runner-runtime-provisioning-plan-v1"]
    client_date: str
    scope: Literal["PLANNING_METADATA_NOT_PROVISIONED_OR_AUTHORIZED_EXECUTION"]
    qemu_version: Literal["11.1.1"]
    architecture: Literal["arm64_tahoe"]
    homebrew_prefix: Literal["/opt/homebrew"]
    homebrew_changes: tuple[PackagePinV1, ...]
    protected_existing_changes: dict[str, UpgradePinV1]
    old_keg_deletion_authorized: Literal[False]
    unlisted_updates_authorized: Literal[False]
    linux_image: ImagePinV1
    linux_uv: UvPinV1
    project_dependencies: str
    runtime_vm_authorized: Literal[False]
    native_tests_executed: Literal[0]


class ProvisioningDeadlinesV1(FrozenContract):
    work_deadline_ns: U64
    cleanup_deadline_ns: U64


class ProvisioningJobV1(FrozenContract):
    job_id: str
    actual_pid: U32 | None
    raw_wait: tuple[int, int] | None
    normal_completion: bool
    helpers_accounted: bool
    forced_stop: bool


class ProvisioningOutcomeV1(FrozenContract):
    contract_kind: Literal["novcheck-provisioning-observation-v1"]
    schema_version: Literal[1]
    state: Literal["PASSED", "FAILED", "INCOMPLETE"]
    retain_fence: bool
    jobs: tuple[ProvisioningJobV1, ...]
    partial_paths: tuple[Path, ...]


class StagedArtifactV1(FrozenContract):
    contract_kind: Literal["novcheck-staged-artifact-v1"]
    schema_version: Literal[1]
    path: Path
    partial_path: Path
    source_url: str | None
    expected_sha256: Digest
    actual_sha256: Digest
    byte_count: U64
    verified: Literal[True]
    installed: Literal[False]


class ArtifactReceiptV1(FrozenContract):
    contract_kind: Literal["novcheck-provisioning-artifact-receipt-v1"]
    schema_version: Literal[1]
    run_id: Digest
    source_sha256: Digest
    plan_sha256: Digest
    artifacts: tuple[StagedArtifactV1, ...]
    downloaded: Literal[True]
    verified: Literal[True]
    installed: Literal[False]


class ArtifactPinV1(FrozenContract):
    name: str
    kind: Literal["bottle", "linux_image", "linux_uv", "project_wheel", "homebrew_formula"]
    filename: str
    url: str
    sha256: Digest


class ProvisioningAuthorizationV1(FrozenContract):
    # Exact, separately pinned owner-record schema; not a new authorization event.
    recorded_utc: AwareDatetime
    exact_answer: str
    normalized_answer: str
    responds_to: str
    plan: str
    plan_sha256: Digest
    approved_scope: Literal[
        "INLINE_P0_P7_IMPLEMENTATION_AND_QUALIFICATION_INCLUDING_CONDITIONAL_LINUX_PROVISIONING"
    ]
    linux_manifest_sha256: Digest
    linux_changes: str
    not_authorized: tuple[str, ...]
    application_baseline: GitCommit
    execution_baseline: GitCommit


class _PublisherMetadataSubset(FrozenContract):
    # Homebrew metadata has additional publisher fields. Preserve the entire raw
    # hashed receipt, while parsing only the fields this consumer understands.
    model_config = ConfigDict(extra="ignore", frozen=True)


class _PublisherVersionsV1(_PublisherMetadataSubset):
    stable: str


class _PublisherSourceV1(_PublisherMetadataSubset):
    versions: _PublisherVersionsV1


class FrozenFormulaMetadataV1(_PublisherMetadataSubset):
    name: str
    versions: _PublisherVersionsV1
    revision: U32
    ruby_source_path: str
    ruby_source_checksum: dict[str, Digest]
    tap_git_head: GitCommit
    post_install_defined: Literal[False]
    post_install_steps: tuple[dict[str, JsonValue], ...] | None
    service: None


class FrozenFormulaSnapshotV1(_PublisherMetadataSubset):
    formulae: tuple[FrozenFormulaMetadataV1, ...]


class BottlePublisherReceiptV1(_PublisherMetadataSubset):
    arch: Literal["arm64"]
    built_as_bottle: Literal[True]
    source: _PublisherSourceV1


class BottleMetadataV1(FrozenContract):
    contract_kind: Literal["novcheck-pinned-bottle-metadata-v1"]
    schema_version: Literal[1]
    package: str
    version: str
    revision: U32
    keg: Path
    formula: Path
    formula_sha256: Digest
    official_formula: Path
    official_formula_sha256: Digest
    archive: Path
    archive_sha256: Digest
    publisher_receipt: Path
    publisher_receipt_sha256: Digest
    arch: Literal["arm64"]


class MediaInputV1(FrozenContract):
    name: str
    path: Path
    sha256: Digest
    byte_count: U64
    mode: U32


class NoCloudMediaV1(FrozenContract):
    contract_kind: Literal["novcheck-nocloud-media-v1"]
    schema_version: Literal[1]
    path: Path
    partial_path: Path
    sha256: Digest
    byte_count: U64
    created_utc: AwareDatetime
    volume_id: Literal["CIDATA"]
    format: Literal["iso9660-joliet-level3"]
    inputs: tuple[MediaInputV1, ...]
