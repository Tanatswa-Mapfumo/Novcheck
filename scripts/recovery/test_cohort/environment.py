"""Copy a locked test environment without resolving or modifying dependencies."""

import hashlib
import json
import os
import plistlib
import shutil
import stat
import sys
from pathlib import Path

from pydantic import JsonValue

from scripts.recovery.test_cohort.bootstrap import digest_file, write_record_new
from scripts.recovery.test_cohort.models import (
    EnvironmentReceiptV1,
    InventoryEntryV1,
    RuntimeManifestV1,
    ToolRecipeV1,
)


def observe_darwin_os() -> dict[str, JsonValue]:
    """Actual kernel tuple and OS product file; no lazy platform subprocesses."""
    if sys.platform != "darwin":
        raise ValueError("Darwin OS observation required")
    path = Path("/System/Library/CoreServices/SystemVersion.plist")
    with path.open("rb") as stream:
        product = plistlib.load(stream)
    version = product.get("ProductVersion")
    if not isinstance(version, str) or not version:
        raise ValueError("actual OS product version is unavailable")
    return {
        "contract_kind": "novcheck-darwin-os-observation-v1",
        "schema_version": 1,
        "uname": list(os.uname()),
        "product_version": version,
    }


def file_inventory(root: Path) -> tuple[InventoryEntryV1, ...]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("inventory requires an actual owned directory")
    entries: list[InventoryEntryV1] = []
    for parent, directories, filenames in os.walk(root, followlinks=False):
        for name in sorted(directories + filenames):
            path = Path(parent) / name
            information = path.lstat()
            values: dict[str, object] = {
                "path": path.relative_to(root).as_posix(),
                "mode": stat.S_IMODE(information.st_mode),
            }
            if stat.S_ISLNK(information.st_mode):
                values.update(kind="symlink", target=os.readlink(path))
            elif stat.S_ISDIR(information.st_mode):
                values["kind"] = "directory"
            elif stat.S_ISREG(information.st_mode):
                values.update(kind="file", sha256=digest_file(path))
            else:
                raise ValueError("unsupported special file in runtime inventory")
            entries.append(InventoryEntryV1.model_validate(values))
    return tuple(sorted(entries, key=lambda entry: entry.path))


def inventory_digest(entries: tuple[InventoryEntryV1, ...]) -> str:
    data = [entry.model_dump(mode="json") for entry in entries]
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def verify_file_inventory(root: Path, inventory: tuple[InventoryEntryV1, ...]) -> None:
    if file_inventory(root) != inventory:
        raise ValueError("runtime inventory changed")


def verify_runtime_inventory(runtime: RuntimeManifestV1, *, manifest_sha256: str) -> None:
    """Recompute every byte and mode, with the self-excluded manifest pinned separately."""
    root = runtime.executable.parent.parent
    if digest_file(root / "runtime-manifest.json") != manifest_sha256:
        raise ValueError("runtime manifest changed")
    actual = tuple(entry for entry in file_inventory(root) if entry.path != "runtime-manifest.json")
    expected = tuple(sorted(runtime.files + runtime.symlinks, key=lambda entry: entry.path))
    if actual != expected or inventory_digest(actual) != runtime.environment_sha256:
        raise ValueError("runtime inventory changed")


def verified_helper_bytes(path: Path, expected_sha256: str) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("actual regular helper source required")
        source = stream.read()
    if hashlib.sha256(source).hexdigest() != expected_sha256 or b"\0" in source:
        raise ValueError("helper source digest mismatch")
    return source


def build_test_environment(
    root: Path, destination: Path, runtime: RuntimeManifestV1
) -> EnvironmentReceiptV1:
    if destination.exists() or destination.is_symlink():
        raise ValueError("fresh copied environment destination required")
    root, destination = root.resolve(), destination.absolute()
    if not destination.resolve().is_relative_to(root):
        raise ValueError("fresh runtime must stay within the owned source checkout")
    if root != Path(runtime.source_root).resolve():
        raise ValueError("runtime source checkout differs")
    source = root / ".venv"
    original = file_inventory(source)
    source_digest = inventory_digest(original)
    if source_digest != runtime.environment_sha256:
        raise ValueError("locked source environment inventory changed")
    if digest_file(root / "uv.lock") != runtime.uv_lock_sha256:
        raise ValueError("locked dependency source changed")
    for path, expected in (
        (Path(runtime.executable), runtime.executable_sha256),
        (Path(runtime.libpython), runtime.libpython_sha256),
        (Path(runtime.guard), runtime.guard_sha256),
        (Path(runtime.guard).with_suffix(".json"), runtime.guard_receipt_sha256),
    ):
        if digest_file(path) != expected:
            raise ValueError("runtime build input changed")
    helper_source = verified_helper_bytes(Path(runtime.helper), runtime.helper_sha256)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, symlinks=True, copy_function=shutil.copy2)
    verify_file_inventory(destination, original)
    executable = destination / "bin/python"
    # Preserve the copy's original link; never follow it while replacing the entry.
    executable.rename(destination / "bin/python.original-link")
    shutil.copy2(runtime.executable, executable, follow_symlinks=False)
    executable.chmod(0o755)
    helper = destination / "_novcheck_entry_helper.py"
    with helper.open("xb") as stream:
        stream.write(helper_source)
    helper.chmod(0o600)
    verify_file_inventory(source, original)
    # This is an owned test-runtime copy. Freeze its inputs; never change the
    # original environment or use writable package files as an execution cache.
    control = destination / "_novcheck_runtime_write_control.txt"
    control.write_bytes(b"owned immutable runtime control\n")
    for parent, directories, filenames in os.walk(destination, topdown=False, followlinks=False):
        for name in filenames + directories:
            path = Path(parent) / name
            if not path.is_symlink():
                path.chmod(stat.S_IMODE(path.stat().st_mode) & ~0o222)
    from scripts.recovery.test_cohort._entry_helper import EPOCH_NAME, runtime_stat_entries

    info = destination.stat()
    write_record_new(
        destination / EPOCH_NAME,
        {
            "contract_kind": "novcheck-runtime-stat-epoch-v1",
            "schema_version": 1,
            "device": info.st_dev,
            "inode": info.st_ino,
            "entries": runtime_stat_entries(destination),
        },
    )
    (destination / EPOCH_NAME).chmod(0o400)
    copied = file_inventory(destination)
    actual = RuntimeManifestV1.model_validate(
        runtime.model_dump(mode="python")
        | {
            "executable": executable,
            "helper": helper,
            "environment_sha256": inventory_digest(copied),
            "files": tuple(entry for entry in copied if entry.kind != "symlink"),
            "symlinks": tuple(entry for entry in copied if entry.kind == "symlink"),
        }
    )
    receipt = EnvironmentReceiptV1(
        contract_kind="novcheck-environment-receipt-v1",
        schema_version=1,
        destination=str(destination),
        source_inventory_sha256=source_digest,
        copied_inventory_sha256=inventory_digest(copied),
        source_environment_unchanged=True,
        runtime=actual,
    )
    # The manifest is separately hashed by each startup capability; it is not
    # recursively included in the inventory it describes.
    write_record_new(destination / "runtime-manifest.json", actual.model_dump(mode="json"))
    (destination / "runtime-manifest.json").chmod(0o400)
    destination.chmod(stat.S_IMODE(destination.stat().st_mode) & ~0o222)
    write_record_new(
        destination.parent / (destination.name + "-environment-receipt.json"),
        receipt.model_dump(mode="json"),
    )
    return receipt


def verify_locked_runtime_epoch(root: Path, manifest: dict[str, object]) -> bool:
    from scripts.recovery.test_cohort._entry_helper import verify_locked_metadata

    return verify_locked_metadata(root, manifest)


def build_native_entry(root: Path, evidence: Path) -> Path:
    """Only the three reviewed native units, through qualified direct tools."""
    from scripts.recovery.test_cohort import bootstrap

    root, evidence = root.resolve(), evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    directory = root / "scripts/recovery/test_cohort/native"
    sources = [directory / name for name in ("entry.c", "guardian.c", "protocol.c")]
    pins = {str(path): digest_file(path) for path in sources + [directory / "protocol.h"]}
    identity = hashlib.sha256(json.dumps(pins, sort_keys=True).encode()).hexdigest()
    python = Path(sys.base_prefix)
    include = python / "include/python3.12"
    library = python / "lib/libpython3.12.dylib"
    objects: list[Path] = []
    receipts: list[str] = []

    def execute_plan(label: str, arguments: list[str], output: Path) -> None:
        plan = ToolRecipeV1(
            profile="clang_plan",
            argv=(
                str(bootstrap.CLANG),
                "-###",
                "-isysroot",
                str(bootstrap.SDK),
                *arguments,
                "-o",
                str(output),
            ),
            source_digests=pins,
            output_paths=(str(output),),
            admission_identity=identity,
        )
        parent_path = evidence / f"{label}-plan/receipt.json"
        planned = bootstrap.run_tool_recipe(plan, root=root, evidence=parent_path.parent)
        if planned.state != "SUCCEEDED" or len(planned.planned_jobs) != 1:
            raise ValueError(f"native {label} compiler planning failed")
        job = planned.planned_jobs[0]
        profile = "clang_cc1" if label != "link" else "ld"
        actual = ToolRecipeV1(
            profile=profile,
            argv=job,
            source_digests=pins,
            output_paths=(str(output),),
            admission_identity=identity,
            plan_receipt=str(parent_path),
        )
        result = bootstrap.run_tool_recipe(actual, root=root, evidence=evidence / label)
        if result.state != "SUCCEEDED":
            raise ValueError(f"native {label} job failed; preserve actual receipt")
        receipts.extend([str(parent_path), str(evidence / label / "receipt.json")])

    with bootstrap.hard_deadline(125):
        for source in sources:
            output = evidence / f"{source.stem}-plan/{source.stem}.o"
            execute_plan(
                source.stem,
                [
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-pthread",
                    "-I",
                    str(include),
                    "-I",
                    str(directory),
                    "-c",
                    str(source),
                ],
                output,
            )
            objects.append(output)
            pins[str(output)] = digest_file(output)
        binary = evidence / "link-plan/python"
        execute_plan(
            "link",
            [
                *(str(path) for path in objects),
                str(library),
                f"-Wl,-rpath,{library.parent}",
                "-pthread",
            ],
            binary,
        )
    write_record_new(
        evidence / "build.json",
        {
            "contract_kind": "novcheck-native-entry-build-v1",
            "schema_version": 1,
            "executable": str(binary),
            "executable_sha256": digest_file(binary),
            "source_digests": pins,
            "compiler_receipts": receipts,
            "libpython": str(library),
            "libpython_sha256": digest_file(library),
            "python_header_sha256": digest_file(include / "Python.h"),
            "sdk": str(bootstrap.SDK),
            "sdk_settings_sha256": digest_file(bootstrap.SDK / "SDKSettings.json"),
        },
    )
    return binary
