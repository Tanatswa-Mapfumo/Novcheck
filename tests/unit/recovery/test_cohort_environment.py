"""The copied runtime must have explicit, immutable and rechecked provenance."""

import hashlib
import importlib

import pytest


def module(name):
    try:
        return importlib.import_module(f"scripts.recovery.test_cohort.{name}")
    except ModuleNotFoundError as exc:
        pytest.fail(f"approved runtime interface missing: {exc.name}")


def runtime_values(tmp_path):
    return {
        "contract_kind": "novcheck-runtime-manifest-v1",
        "schema_version": 1,
        "source_root": str(tmp_path),
        "source_sha256": "11" * 32,
        "environment_sha256": "22" * 32,
        "executable": str(tmp_path / "built/python"),
        "executable_sha256": "33" * 32,
        "libpython": "/trusted/libpython3.12.dylib",
        "libpython_sha256": "44" * 32,
        "helper": str(tmp_path / "helper.py"),
        "helper_sha256": "55" * 32,
        "guard": str(tmp_path / "guard.dylib"),
        "guard_sha256": "66" * 32,
        "guard_source_sha256": "77" * 32,
        "guard_receipt_sha256": "88" * 32,
        "uv_lock_sha256": "99" * 32,
        "python_version": "3.12.13",
        "machine": "arm64",
        "platform": "recorded Darwin",
        "compiler_receipts": [str(tmp_path / "compiler/receipt.json")],
        "files": [],
        "symlinks": [],
    }


def runtime(tmp_path):
    models = module("models")
    assert hasattr(models, "RuntimeManifestV1"), "missing approved RuntimeManifestV1"
    return models.RuntimeManifestV1.model_validate(runtime_values(tmp_path))


def test_runtime_builder_refuses_existing_or_symlink_destination(tmp_path):
    manifest = runtime(tmp_path)
    environment = module("environment")
    destination = tmp_path / "existing"
    destination.mkdir()
    marker = destination / "preserved"
    marker.write_text("owner data")
    with pytest.raises(ValueError, match="fresh"):
        environment.build_test_environment(root=tmp_path, destination=destination, runtime=manifest)
    linked = tmp_path / "linked"
    linked.symlink_to(destination, target_is_directory=True)
    with pytest.raises(ValueError, match="fresh"):
        environment.build_test_environment(root=tmp_path, destination=linked, runtime=manifest)
    assert marker.read_text() == "owner data"


def test_runtime_contract_preserves_identity_and_rejects_unrecorded_settings(tmp_path):
    manifest = runtime(tmp_path)
    assert manifest.executable == tmp_path / "built/python"
    with pytest.raises(ValueError):
        manifest.executable = tmp_path / "original/python"
    values = runtime_values(tmp_path)
    values["memory_cap"] = 100
    with pytest.raises(ValueError):
        type(manifest).model_validate(values)


@pytest.mark.parametrize("change", ["bytes", "mode", "unlisted", "symlink"])
def test_runtime_inventory_rejects_changed_or_unlisted_files(tmp_path, change):
    environment = module("environment")
    package = tmp_path / "site-packages"
    package.mkdir()
    file = package / "trusted.py"
    file.write_text("VALUE = 1\n")
    inventory = environment.file_inventory(tmp_path)
    environment.verify_file_inventory(tmp_path, inventory)
    if change == "bytes":
        file.write_text("VALUE = 2\n")
    elif change == "mode":
        file.chmod(file.stat().st_mode ^ 0o100)
    elif change == "unlisted":
        (package / "unreviewed.pth").write_text("import os\n")
    else:
        target = tmp_path / "outside"
        target.write_text("different")
        file.unlink()
        file.symlink_to(target)
    with pytest.raises(ValueError, match="inventory"):
        environment.verify_file_inventory(tmp_path, inventory)


def test_helper_digest_uses_actual_bytes_not_a_reencoded_source(tmp_path):
    environment = module("environment")
    helper = tmp_path / "helper.py"
    helper.write_bytes(b"# unicode: \xc3\xa9\r\nVALUE = 1\r\n")
    digest = hashlib.sha256(helper.read_bytes()).hexdigest()
    assert environment.verified_helper_bytes(helper, digest) == helper.read_bytes()
    helper.write_bytes(b"# unicode: \xc3\xa9\nVALUE = 1\n")
    with pytest.raises(ValueError):
        environment.verified_helper_bytes(helper, digest)


def tiny_copied_runtime(tmp_path):
    environment = module("environment")
    models = module("models")
    source = tmp_path / ".venv"
    (source / "bin").mkdir(parents=True)
    original_python = tmp_path / "original-python"
    original_python.write_bytes(b"original fixture executable")
    (source / "bin/python").symlink_to(original_python)
    (source / "package.py").write_text("VALUE = 1\n")
    inputs = {
        "executable": tmp_path / "built-entry",
        "libpython": tmp_path / "libpython3.12.dylib",
        "helper": tmp_path / "helper.py",
        "guard": tmp_path / "guard.dylib",
    }
    for name, path in inputs.items():
        path.write_bytes(("fixture " + name).encode())
    guard_receipt = inputs["guard"].with_suffix(".json")
    guard_receipt.write_text("{}")
    lock = tmp_path / "uv.lock"
    lock.write_text("frozen fixture lock")
    values = runtime_values(tmp_path)
    for name, path in inputs.items():
        values[name] = str(path)
        values[name + "_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    values["guard_receipt_sha256"] = hashlib.sha256(guard_receipt.read_bytes()).hexdigest()
    values["uv_lock_sha256"] = hashlib.sha256(lock.read_bytes()).hexdigest()
    before = environment.file_inventory(source)
    values["environment_sha256"] = environment.inventory_digest(before)
    receipt = environment.build_test_environment(
        tmp_path, tmp_path / "runtime", models.RuntimeManifestV1.model_validate(values)
    )
    return environment, source, before, receipt


def test_copied_runtime_is_frozen_without_changing_the_source_environment(tmp_path):
    environment, source, before, receipt = tiny_copied_runtime(tmp_path)
    copied_file = tmp_path / "runtime/package.py"
    assert copied_file.stat().st_mode & 0o222 == 0
    assert (tmp_path / "runtime").stat().st_mode & 0o222 == 0
    with pytest.raises(PermissionError):
        copied_file.write_text("unapproved mutation")
    environment.verify_file_inventory(source, before)
    assert receipt.source_environment_unchanged


def test_fast_epoch_rejects_same_size_bytes_even_when_mtime_and_mode_are_restored(tmp_path):
    import os

    environment, _, _, receipt = tiny_copied_runtime(tmp_path)
    assert hasattr(environment, "verify_locked_runtime_epoch"), (
        "missing actual-stat runtime epoch gate"
    )
    runtime = tmp_path / "runtime"
    manifest = receipt.runtime.model_dump(mode="json")
    assert environment.verify_locked_runtime_epoch(runtime, manifest)
    file = runtime / "package.py"
    before = file.stat()
    file.chmod(0o644)
    file.write_text("VALUE = 2\n")
    file.chmod(before.st_mode & 0o7777)
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(RuntimeError, match="epoch"):
        environment.verify_locked_runtime_epoch(runtime, manifest)


def test_darwin_os_observation_uses_no_subprocess_helper(monkeypatch):
    import os
    import subprocess

    environment = module("environment")
    observer = getattr(environment, "observe_darwin_os", None)
    assert callable(observer), "missing helper-free native Darwin OS observation"

    def forbidden(*args, **kwargs):
        raise AssertionError("OS observation attempted a subprocess helper")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    actual = observer()
    assert actual["contract_kind"] == "novcheck-darwin-os-observation-v1"
    assert actual["uname"] == list(os.uname())
    assert actual["product_version"] and actual["uname"][0] == "Darwin"
