"""Pinned provisioning validation; no import-time download or installation."""

import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import tarfile
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, cast

from pydantic import JsonValue

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.provision_models import (
    ArtifactPinV1,
    ArtifactReceiptV1,
    BottleMetadataV1,
    BottlePublisherReceiptV1,
    FrozenFormulaSnapshotV1,
    PackagePinV1,
    ProvisioningAuthorizationV1,
    ProvisioningDeadlinesV1,
    ProvisioningJobV1,
    ProvisioningOutcomeV1,
    ProvisioningPlanV1,
    StagedArtifactV1,
)

PLAN_SHA256 = "b8c522b11b8038a3d2777f78719820840d346b3946df89a2a20ce108816b4fb2"
APPROVAL_SHA256 = "9791b8dcc52979152137622b9f4e90897a7203b650a12f00d5c7cb3b9da0e65b"
APPROVED_PLAN_SHA256 = "0569970de33011abcd171b209a09c4f58c2f7df6fedc139df96d83b16cf79f3a"
FROZEN_CORE_COMMIT = "87b31c623462c05a194d2d73a964e25cfe1ab9a0"
PINNED_PLAN = (
    Path(__file__).resolve().parents[3]
    / "docs/superpowers/plans/2026-11-25-private-alpha-runner-runtime-artifacts.json"
)
STAGE_SECONDS = {
    "staging": 900,
    "dry_run": 60,
    "installer": 480,
    "media": 180,
    "cleanup": 120,
    "persistence": 30,
    "reserve": 30,
}
FROZEN_POST_INSTALL_STEPS: dict[str, tuple[dict[str, JsonValue], ...]] = {
    "gnutls": (
        {
            "source": {"path": "{{etc}}/ca-certificates/cert.pem"},
            "target": {"path": "{{pkgetc}}/cert.pem"},
            "force": True,
            "type": "symlink",
        },
    ),
    "glib": ({"path": {"path": "{{HOMEBREW_PREFIX}}/lib/gio/modules"}, "type": "mkdir_p"},),
}


def load_provisioning_plan(path: Path = PINNED_PLAN) -> ProvisioningPlanV1:
    if path.is_symlink() or not path.is_file():
        raise ValueError("actual pinned provisioning manifest required")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PLAN_SHA256:
        raise ValueError("unapproved provisioning digest or package/upgrade scope")
    return ProvisioningPlanV1.model_validate_json(raw)


def load_provisioning_authorization(path: Path) -> ProvisioningAuthorizationV1:
    """Validate the preserved record; this alone creates no active execution authority."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("actual explicit execution approval record is required")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != APPROVAL_SHA256:
        raise ValueError("approval bytes or explicit installation scope differ")
    approval = ProvisioningAuthorizationV1.model_validate_json(raw)
    if (
        approval.linux_manifest_sha256 != PLAN_SHA256
        or approval.plan_sha256 != APPROVED_PLAN_SHA256
        or set(approval.not_authorized)
        != {"AWS", "PAID_CALLS", "LIVE_PROFILE_ACTIVATION", "ATTENDED_RESTART_NOW"}
    ):
        raise ValueError("approval has a foreign plan, manifest or reserved-action scope")
    return approval


def _assert_pinned_manifest(manifest: ProvisioningPlanV1) -> None:
    if manifest != load_provisioning_plan():
        raise ValueError(
            "provisioning manifest differs from the exact approved package/input scope"
        )


def planned_artifacts(manifest: ProvisioningPlanV1) -> tuple[ArtifactPinV1, ...]:
    """The19 frozen binary inputs; formula metadata and locked wheels are separate."""
    _assert_pinned_manifest(manifest)
    artifacts: list[ArtifactPinV1] = []
    for package in manifest.homebrew_changes:
        version = package.version + (f"_{package.revision}" if package.revision else "")
        artifacts.append(
            ArtifactPinV1(
                name=package.name,
                kind="bottle",
                filename=f"{package.name}--{version}.{manifest.architecture}.bottle.tar.gz",
                url=package.bottle.url,
                sha256=package.bottle.sha256,
            )
        )
    artifacts += [
        ArtifactPinV1(
            name="linux_image",
            kind="linux_image",
            filename="ubuntu-24.04-server-cloudimg-arm64.img",
            url=manifest.linux_image.url,
            sha256=manifest.linux_image.sha256,
        ),
        ArtifactPinV1(
            name="linux_uv",
            kind="linux_uv",
            filename=manifest.linux_uv.artifact.filename,
            url=manifest.linux_uv.artifact.url,
            sha256=manifest.linux_uv.artifact.sha256,
        ),
    ]
    return tuple(artifacts)


def formula_metadata_artifacts(
    manifest: ProvisioningPlanV1, frozen_metadata: object
) -> tuple[ArtifactPinV1, ...]:
    _assert_pinned_manifest(manifest)
    metadata = FrozenFormulaSnapshotV1.model_validate(frozen_metadata)
    by_name = {formula.name: formula for formula in metadata.formulae}
    if len(by_name) != len(metadata.formulae) or set(by_name) != {
        package.name for package in manifest.homebrew_changes
    }:
        raise ValueError("frozen formula metadata has a foreign or duplicate package set")
    artifacts: list[ArtifactPinV1] = []
    for package in manifest.homebrew_changes:
        formula = by_name[package.name]
        shard = "lib" if package.name.startswith("lib") else package.name[0]
        expected_path = f"Formula/{shard}/{package.name}.rb"
        if (
            formula.tap_git_head != FROZEN_CORE_COMMIT
            or formula.ruby_source_path != expected_path
            or formula.ruby_source_checksum != {"sha256": package.source_sha256}
            or formula.versions.stable != package.version
            or formula.revision != package.revision
            or (formula.post_install_steps or ()) != FROZEN_POST_INSTALL_STEPS.get(package.name, ())
        ):
            raise ValueError(
                "formula source/version or post-install scope differs from frozen inputs"
            )
        artifacts.append(
            ArtifactPinV1(
                name=package.name,
                kind="homebrew_formula",
                filename=package.name + ".rb",
                url=(
                    "https://raw.githubusercontent.com/Homebrew/homebrew-core/"
                    + FROZEN_CORE_COMMIT
                    + "/"
                    + formula.ruby_source_path
                ),
                sha256=package.source_sha256,
            )
        )
    return tuple(artifacts)


def dependency_order(
    manifest: ProvisioningPlanV1, *, installed: Mapping[str, str]
) -> tuple[PackagePinV1, ...]:
    _assert_pinned_manifest(manifest)
    pending = {package.name: package for package in manifest.homebrew_changes}
    external = {dep for package in pending.values() for dep in package.dependencies} - set(pending)
    if any(not installed.get(name) for name in external):
        raise ValueError("unresolved existing dependency in pinned package graph")
    complete = set(installed) - set(pending)
    ordered: list[PackagePinV1] = []
    while pending:
        ready = [
            package for package in pending.values() if set(package.dependencies).issubset(complete)
        ]
        if not ready:
            raise ValueError("pinned dependency graph is cyclic or unresolved")
        for package in ready:
            ordered.append(package)
            complete.add(package.name)
            del pending[package.name]
    return tuple(ordered)


def validate_archive_member(name: str, *, kind: str, target: str = "") -> PurePosixPath:
    if (
        not name
        or "\0" in name
        or name.startswith("/")
        or ".." in name.split("/")
        or kind not in {"file", "directory", "symlink", "hardlink"}
    ):
        raise ValueError("archive member escapes staging or has an unsupported type")
    path = PurePosixPath(name)
    if kind in {"symlink", "hardlink"}:
        if not target or "\0" in target or target.startswith("/"):
            raise ValueError("archive link escapes staging")
        parts = list(path.parent.parts) if kind == "symlink" else []
        for part in target.split("/"):
            if part == "..":
                if not parts:
                    raise ValueError("archive link escapes staging")
                parts.pop()
            elif part not in {"", "."}:
                parts.append(part)
    return path


def verify_prefix_preservation(
    before: Mapping[str, str],
    after: Mapping[str, str],
    *,
    allowed_links: tuple[str, ...],
) -> None:
    for path, fingerprint in before.items():
        if fingerprint == after.get(path):
            continue
        if (
            path.startswith("Cellar/")
            or path not in allowed_links
            or not fingerprint.startswith("link:")
            or not after.get(path, "").startswith("link:")
        ):
            raise ValueError("original keg or unrelated prefix entry changed")


def provisioning_deadlines(
    *,
    run_started_ns: int,
    now_ns: int,
    stage: str,
    enclosing_deadline_ns: int,
    stage_started_ns: int | None = None,
) -> ProvisioningDeadlinesV1:
    if stage_started_ns is None:
        if stage != "staging":
            raise ValueError("actual stage start required outside artifact staging")
        stage_started_ns = run_started_ns
    if stage not in STAGE_SECONDS or not 0 < run_started_ns <= stage_started_ns <= now_ns:
        raise ValueError("unknown provisioning stage or invalid monotonic time")
    maximum, cleanup = (180, 10) if stage == "staging" else (300, 30)
    deadline = min(
        stage_started_ns + STAGE_SECONDS[stage] * 1_000_000_000,
        run_started_ns + 1800_000_000_000,
        enclosing_deadline_ns,
        now_ns + maximum * 1_000_000_000,
    )
    work = deadline - cleanup * 1_000_000_000
    if work <= now_ns:
        raise ValueError("provisioning stage has no work budget after cleanup reserve")
    return ProvisioningDeadlinesV1(work_deadline_ns=work, cleanup_deadline_ns=deadline)


def evaluate_provisioning_jobs(
    observations: tuple[dict[str, object], ...], *, partial_paths: tuple[Path, ...]
) -> ProvisioningOutcomeV1:
    jobs = tuple(ProvisioningJobV1.model_validate(value) for value in observations)
    if not jobs:
        raise ValueError("no actual installer observations were supplied")
    incomplete = any(
        job.actual_pid is None
        or job.raw_wait is None
        or job.raw_wait[0] != job.actual_pid
        or not job.normal_completion
        or not job.helpers_accounted
        or job.forced_stop
        for job in jobs
    )
    state = (
        "INCOMPLETE"
        if incomplete
        else "FAILED"
        if any(job.raw_wait is not None and job.raw_wait[1] != 0 for job in jobs)
        else "PASSED"
    )
    return ProvisioningOutcomeV1(
        contract_kind="novcheck-provisioning-observation-v1",
        schema_version=1,
        state=state,
        retain_fence=incomplete,
        jobs=jobs,
        partial_paths=partial_paths,
    )


def stage_artifact_stream(
    stream: BinaryIO,
    destination: Path,
    *,
    expected_sha256: str,
    source_url: str | None = None,
) -> StagedArtifactV1:
    if re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
        raise ValueError("valid pinned artifact digest required before I/O")
    if destination.exists() or destination.is_symlink():
        raise ValueError("artifact destination must be fresh")
    partial = destination.with_name(destination.name + ".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    digest = hashlib.sha256()
    count = 0
    with os.fdopen(descriptor, "wb") as output:
        while chunk := stream.read(1024 * 1024):
            output.write(chunk)
            digest.update(chunk)
            count += len(chunk)
        output.flush()
        os.fsync(output.fileno())
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise ValueError("publisher artifact digest mismatch; partial bytes preserved")
        os.fchmod(output.fileno(), 0o444)
    # An exclusive link publishes verified bytes without overwriting any prior work.
    # Retain the input name as evidence, including after successful verification.
    os.link(partial, destination, follow_symlinks=False)
    return StagedArtifactV1(
        contract_kind="novcheck-staged-artifact-v1",
        schema_version=1,
        path=destination,
        partial_path=partial,
        source_url=source_url,
        expected_sha256=expected_sha256,
        actual_sha256=actual,
        byte_count=count,
        verified=True,
        installed=False,
    )


def extract_archive_safely(archive: Path, destination: Path, *, expected_sha256: str) -> None:
    if archive.is_symlink() or bootstrap.digest_file(archive) != expected_sha256:
        raise ValueError("archive digest differs from verified input")
    if destination.exists() or destination.is_symlink():
        raise ValueError("archive staging destination must be fresh")
    with tarfile.open(archive, "r:*") as source:
        members = source.getmembers()
        for member in members:
            kind = (
                "file"
                if member.isfile()
                else "directory"
                if member.isdir()
                else "symlink"
                if member.issym()
                else "hardlink"
                if member.islnk()
                else "unsupported"
            )
            validate_archive_member(member.name, kind=kind, target=member.linkname)
        destination.mkdir(mode=0o700)
        source.extractall(destination, members=members, filter="data")


def _bottle_member_hashes(
    archive: Path, expected_sha256: str, members: tuple[str, ...]
) -> dict[str, str]:
    if archive.is_symlink() or not archive.is_file():
        raise ValueError("actual approved bottle archive is required")
    descriptor = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW)
    hashes: dict[str, str] = {}
    with os.fdopen(descriptor, "rb") as raw:
        before = os.fstat(raw.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("actual regular approved archive is required")
        if hashlib.file_digest(raw, "sha256").hexdigest() != expected_sha256:
            raise ValueError("bottle archive differs from the approved publisher digest")
        raw.seek(0)
        with tarfile.open(fileobj=raw, mode="r:*") as source:
            entries = source.getmembers()
            for name in members:
                matches = [member for member in entries if str(PurePosixPath(member.name)) == name]
                if len(matches) != 1 or not matches[0].isfile():
                    raise ValueError("unambiguous regular metadata member missing from bottle")
                body = source.extractfile(matches[0])
                if body is None:
                    raise ValueError("actual bottle metadata bytes are missing")
                digest = hashlib.sha256()
                with body:
                    while chunk := body.read(1024 * 1024):
                        digest.update(chunk)
                hashes[name] = digest.hexdigest()
        after = os.fstat(raw.fileno())
        if any(
            getattr(before, field) != getattr(after, field)
            for field in ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        ):
            raise ValueError("approved bottle archive changed while reading metadata")
    return hashes


def inspect_bottle_metadata(
    staging: Path,
    package: PackagePinV1,
    *,
    archive: Path,
    official_formula: Path,
) -> BottleMetadataV1:
    version = package.version + (f"_{package.revision}" if package.revision else "")
    rack, keg = staging / package.name, staging / package.name / version
    if (
        staging.is_symlink()
        or not staging.is_dir()
        or {path.name for path in staging.iterdir()} != {package.name}
        or rack.is_symlink()
        or not rack.is_dir()
        or {path.name for path in rack.iterdir()} != {version}
        or keg.is_symlink()
        or not keg.is_dir()
        or (keg / ".brew").is_symlink()
    ):
        raise ValueError("bottle contains an unlisted package/version or indirect keg")
    formula = keg / ".brew" / (package.name + ".rb")
    receipt = keg / "INSTALL_RECEIPT.json"
    if any(path.is_symlink() or not path.is_file() for path in (formula, receipt)):
        raise ValueError("actual publisher formula and bottle receipt are required")
    if (
        official_formula.is_symlink()
        or not official_formula.is_file()
        or bootstrap.digest_file(official_formula) != package.source_sha256
    ):
        raise ValueError("official formula differs from the pinned publisher source digest")
    formula_name = (formula.relative_to(staging)).as_posix()
    receipt_name = (receipt.relative_to(staging)).as_posix()
    hashes = _bottle_member_hashes(archive, package.bottle.sha256, (formula_name, receipt_name))
    actual_formula = bootstrap.digest_file(formula)
    receipt_bytes = receipt.read_bytes()
    actual_receipt = hashlib.sha256(receipt_bytes).hexdigest()
    if actual_formula != hashes[formula_name] or actual_receipt != hashes[receipt_name]:
        raise ValueError("extracted formula or receipt differs from the authenticated bottle bytes")
    # Homebrew strips the bottle block from its build formula. The two published
    # representations have independent authorities; their hashes need not match.
    metadata = BottlePublisherReceiptV1.model_validate_json(receipt_bytes)
    if metadata.source.versions.stable != package.version:
        raise ValueError("publisher bottle receipt has a foreign version")
    return BottleMetadataV1(
        contract_kind="novcheck-pinned-bottle-metadata-v1",
        schema_version=1,
        package=package.name,
        version=package.version,
        revision=package.revision,
        keg=keg,
        formula=formula,
        formula_sha256=actual_formula,
        official_formula=official_formula,
        official_formula_sha256=package.source_sha256,
        archive=archive,
        archive_sha256=package.bottle.sha256,
        publisher_receipt=receipt,
        publisher_receipt_sha256=actual_receipt,
        arch=metadata.arch,
    )


@dataclass(frozen=True)
class _StagingAuthority:
    root: Path
    evidence: Path
    lock_fd: int
    run_id: str
    source_sha256: str
    run_started_ns: int
    stage_started_ns: int
    enclosing_deadline_ns: int


_STAGING: ContextVar[_StagingAuthority | None] = ContextVar("novcheck_pinned_staging", default=None)


def _require_staging_authority(
    manifest: ProvisioningPlanV1, destination: Path
) -> _StagingAuthority:
    authority = _STAGING.get()
    if authority is None:
        raise ValueError("current explicit provisioning authority is required before I/O")
    if (
        manifest != load_provisioning_plan()
        or authority.root != PINNED_PLAN.parents[3]
        or destination != authority.evidence / "artifacts"
        or signal.getsignal(signal.SIGALRM) != signal.SIG_DFL
        or signal.getitimer(signal.ITIMER_REAL)[0] <= 0
    ):
        raise ValueError(
            "provisioning authority, pinned plan, destination or kernel deadline differs"
        )
    lock = os.fstat(authority.lock_fd)
    expected = (authority.root / ".git/novcheck-resource.lock").stat()
    if (lock.st_dev, lock.st_ino) != (expected.st_dev, expected.st_ino):
        raise ValueError("provisioning authority has no actual common admission lock")
    fcntl.flock(authority.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fence = json.loads((authority.root / ".git" / bootstrap.FENCE_NAME).read_bytes())
    if (
        fence.get("kind") != "novcheck-pinned-provisioning-run-v1"
        or fence.get("run_id") != authority.run_id
        or fence.get("plan_sha256") != PLAN_SHA256
        or fence.get("approval_sha256") != APPROVAL_SHA256
        or fence.get("source_sha256") != authority.source_sha256
        or fence.get("evidence") != str(authority.evidence)
    ):
        raise ValueError("provisioning authority differs from its durable run fence")
    return authority


def _public_response(url: str, *, timeout: float) -> BinaryIO:
    if not url.startswith("https://"):
        raise ValueError("HTTPS publisher artifact required")
    try:
        return cast(BinaryIO, urllib.request.urlopen(url, timeout=timeout))
    except urllib.error.HTTPError as exc:
        if exc.code != 401 or not url.startswith("https://ghcr.io/v2/homebrew/core/"):
            raise
    # Public GHCR pull authentication: no account credential and no token is persisted.
    package = url.split("/blobs/", 1)[0].removeprefix("https://ghcr.io/v2/")
    token_url = "https://ghcr.io/token?service=ghcr.io&scope=repository:" + package + ":pull"
    with urllib.request.urlopen(token_url, timeout=timeout) as response:
        value = json.loads(response.read())
    token: object = value.get("token")
    if not isinstance(token, str) or not token:
        raise ValueError("publisher public pull authentication failed")
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    return cast(BinaryIO, urllib.request.urlopen(request, timeout=timeout))


def stage_artifacts(manifest: ProvisioningPlanV1, *, destination: Path) -> ArtifactReceiptV1:
    authority = _require_staging_authority(manifest, destination)
    destination.mkdir(mode=0o700)
    receipts: list[StagedArtifactV1] = []
    for index, artifact in enumerate(planned_artifacts(manifest)):
        name, url, digest = artifact.filename, artifact.url, artifact.sha256
        budget = provisioning_deadlines(
            run_started_ns=authority.run_started_ns,
            stage_started_ns=authority.stage_started_ns,
            now_ns=time.monotonic_ns(),
            stage="staging",
            enclosing_deadline_ns=authority.enclosing_deadline_ns,
        )
        intent = {
            "artifact": name,
            "url": url,
            "expected_sha256": digest,
            "work_deadline_ns": budget.work_deadline_ns,
            "cleanup_deadline_ns": budget.cleanup_deadline_ns,
        }
        bootstrap.write_record_new(destination / f"{index:02d}-intent.json", intent)
        remaining = (budget.work_deadline_ns - time.monotonic_ns()) / 1_000_000_000
        if remaining <= 0:
            raise ValueError("artifact work deadline exhausted before download")
        with bootstrap.hard_deadline(remaining):
            with _public_response(url, timeout=min(30, remaining)) as response:
                receipt = stage_artifact_stream(
                    response, destination / name, expected_sha256=digest, source_url=url
                )
        bootstrap.write_record_new(
            destination / f"{index:02d}-verified.json", receipt.model_dump(mode="json")
        )
        receipts.append(receipt)
    result = ArtifactReceiptV1(
        contract_kind="novcheck-provisioning-artifact-receipt-v1",
        schema_version=1,
        run_id=authority.run_id,
        source_sha256=authority.source_sha256,
        plan_sha256=PLAN_SHA256,
        artifacts=tuple(receipts),
        downloaded=True,
        verified=True,
        installed=False,
    )
    bootstrap.write_record_new(destination / "receipt.json", result.model_dump(mode="json"))
    return result
