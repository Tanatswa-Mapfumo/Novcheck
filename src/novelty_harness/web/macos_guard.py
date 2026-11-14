"""Build the small native child guard from reviewed source; no runtime downloads."""

import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from importlib.resources import files
from pathlib import Path


def verify_native_guard(library: Path) -> str:
    receipt = library.with_suffix(".json")
    if library.is_symlink() or receipt.is_symlink():
        raise ValueError("native guard identity must not use symbolic links")
    metadata = json.loads(receipt.read_text())
    source = files("novelty_harness.web").joinpath("native", "macos_guard.c").read_bytes()
    binary_hash = hashlib.sha256(library.read_bytes()).hexdigest()
    if (
        metadata["source_sha256"] != hashlib.sha256(source).hexdigest()
        or metadata["binary_sha256"] != binary_hash
        or metadata["machine"] != platform.machine()
    ):
        raise RuntimeError("native guard identity differs")
    return binary_hash


def build_native_guard(directory: Path) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("the native Darwin guard requires macOS")
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise ValueError("native build directory must be private")
    source = files("novelty_harness.web").joinpath("native", "macos_guard.c")
    source_bytes = source.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    compiler = Path("/usr/bin/cc")
    version = subprocess.run(
        [str(compiler), "--version"], check=True, capture_output=True, text=True, timeout=10
    ).stdout
    target = directory / ("macos-guard-" + source_hash[:16] + ".dylib")
    receipt = target.with_suffix(".json")
    if target.exists() or receipt.exists():
        if target.is_symlink() or receipt.is_symlink():
            raise ValueError("native build must not use symbolic links")
        metadata = json.loads(receipt.read_text())
        if (
            metadata["source_sha256"] != source_hash
            or metadata["compiler_version"] != version
            or metadata["machine"] != platform.machine()
            or metadata["binary_sha256"] != hashlib.sha256(target.read_bytes()).hexdigest()
        ):
            raise RuntimeError("native build identity differs")
        return target
    descriptor, temporary = tempfile.mkstemp(prefix=".guard-", suffix=".dylib", dir=directory)
    os.close(descriptor)
    temporary_path = Path(temporary)
    command = [
        str(compiler),
        "-dynamiclib",
        "-pthread",
        "-Wall",
        "-Wextra",
        "-O2",
        "-o",
        str(temporary_path),
        str(source),
        "-lsandbox",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        (directory / "compiler.log").write_text(result.stdout + result.stderr)
        if result.returncode != 0:
            raise RuntimeError("native guard compilation failed; operation was not launched")
        temporary_path.chmod(0o600)
        metadata = {
            "source_sha256": source_hash,
            "binary_sha256": hashlib.sha256(temporary_path.read_bytes()).hexdigest(),
            "compiler_version": version,
            "command": command,
            "machine": platform.machine(),
            "platform": platform.platform(),
        }
        os.replace(temporary_path, target)
        receipt.write_text(json.dumps(metadata, indent=2) + "\n")
    finally:
        temporary_path.unlink(missing_ok=True)
    return target
