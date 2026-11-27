"""Explicit verified prebuilt guard fixture; ordinary fixture builds are unchanged."""

import importlib.util
import json
import platform
from pathlib import Path
from typing import Protocol

from novelty_harness.web.macos_guard import build_native_guard, verify_native_guard
from scripts.recovery.test_cohort import bootstrap, environment


class TempDirectories(Protocol):
    def mktemp(self, basename: str) -> Path: ...


def guard_library(factory: TempDirectories, basename: str) -> Path:
    specification = importlib.util.find_spec("_novcheck_cohort_native")
    if specification is None:
        return build_native_guard(factory.mktemp(basename))
    if specification.origin != "built-in":
        raise ValueError("prebuilt fixture requires actual native test-entry authority")
    from scripts.recovery.test_cohort._entry_helper import native_bridge

    context = native_bridge().context()
    if context["role"] != 2:
        raise ValueError("prebuilt fixture is scoped to the actual pytest controller")
    manifest_path = Path(context["paths"][2]) / "runtime-manifest.json"
    if bootstrap.digest_file(manifest_path) != context["digests"][3]:
        raise ValueError("prebuilt runtime authority changed")
    manifest = json.loads(manifest_path.read_bytes())
    library = Path(context["paths"][4])
    receipt = library.with_suffix(".json")
    metadata = json.loads(receipt.read_bytes())
    actual_os = environment.observe_darwin_os()
    if (
        verify_native_guard(library) != manifest["guard_sha256"]
        or bootstrap.digest_file(receipt) != manifest["guard_receipt_sha256"]
        or metadata["source_sha256"] != manifest["guard_source_sha256"]
        or metadata["machine"] != platform.machine()
        or metadata["platform"] != manifest["platform"]
        or manifest.get("platform_provenance") != "GUARD_BUILD_WITH_NATIVE_DARWIN_COMPATIBILITY"
        or manifest.get("os_observation") != actual_os
        or not metadata["platform"].startswith("macOS-" + str(actual_os["product_version"]) + "-")
        or not metadata["compiler_version"]
        or not metadata["command"]
    ):
        raise ValueError("prebuilt guard source/binary/compiler/OS provenance differs")
    return library
