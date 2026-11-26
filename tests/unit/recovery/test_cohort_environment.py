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
